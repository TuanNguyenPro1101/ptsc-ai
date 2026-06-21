# ruff: noqa: E402
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from business_keys import append_fact_key_registry, business_key_registry


def test_mechanical_business_key_registry_is_locked_to_approved_keys() -> None:
    registry = business_key_registry("mechanical_manufacturing")

    assert registry["dim_machine"].columns == ("machine_code",)
    assert registry["dim_product"].columns == ("sku",)
    assert registry["dim_customer"].columns == ("customer_code",)
    assert registry["fact_inventory_on_hand"].columns == ("product_id", "snapshot_date")
    assert registry["fact_ar_aging"].columns == ("invoice_id", "snapshot_date")
    assert registry["fact_sales_order"].columns == ("order_id", "product_id")
    assert registry["fact_sales_order"].db_enforced is False


def test_append_fact_key_registry_returns_fact_tables_only() -> None:
    registry = append_fact_key_registry("mechanical_manufacturing")

    assert "dim_customer" not in registry
    assert set(registry) == {
        "fact_production_run",
        "fact_downtime",
        "fact_inventory_on_hand",
        "fact_sales_order",
        "fact_invoice",
        "fact_ar_aging",
    }
