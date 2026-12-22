import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="cockpit-test-"))
os.environ["OFFLINE_MODE"] = "1"
os.environ["OLLAMA_URL"] = "http://127.0.0.1:1"      # nothing listens here
os.environ["ALLOWED_HOSTS"] = "testserver,localhost"

import pytest


@pytest.fixture(scope="module")
def client(request):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        response = c.post("/api/profiles", json={"name": request.module.__name__, "password": "secret-123"})
        assert response.status_code == 200
        yield c
