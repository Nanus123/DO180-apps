"""Cross-platform de-duplication.

The same apartment is often advertised on several platforms. Listings with the
same offer type, postcode, street, room count and nearly identical area and
price are grouped; the cheapest copy becomes the primary entry and the others
are shown as "auch inseriert auf …".
"""

from __future__ import annotations

import re
import sqlite3
from collections import defaultdict

from .geo import fold

_STREET_SUFFIXES = [(r"strasse\b", "str"), (r"str\.", "str"), (r"\bstr\b", "str"),
                    (r"\bavenue\b", "av"), (r"\bav\.", "av"), (r"\bchemin\b", "ch"), (r"\bch\.", "ch")]


def normalize_street(street: str | None) -> str:
    if not street:
        return ""
    s = fold(street).replace("ß", "ss")
    for pattern, repl in _STREET_SUFFIXES:
        s = re.sub(pattern, repl, s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _similar(a: sqlite3.Row, b: sqlite3.Row) -> bool:
    if a["area_m2"] and b["area_m2"]:
        if abs(a["area_m2"] - b["area_m2"]) > max(3.0, 0.05 * a["area_m2"]):
            return False
    return abs(a["price"] - b["price"]) <= 0.06 * max(a["price"], b["price"])


def assign_groups(conn: sqlite3.Connection) -> dict:
    rows = conn.execute(
        "SELECT id, source, offer_type, zip, street, rooms, area_m2, price FROM listings"
    ).fetchall()
    buckets: dict[tuple, list] = defaultdict(list)
    updates: list[tuple] = []  # (group_id, is_primary, listing_id)
    groups = 0
    duplicates = 0
    for row in rows:
        street = normalize_street(row["street"])
        if not street or not row["zip"] or not re.search(r"\d", street):
            # Without a street address incl. house number we cannot match safely.
            updates.append((row["id"], 1, row["id"]))
            groups += 1
            continue
        buckets[(row["offer_type"], row["zip"], street, row["rooms"])].append(row)

    for items in buckets.values():
        clusters: list[list] = []
        for item in sorted(items, key=lambda r: (r["price"], r["id"])):
            for cluster in clusters:
                if item["source"] not in {m["source"] for m in cluster} and _similar(cluster[0], item):
                    cluster.append(item)
                    break
            else:
                clusters.append([item])
        for cluster in clusters:
            group_id = cluster[0]["id"]
            groups += 1
            for index, member in enumerate(cluster):
                updates.append((group_id, 1 if index == 0 else 0, member["id"]))
            duplicates += len(cluster) - 1

    conn.executemany("UPDATE listings SET group_id = ?, is_primary = ? WHERE id = ?", updates)
    conn.commit()
    return {"groups": groups, "duplicates": duplicates}
