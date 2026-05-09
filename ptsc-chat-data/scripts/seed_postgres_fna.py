from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import settings

SCHEMA_SQL = ROOT_DIR / "infra" / "postgres" / "init" / "002_fna_schema.sql"


def _connect(database_url: str):
    import psycopg
    from psycopg.rows import dict_row

    return psycopg.connect(database_url, row_factory=dict_row)


def _read_schema_sql() -> str:
    return SCHEMA_SQL.read_text(encoding="utf-8")


def _executemany(conn, sql: str, rows: list[tuple]) -> None:
    with conn.cursor() as cursor:
        cursor.executemany(sql, rows)


def seed_postgres_fna(database_url: str, *, reset: bool = True) -> dict[str, int]:
    with _connect(database_url) as conn:
        if reset:
            conn.execute(
                """
                DROP TABLE IF EXISTS fact_ar_aging;
                DROP TABLE IF EXISTS fact_contract_billing;
                DROP TABLE IF EXISTS fact_project_finance;
                DROP TABLE IF EXISTS dim_contract;
                DROP TABLE IF EXISTS dim_project;
                DROP TABLE IF EXISTS dim_customer;
                DROP TABLE IF EXISTS dim_business_unit;
                """
            )

        conn.execute(_read_schema_sql())

        conn.execute(
            """
            INSERT INTO dim_business_unit (
                business_unit_id, unit_code, unit_name, operation_zone, manager_name, established_date
            )
            VALUES
                ('BU-OFF', 'OFF', 'Offshore Services', 'Offshore', 'Nguyen Van Offshore', DATE '2010-01-01'),
                ('BU-ONS', 'ONS', 'Onshore Projects', 'Onshore', 'Tran Thi Onshore', DATE '2012-01-01'),
                ('BU-MAR', 'MAR', 'Marine Services', 'Marine', 'Le Van Marine', DATE '2015-01-01')
            ON CONFLICT (business_unit_id) DO UPDATE SET
                unit_code = EXCLUDED.unit_code,
                unit_name = EXCLUDED.unit_name,
                operation_zone = EXCLUDED.operation_zone,
                manager_name = EXCLUDED.manager_name,
                established_date = EXCLUDED.established_date
            """
        )

        conn.execute(
            """
            INSERT INTO dim_customer (
                customer_id, customer_name, customer_type, industry_segment, country, risk_tier,
                revenue_concentration_risk, revenue_loss_probability, customer_financial_health
            )
            VALUES
                ('CUS-PVN', 'PVN', 'Enterprise', 'Oil & Gas', 'VN', 'Medium', 'medium', 0.25, 'stable'),
                ('CUS-VSP', 'Vietsovpetro', 'Enterprise', 'Oil & Gas', 'VN', 'Low', 'low', 0.10, 'stable'),
                ('CUS-BSR', 'Binh Son Refining', 'Enterprise', 'Refinery', 'VN', 'High', 'high', 0.45, 'watchlist'),
                ('CUS-NSRP', 'Nghi Son Refinery', 'Enterprise', 'Refinery', 'VN', 'Medium', 'medium', 0.30, 'stable'),
                ('CUS-PTTEP', 'PTTEP Vietnam', 'Enterprise', 'Oil & Gas', 'TH', 'Medium', 'medium', 0.28, 'stable')
            ON CONFLICT (customer_id) DO UPDATE SET
                customer_name = EXCLUDED.customer_name,
                customer_type = EXCLUDED.customer_type,
                industry_segment = EXCLUDED.industry_segment,
                country = EXCLUDED.country,
                risk_tier = EXCLUDED.risk_tier,
                revenue_concentration_risk = EXCLUDED.revenue_concentration_risk,
                revenue_loss_probability = EXCLUDED.revenue_loss_probability,
                customer_financial_health = EXCLUDED.customer_financial_health
            """
        )

        projects = [
            ("PRJ-001", "Binh Minh Offshore Hook-up", "BU-OFF", "EPC", "2024-01-01", "2024-12-31", 0.78, 25, "medium", 0, 0),
            ("PRJ-002", "Sao Vang Platform Maintenance", "BU-OFF", "Maintenance", "2024-02-01", "2024-11-30", 0.72, 55, "high", 1, 0),
            ("PRJ-003", "Onshore Gas Terminal Upgrade", "BU-ONS", "Construction", "2024-01-15", "2024-10-31", 0.68, 35, "medium", 0, 1),
            ("PRJ-004", "Marine Vessel Support 2024", "BU-MAR", "Marine", "2024-03-01", "2024-09-30", 0.82, 18, "low", 0, 0),
            ("PRJ-005", "Ca Voi Xanh Subsea Package", "BU-OFF", "Subsea", "2024-01-01", "2025-03-31", 0.52, 70, "high", 1, 1),
            ("PRJ-006", "Nghi Son Turnaround Support", "BU-ONS", "Shutdown", "2024-04-01", "2024-08-31", 0.74, 32, "medium", 0, 0),
            ("PRJ-007", "LNG Jetty Marine Works", "BU-MAR", "Marine", "2024-01-01", "2024-12-31", 0.63, 48, "medium", 1, 0),
            ("PRJ-008", "Block B Offshore Fabrication", "BU-OFF", "Fabrication", "2024-02-01", "2025-02-28", 0.58, 62, "high", 1, 1),
        ]
        _executemany(
            conn,
            """
            INSERT INTO dim_project (
                project_id, project_name, business_unit_id, project_type, start_date, end_date,
                planned_progress, project_risk_score, risk_category, schedule_delay_flag, cost_overrun_flag
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (project_id) DO UPDATE SET
                project_name = EXCLUDED.project_name,
                business_unit_id = EXCLUDED.business_unit_id,
                project_type = EXCLUDED.project_type,
                start_date = EXCLUDED.start_date,
                end_date = EXCLUDED.end_date,
                planned_progress = EXCLUDED.planned_progress,
                project_risk_score = EXCLUDED.project_risk_score,
                risk_category = EXCLUDED.risk_category,
                schedule_delay_flag = EXCLUDED.schedule_delay_flag,
                cost_overrun_flag = EXCLUDED.cost_overrun_flag
            """,
            projects,
        )

        contracts = [
            ("CTR-001", "PVN Binh Minh EPC", "PRJ-001", "CUS-PVN", "EPC", 1_250_000_000, "2024-01-05", "Active", "VND", 18),
            ("CTR-002", "VSP Platform Maintenance", "PRJ-002", "CUS-VSP", "Maintenance", 820_000_000, "2024-02-10", "Active", "VND", 42),
            ("CTR-003", "PVN Gas Terminal Upgrade", "PRJ-003", "CUS-PVN", "Construction", 980_000_000, "2024-01-20", "Active", "VND", 35),
            ("CTR-004", "PTTEP Marine Support", "PRJ-004", "CUS-PTTEP", "Service", 640_000_000, "2024-03-12", "Active", "USD", 20),
            ("CTR-005", "PVN Ca Voi Xanh Subsea", "PRJ-005", "CUS-PVN", "Subsea", 1_800_000_000, "2024-01-12", "Active", "VND", 65),
            ("CTR-006", "Nghi Son Turnaround", "PRJ-006", "CUS-NSRP", "Shutdown", 760_000_000, "2024-04-03", "Active", "VND", 30),
            ("CTR-007", "BSR LNG Jetty Works", "PRJ-007", "CUS-BSR", "Marine", 910_000_000, "2024-01-18", "Active", "VND", 50),
            ("CTR-008", "Block B Fabrication", "PRJ-008", "CUS-VSP", "Fabrication", 1_420_000_000, "2024-02-15", "Active", "USD", 60),
        ]
        _executemany(
            conn,
            """
            INSERT INTO dim_contract (
                contract_id, contract_name, project_id, customer_id, contract_type, contract_value,
                signed_date, status, contract_currency, contract_risk_score
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (contract_id) DO UPDATE SET
                contract_name = EXCLUDED.contract_name,
                project_id = EXCLUDED.project_id,
                customer_id = EXCLUDED.customer_id,
                contract_type = EXCLUDED.contract_type,
                contract_value = EXCLUDED.contract_value,
                signed_date = EXCLUDED.signed_date,
                status = EXCLUDED.status,
                contract_currency = EXCLUDED.contract_currency,
                contract_risk_score = EXCLUDED.contract_risk_score
            """,
            contracts,
        )

        monthly_finance = []
        project_base = {
            "PRJ-001": (210_000_000, 128_000_000, 0.70),
            "PRJ-002": (140_000_000, 104_000_000, 0.58),
            "PRJ-003": (160_000_000, 122_000_000, 0.64),
            "PRJ-004": (108_000_000, 72_000_000, 0.78),
            "PRJ-005": (245_000_000, 205_000_000, 0.42),
            "PRJ-006": (132_000_000, 89_000_000, 0.70),
            "PRJ-007": (150_000_000, 114_000_000, 0.55),
            "PRJ-008": (198_000_000, 169_000_000, 0.47),
        }
        for month in range(1, 7):
            for project_id, (revenue, cost, progress) in project_base.items():
                growth = 1 + (month - 3) * 0.035
                monthly_finance.append(
                    (
                        project_id,
                        f"2024-{month:02d}-28",
                        round(revenue * growth, 2),
                        round(cost * (growth + (0.03 if project_id in {"PRJ-005", "PRJ-008"} else 0)), 2),
                        min(round(progress + month * 0.035, 4), 0.98),
                    )
                )
        _executemany(
            conn,
            """
            INSERT INTO fact_project_finance (project_id, date, revenue, cost, actual_progress)
            VALUES (%s, %s, %s, %s, %s)
            """,
            monthly_finance,
        )

        billing_rows = []
        for contract_id, _name, _project, _customer, _type, contract_value, _signed, _status, currency, _risk in contracts:
            for month in range(1, 5):
                billing_rows.append(
                    (
                        contract_id,
                        f"2024-{month:02d}-25",
                        round(contract_value * (0.12 + month * 0.035), 2),
                        contract_value,
                        f"INV-{contract_id[-3:]}-{month:02d}",
                        currency,
                        1 if currency == "VND" else 24_500,
                    )
                )
        _executemany(
            conn,
            """
            INSERT INTO fact_contract_billing (
                contract_id, billing_date, billed_value, contract_value, invoice_number, billing_currency, exchange_rate_on_date
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            billing_rows,
        )

        ar_rows = [
            ("CUS-PVN", "PRJ-001", "2024-06-30", "0-30", 95_000_000),
            ("CUS-PVN", "PRJ-005", "2024-06-30", "31-60", 180_000_000),
            ("CUS-VSP", "PRJ-002", "2024-06-30", "0-30", 60_000_000),
            ("CUS-VSP", "PRJ-008", "2024-06-30", "61-90", 155_000_000),
            ("CUS-BSR", "PRJ-007", "2024-06-30", ">90", 210_000_000),
            ("CUS-NSRP", "PRJ-006", "2024-06-30", "31-60", 88_000_000),
            ("CUS-PTTEP", "PRJ-004", "2024-06-30", "0-30", 45_000_000),
        ]
        _executemany(
            conn,
            """
            INSERT INTO fact_ar_aging (customer_id, project_id, as_of_date, bucket, amount)
            VALUES (%s, %s, %s, %s, %s)
            """,
            ar_rows,
        )

        conn.execute(
            """
            WITH perf AS (
                SELECT
                    c.customer_id,
                    CASE WHEN SUM(c.contract_value) > 0
                        THEN SUM(b.billed_value) / SUM(c.contract_value)
                        ELSE 0
                    END AS payment_performance
                FROM dim_contract c
                LEFT JOIN fact_contract_billing b ON b.contract_id = c.contract_id
                GROUP BY c.customer_id
            )
            UPDATE dim_customer c
            SET contract_payment_performance = perf.payment_performance,
                customer_revenue_risk_score = ROUND((100 * (COALESCE(c.revenue_loss_probability, 0) * 0.6 + (1 - COALESCE(perf.payment_performance, 0)) * 0.4))::numeric, 2)
            FROM perf
            WHERE perf.customer_id = c.customer_id
            """
        )

        counts = {}
        for table in [
            "dim_business_unit",
            "dim_customer",
            "dim_project",
            "dim_contract",
            "fact_project_finance",
            "fact_contract_billing",
            "fact_ar_aging",
        ]:
            counts[table] = int(conn.execute(f"SELECT COUNT(1) AS count FROM {table}").fetchone()["count"])
        return counts


def main() -> int:
    parser = argparse.ArgumentParser(description="Reset and seed the local Postgres F&A pilot schema with mock data.")
    parser.add_argument("--database-url", default=settings.DATABASE_URL or "postgresql://ptsc:ptsc@localhost:5432/ptsc_ai")
    parser.add_argument("--no-reset", action="store_true", help="Do not drop/recreate F&A tables before seeding.")
    args = parser.parse_args()
    counts = seed_postgres_fna(args.database_url, reset=not args.no_reset)
    for table, count in counts.items():
        print(f"{table}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
