"""Prod QA round 3 (#6/#7 sub-fix): app-level logger.info() must reach stdout.

Uvicorn configures only its own named loggers and leaves the ROOT logger
unconfigured, so module-level INFO logs (e.g. the ``chart_drill:`` drill
diagnostics) were silently dropped on prod. ``_configure_app_logging`` sets the
root logger to INFO and attaches a stdout StreamHandler when none exists.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main


def test_configure_app_logging_emits_info_when_root_unconfigured(capsys):
    """Simulate the prod state (root unconfigured at WARNING, no handlers) →
    after _configure_app_logging, an app INFO log reaches stdout."""
    root = logging.getLogger()
    saved_handlers = list(root.handlers)
    saved_level = root.level
    try:
        root.handlers.clear()
        root.setLevel(logging.WARNING)

        main._configure_app_logging()

        assert root.level == logging.INFO
        assert any(isinstance(h, logging.StreamHandler) for h in root.handlers)

        logging.getLogger("chart_drill").info("chart_drill: probe-line")
        out = capsys.readouterr().out
        assert "chart_drill: probe-line" in out
    finally:
        root.handlers[:] = saved_handlers
        root.setLevel(saved_level)


def test_configure_app_logging_is_idempotent_no_duplicate_stream_handler():
    """Calling it when a StreamHandler already exists must not stack handlers."""
    root = logging.getLogger()
    saved_handlers = list(root.handlers)
    saved_level = root.level
    try:
        root.handlers.clear()
        existing = logging.StreamHandler(sys.stdout)
        root.addHandler(existing)

        main._configure_app_logging()

        stream_handlers = [h for h in root.handlers if isinstance(h, logging.StreamHandler)]
        assert len(stream_handlers) == 1
        assert root.level == logging.INFO
    finally:
        root.handlers[:] = saved_handlers
        root.setLevel(saved_level)
