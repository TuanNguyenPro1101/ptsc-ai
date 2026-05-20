"""Trial cost-saved estimate is cache-only (honest) rather than the inflated
analyst-hour valuation that made the trial card look random. Trial entitlement
display (50 queries / no RAG / no invite) is rendered on the frontend, so
seat/RAG enforcement limits are intentionally NOT altered here."""
import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main


def test_trial_usage_limits_and_cost(tmp_path) -> None:
    original = (main.DB_PATH, main.settings.DB_PATH, main.settings.OPENAI_API_KEY,
                main.settings.APP_API_KEY, main.settings.DATA_CONNECTOR, main.settings.OPERATIONS_STORE)
    main.DB_PATH = str(tmp_path / "trial_usage.db")
    main.settings.DB_PATH = main.DB_PATH
    main.settings.OPENAI_API_KEY = "sk-test-key"
    main.settings.APP_API_KEY = "local-secret"
    main.settings.DATA_CONNECTOR = "sqlite"
    main.settings.OPERATIONS_STORE = "sqlite"

    try:
        with TestClient(main.app) as client:
            create = client.post(
                "/api/auth/post-signup",
                headers={"X-App-Key": "local-secret"},
                json={
                    "user_id": "trial@example.com", "email": "trial@example.com",
                    "org_name": "Trial Co", "org_id": "trial-co",
                    "industry": "heavy_industry", "role": "trial", "plan": "trial",
                },
            )
            assert create.status_code == 200

            res = client.get(
                "/api/orgs/current/usage",
                headers={"X-App-Key": "local-secret", "X-PTSC-Org-Id": "trial-co"},
            )
            assert res.status_code == 200
            usage = res.json()
            assert usage["plan"] == "trial"
            # Fresh trial has no cache hits → honest $0 saved (cache-only formula,
            # not the inflated analyst-hour valuation).
            assert usage["usage"]["estimated_cost_saved_usd"] == 0.0
    finally:
        (main.DB_PATH, main.settings.DB_PATH, main.settings.OPENAI_API_KEY,
         main.settings.APP_API_KEY, main.settings.DATA_CONNECTOR, main.settings.OPERATIONS_STORE) = original
