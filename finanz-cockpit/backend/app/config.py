"""Runtime settings, all overridable through environment variables."""
import os
from pathlib import Path


def _flag(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


DATA_DIR = Path(os.getenv("DATA_DIR", "./data")).resolve()
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "cockpit.db"
STATIC_DIR = Path(os.getenv("STATIC_DIR", "./static")).resolve()

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://host.docker.internal:11434").rstrip("/")
DEFAULT_MODEL = os.getenv("OLLAMA_MODEL", "")
# Your own SearXNG instance, used for company news. Empty disables web research.
SEARXNG_URL = os.getenv("SEARXNG_URL", "http://host.docker.internal:8080").rstrip("/")
EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "bge-m3")
NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX", "32768"))

# When set, the app makes no request to the internet at all.
OFFLINE_MODE = _flag("OFFLINE_MODE")

# Host headers the app answers to. Protects against DNS-rebinding attacks.
ALLOWED_HOSTS = {h.strip() for h in os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]").split(",") if h.strip()}

MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_MB", "40")) * 1024 * 1024


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
