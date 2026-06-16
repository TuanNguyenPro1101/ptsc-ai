"""Contract tests for backend/prompts package.

Guarantees that every advertised prompt + version is importable, non-empty,
and free of legacy brand mentions. New prompts added under ``backend/prompts/``
should add a matching entry below.
"""

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def test_all_prompts_and_versions_are_importable_and_non_empty() -> None:
    import prompts

    expected_pairs = [
        ("PLANNER_SYSTEM_PROMPT", "PLANNER_PROMPT_VERSION"),
        ("INSIGHT_SYSTEM_PROMPT", "INSIGHT_PROMPT_VERSION"),
        ("INSIGHT_EVIDENCE_APPEND", "INSIGHT_PROMPT_VERSION"),
        ("CHART_SYSTEM_PROMPT", "CHART_PROMPT_VERSION"),
        ("SQL_SYSTEM_PROMPT", "SQL_PROMPT_VERSION"),
        ("RAG_RERANK_SYSTEM_PROMPT", "RAG_RERANK_PROMPT_VERSION"),
        ("RAG_RERANK_USER_PROMPT", "RAG_RERANK_PROMPT_VERSION"),
    ]
    for prompt_name, version_name in expected_pairs:
        prompt = getattr(prompts, prompt_name, None)
        version = getattr(prompts, version_name, None)
        assert isinstance(prompt, str) and prompt.strip(), f"{prompt_name} is missing or empty"
        assert isinstance(version, str) and version.strip(), f"{version_name} is missing or empty"


def test_prompts_do_not_mention_legacy_customer_brand() -> None:
    """Per generic-branding policy: prompts must use neutral terms, not PTSC.

    Real domain content (sample-rag/, customer-specific docs) may still
    reference PTSC, but the LLM prompts shipped with the platform must not.
    """
    import prompts

    legacy_brand = "PTSC"
    prompt_attrs = [
        "PLANNER_SYSTEM_PROMPT",
        "INSIGHT_SYSTEM_PROMPT",
        "INSIGHT_EVIDENCE_APPEND",
        "CHART_SYSTEM_PROMPT",
        "SQL_SYSTEM_PROMPT",
        "RAG_RERANK_SYSTEM_PROMPT",
        "RAG_RERANK_USER_PROMPT",
    ]
    offenders = []
    for name in prompt_attrs:
        text = getattr(prompts, name, "")
        if legacy_brand in text:
            offenders.append(name)
    assert not offenders, f"Legacy brand '{legacy_brand}' found in prompts: {offenders}"


def test_domain_modules_re_export_prompts_for_backward_compat() -> None:
    """Existing call sites continued to work after extraction (no broken imports)."""
    import planner
    import insight
    import sql_engine
    import rag_reranker

    assert planner.PLANNER_SYSTEM_PROMPT
    assert planner.PLANNER_PROMPT_VERSION
    assert insight.INSIGHT_SYSTEM_PROMPT
    assert insight.INSIGHT_EVIDENCE_APPEND
    assert insight.INSIGHT_PROMPT_VERSION
    assert insight.CHART_SYSTEM_PROMPT
    assert insight.CHART_PROMPT_VERSION
    assert sql_engine.SQL_SYSTEM_PROMPT
    assert sql_engine.SQL_PROMPT_VERSION
    assert rag_reranker._SYSTEM_PROMPT
    assert rag_reranker._RERANK_PROMPT
    assert rag_reranker.RAG_RERANK_PROMPT_VERSION


def test_sql_prompt_has_required_placeholders() -> None:
    """sql_engine.py formats the SQL prompt with these placeholders."""
    import prompts

    for placeholder in ("{schema}", "{kpis}", "{max_rows}"):
        assert placeholder in prompts.SQL_SYSTEM_PROMPT, f"SQL prompt missing {placeholder}"


def test_rag_user_prompt_has_required_placeholders() -> None:
    """rag_reranker.py formats the user prompt with these placeholders."""
    import prompts

    for placeholder in ("{question}", "{n}", "{chunks_text}"):
        assert placeholder in prompts.RAG_RERANK_USER_PROMPT, f"RAG user prompt missing {placeholder}"


def test_chart_prompt_forces_line_or_area_for_time_axes() -> None:
    import prompts

    assert "line hoặc area" in prompts.CHART_SYSTEM_PROMPT
