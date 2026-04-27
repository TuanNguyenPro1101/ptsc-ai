import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from conversation_context import SessionContextStore
from metadata_registry import QUERY_COMPILER, REGISTRY


def test_entity_registry_contains_required_entities() -> None:
    expected = {
        "business_unit",
        "customer",
        "service_type",
        "employee",
        "vendor",
        "asset",
        "project",
        "contract",
        "work_package",
    }
    actual = {spec.entity_type for spec in REGISTRY.entities}
    assert expected.issubset(actual)

    project_spec = REGISTRY.entity_by_type["project"]
    assert project_spec.table == "dim_project"
    assert project_spec.id_field == "project_id"
    assert project_spec.label_field == "project_name"


def test_relationship_graph_resolves_derived_paths() -> None:
    path_customer_vendor = REGISTRY.relationship_graph.find_path("dim_customer", "dim_vendor")
    assert path_customer_vendor is not None
    assert "dim_contract" in path_customer_vendor.tables
    assert "fact_purchase_order" in path_customer_vendor.tables

    path_project_asset = REGISTRY.relationship_graph.find_path("dim_project", "dim_asset")
    assert path_project_asset is not None
    assert "fact_asset_utilization" in path_project_asset.tables


def test_query_compiler_relationship_lookup_sql() -> None:
    context = {
        "resolved_reference": {
            "operation": "relationship_lookup",
            "source_scope": {
                "key_field": "vendor_id",
                "scope_ids": ["VND-001", "VND-002"],
            },
        }
    }
    sql, debug = QUERY_COMPILER.compile_relationship_lookup(
        source_entity_type="vendor",
        target_entity_type="customer",
        conversation_context=context,
        limit=15,
    )
    assert sql is not None
    assert "FROM dim_vendor" in sql
    assert "JOIN fact_purchase_order" in sql
    assert "JOIN dim_contract" in sql
    assert "JOIN dim_customer" in sql
    assert "vendor_id IN ('VND-001', 'VND-002')" in sql
    assert debug.get("join_path")


def test_query_compiler_metric_query_procurement_value() -> None:
    context = {
        "resolved_reference": {
            "source_scope": {
                "key_field": "vendor_id",
                "scope_ids": ["VND-010", "VND-011"],
            }
        }
    }
    sql, debug = QUERY_COMPILER.compile_metric_query(
        metric="procurement_value",
        dimension_field="vendor_name",
        limit=10,
        conversation_context=context,
    )
    assert sql is not None
    assert "FROM fact_purchase_order" in sql
    assert "JOIN dim_vendor" in sql
    assert "SUM(" in sql
    assert "AS procurement_value" in sql
    assert debug.get("metric_source") == "fact_purchase_order"


def test_session_context_detects_vendor_followup() -> None:
    store = SessionContextStore(max_values=5)
    store.record_turn(
        session_id="s_vendor",
        question="Top vendor theo giá trị PO",
        sql="SELECT vendor_name, vendor_id FROM dim_vendor",
        columns=["vendor_name", "vendor_id"],
        rows=[
            {"vendor_name": "Vendor A", "vendor_id": "VND-001"},
            {"vendor_name": "Vendor B", "vendor_id": "VND-002"},
        ],
    )

    context = store.get_followup_context("s_vendor", "các vendor này liên quan hợp đồng nào")
    assert context is not None
    resolved = context.get("resolved_reference") or {}
    assert resolved.get("source_entity_type") == "vendor"
    assert resolved.get("target_entity_type") == "contract"
    assert resolved.get("source_key_field") == "vendor_id"


def test_session_context_keeps_root_and_current_focus_stack() -> None:
    store = SessionContextStore(max_values=5)
    store.record_turn(
        session_id="s_stack",
        question="Top 3 dự án theo lợi nhuận",
        sql="SELECT project_name, project_id FROM dim_project",
        columns=["project_name", "project_id"],
        rows=[
            {"project_name": "P1", "project_id": "PRJ-001"},
            {"project_name": "P2", "project_id": "PRJ-002"},
        ],
    )
    store.record_turn(
        session_id="s_stack",
        question="các dự án này liên quan khách hàng nào",
        sql="SELECT project_name, customer_name, customer_id FROM x",
        columns=["project_name", "customer_name", "customer_id"],
        rows=[
            {"project_name": "P1", "customer_name": "C1", "customer_id": "CUST-001"},
            {"project_name": "P2", "customer_name": "C2", "customer_id": "CUST-002"},
        ],
        resolved_reference={
            "source_entity_type": "project",
            "target_entity_type": "customer",
            "operation": "relationship_lookup",
            "source_scope": {"key_field": "project_id", "scope_ids": ["PRJ-001", "PRJ-002"]},
        },
    )

    context = store.get_followup_context("s_stack", "các khách hàng này đang có công nợ bao nhiêu")
    assert context is not None
    assert context.get("root_anchor") is not None
    assert context.get("current_focus") is not None
    assert context.get("active_focus_stack")
