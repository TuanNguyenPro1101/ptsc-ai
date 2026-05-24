"""Eval suite configuration."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
GOLDEN_SETS_DIR = EVAL_DIR / "regression" / "golden_sets"
REPORTS_DIR = EVAL_DIR / "reports"

TEMPLATES = [
    "heavy_industry",
    "commerce_logistics",
    "real_estate_services",
    "mechanical_manufacturing",
]


@dataclass
class EvalConfig:
    """Configuration for an eval run."""

    templates: list[str] = field(default_factory=lambda: list(TEMPLATES))
    ci_mode: bool = False
    fail_on_regression: bool = False
    diff_mode: bool = False
    update_baseline: bool = False
    # Thresholds
    regression_tolerance: float = 0.05  # 5% answer drift allowed
    semantic_drift_threshold: float = 0.15  # cosine distance threshold
    min_pass_rate: float = 0.90  # 90% of golden questions must pass
