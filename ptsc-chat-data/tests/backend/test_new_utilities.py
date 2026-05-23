"""Tests for definitions_store.py and rag_embeddings.py.

definitions_store: org-scoped metric/column definition management with
  per-tenant YAML overrides. All tests mock the file-system/DB dependencies.

rag_embeddings: multi-backend embedding router (local-hash, OpenAI, e5).
  Tests use only the local-hash-v1 backend (offline, no external deps).
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import definitions_store
import rag_embeddings
import metric_registry
import org_store
from request_context import RequestContext, request_context_scope


# ═══════════════════════════════════════════════════════════════════════════════
# metric_registry.get_current_org_template — template context resolution
# ═══════════════════════════════════════════════════════════════════════════════

def test_known_templates_includes_all_four_templates() -> None:
    known = metric_registry._known_templates()
    for slug in (
        "heavy_industry",
        "commerce_logistics",
        "real_estate_services",
        "mechanical_manufacturing",
    ):
        assert slug in known, f"{slug} missing from known templates"


def test_get_current_org_template_resolves_mechanical_manufacturing() -> None:
    """Regression: a 4th template (mechanical_manufacturing) used to be absent from
    the hardcoded allowlist, so its workspaces silently fell back to heavy_industry
    and every query targeted fact_project_finance (a non-existent table)."""
    with request_context_scope(RequestContext(org_id="mech-org")):
        with patch.object(
            org_store,
            "get_org",
            return_value={"org_id": "mech-org", "industry": "mechanical_manufacturing"},
        ):
            assert metric_registry.get_current_org_template() == "mechanical_manufacturing"


# ═══════════════════════════════════════════════════════════════════════════════
# definitions_store
# ═══════════════════════════════════════════════════════════════════════════════

# ── _humanize ─────────────────────────────────────────────────────────────────

def test_humanize_converts_snake_to_title() -> None:
    assert definitions_store._humanize("contract_value") == "Contract Value"


def test_humanize_handles_empty_string() -> None:
    assert definitions_store._humanize("") == ""


def test_humanize_handles_already_title() -> None:
    assert definitions_store._humanize("Revenue") == "Revenue"


# ── _template_slug_for_org ────────────────────────────────────────────────────

def test_template_slug_uses_explicit_slug_when_provided() -> None:
    with patch.object(definitions_store, "get_org", return_value={"industry": "heavy_industry"}):
        result = definitions_store._template_slug_for_org("org-1", "commerce_logistics")
    assert result == "commerce_logistics"


def test_template_slug_falls_back_to_org_industry() -> None:
    with patch.object(definitions_store, "get_org", return_value={"industry": "real_estate_services"}):
        result = definitions_store._template_slug_for_org("org-1", None)
    assert result == "real_estate_services"


def test_template_slug_falls_back_to_default_when_org_missing() -> None:
    with (
        patch.object(definitions_store, "get_org", return_value=None),
        patch.object(definitions_store, "get_current_org_template", return_value="heavy_industry"),
    ):
        result = definitions_store._template_slug_for_org("org-missing", None)
    assert result == "heavy_industry"


# ── get_org_definitions ───────────────────────────────────────────────────────

def _mock_get_org_definitions(org_id: str = "org-test"):
    """Patch all IO dependencies for get_org_definitions and return the result."""
    mock_path = MagicMock()
    mock_path.exists.return_value = False

    with (
        patch.object(definitions_store, "get_org", return_value={"industry": "heavy_industry"}),
        patch.object(definitions_store, "load_override_payload", return_value={}),
        patch.object(definitions_store, "load_effective_metric_records", return_value=[
            {"name": "revenue", "label": "Revenue", "overridden": False},
            {"name": "cost", "label": "Cost", "overridden": True},
        ]),
        patch.object(definitions_store, "_template_column_records", return_value=[
            {"table_name": "dim_project", "column_name": "project_id", "label": "Project ID", "overridden": False},
        ]),
        patch.object(definitions_store, "override_file_path", return_value=mock_path),
    ):
        return definitions_store.get_org_definitions(org_id)


def test_get_org_definitions_returns_required_keys() -> None:
    result = _mock_get_org_definitions()
    for key in ("org_id", "template_slug", "metrics", "columns",
                "metric_override_count", "column_override_count"):
        assert key in result, f"Missing key '{key}' in result"


def test_get_org_definitions_counts_overrides_correctly() -> None:
    result = _mock_get_org_definitions()
    # 1 out of 2 metrics is overridden
    assert result["metric_override_count"] == 1
    # 0 out of 1 column is overridden
    assert result["column_override_count"] == 0


def test_get_org_definitions_includes_notes() -> None:
    result = _mock_get_org_definitions()
    assert isinstance(result["notes"], list)
    assert len(result["notes"]) > 0


def test_get_org_definitions_override_file_is_none_when_not_exists() -> None:
    result = _mock_get_org_definitions()
    # mock_path.exists() == False → override_file should be None
    assert result["override_file"] is None


# ── update_org_definitions ────────────────────────────────────────────────────

def test_update_org_definitions_persists_metric_label_override(tmp_path: Path) -> None:
    """update_org_definitions stores a metric label override and reflects it in the result."""
    saved: list[dict] = []

    def _capture_save(org_id, payload):
        saved.append(dict(payload))

    def _load_payload(org_id):
        return saved[-1] if saved else {}

    mock_path = MagicMock()
    mock_path.exists.return_value = False

    with (
        patch.object(definitions_store, "get_org", return_value={"industry": "heavy_industry"}),
        patch.object(definitions_store, "load_override_payload", side_effect=_load_payload),
        patch.object(definitions_store, "save_override_payload", side_effect=_capture_save),
        patch.object(definitions_store, "load_effective_metric_records", return_value=[
            {"name": "revenue", "label": "Revenue", "overridden": False},
        ]),
        patch.object(definitions_store, "_template_column_records", return_value=[]),
        patch.object(definitions_store, "override_file_path", return_value=mock_path),
    ):
        definitions_store.update_org_definitions(
            org_id="org-test",
            metric_updates=[{"name": "revenue", "label": "Doanh thu"}],
        )

    assert saved, "save_override_payload was not called"
    metric_overrides = saved[-1].get("metrics", {})
    assert "revenue" in metric_overrides
    assert metric_overrides["revenue"]["label"] == "Doanh thu"


def test_update_org_definitions_clears_metric_override() -> None:
    """clear_override=True removes the entry from the stored overrides."""
    saved: list[dict] = []
    initial_payload = {"metrics": {"revenue": {"label": "Doanh thu"}}, "columns": {}}

    def _load_payload(org_id):
        return dict(saved[-1]) if saved else dict(initial_payload)

    def _capture_save(org_id, payload):
        saved.append(dict(payload))

    mock_path = MagicMock()
    mock_path.exists.return_value = False

    with (
        patch.object(definitions_store, "get_org", return_value={"industry": "heavy_industry"}),
        patch.object(definitions_store, "load_override_payload", side_effect=_load_payload),
        patch.object(definitions_store, "save_override_payload", side_effect=_capture_save),
        patch.object(definitions_store, "load_effective_metric_records", return_value=[]),
        patch.object(definitions_store, "_template_column_records", return_value=[]),
        patch.object(definitions_store, "override_file_path", return_value=mock_path),
    ):
        definitions_store.update_org_definitions(
            org_id="org-test",
            metric_updates=[{"name": "revenue", "clear_override": True}],
        )

    assert saved
    assert "revenue" not in saved[-1].get("metrics", {})


def test_update_org_definitions_skips_metric_with_no_name() -> None:
    """Metric update entries without a name are silently skipped."""
    saved: list[dict] = []

    with (
        patch.object(definitions_store, "get_org", return_value={"industry": "heavy_industry"}),
        patch.object(definitions_store, "load_override_payload", return_value={}),
        patch.object(definitions_store, "save_override_payload", lambda org_id, p: saved.append(p)),
        patch.object(definitions_store, "load_effective_metric_records", return_value=[]),
        patch.object(definitions_store, "_template_column_records", return_value=[]),
        patch.object(definitions_store, "override_file_path", return_value=MagicMock(exists=lambda: False)),
    ):
        definitions_store.update_org_definitions(
            org_id="org-test",
            metric_updates=[{"label": "No Name Here"}],
        )

    assert saved
    assert saved[-1].get("metrics", {}) == {}


# ═══════════════════════════════════════════════════════════════════════════════
# rag_embeddings
# ═══════════════════════════════════════════════════════════════════════════════

@pytest.fixture(autouse=True)
def _force_local_hash():
    """Override RAG_EMBEDDING_MODEL to local-hash-v1 for every test in this module."""
    original = rag_embeddings.embedding_model_name()
    rag_embeddings.settings.RAG_EMBEDDING_MODEL = "local-hash-v1"
    try:
        yield
    finally:
        rag_embeddings.settings.RAG_EMBEDDING_MODEL = original


# ── embedding_model_name / embedding_dim ──────────────────────────────────────

def test_embedding_model_name_returns_local_hash() -> None:
    assert rag_embeddings.embedding_model_name() == "local-hash-v1"


def test_embedding_dim_is_256_for_local_hash() -> None:
    assert rag_embeddings.embedding_dim() == 256


def test_embedding_dim_is_1536_for_openai() -> None:
    rag_embeddings.settings.RAG_EMBEDDING_MODEL = "text-embedding-3-small"
    assert rag_embeddings.embedding_dim() == 1536


def test_embedding_dim_is_768_for_e5() -> None:
    rag_embeddings.settings.RAG_EMBEDDING_MODEL = "multilingual-e5-base"
    assert rag_embeddings.embedding_dim() == 768


# ── embed_texts ───────────────────────────────────────────────────────────────

def test_embed_texts_returns_one_vector_per_input() -> None:
    texts = ["hello", "world", "PTSC doanh thu"]
    result = rag_embeddings.embed_texts(texts)
    assert len(result) == 3


def test_embed_texts_each_vector_has_correct_dimension() -> None:
    result = rag_embeddings.embed_texts(["test"])
    assert len(result[0]) == 256


def test_embed_texts_returns_list_of_floats() -> None:
    result = rag_embeddings.embed_texts(["abc"])
    assert all(isinstance(v, float) for v in result[0])


def test_embed_texts_empty_string_does_not_crash() -> None:
    result = rag_embeddings.embed_texts([""])
    assert len(result) == 1
    assert len(result[0]) == 256


def test_embed_texts_returns_different_vectors_for_different_inputs() -> None:
    """The local hash backend is deterministic but distinct for different inputs."""
    a = rag_embeddings.embed_texts(["revenue"])
    b = rag_embeddings.embed_texts(["cost"])
    assert a[0] != b[0]


def test_embed_texts_is_deterministic() -> None:
    """Same input → same output (no randomness)."""
    a = rag_embeddings.embed_texts(["doanh thu tháng 3"])
    b = rag_embeddings.embed_texts(["doanh thu tháng 3"])
    assert a == b


# ── embed_one ─────────────────────────────────────────────────────────────────

def test_embed_one_returns_single_vector() -> None:
    result = rag_embeddings.embed_one("test query")
    assert isinstance(result, list)
    assert len(result) == 256


# ── embed_query ───────────────────────────────────────────────────────────────

def test_embed_query_returns_same_as_embed_one_for_local_hash() -> None:
    """For local-hash-v1, embed_query and embed_one are symmetric."""
    a = rag_embeddings.embed_query("test query")
    b = rag_embeddings.embed_one("test query")
    assert a == b


# ── to_pgvector ───────────────────────────────────────────────────────────────

def test_to_pgvector_formats_correctly() -> None:
    result = rag_embeddings.to_pgvector([1.0, 2.5, -0.333333])
    assert result.startswith("[")
    assert result.endswith("]")
    assert "1.000000" in result
    assert "2.500000" in result


def test_to_pgvector_is_parseable_back_to_floats() -> None:
    vec = [0.1, 0.2, 0.3]
    pg = rag_embeddings.to_pgvector(vec)
    parsed = [float(x) for x in pg.strip("[]").split(",")]
    assert len(parsed) == 3
    assert all(abs(a - b) < 1e-5 for a, b in zip(parsed, vec))


# ── error cases ───────────────────────────────────────────────────────────────

def test_embed_texts_raises_for_unsupported_model() -> None:
    """Unknown model name → RuntimeError (not a silent wrong result)."""
    rag_embeddings.settings.RAG_EMBEDDING_MODEL = "completely-unknown-model-xyz"
    with pytest.raises(RuntimeError, match="Unsupported"):
        rag_embeddings.embed_texts(["test"])


def test_openai_backend_raises_without_api_key() -> None:
    """text-embedding-3-small with no OPENAI_API_KEY → RuntimeError."""
    rag_embeddings.settings.RAG_EMBEDDING_MODEL = "text-embedding-3-small"
    original_key = rag_embeddings.settings.OPENAI_API_KEY
    original_client = rag_embeddings._openai_client
    rag_embeddings._openai_client = None  # force re-init
    rag_embeddings.settings.OPENAI_API_KEY = ""
    try:
        with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
            rag_embeddings.embed_texts(["test"])
    finally:
        rag_embeddings.settings.OPENAI_API_KEY = original_key
        rag_embeddings._openai_client = original_client
