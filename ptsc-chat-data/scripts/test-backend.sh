#!/usr/bin/env bash
#
# Run the backend test suite locally with CI-parity environment.
#
# WHY THIS EXISTS — the committed ptsc-chat-data/.env points config at the LIVE
# Supabase Postgres + Redis and carries a real OPENAI_API_KEY. pydantic-settings
# auto-loads that file (config.py `_ENV_FILE`), so a naive `pytest tests/backend`:
#   * hangs ~6.5 min in COLLECTION at 0% CPU — import-time code opens real
#     Postgres/Redis connections that time out/retry; and
#   * makes REAL OpenAI calls during execution (un-mocked LLM paths) → 40+ min.
# CI is fast because the runner has NO .env and sets OPENAI_API_KEY=test-key.
#
# Env-var overrides alone are NOT enough: subprocess-based tests (e.g.
# test_activation_cli.py) launch the CLI with a minimal explicit env and re-read
# .env from disk, ignoring shell overrides. So we move .env aside for the run
# (restored on ANY exit via trap) — reproducing CI exactly: fast AND fully green.
#
# Usage:  bash scripts/test-backend.sh [pytest args...]
#   e.g.  bash scripts/test-backend.sh -q
#         bash scripts/test-backend.sh tests/backend/test_activation_cli.py -v
#
set -uo pipefail

cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"   # -> ptsc-chat-data

ENV_FILE=".env"
BAK=".env.testbak.$$"
restore() { [ -f "$BAK" ] && mv -f "$BAK" "$ENV_FILE"; }
trap restore EXIT INT TERM
[ -f "$ENV_FILE" ] && mv "$ENV_FILE" "$BAK"

OPENAI_API_KEY=test-key .venv/bin/python -m pytest tests/backend -p no:cacheprovider "$@"
exit $?
