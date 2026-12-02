"""Ingestion pipeline: fetch -> normalise/enrich -> store -> de-duplicate -> (re)train.

CLI:
    python -m app.ingest                       # sources from $SOURCES (default: demo)
    python -m app.ingest --sources flatfox,homegate --transit
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
from datetime import datetime, timezone

from . import db, dedup, enrichment
from .config import Settings
from .ml import price_model
from .sources import build_sources
from .transit import TransitClient

log = logging.getLogger(__name__)


def run_ingest(conn: sqlite3.Connection, settings: Settings, source_names: list[str] | None = None,
               transit: bool | None = None) -> dict:
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    use_transit = settings.transit_enrich if transit is None else transit
    transit_client = TransitClient(conn, delay_s=0.3) if use_transit else None
    transit_lookups = 0
    stats: dict = {"started_at": started, "sources": {}}

    try:
        for adapter in build_sources(settings, source_names):
            source_stats = {"fetched": 0, "stored": 0, "skipped": 0, "error": None}
            rows: list[dict] = []
            seen_sources: set[str] = set()
            try:
                for raw in adapter.fetch():
                    source_stats["fetched"] += 1
                    row = enrichment.normalize(raw, now=started) if raw else None
                    if row is None:
                        source_stats["skipped"] += 1
                        continue
                    if (transit_client and row["transit_distance_m"] is None
                            and transit_lookups < settings.transit_max_lookups):
                        transit_lookups += 1
                        transit_client.enrich(row)
                    rows.append(row)
                    seen_sources.add(row["source"])
                    if len(rows) >= 500:
                        source_stats["stored"] += db.upsert_listings(conn, rows)
                        rows = []
                source_stats["stored"] += db.upsert_listings(conn, rows)
                # Listings no longer offered by a successfully fetched source are removed.
                if adapter.name == "demo":
                    conn.execute("DELETE FROM listings WHERE is_demo = 1 AND last_seen < ?", (started,))
                else:
                    for src in seen_sources:
                        conn.execute("DELETE FROM listings WHERE source = ? AND is_demo = 0 AND last_seen < ?",
                                     (src, started))
                conn.commit()
            except Exception as exc:  # one failing source must not stop the others
                log.exception("Quelle %s fehlgeschlagen", adapter.name)
                source_stats["error"] = str(exc)
                conn.rollback()
            stats["sources"][adapter.name] = source_stats
    finally:
        if transit_client:
            transit_client.close()

    stats["dedup"] = dedup.assign_groups(conn)
    stats["transit_lookups"] = transit_lookups
    stats["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn.execute("INSERT INTO ingest_runs (started_at, finished_at, stats) VALUES (?, ?, ?)",
                 (started, stats["finished_at"], json.dumps(stats)))
    conn.commit()
    return stats


def refresh(conn: sqlite3.Connection, settings: Settings, source_names: list[str] | None = None,
            transit: bool | None = None) -> tuple[dict, dict]:
    stats = run_ingest(conn, settings, source_names, transit)
    models = price_model.train_all(conn, settings.model_dir)
    stats["models"] = {k: m.metrics for k, m in models.items()}
    return stats, models


def main() -> None:
    parser = argparse.ArgumentParser(description="Inserate importieren und KI-Modell trainieren")
    parser.add_argument("--sources", help="Kommagetrennt, z.B. demo,flatfox,homegate")
    parser.add_argument("--transit", action="store_true", help="ÖV-Daten via transport.opendata.ch ergänzen")
    parser.add_argument("--no-train", action="store_true", help="Modell nicht neu trainieren")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    settings = Settings.from_env()
    conn = db.connect(settings.database_path)
    db.init_db(conn)
    names = [s.strip().lower() for s in args.sources.split(",")] if args.sources else None
    transit = True if args.transit else None
    if args.no_train:
        stats = run_ingest(conn, settings, names, transit)
    else:
        stats, _ = refresh(conn, settings, names, transit)
    print(json.dumps(stats, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
