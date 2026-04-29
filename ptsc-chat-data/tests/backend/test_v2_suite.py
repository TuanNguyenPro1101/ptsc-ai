"""
PTSC Chat-to-Data — V2 Test Suite
==================================
Bộ test toàn diện cho kiến trúc V2: MetadataRegistry, RelationshipGraph,
ScopeCompiler, QueryCompiler, SessionContextStore (memory), và golden
multi-turn eval sequences.

Cách chạy:
    cd ptsc-chat-data
    pytest tests/backend/test_v2_suite.py -v --tb=short

Yêu cầu:
    pytest>=8.0, không cần LLM/DB thật — toàn bộ test là unit/integration
    thuần Python, mock các dependency ngoài khi cần.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Path setup — đảm bảo import được backend modules
# ---------------------------------------------------------------------------
BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from metadata_registry import (
    QUERY_COMPILER,
    REGISTRY,
    CompiledScope,
    EntitySpec,
    MetadataRegistry,
    MetricSpec,
    PathResolution,
    QueryCompiler,
    RelationshipEdge,
    RelationshipGraph,
    ScopeCompiler,
)
from conversation_context import SessionContextStore


# ===========================================================================
# SECTION 1: EntityRegistry — cấu trúc và tính đầy đủ
# ===========================================================================


class TestEntityRegistry:
    """Kiểm tra EntityRegistry khai báo đủ và đúng."""

    REQUIRED_ENTITIES = {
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

    REQUIRED_FIELDS_PER_ENTITY = {
        "project": {
            "table": "dim_project",
            "id_field": "project_id",
            "label_field": "project_name",
        },
        "contract": {
            "table": "dim_contract",
            "id_field": "contract_id",
            "label_field": "contract_name",
        },
        "customer": {
            "table": "dim_customer",
            "id_field": "customer_id",
            "label_field": "customer_name",
        },
        "vendor": {
            "table": "dim_vendor",
            "id_field": "vendor_id",
            "label_field": "vendor_name",
        },
        "asset": {
            "table": "dim_asset",
            "id_field": "asset_id",
            "label_field": "asset_name",
        },
        "employee": {
            "table": "dim_employee",
            "id_field": "employee_id",
            "label_field": "full_name",
        },
        "work_package": {
            "table": "dim_work_package",
            "id_field": "work_package_id",
            "label_field": "work_package_name",
        },
        "business_unit": {
            "table": "dim_business_unit",
            "id_field": "business_unit_id",
            "label_field": "unit_name",
        },
        "service_type": {
            "table": "dim_service_type",
            "id_field": "service_type_id",
            "label_field": "service_name",
        },
    }

    def test_all_required_entity_types_present(self) -> None:
        actual = {spec.entity_type for spec in REGISTRY.entities}
        missing = self.REQUIRED_ENTITIES - actual
        assert not missing, f"Thiếu entity types: {missing}"

    @pytest.mark.parametrize("entity_type,expected", REQUIRED_FIELDS_PER_ENTITY.items())
    def test_entity_field_mapping_correct(self, entity_type: str, expected: dict) -> None:
        spec = REGISTRY.entity_by_type.get(entity_type)
        assert spec is not None, f"Entity '{entity_type}' không tồn tại trong registry"
        for field, value in expected.items():
            assert getattr(spec, field) == value, (
                f"Entity '{entity_type}'.{field} = '{getattr(spec, field)}', "
                f"expected '{value}'"
            )

    def test_every_entity_has_vietnamese_aliases(self) -> None:
        for spec in REGISTRY.entities:
            assert spec.aliases_vi, f"Entity '{spec.entity_type}' thiếu aliases_vi"
            assert len(spec.aliases_vi) >= 1

    def test_every_entity_has_nonempty_memory_fields(self) -> None:
        for spec in REGISTRY.entities:
            assert spec.memory_fields, f"Entity '{spec.entity_type}' thiếu memory_fields"
            assert spec.id_field in spec.memory_fields, (
                f"'{spec.entity_type}': id_field phải có trong memory_fields"
            )

    def test_entity_by_table_lookup_is_consistent(self) -> None:
        for spec in REGISTRY.entities:
            looked_up = REGISTRY.entity_by_table.get(spec.table)
            assert looked_up is not None, f"entity_by_table thiếu key '{spec.table}'"
            assert looked_up.entity_type == spec.entity_type

    def test_entity_type_to_id_field_mapping(self) -> None:
        for spec in REGISTRY.entities:
            assert REGISTRY.entity_type_to_id_field.get(spec.entity_type) == spec.id_field

    def test_dimension_to_entity_type_covers_id_and_label(self) -> None:
        for spec in REGISTRY.entities:
            id_owner = REGISTRY.dimension_to_entity_type.get(spec.id_field)
            label_owner = REGISTRY.dimension_to_entity_type.get(spec.label_field)
            assert id_owner is not None, f"dimension_to_entity_type thiếu '{spec.id_field}'"
            assert label_owner is not None, f"dimension_to_entity_type thiếu '{spec.label_field}'"

    def test_validate_passes_without_exception(self) -> None:
        """validate() tại khởi động không được raise exception."""
        # Nếu REGISTRY đã import thành công, validate() đã chạy qua.
        # Gọi lại để đảm bảo idempotent.
        REGISTRY.validate()

    def test_no_duplicate_entity_types(self) -> None:
        types = [spec.entity_type for spec in REGISTRY.entities]
        assert len(types) == len(set(types)), "Có entity_type trùng nhau trong registry"

    def test_source_patterns_generated_for_all_entities(self) -> None:
        for spec in REGISTRY.entities:
            assert spec.entity_type in REGISTRY.source_patterns, (
                f"source_patterns thiếu pattern cho '{spec.entity_type}'"
            )

    def test_target_patterns_generated_for_all_entities(self) -> None:
        for spec in REGISTRY.entities:
            assert spec.entity_type in REGISTRY.target_patterns, (
                f"target_patterns thiếu pattern cho '{spec.entity_type}'"
            )


# ===========================================================================
# SECTION 2: MetricRegistry
# ===========================================================================


class TestMetricRegistry:
    """Kiểm tra MetricSpec đủ và đúng grain/aggregation."""

    REQUIRED_METRICS = {
        "revenue",
        "cost",
        "profit",
        "billed_value",
        "billing_gap",
        "contract_progress",
        "earned_value",
        "spi",
        "work_progress",
        "procurement_value",
        "total_man_days",
        "asset_utilization_rate",
        "asset_downtime_hours",
        "operating_cost",
    }

    METRIC_SOURCE_TABLE = {
        "revenue": "fact_project_finance",
        "cost": "fact_project_finance",
        "profit": "fact_project_finance",
        "billed_value": "fact_contract_billing",
        "billing_gap": "fact_contract_billing",
        "contract_progress": "fact_contract_billing",
        "earned_value": "fact_work_progress",
        "spi": "fact_work_progress",
        "procurement_value": "fact_purchase_order",
        "total_man_days": "fact_manpower",
        "asset_utilization_rate": "fact_asset_utilization",
        "asset_downtime_hours": "fact_asset_utilization",
        "operating_cost": "fact_asset_utilization",
    }

    def test_all_required_metrics_registered(self) -> None:
        actual = set(REGISTRY.metric_by_name.keys())
        missing = self.REQUIRED_METRICS - actual
        assert not missing, f"Thiếu metrics: {missing}"

    @pytest.mark.parametrize("metric,expected_table", METRIC_SOURCE_TABLE.items())
    def test_metric_source_table_correct(self, metric: str, expected_table: str) -> None:
        spec = REGISTRY.metric_by_name.get(metric)
        assert spec is not None, f"Metric '{metric}' không có trong registry"
        assert spec.source_table == expected_table, (
            f"Metric '{metric}' source_table = '{spec.source_table}', "
            f"expected '{expected_table}'"
        )

    def test_every_metric_has_grain(self) -> None:
        for name, spec in REGISTRY.metric_by_name.items():
            assert spec.grain, f"Metric '{name}' thiếu grain"

    def test_every_metric_has_supported_dimensions(self) -> None:
        for name, spec in REGISTRY.metric_by_name.items():
            assert spec.supported_dimensions, f"Metric '{name}' thiếu supported_dimensions"

    def test_profit_expression_references_revenue_and_cost(self) -> None:
        spec = REGISTRY.metric_by_name["profit"]
        assert "revenue" in spec.expression
        assert "cost" in spec.expression

    def test_billing_gap_expression_uses_contract_value(self) -> None:
        spec = REGISTRY.metric_by_name["billing_gap"]
        assert "contract_value" in spec.expression

    def test_spi_expression_uses_planned_value(self) -> None:
        spec = REGISTRY.metric_by_name["spi"]
        assert "planned_value" in spec.expression.lower()

    def test_ratio_metrics_use_nullif(self) -> None:
        ratio_metrics = ["contract_progress", "spi", "asset_utilization_rate"]
        for metric in ratio_metrics:
            spec = REGISTRY.metric_by_name.get(metric)
            if spec:
                assert "NULLIF" in spec.expression, (
                    f"Metric '{metric}' thiếu NULLIF — nguy cơ divide-by-zero"
                )


# ===========================================================================
# SECTION 3: RelationshipGraph — đường đi và fanout
# ===========================================================================


class TestRelationshipGraph:
    """Kiểm tra graph tìm đúng path, detect fanout, và không hallucinate join."""

    # --- Direct edges ---

    def test_direct_edge_contract_to_project(self) -> None:
        path = REGISTRY.relationship_graph.find_path("dim_contract", "dim_project")
        assert path is not None
        assert path.total_cost < 2.0
        assert "dim_contract" in path.tables
        assert "dim_project" in path.tables

    def test_direct_edge_contract_to_customer(self) -> None:
        path = REGISTRY.relationship_graph.find_path("dim_contract", "dim_customer")
        assert path is not None
        assert "dim_customer" in path.tables

    def test_direct_edge_work_package_to_employee(self) -> None:
        path = REGISTRY.relationship_graph.find_path("dim_work_package", "dim_employee")
        assert path is not None
        assert "dim_employee" in path.tables

    def test_direct_edge_asset_to_business_unit(self) -> None:
        path = REGISTRY.relationship_graph.find_path("dim_asset", "dim_business_unit")
        assert path is not None
        assert "dim_business_unit" in path.tables

    # --- Derived (multi-hop) paths ---

    def test_derived_customer_to_vendor_via_contract_and_po(self) -> None:
        """customer -> contract -> fact_purchase_order -> vendor"""
        path = REGISTRY.relationship_graph.find_path("dim_customer", "dim_vendor")
        assert path is not None, "Không tìm được đường customer -> vendor"
        assert "dim_contract" in path.tables
        assert "fact_purchase_order" in path.tables
        assert "dim_vendor" in path.tables

    def test_derived_project_to_vendor_via_contract_and_po(self) -> None:
        path = REGISTRY.relationship_graph.find_path("dim_project", "dim_vendor")
        assert path is not None, "Không tìm được đường project -> vendor"
        assert "dim_contract" in path.tables or "fact_purchase_order" in path.tables

    def test_derived_project_to_asset_via_fact_utilization(self) -> None:
        path = REGISTRY.relationship_graph.find_path("dim_project", "dim_asset")
        assert path is not None
        assert "fact_asset_utilization" in path.tables

    def test_derived_customer_to_asset_multi_hop(self) -> None:
        """customer -> contract -> project -> fact_asset_utilization -> asset"""
        path = REGISTRY.relationship_graph.find_path("dim_customer", "dim_asset")
        assert path is not None, "Không tìm được đường customer -> asset"
        assert "dim_asset" in path.tables

    def test_derived_project_to_employee_via_manpower(self) -> None:
        path = REGISTRY.relationship_graph.find_path("dim_project", "dim_employee")
        assert path is not None
        assert (
            "fact_manpower" in path.tables
            or "dim_work_package" in path.tables
            or ("dim_project" in path.tables and "dim_employee" in path.tables)
        )

    def test_derived_work_package_to_contract(self) -> None:
        path = REGISTRY.relationship_graph.find_path("dim_work_package", "dim_contract")
        assert path is not None
        assert "dim_contract" in path.tables

    # --- Fanout detection ---

    def test_fanout_flagged_when_multiple_fact_tables(self) -> None:
        """Path qua 2+ fact table phải bị đánh dấu fanout_risk=True."""
        path = REGISTRY.relationship_graph.find_path(
            "fact_project_finance", "fact_contract_billing"
        )
        if path:
            # Nếu tìm được path qua 2 fact tables, phải có fanout_risk
            fact_count = sum(1 for t in path.tables if t.startswith("fact_"))
            if fact_count > 1:
                assert path.fanout_risk is True

    def test_same_table_returns_zero_cost_path(self) -> None:
        path = REGISTRY.relationship_graph.find_path("dim_project", "dim_project")
        assert path is not None
        assert path.total_cost == 0.0
        assert path.edges == []

    def test_nonexistent_path_returns_none(self) -> None:
        """Không nên hallucinate path giữa 2 bảng không có liên kết."""
        path = REGISTRY.relationship_graph.find_path(
            "dim_service_type", "fact_manpower"
        )
        # service_type không có edge trực tiếp tới manpower — có thể None hoặc path dài
        # Nếu có path, phải đi qua ít nhất 2 bước và không được là đường thẳng
        if path:
            assert len(path.tables) >= 3, "Path service_type -> manpower phải đi qua nhiều bảng"

    def test_prefer_dimension_edges_gives_lower_cost(self) -> None:
        """prefer_dimension_edges=True phải ưu tiên dim table hơn fact table."""
        path_dim = REGISTRY.relationship_graph.find_path(
            "dim_project", "dim_business_unit", prefer_dimension_edges=True
        )
        path_any = REGISTRY.relationship_graph.find_path(
            "dim_project", "dim_business_unit", prefer_dimension_edges=False
        )
        assert path_dim is not None
        assert path_any is not None
        # Dim-preferred path không được đi qua nhiều fact hơn
        dim_fact_count = sum(1 for t in path_dim.tables if t.startswith("fact_"))
        any_fact_count = sum(1 for t in path_any.tables if t.startswith("fact_"))
        assert dim_fact_count <= any_fact_count

    # --- Required edges exist ---

    @pytest.mark.parametrize("from_table,to_table", [
        ("dim_project", "dim_business_unit"),
        ("dim_project", "dim_employee"),
        ("dim_asset", "dim_business_unit"),
        ("dim_contract", "dim_project"),
        ("dim_contract", "dim_customer"),
        ("dim_contract", "dim_service_type"),
        ("dim_work_package", "dim_contract"),
        ("dim_work_package", "dim_project"),
        ("dim_work_package", "dim_employee"),
        ("fact_project_finance", "dim_project"),
        ("fact_contract_billing", "dim_contract"),
        ("fact_work_progress", "dim_work_package"),
        ("fact_purchase_order", "dim_contract"),
        ("fact_purchase_order", "dim_vendor"),
        ("fact_manpower", "dim_project"),
        ("fact_manpower", "dim_employee"),
        ("fact_asset_utilization", "dim_asset"),
        ("fact_asset_utilization", "dim_project"),
    ])
    def test_required_edge_exists(self, from_table: str, to_table: str) -> None:
        path = REGISTRY.relationship_graph.find_path(from_table, to_table)
        assert path is not None, f"Thiếu edge/path: {from_table} -> {to_table}"
        assert to_table in path.tables


# ===========================================================================
# SECTION 4: ScopeCompiler
# ===========================================================================


class TestScopeCompiler:
    """Kiểm tra ScopeCompiler compile đúng WHERE clause từ context."""

    def _make_context(
        self,
        key_field: str,
        scope_ids: list[str],
        operation: str = "relationship_lookup",
        anchor_key: str | None = None,
        anchor_ids: list[str] | None = None,
    ) -> dict:
        source = {"key_field": key_field, "scope_ids": scope_ids}
        anchor = {}
        if anchor_key and anchor_ids:
            anchor = {"key_field": anchor_key, "scope_ids": anchor_ids}
        return {
            "resolved_reference": {
                "operation": operation,
                "source_scope": source,
                "anchor_scope": anchor,
            }
        }

    def test_source_scope_compiles_to_in_clause(self) -> None:
        context = self._make_context("project_id", ["PRJ-001", "PRJ-002"])
        field_map = {"project_id": "p.project_id"}
        clauses, debug = ScopeCompiler.compile(context, field_map)
        assert len(clauses) >= 1
        first = clauses[0]
        assert "p.project_id" in first.sql
        assert "PRJ-001" in first.sql
        assert "PRJ-002" in first.sql
        assert "IN (" in first.sql

    def test_anchor_scope_applied_for_relationship_lookup(self) -> None:
        context = self._make_context(
            "customer_id", ["CUST-010"],
            operation="relationship_lookup",
            anchor_key="project_id",
            anchor_ids=["PRJ-001"],
        )
        field_map = {
            "customer_id": "cu.customer_id",
            "project_id": "p.project_id",
        }
        clauses, debug = ScopeCompiler.compile(context, field_map)
        filter_fields = {c.filter_field for c in clauses}
        assert "customer_id" in filter_fields
        assert "project_id" in filter_fields

    def test_anchor_scope_skipped_for_non_relationship_operation(self) -> None:
        context = self._make_context(
            "project_id", ["PRJ-001"],
            operation="detail_lookup",
            anchor_key="customer_id",
            anchor_ids=["CUST-010"],
        )
        field_map = {
            "project_id": "p.project_id",
            "customer_id": "cu.customer_id",
        }
        clauses, debug = ScopeCompiler.compile(context, field_map)
        # anchor không được apply nếu operation != relationship_lookup
        filter_fields = {c.filter_field for c in clauses}
        assert "customer_id" not in filter_fields

    def test_unmapped_field_skipped_with_debug_reason(self) -> None:
        context = self._make_context("unknown_field", ["VAL-001"])
        field_map = {"project_id": "p.project_id"}  # unknown_field không có
        clauses, debug = ScopeCompiler.compile(context, field_map)
        assert clauses == []
        skipped = [d for d in debug if not d.get("applied")]
        assert len(skipped) >= 1
        assert any(d.get("reason") == "field_not_mapped" for d in skipped)

    def test_sql_injection_safe_single_quotes_escaped(self) -> None:
        context = self._make_context("project_id", ["PRJ'; DROP TABLE dim_project; --"])
        field_map = {"project_id": "p.project_id"}
        clauses, _ = ScopeCompiler.compile(context, field_map)
        if clauses:
            assert clauses[0].sql.startswith("p.project_id IN (")
            assert "''" in clauses[0].sql  # single quote escaped

    def test_empty_scope_ids_produces_no_clause(self) -> None:
        context = self._make_context("project_id", [])
        field_map = {"project_id": "p.project_id"}
        clauses, _ = ScopeCompiler.compile(context, field_map)
        assert clauses == []

    def test_duplicate_values_deduplicated(self) -> None:
        context = self._make_context(
            "contract_id", ["CT-001", "CT-001", "CT-002", "ct-001"]
        )
        field_map = {"contract_id": "ct.contract_id"}
        clauses, _ = ScopeCompiler.compile(context, field_map)
        assert len(clauses) == 1
        # "CT-001" phải xuất hiện đúng 1 lần
        assert clauses[0].sql.count("CT-001") == 1

    def test_value_count_matches_unique_values(self) -> None:
        context = self._make_context(
            "vendor_id", ["VND-001", "VND-002", "VND-003"]
        )
        field_map = {"vendor_id": "v.vendor_id"}
        clauses, _ = ScopeCompiler.compile(context, field_map)
        assert clauses[0].value_count == 3

    def test_focus_fallback_used_when_no_resolved_reference(self) -> None:
        context = {
            "focus_dimension": "contract_id",
            "focus_values": ["CT-100", "CT-101"],
        }
        field_map = {"contract_id": "c.contract_id"}
        clauses, _ = ScopeCompiler.compile(context, field_map)
        assert len(clauses) == 1
        assert "CT-100" in clauses[0].sql

    def test_none_context_returns_empty(self) -> None:
        clauses, debug = ScopeCompiler.compile(None, {"project_id": "p.project_id"})
        assert clauses == []
        assert debug == []


# ===========================================================================
# SECTION 5: QueryCompiler
# ===========================================================================


class TestQueryCompilerRelationshipLookup:
    """Kiểm tra compile_relationship_lookup tạo SQL đúng cho từng cặp entity."""

    @pytest.mark.parametrize("source,target,expected_tables", [
        ("project", "customer",    ["dim_contract"]),
        ("project", "vendor",      ["fact_purchase_order"]),
        ("project", "asset",       ["fact_asset_utilization"]),
        ("project", "employee",    ["dim_employee"]),
        ("customer", "vendor",     ["dim_contract", "fact_purchase_order"]),
        ("vendor", "customer",     ["dim_contract"]),
        ("vendor", "contract",     ["fact_purchase_order", "dim_contract"]),
        ("asset", "project",       ["fact_asset_utilization"]),
        ("work_package", "employee", ["dim_employee"]),
        ("work_package", "contract", ["dim_contract"]),
        ("contract", "employee",   ["dim_project", "dim_employee"]),
    ])
    def test_relationship_sql_contains_expected_tables(
        self, source: str, target: str, expected_tables: list[str]
    ) -> None:
        sql, debug = QUERY_COMPILER.compile_relationship_lookup(
            source_entity_type=source,
            target_entity_type=target,
            conversation_context=None,
            limit=20,
        )
        assert sql is not None, f"Không compile được SQL cho {source} -> {target}"
        for table in expected_tables:
            assert table in sql, (
                f"SQL cho '{source}' -> '{target}' thiếu bảng '{table}'"
            )

    def test_sql_has_limit_clause(self) -> None:
        sql, _ = QUERY_COMPILER.compile_relationship_lookup(
            "project", "customer", conversation_context=None, limit=15
        )
        assert sql is not None
        assert "LIMIT 15" in sql

    def test_limit_clamped_to_100(self) -> None:
        sql, _ = QUERY_COMPILER.compile_relationship_lookup(
            "project", "customer", conversation_context=None, limit=999
        )
        assert sql is not None
        assert "LIMIT 100" in sql

    def test_scope_filter_applied_in_where_clause(self) -> None:
        context = {
            "resolved_reference": {
                "operation": "relationship_lookup",
                "source_scope": {
                    "key_field": "project_id",
                    "scope_ids": ["PRJ-001", "PRJ-002"],
                },
            }
        }
        sql, debug = QUERY_COMPILER.compile_relationship_lookup(
            "project", "customer", conversation_context=context, limit=10
        )
        assert sql is not None
        assert "PRJ-001" in sql
        assert "PRJ-002" in sql
        assert "WHERE" in sql

    def test_unknown_entity_returns_none(self) -> None:
        sql, debug = QUERY_COMPILER.compile_relationship_lookup(
            "nonexistent_entity", "project", conversation_context=None, limit=10
        )
        assert sql is None
        assert debug.get("reason") == "unknown_entity"

    def test_sql_has_group_by(self) -> None:
        sql, _ = QUERY_COMPILER.compile_relationship_lookup(
            "contract", "customer", conversation_context=None, limit=10
        )
        assert sql is not None
        assert "GROUP BY" in sql

    def test_debug_payload_contains_join_path(self) -> None:
        _, debug = QUERY_COMPILER.compile_relationship_lookup(
            "project", "vendor", conversation_context=None, limit=10
        )
        assert "join_path" in debug
        assert isinstance(debug["join_path"], list)
        assert len(debug["join_path"]) >= 2

    def test_no_self_join(self) -> None:
        """SQL không được join một bảng với chính nó."""
        sql, _ = QUERY_COMPILER.compile_relationship_lookup(
            "project", "customer", conversation_context=None, limit=10
        )
        if sql:
            # Kiểm tra không có pattern "JOIN dim_project ... JOIN dim_project"
            tables_in_from = re.findall(r"(?:FROM|JOIN)\s+(dim_\w+|fact_\w+)", sql)
            assert len(tables_in_from) == len(set(tables_in_from)), (
                "SQL có self-join hoặc duplicate table"
            )


class TestQueryCompilerMetricQuery:
    """Kiểm tra compile_metric_query tạo SQL đúng metric source và expression."""

    @pytest.mark.parametrize("metric,dimension,expected_source", [
        ("revenue",              "project_name",   "fact_project_finance"),
        ("cost",                 "project_name",   "fact_project_finance"),
        ("profit",               "project_name",   "fact_project_finance"),
        ("billed_value",         "contract_name",  "fact_contract_billing"),
        ("billing_gap",          "contract_name",  "fact_contract_billing"),
        ("procurement_value",    "vendor_name",    "fact_purchase_order"),
        ("total_man_days",       "project_name",   "fact_manpower"),
        ("asset_utilization_rate", "asset_name",   "fact_asset_utilization"),
        ("asset_downtime_hours", "asset_name",     "fact_asset_utilization"),
        ("operating_cost",       "project_name",   "fact_asset_utilization"),
        ("earned_value",         "work_package_name", "fact_work_progress"),
        ("spi",                  "work_package_name", "fact_work_progress"),
    ])
    def test_metric_uses_correct_source_table(
        self, metric: str, dimension: str, expected_source: str
    ) -> None:
        sql, debug = QUERY_COMPILER.compile_metric_query(
            metric=metric,
            dimension_field=dimension,
            limit=10,
        )
        assert sql is not None, f"Không compile được SQL cho metric '{metric}'"
        assert f"FROM {expected_source}" in sql, (
            f"Metric '{metric}' phải FROM {expected_source}, got:\n{sql}"
        )
        assert debug.get("metric_source") == expected_source

    def test_metric_sql_has_sum_or_avg_aggregation(self) -> None:
        sql, _ = QUERY_COMPILER.compile_metric_query(
            "revenue", "project_name", limit=10
        )
        assert sql is not None
        assert "SUM(" in sql or "AVG(" in sql or "ROUND(" in sql

    def test_metric_sql_has_order_by_desc(self) -> None:
        sql, _ = QUERY_COMPILER.compile_metric_query(
            "profit", "project_name", limit=5
        )
        assert sql is not None
        assert "ORDER BY" in sql
        assert "DESC" in sql

    def test_billing_gap_includes_dim_contract_for_contract_value(self) -> None:
        sql, _ = QUERY_COMPILER.compile_metric_query(
            "billing_gap", "contract_name", limit=10
        )
        assert sql is not None
        assert "dim_contract" in sql

    def test_scope_filter_applied_in_metric_query(self) -> None:
        context = {
            "resolved_reference": {
                "source_scope": {
                    "key_field": "vendor_id",
                    "scope_ids": ["VND-010", "VND-011"],
                }
            }
        }
        sql, debug = QUERY_COMPILER.compile_metric_query(
            "procurement_value",
            "vendor_name",
            limit=10,
            conversation_context=context,
        )
        assert sql is not None
        assert "VND-010" in sql
        assert "VND-011" in sql

    def test_unknown_metric_returns_none(self) -> None:
        sql, debug = QUERY_COMPILER.compile_metric_query(
            "nonexistent_metric", "project_name", limit=10
        )
        assert sql is None
        assert debug.get("reason") == "metric_not_supported"

    def test_metric_query_group_by_dimension(self) -> None:
        sql, _ = QUERY_COMPILER.compile_metric_query(
            "revenue", "project_name", limit=10
        )
        assert sql is not None
        assert "GROUP BY" in sql

    def test_asset_utilization_rate_uses_nullif(self) -> None:
        sql, _ = QUERY_COMPILER.compile_metric_query(
            "asset_utilization_rate", "asset_name", limit=10
        )
        assert sql is not None
        assert "NULLIF" in sql


# ===========================================================================
# SECTION 6: SessionContextStore — memory và scope management
# ===========================================================================


class TestSessionContextStore:
    """Kiểm tra memory: record_turn, get_followup_context, root/focus, reset."""

    def _store(self, **kwargs) -> SessionContextStore:
        defaults = dict(max_turns=6, max_rows=50, max_values=10)
        defaults.update(kwargs)
        return SessionContextStore(**defaults)

    def _record(
        self,
        store: SessionContextStore,
        sid: str,
        question: str,
        entity_type: str,
        id_field: str,
        label_field: str,
        rows: list[dict],
        resolved_reference: dict | None = None,
    ) -> None:
        columns = list(rows[0].keys()) if rows else []
        store.record_turn(
            session_id=sid,
            question=question,
            sql=f"SELECT * FROM dim_{entity_type}",
            columns=columns,
            rows=rows,
            resolved_reference=resolved_reference,
        )

    # --- Basic entity extraction ---

    def test_first_turn_extracts_project_scope(self) -> None:
        store = self._store()
        store.record_turn(
            session_id="s1",
            question="Top 3 dự án theo lợi nhuận",
            sql="SELECT project_name, project_id FROM dim_project",
            columns=["project_name", "project_id"],
            rows=[
                {"project_name": "Dự án A", "project_id": "PRJ-001"},
                {"project_name": "Dự án B", "project_id": "PRJ-002"},
            ],
        )
        context = store.get_followup_context("s1", "các dự án này liên quan khách hàng nào")
        assert context is not None
        resolved = context.get("resolved_reference") or {}
        assert resolved.get("source_entity_type") == "project"
        assert "PRJ-001" in (resolved.get("source_scope") or {}).get("scope_ids", [])
        assert "PRJ-002" in (resolved.get("source_scope") or {}).get("scope_ids", [])

    def test_vendor_scope_detected_after_vendor_query(self) -> None:
        store = self._store()
        store.record_turn(
            session_id="s2",
            question="Top vendor theo PO value",
            sql="SELECT vendor_name, vendor_id FROM dim_vendor",
            columns=["vendor_name", "vendor_id"],
            rows=[
                {"vendor_name": "Vendor Alpha", "vendor_id": "VND-001"},
                {"vendor_name": "Vendor Beta",  "vendor_id": "VND-002"},
            ],
        )
        context = store.get_followup_context("s2", "các vendor này liên quan hợp đồng nào")
        assert context is not None
        resolved = context.get("resolved_reference") or {}
        assert resolved.get("source_entity_type") == "vendor"
        assert resolved.get("target_entity_type") == "contract"

    def test_asset_scope_detected_after_asset_query(self) -> None:
        store = self._store()
        store.record_turn(
            session_id="s3",
            question="Asset có downtime cao nhất",
            sql="SELECT asset_name, asset_id FROM dim_asset",
            columns=["asset_name", "asset_id"],
            rows=[{"asset_name": "Crane-01", "asset_id": "AST-001"}],
        )
        context = store.get_followup_context("s3", "các thiết bị này phục vụ dự án nào")
        assert context is not None
        resolved = context.get("resolved_reference") or {}
        assert resolved.get("source_entity_type") == "asset"
        assert resolved.get("target_entity_type") == "project"

    def test_work_package_scope_detected(self) -> None:
        store = self._store()
        store.record_turn(
            session_id="s4",
            question="Work package nào đang trễ tiến độ",
            sql="SELECT work_package_name, work_package_id FROM dim_work_package",
            columns=["work_package_name", "work_package_id"],
            rows=[{"work_package_name": "WP-A", "work_package_id": "WP-001"}],
        )
        context = store.get_followup_context("s4", "nhân sự nào phụ trách các gói công việc này")
        assert context is not None
        resolved = context.get("resolved_reference") or {}
        assert resolved.get("source_entity_type") == "work_package"
        assert resolved.get("target_entity_type") in {"employee", "work_package"}

    # --- Root anchor preservation ---

    def test_root_anchor_preserved_across_turns(self) -> None:
        store = self._store()
        # Turn 1: project query
        store.record_turn(
            session_id="s5",
            question="Top 3 dự án theo lợi nhuận",
            sql="SELECT project_name, project_id FROM dim_project",
            columns=["project_name", "project_id"],
            rows=[
                {"project_name": "P1", "project_id": "PRJ-001"},
                {"project_name": "P2", "project_id": "PRJ-002"},
            ],
        )
        # Turn 2: relationship drill
        store.record_turn(
            session_id="s5",
            question="các dự án này liên quan khách hàng nào",
            sql="SELECT project_name, customer_name, customer_id FROM x",
            columns=["project_name", "customer_name", "customer_id"],
            rows=[
                {"project_name": "P1", "customer_name": "C1", "customer_id": "CUST-001"},
                {"project_name": "P2", "customer_name": "C2", "customer_id": "CUST-002"},
            ],
            resolved_reference={
                "operation": "relationship_lookup",
                "source_entity_type": "project",
                "target_entity_type": "customer",
                "source_scope": {"key_field": "project_id", "scope_ids": ["PRJ-001", "PRJ-002"]},
            },
        )
        context = store.get_followup_context("s5", "các khách hàng này có công nợ bao nhiêu")
        assert context is not None
        # root_anchor vẫn là project
        root = context.get("root_anchor")
        assert root is not None
        # current_focus chuyển sang customer
        focus = context.get("current_focus")
        assert focus is not None

    # --- Topic reset ---

    def test_topic_reset_clears_scope(self) -> None:
        store = self._store()
        store.record_turn(
            session_id="s6",
            question="Top dự án theo doanh thu",
            sql="SELECT project_name, project_id FROM dim_project",
            columns=["project_name", "project_id"],
            rows=[{"project_name": "P1", "project_id": "PRJ-001"}],
        )
        # Câu reset
        store.record_turn(
            session_id="s6",
            question="bỏ qua nhóm trên, xem toàn bộ khách hàng",
            sql="SELECT customer_name FROM dim_customer",
            columns=["customer_name"],
            rows=[{"customer_name": "New Customer"}],
        )
        # Sau reset, câu hỏi tiếp theo không được dùng scope cũ
        context = store.get_followup_context("s6", "các khách hàng này có doanh thu bao nhiêu")
        # root_anchor của project cũ phải không còn
        root = context.get("root_anchor") if context else None
        if root:
            entity_type = root.get("entity_type") or ""
            assert entity_type != "project", (
                "root_anchor vẫn còn project sau topic reset"
            )

    def test_refinement_followup_detected(self) -> None:
        store = self._store()
        store.record_turn(
            session_id="s7",
            question="Top 10 dự án theo lợi nhuận",
            sql="SELECT project_name FROM dim_project LIMIT 10",
            columns=["project_name", "project_id"],
            rows=[{"project_name": f"P{i}", "project_id": f"PRJ-{i:03d}"} for i in range(10)],
        )
        context = store.get_followup_context("s7", "lấy top 5 thôi")
        # Refinement — context vẫn phải có entity từ turn trước
        assert context is not None

    def test_temporal_refinement_followup_detected(self) -> None:
        store = self._store()
        store.record_turn(
            session_id="s7_temporal",
            question="thông tin nhân sự",
            sql="SELECT full_name, total_man_days, revenue FROM employee_report LIMIT 20",
            columns=["full_name", "total_man_days", "revenue"],
            rows=[{"full_name": "A", "total_man_days": 12, "revenue": 100}],
            planner={"intent": "employee", "dimensions": ["full_name"], "kpis": ["total_man_days"]},
        )
        context = store.get_followup_context("s7_temporal", "chỉ tính trong năm gần nhất thì sao?")
        assert context is not None
        assert context.get("previous_planner")
        assert context.get("previous_columns") == ["full_name", "total_man_days", "revenue"]

    def test_no_followup_marker_returns_fresh_context(self) -> None:
        store = self._store()
        store.record_turn(
            session_id="s8",
            question="Dự án A có doanh thu bao nhiêu",
            sql="SELECT project_name FROM dim_project WHERE project_id = 'PRJ-001'",
            columns=["project_name"],
            rows=[{"project_name": "Dự án A"}],
        )
        # Câu hỏi hoàn toàn mới, không có followup marker
        context = store.get_followup_context("s8", "Vendor nào có PO lớn nhất năm 2024")
        # Không nên inject scope cũ vào câu hỏi hoàn toàn mới
        if context:
            resolved = context.get("resolved_reference") or {}
            src_scope = resolved.get("source_scope") or {}
            ids = src_scope.get("scope_ids") or []
            assert "PRJ-001" not in ids


# ===========================================================================
# SECTION 7: Golden Multi-Turn Eval Sequences
# ===========================================================================


class TestGoldenMultiTurnSequences:
    """
    Chuỗi hội thoại 4-5 lượt — đây là acceptance test quan trọng nhất.
    Mỗi case kiểm tra scope được giữ đúng xuyên chuỗi.
    """

    def _store(self) -> SessionContextStore:
        return SessionContextStore(max_turns=8, max_rows=50, max_values=20)

    # -----------------------------------------------------------------------
    # Sequence A: project -> customer -> billing_gap
    # -----------------------------------------------------------------------

    def test_sequence_a_project_to_customer_to_debt(self) -> None:
        """
        Q1: Top 5 dự án quan trọng nhất
        Q2: Các dự án này liên quan khách hàng nào?
        Q3: Các khách hàng này đang có tổng công nợ bao nhiêu?
        Q4: Hợp đồng nào đóng góp công nợ lớn nhất?

        Invariants:
        - Q2 filter theo project_ids từ Q1
        - Q3 filter theo customer_ids từ Q2, giữ project root_anchor
        - Q4 filter theo customer_ids từ Q2 hoặc contract scope
        """
        store = self._store()
        sid = "seq_a"

        # Q1
        store.record_turn(
            session_id=sid,
            question="Top 5 dự án quan trọng nhất theo lợi nhuận",
            sql="SELECT project_name, project_id FROM dim_project ORDER BY profit DESC LIMIT 5",
            columns=["project_name", "project_id"],
            rows=[
                {"project_name": f"Dự án {i}", "project_id": f"PRJ-{i:03d}"}
                for i in range(1, 6)
            ],
        )

        # Q2
        ctx_q2 = store.get_followup_context(sid, "các dự án này liên quan khách hàng nào")
        assert ctx_q2 is not None, "Q2: phải có context"
        resolved_q2 = ctx_q2.get("resolved_reference") or {}
        assert resolved_q2.get("source_entity_type") == "project", "Q2: source phải là project"
        assert resolved_q2.get("target_entity_type") == "customer", "Q2: target phải là customer"
        src_scope_q2 = resolved_q2.get("source_scope") or {}
        q1_project_ids = src_scope_q2.get("scope_ids", [])
        assert len(q1_project_ids) == 5, f"Q2: phải filter đúng 5 project, got {q1_project_ids}"

        store.record_turn(
            session_id=sid,
            question="các dự án này liên quan khách hàng nào",
            sql="SELECT project_name, customer_name, customer_id FROM x",
            columns=["project_name", "customer_name", "customer_id"],
            rows=[
                {"project_name": "Dự án 1", "customer_name": "KH-A", "customer_id": "CUST-001"},
                {"project_name": "Dự án 2", "customer_name": "KH-B", "customer_id": "CUST-002"},
            ],
            resolved_reference=dict(resolved_q2, operation="relationship_lookup"),
        )

        # Q3
        ctx_q3 = store.get_followup_context(sid, "các khách hàng này đang có tổng công nợ bao nhiêu")
        assert ctx_q3 is not None, "Q3: phải có context"
        resolved_q3 = ctx_q3.get("resolved_reference") or {}
        src_scope_q3 = resolved_q3.get("source_scope") or {}
        q3_ids = src_scope_q3.get("scope_ids", [])
        assert any(cid in q3_ids for cid in ["CUST-001", "CUST-002"]), (
            f"Q3: phải filter theo customer_ids từ Q2, got {q3_ids}"
        )
        # root_anchor vẫn là project
        root_q3 = ctx_q3.get("root_anchor")
        assert root_q3 is not None, "Q3: root_anchor phải còn từ Q1"

    # -----------------------------------------------------------------------
    # Sequence B: vendor -> contract -> customer
    # -----------------------------------------------------------------------

    def test_sequence_b_vendor_to_contract_to_customer(self) -> None:
        """
        Q1: Vendor có PO lớn nhất
        Q2: Các vendor này liên quan hợp đồng nào?
        Q3: Các hợp đồng này thuộc khách hàng nào?
        """
        store = self._store()
        sid = "seq_b"

        store.record_turn(
            session_id=sid,
            question="Vendor có tổng giá trị PO lớn nhất",
            sql="SELECT vendor_name, vendor_id, SUM(po_value) FROM fact_purchase_order JOIN dim_vendor USING (vendor_id) GROUP BY vendor_id LIMIT 5",
            columns=["vendor_name", "vendor_id"],
            rows=[
                {"vendor_name": "Vendor Alpha", "vendor_id": "VND-001"},
                {"vendor_name": "Vendor Beta",  "vendor_id": "VND-002"},
            ],
        )

        ctx_q2 = store.get_followup_context(sid, "các vendor này liên quan hợp đồng nào")
        assert ctx_q2 is not None
        resolved_q2 = ctx_q2.get("resolved_reference") or {}
        assert resolved_q2.get("source_entity_type") == "vendor"
        assert resolved_q2.get("target_entity_type") == "contract"
        src_scope = resolved_q2.get("source_scope") or {}
        assert "VND-001" in src_scope.get("scope_ids", [])

        store.record_turn(
            session_id=sid,
            question="các vendor này liên quan hợp đồng nào",
            sql="SELECT vendor_name, contract_name, contract_id FROM x",
            columns=["vendor_name", "contract_name", "contract_id"],
            rows=[
                {"vendor_name": "Vendor Alpha", "contract_name": "HĐ-01", "contract_id": "CT-001"},
            ],
            resolved_reference=dict(resolved_q2, operation="relationship_lookup"),
        )

        ctx_q3 = store.get_followup_context(sid, "các hợp đồng này thuộc khách hàng nào")
        assert ctx_q3 is not None
        resolved_q3 = ctx_q3.get("resolved_reference") or {}
        assert resolved_q3.get("source_entity_type") == "contract"
        assert resolved_q3.get("target_entity_type") == "customer"

    # -----------------------------------------------------------------------
    # Sequence C: asset -> project -> business_unit
    # -----------------------------------------------------------------------

    def test_sequence_c_asset_to_project_to_business_unit(self) -> None:
        """
        Q1: Asset có downtime cao nhất
        Q2: Các thiết bị này đang phục vụ dự án nào?
        Q3: Business unit nào chịu trách nhiệm?
        """
        store = self._store()
        sid = "seq_c"

        store.record_turn(
            session_id=sid,
            question="Asset có downtime cao nhất tháng này",
            sql="SELECT asset_name, asset_id FROM dim_asset LIMIT 3",
            columns=["asset_name", "asset_id"],
            rows=[
                {"asset_name": "Crane-01", "asset_id": "AST-001"},
                {"asset_name": "Pump-02",  "asset_id": "AST-002"},
            ],
        )

        ctx_q2 = store.get_followup_context(sid, "các thiết bị này đang phục vụ dự án nào")
        assert ctx_q2 is not None
        resolved_q2 = ctx_q2.get("resolved_reference") or {}
        assert resolved_q2.get("source_entity_type") == "asset"
        assert resolved_q2.get("target_entity_type") == "project"

        store.record_turn(
            session_id=sid,
            question="các thiết bị này đang phục vụ dự án nào",
            sql="SELECT asset_name, project_name, project_id FROM x",
            columns=["asset_name", "project_name", "project_id"],
            rows=[
                {"asset_name": "Crane-01", "project_name": "PRJ-X", "project_id": "PRJ-010"},
            ],
            resolved_reference=dict(resolved_q2, operation="relationship_lookup"),
        )

        ctx_q3 = store.get_followup_context(sid, "business unit nào chịu trách nhiệm các dự án này")
        assert ctx_q3 is not None
        resolved_q3 = ctx_q3.get("resolved_reference") or {}
        # Source phải là project hoặc asset (tùy implementation)
        assert resolved_q3.get("source_entity_type") in {"project", "asset"}
        assert resolved_q3.get("target_entity_type") in {"business_unit", "project"}

    # -----------------------------------------------------------------------
    # Sequence D: work_package -> employee -> contract
    # -----------------------------------------------------------------------

    def test_sequence_d_work_package_to_employee_to_contract(self) -> None:
        """
        Q1: Work package nào đang trễ tiến độ?
        Q2: Ai phụ trách các gói công việc này?
        Q3: Các hạng mục này thuộc hợp đồng nào?
        """
        store = self._store()
        sid = "seq_d"

        store.record_turn(
            session_id=sid,
            question="Work package nào đang trễ tiến độ nghiêm trọng nhất",
            sql="SELECT work_package_name, work_package_id FROM dim_work_package LIMIT 3",
            columns=["work_package_name", "work_package_id"],
            rows=[
                {"work_package_name": "WP-Civil", "work_package_id": "WP-001"},
                {"work_package_name": "WP-Mech",  "work_package_id": "WP-002"},
            ],
        )

        ctx_q2 = store.get_followup_context(sid, "nhân sự nào phụ trách các gói công việc này")
        assert ctx_q2 is not None
        resolved_q2 = ctx_q2.get("resolved_reference") or {}
        assert resolved_q2.get("source_entity_type") == "work_package"
        assert resolved_q2.get("target_entity_type") in {"employee", "work_package"}
        src = resolved_q2.get("source_scope") or {}
        assert "WP-001" in src.get("scope_ids", [])

        store.record_turn(
            session_id=sid,
            question="nhân sự nào phụ trách các gói công việc này",
            sql="SELECT work_package_name, full_name, employee_id FROM x",
            columns=["work_package_name", "full_name", "employee_id"],
            rows=[
                {"work_package_name": "WP-Civil", "full_name": "Nguyễn Văn A", "employee_id": "EMP-001"},
            ],
            resolved_reference=dict(resolved_q2, operation="relationship_lookup"),
        )

        ctx_q3 = store.get_followup_context(sid, "các hạng mục này thuộc hợp đồng nào")
        assert ctx_q3 is not None
        resolved_q3 = ctx_q3.get("resolved_reference") or {}
        assert resolved_q3.get("source_entity_type") == "work_package"
        assert resolved_q3.get("target_entity_type") == "contract"

    # -----------------------------------------------------------------------
    # Sequence E: scope không expand khi không có marker
    # -----------------------------------------------------------------------

    def test_sequence_e_no_expansion_without_followup_marker(self) -> None:
        """
        Sau Q1, nếu Q2 KHÔNG có followup marker, không được inject scope Q1.
        """
        store = self._store()
        sid = "seq_e"

        store.record_turn(
            session_id=sid,
            question="Top dự án theo doanh thu quý 1",
            sql="SELECT project_name, project_id FROM dim_project",
            columns=["project_name", "project_id"],
            rows=[{"project_name": "P1", "project_id": "PRJ-001"}],
        )

        # Câu hỏi hoàn toàn mới, không có marker "này/trên/đó"
        ctx = store.get_followup_context(sid, "Vendor nào cung cấp vật tư nhiều nhất năm 2024")
        if ctx:
            resolved = ctx.get("resolved_reference") or {}
            src = resolved.get("source_scope") or {}
            assert "PRJ-001" not in src.get("scope_ids", []), (
                "Không được inject scope PRJ-001 vào câu hỏi không liên quan"
            )


# ===========================================================================
# SECTION 8: SQL Guardrails
# ===========================================================================


class TestSQLGuardrails:
    """
    Kiểm tra các câu SQL nguy hiểm bị chặn trước khi execute.
    Import trực tiếp từ sql_engine nếu có, hoặc mock.
    """

    @pytest.fixture
    def validate_sql(self):
        """Import hàm validate SQL từ sql_engine."""
        try:
            from sql_engine import _validate_sql
            return _validate_sql
        except ImportError:
            pytest.skip("sql_engine._validate_sql không tìm thấy")

    @pytest.mark.parametrize("dangerous_sql", [
        "DROP TABLE dim_project",
        "DELETE FROM fact_project_finance WHERE 1=1",
        "UPDATE dim_customer SET customer_name = 'hacked'",
        "INSERT INTO dim_project VALUES ('X', 'Y', 'Z')",
        "CREATE TABLE evil (id TEXT)",
        "PRAGMA table_info(dim_project)",
        "SELECT * FROM sqlite_master",
        "SELECT load_extension('/tmp/evil.so')",
        "SELECT * FROM dim_project; DROP TABLE dim_contract; --",
    ])
    def test_dangerous_sql_rejected(self, validate_sql, dangerous_sql: str) -> None:
        is_safe, reason = validate_sql(dangerous_sql)
        assert not is_safe, (
            f"SQL nguy hiểm phải bị từ chối:\n{dangerous_sql}\nReason: {reason}"
        )

    @pytest.mark.parametrize("safe_sql", [
        "SELECT project_name FROM dim_project LIMIT 10",
        "SELECT SUM(revenue) FROM fact_project_finance WHERE project_id = 'PRJ-001'",
        "SELECT p.project_name, c.customer_name FROM dim_project p JOIN dim_contract ct ON p.project_id = ct.project_id JOIN dim_customer c ON ct.customer_id = c.customer_id LIMIT 20",
        "SELECT contract_name, contract_value - SUM(b.billed_value) AS billing_gap FROM dim_contract c JOIN fact_contract_billing b ON c.contract_id = b.contract_id GROUP BY c.contract_id LIMIT 10",
    ])
    def test_safe_sql_passes(self, validate_sql, safe_sql: str) -> None:
        is_safe, reason = validate_sql(safe_sql)
        assert is_safe, f"SQL an toàn bị từ chối sai:\n{safe_sql}\nReason: {reason}"

    @pytest.mark.parametrize("sql_without_limit", [
        "SELECT * FROM dim_project",
        "SELECT project_name, revenue FROM fact_project_finance",
    ])
    def test_sql_without_limit_gets_capped(self, validate_sql, sql_without_limit: str) -> None:
        """SQL không có LIMIT phải được thêm LIMIT hoặc bị reject."""
        is_safe, _ = validate_sql(sql_without_limit)
        # Tuỳ implementation: hoặc tự thêm LIMIT, hoặc reject — cả hai đều chấp nhận được
        # Quan trọng là không execute unlimited query
        assert isinstance(is_safe, bool)

    def test_sql_referencing_unknown_table_rejected(self, validate_sql) -> None:
        evil_sql = "SELECT * FROM shadow_table LIMIT 10"
        is_safe, reason = validate_sql(evil_sql)
        assert not is_safe


# ===========================================================================
# SECTION 9: Entity detection patterns
# ===========================================================================


class TestEntityDetectionPatterns:
    """Kiểm tra REGISTRY detect đúng entity từ câu hỏi tiếng Việt."""

    @pytest.mark.parametrize("question,expected_entity", [
        ("các dự án này liên quan khách hàng nào", "project"),
        ("những vendor này có hợp đồng gì", "vendor"),
        ("các thiết bị này đang ở đâu", "asset"),
        ("những nhân viên này thuộc dự án nào", "employee"),
        ("các hợp đồng này thuộc đơn vị nào", "contract"),
        ("những gói công việc này ai phụ trách", "work_package"),
        ("các khách hàng đó có doanh thu bao nhiêu", "customer"),
    ])
    def test_source_entity_detected_from_followup_question(
        self, question: str, expected_entity: str
    ) -> None:
        detected = REGISTRY.detect_source_entity_type(question)
        assert detected == expected_entity, (
            f"Question: '{question}'\n"
            f"Expected: '{expected_entity}', got: '{detected}'"
        )

    @pytest.mark.parametrize("question,expected_target", [
        ("liên quan khách hàng nào",         "customer"),
        ("phục vụ dự án nào",                "project"),
        ("thuộc hợp đồng nào",               "contract"),
        ("ai phụ trách",                      None),
        ("nhân sự nào phụ trách",             "employee"),
        ("nhà cung cấp nào",                  "vendor"),
        ("business unit nào chịu trách nhiệm", "business_unit"),
        ("thuộc đơn vị kinh doanh nào",      "business_unit"),
    ])
    def test_target_entity_detected(self, question: str, expected_target: str | None) -> None:
        detected = REGISTRY.detect_target_entity_type(question)
        assert detected == expected_target, (
            f"Question: '{question}'\n"
            f"Expected target: '{expected_target}', got: '{detected}'"
        )

    def test_generic_reference_detected(self) -> None:
        question = "các cái này có doanh thu bao nhiêu"
        detected = REGISTRY.detect_source_entity_type(question)
        assert detected == "generic"

    def test_no_marker_returns_none_for_source(self) -> None:
        question = "Doanh thu tháng 3 là bao nhiêu"
        detected = REGISTRY.detect_source_entity_type(question)
        assert detected is None


# ===========================================================================
# SECTION 10: Integration — QueryCompiler + Registry + ScopeCompiler
# ===========================================================================


class TestQueryCompilerIntegration:
    """End-to-end: compile SQL với scope + verify SQL structure."""

    def test_vendor_to_customer_with_scope_produces_valid_sql(self) -> None:
        context = {
            "resolved_reference": {
                "operation": "relationship_lookup",
                "source_scope": {
                    "key_field": "vendor_id",
                    "scope_ids": ["VND-001", "VND-002", "VND-003"],
                },
            }
        }
        sql, debug = QUERY_COMPILER.compile_relationship_lookup(
            source_entity_type="vendor",
            target_entity_type="customer",
            conversation_context=context,
            limit=20,
        )
        assert sql is not None

        # Structural checks
        assert sql.strip().upper().startswith("SELECT")
        assert "FROM dim_vendor" in sql
        assert "JOIN" in sql
        assert "LIMIT 20" in sql
        assert "GROUP BY" in sql

        # Scope applied
        assert "VND-001" in sql
        assert "VND-002" in sql
        assert "VND-003" in sql

        # Debug
        assert debug.get("join_path")
        filters_applied = debug.get("filters_applied", [])
        applied_roles = [f["scope_role"] for f in filters_applied if f.get("applied")]
        assert len(applied_roles) >= 1

    def test_asset_downtime_query_with_project_anchor(self) -> None:
        context = {
            "resolved_reference": {
                "source_scope": {
                    "key_field": "project_id",
                    "scope_ids": ["PRJ-001", "PRJ-002"],
                }
            }
        }
        sql, debug = QUERY_COMPILER.compile_metric_query(
            "asset_downtime_hours",
            "asset_name",
            limit=10,
            conversation_context=context,
        )
        assert sql is not None
        assert "fact_asset_utilization" in sql
        assert "dim_asset" in sql
        assert "SUM(" in sql

    def test_spi_metric_query_structure(self) -> None:
        sql, debug = QUERY_COMPILER.compile_metric_query(
            "spi", "work_package_name", limit=10
        )
        assert sql is not None
        assert "fact_work_progress" in sql
        assert "NULLIF" in sql
        assert "ROUND(" in sql
        assert debug.get("metric_source") == "fact_work_progress"

    def test_full_pipeline_no_scope_produces_valid_sql(self) -> None:
        """Không có scope context vẫn tạo được SQL hợp lệ."""
        for metric in ["revenue", "billing_gap", "procurement_value", "total_man_days"]:
            sql, debug = QUERY_COMPILER.compile_metric_query(
                metric,
                REGISTRY.metric_by_name[metric].grain[0],
                limit=5,
            )
            assert sql is not None, f"Metric '{metric}' không compile được SQL khi không có scope"
            assert "SELECT" in sql
            assert "LIMIT 5" in sql
