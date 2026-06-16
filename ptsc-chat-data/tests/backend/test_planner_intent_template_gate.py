from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from planner import heuristic_plan
from request_context import RequestContext, request_context_scope


def test_mechanical_asset_keyword_does_not_resolve_heavy_asset_intent() -> None:
    with request_context_scope(RequestContext(org_id="mechanical_manufacturing")):
        plan = heuristic_plan("chi tiết tình hình tài sản")
    assert plan.intent == "generic"


def test_heavy_asset_keyword_still_resolves_asset_intent() -> None:
    with request_context_scope(RequestContext(org_id="heavy_industry")):
        plan = heuristic_plan("chi tiết tình hình tài sản")
    assert plan.intent == "asset"
