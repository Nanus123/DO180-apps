import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="cockpit-test-"))
os.environ["OFFLINE_MODE"] = "1"
os.environ["OLLAMA_URL"] = "http://127.0.0.1:1"      # nothing listens here
os.environ["ALLOWED_HOSTS"] = "testserver,localhost"
