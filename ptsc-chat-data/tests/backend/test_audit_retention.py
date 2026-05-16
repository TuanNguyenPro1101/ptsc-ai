"""Audit log retention background task tests (P1/A5)."""

import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main as backend_main


def _seed_audit_log(conn: sqlite3.Connection, *, query_id: str, days_old: int) -> None:
    ts = (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days_old)).isoformat() + "Z"
    conn.execute(
        """
        INSERT INTO audit_log (
            query_id, user_id, user_role, session_id, question, sql,
            tables_used, row_count, duration_ms, connector, status, error, created_at
        ) VALUES (?, 'u1', 'analyst', 'sess', 'q', 'SELECT 1', '[]', 0, 0, 'sqlite', 'ok', NULL, ?)
        """,
        (query_id, ts),
    )


def test_purge_audit_log_drops_rows_older_than_retention_days(tmp_path, monkeypatch) -> None:
    db_file = tmp_path / "ptsc.db"
    monkeypatch.setattr(backend_main, "DB_PATH", str(db_file))
    monkeypatch.setattr(backend_main.settings, "AUDIT_RETENTION_DAYS", 30)
    monkeypatch.setattr(backend_main.settings, "OPERATIONS_STORE", "sqlite")

    backend_main._ensure_pilot_tables()

    with sqlite3.connect(db_file) as conn:
        _seed_audit_log(conn, query_id="old-1", days_old=120)
        _seed_audit_log(conn, query_id="old-2", days_old=45)
        _seed_audit_log(conn, query_id="recent-1", days_old=1)
        conn.commit()

    removed = backend_main._purge_audit_log_sync()
    assert removed == 2

    with sqlite3.connect(db_file) as conn:
        rows = conn.execute("SELECT query_id FROM audit_log ORDER BY query_id").fetchall()
    assert [r[0] for r in rows] == ["recent-1"]


def test_purge_is_noop_when_retention_disabled(tmp_path, monkeypatch) -> None:
    db_file = tmp_path / "ptsc.db"
    monkeypatch.setattr(backend_main, "DB_PATH", str(db_file))
    monkeypatch.setattr(backend_main.settings, "AUDIT_RETENTION_DAYS", 0)
    monkeypatch.setattr(backend_main.settings, "OPERATIONS_STORE", "sqlite")

    backend_main._ensure_pilot_tables()
    with sqlite3.connect(db_file) as conn:
        _seed_audit_log(conn, query_id="ancient", days_old=999)
        conn.commit()

    removed = backend_main._purge_audit_log_sync()
    assert removed == 0
