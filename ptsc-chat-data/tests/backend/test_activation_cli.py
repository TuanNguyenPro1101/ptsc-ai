"""Tests for scripts/issue_activation_key.py CLI."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPT = PROJECT_ROOT / "scripts" / "issue_activation_key.py"
BACKEND_DIR = PROJECT_ROOT / "backend"


def _run(args: list[str], db_path: Path) -> subprocess.CompletedProcess:
    env = {
        "DB_PATH": str(db_path),
        "PATH": "/usr/bin:/bin",  # minimal PATH
        "HOME": str(Path.home()),
    }
    return subprocess.run(
        [sys.executable, str(SCRIPT)] + args,
        capture_output=True,
        text=True,
        env=env,
    )


@pytest.fixture()
def fresh_db(tmp_path: Path) -> Path:
    """Return a path to a freshly migrated DB."""
    db_path = tmp_path / "test_cli.db"
    # Run migrations using the backend's run_migrations directly
    sys.path.insert(0, str(BACKEND_DIR))
    from sqlite_migrations import run_migrations  # type: ignore

    run_migrations(str(db_path))
    return db_path


class TestIssueKey:
    def test_issue_growth_key_prints_key(self, fresh_db: Path) -> None:
        result = _run(
            ["--tier", "growth", "--issued-by", "test", "--notes", "pytest"],
            fresh_db,
        )
        assert result.returncode == 0, result.stderr
        key = result.stdout.strip()
        assert key.startswith("ORCA-GROWTH-"), f"Unexpected key: {key!r}"
        assert len(key) == len("ORCA-GROWTH-") + 8

    def test_issue_key_with_email_and_list(self, fresh_db: Path) -> None:
        # Issue key
        issue = _run(
            ["--tier", "starter", "--email", "test@example.com", "--issued-by", "ci"],
            fresh_db,
        )
        assert issue.returncode == 0, issue.stderr
        key = issue.stdout.strip()

        # List — should show the key as unredeemed
        lst = _run(["--list"], fresh_db)
        assert lst.returncode == 0, lst.stderr
        assert key in lst.stdout
        assert "UNREDEEMED" in lst.stdout

    def test_lookup_existing_key(self, fresh_db: Path) -> None:
        # Issue key
        issue = _run(
            ["--tier", "business", "--issued-by", "ci", "--notes", "lookup test"],
            fresh_db,
        )
        assert issue.returncode == 0, issue.stderr
        key = issue.stdout.strip()

        # Lookup
        lookup = _run(["--lookup", key], fresh_db)
        assert lookup.returncode == 0, lookup.stderr
        assert key in lookup.stdout
        assert "business" in lookup.stdout
        assert "UNREDEEMED" in lookup.stdout

    def test_lookup_missing_key_returns_nonzero(self, fresh_db: Path) -> None:
        result = _run(["--lookup", "ORCA-GROWTH-NOTEXIST"], fresh_db)
        assert result.returncode != 0

    def test_duplicate_email_warns_but_succeeds(self, fresh_db: Path) -> None:
        args = ["--tier", "growth", "--email", "dup@test.com", "--issued-by", "ci"]
        r1 = _run(args, fresh_db)
        assert r1.returncode == 0
        r2 = _run(args, fresh_db)
        assert r2.returncode == 0
        # Second call should produce a warning on stderr
        assert "WARNING" in r2.stderr or "already" in r2.stderr.lower()
