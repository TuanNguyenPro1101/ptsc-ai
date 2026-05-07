import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main


def test_startup_without_openai_api_key(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(main.settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "ptsc_demo.db"))

    with TestClient(main.app) as client:
        response = client.get("/api/health")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"
