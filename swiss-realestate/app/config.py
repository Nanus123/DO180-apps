"""Runtime configuration, read from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = BASE_DIR / "data"


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "ja"}


def _env_list(name: str, default: list[str]) -> list[str]:
    value = os.getenv(name)
    if not value:
        return list(default)
    return [part.strip().lower() for part in value.split(",") if part.strip()]


@dataclass
class Settings:
    database_path: Path = DEFAULT_DATA_DIR / "listings.db"
    model_dir: Path = DEFAULT_DATA_DIR / "models"
    # Which source adapters to ingest from, e.g. ["demo"] or ["flatfox", "homegate"].
    sources: list[str] = field(default_factory=lambda: ["demo"])
    demo_listings: int = 2500
    demo_seed: int = 7
    # Seed the database and train the model on startup when the database is empty.
    auto_seed: bool = True
    # Look up the nearest public-transport stop via transport.opendata.ch.
    transit_enrich: bool = False
    transit_max_lookups: int = 500
    flatfox_max_pages: int = 20
    # Extra query parameters for the Flatfox API, e.g. "object_category=APARTMENT&offer_type=RENT".
    flatfox_params: str = ""
    request_delay_s: float = 1.0
    # Protects POST /api/admin/refresh. Empty = no protection (local development only).
    admin_token: str = ""

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_path=Path(os.getenv("DATABASE_PATH", str(DEFAULT_DATA_DIR / "listings.db"))),
            model_dir=Path(os.getenv("MODEL_DIR", str(DEFAULT_DATA_DIR / "models"))),
            sources=_env_list("SOURCES", ["demo"]),
            demo_listings=int(os.getenv("DEMO_LISTINGS", "2500")),
            demo_seed=int(os.getenv("DEMO_SEED", "7")),
            auto_seed=_env_bool("AUTO_SEED", True),
            transit_enrich=_env_bool("TRANSIT_ENRICH", False),
            transit_max_lookups=int(os.getenv("TRANSIT_MAX_LOOKUPS", "500")),
            flatfox_max_pages=int(os.getenv("FLATFOX_MAX_PAGES", "20")),
            flatfox_params=os.getenv("FLATFOX_PARAMS", ""),
            request_delay_s=float(os.getenv("REQUEST_DELAY_S", "1.0")),
            admin_token=os.getenv("ADMIN_TOKEN", ""),
        )
