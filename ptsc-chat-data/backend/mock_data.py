import random
from datetime import datetime, timedelta

import aiosqlite

from semantic import SCHEMA_DDL

TARGET_CUSTOMERS = 30
TARGET_PROJECTS = 45
TARGET_CONTRACTS = 120
TARGET_EMPLOYEES = 40
TARGET_VENDORS = 25
TARGET_ASSETS = 80

PROJECT_MONTH_MIN = 24
PROJECT_MONTH_MAX = 36
CONTRACT_INSTALLMENT_MIN = 4
CONTRACT_INSTALLMENT_MAX = 8
WORK_PACKAGES_MIN = 3
WORK_PACKAGES_MAX = 6


def get_vietnamese_project(idx: int) -> str:
    parts = ["Dự án", "Phát triển", "Giếng khoan", "Lắp đặt", "Thi công", "Năng lượng", "Sửa chữa"]
    names = ["Đông Nam", "Tây Nam", "Bình Minh", "Biển Đông", "Cá Voi Xanh", "Sao Vàng", "Đại Nguyệt", "Lô B", "Thái Bình", "Sơn Sói"]
    return f"{random.choice(parts)} {random.choice(names)} {idx}"


def get_vietnamese_contract(idx: int) -> str:
    parts = ["Hợp đồng EPC", "Hợp đồng Cung cấp", "Hợp đồng Vận hành", "Hợp đồng Bảo dưỡng"]
    return f"{random.choice(parts)} {idx}"


def get_vietnamese_customer(idx: int) -> str:
    names = [
        "Tổng công ty Thăm dò Khai thác Dầu khí",
        "Liên doanh Việt - Nga Vietsovpetro",
        "Công ty TNHH Lọc hóa dầu Nghi Sơn",
        "PTSC Marine",
        "PTSC CGGV",
    ]
    return f"{names[idx % len(names)]} {idx}"


def get_vietnamese_employee(idx: int) -> str:
    first = ["Nguyễn", "Trần", "Lê", "Phạm", "Hoàng", "Võ", "Đỗ", "Bùi"]
    middle = ["Văn", "Thị", "Hữu", "Minh", "Quang", "Đức", "Thanh", "Hồng"]
    last = ["An", "Bình", "Chi", "Dũng", "Giang", "Hà", "Khánh", "Long", "Nam", "Phúc", "Quyên", "Sơn"]
    return f"{random.choice(first)} {random.choice(middle)} {random.choice(last)} {idx}"


def get_vendor_name(idx: int) -> str:
    vendor_roots = ["PVChem", "PVTrans", "PTSC Supply", "DNV Marine", "Baker Oil Tools", "NOV Services", "Sigma Offshore"]
    return f"{random.choice(vendor_roots)} {idx}"


def get_asset_name(idx: int) -> str:
    asset_types = ["ROV", "FPSO", "Crane", "Compressor", "Pipeline Segment", "Offshore Vessel", "Generator"]
    return f"{random.choice(asset_types)}-{idx:03d}"


async def _get_count(db: aiosqlite.Connection, table: str) -> int:
    async with db.execute(f"SELECT COUNT(1) FROM {table}") as cursor:
        return int((await cursor.fetchone())[0])


async def _get_max_index(db: aiosqlite.Connection, table: str, id_col: str, prefix_len: int) -> int:
    query = f"SELECT MAX(CAST(SUBSTR({id_col}, {prefix_len + 1}) AS INTEGER)) FROM {table}"
    async with db.execute(query) as cursor:
        value = (await cursor.fetchone())[0]
        return int(value) if value is not None else 0


async def _load_id_pool(db: aiosqlite.Connection, table: str, id_col: str) -> list[str]:
    async with db.execute(f"SELECT {id_col} FROM {table}") as cursor:
        rows = await cursor.fetchall()
    return [str(row[0]) for row in rows]


async def _has_column(db: aiosqlite.Connection, table: str, column: str) -> bool:
    async with db.execute(f"PRAGMA table_info({table})") as cursor:
        rows = await cursor.fetchall()
    return any(str(row[1]) == column for row in rows)


def _normalize_label(value: str | None) -> str:
    return str(value or "").strip().lower()


async def _ensure_dim_project_star_schema(db: aiosqlite.Connection) -> bool:
    async with db.execute("PRAGMA table_info(dim_project)") as cursor:
        rows = await cursor.fetchall()
    columns = [str(row[1]) for row in rows]
    has_business_unit_text = "business_unit" in columns
    has_business_unit_id = "business_unit_id" in columns

    if has_business_unit_id and not has_business_unit_text:
        return False

    async with db.execute(
        "SELECT business_unit_id, unit_code, unit_name, operation_zone FROM dim_business_unit ORDER BY business_unit_id"
    ) as cursor:
        unit_rows = await cursor.fetchall()

    if not unit_rows:
        return False

    by_unit_id: set[str] = {str(row[0]) for row in unit_rows if row and row[0]}
    by_alias: dict[str, str] = {}
    zone_default: dict[str, str] = {}
    default_business_unit_id = str(unit_rows[0][0])

    for unit_id_raw, unit_code, unit_name, zone in unit_rows:
        unit_id = str(unit_id_raw)
        for raw_alias in (unit_code, unit_name, zone):
            alias = _normalize_label(raw_alias)
            if alias and alias not in by_alias:
                by_alias[alias] = unit_id
        zone_key = _normalize_label(zone)
        if zone_key and zone_key not in zone_default:
            zone_default[zone_key] = unit_id

    async with db.execute("SELECT * FROM dim_project") as cursor:
        old_rows = await cursor.fetchall()
        old_columns = [str(col[0]) for col in (cursor.description or [])]

    old_col_set = set(old_columns)
    old_index = {name: idx for idx, name in enumerate(old_columns)}

    def pick(row: tuple, column: str, default=None):
        idx = old_index.get(column)
        if idx is None:
            return default
        value = row[idx]
        return value if value is not None else default

    migrated_rows: list[tuple[str, str, str, str | None, str | None, str, str | None, float]] = []
    for row in old_rows:
        project_id = str(pick(row, "project_id", "")).strip()
        project_name = str(pick(row, "project_name", "")).strip() or project_id

        direct_bu_id = str(pick(row, "business_unit_id", "")).strip() if "business_unit_id" in old_col_set else ""
        business_unit_text = str(pick(row, "business_unit", "")).strip() if "business_unit" in old_col_set else ""

        resolved_bu_id = ""
        if direct_bu_id in by_unit_id:
            resolved_bu_id = direct_bu_id
        if not resolved_bu_id and business_unit_text:
            alias_key = _normalize_label(business_unit_text)
            resolved_bu_id = by_alias.get(alias_key, "")
            if not resolved_bu_id:
                resolved_bu_id = zone_default.get(alias_key, "")
        if not resolved_bu_id:
            resolved_bu_id = default_business_unit_id

        project_manager_id = str(pick(row, "project_manager_id", "")).strip() if "project_manager_id" in old_col_set else ""
        project_type = str(pick(row, "project_type", "")).strip() if "project_type" in old_col_set else ""
        start_date = str(pick(row, "start_date", "")).strip() or "2023-01-01"
        end_date_raw = pick(row, "end_date", None)
        end_date = str(end_date_raw).strip() if end_date_raw is not None else None
        planned_progress_raw = pick(row, "planned_progress", 0.0)
        planned_progress = float(planned_progress_raw or 0.0)

        migrated_rows.append(
            (
                project_id,
                project_name,
                resolved_bu_id,
                project_manager_id or None,
                project_type or None,
                start_date,
                end_date,
                planned_progress,
            )
        )

    await db.execute("PRAGMA foreign_keys = OFF")
    await db.execute("ALTER TABLE dim_project RENAME TO dim_project_legacy")
    await db.execute(
        """
        CREATE TABLE dim_project (
          project_id         TEXT PRIMARY KEY,
          project_name       TEXT NOT NULL,
          business_unit_id   TEXT NOT NULL REFERENCES dim_business_unit,
          project_manager_id TEXT REFERENCES dim_employee,
          project_type       TEXT,
          start_date         DATE NOT NULL,
          end_date           DATE,
          planned_progress   REAL NOT NULL
        )
        """
    )
    await db.executemany(
        """
        INSERT INTO dim_project
        (project_id, project_name, business_unit_id, project_manager_id, project_type, start_date, end_date, planned_progress)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        migrated_rows,
    )
    await db.execute("DROP TABLE dim_project_legacy")
    await db.execute("PRAGMA foreign_keys = ON")
    await db.commit()
    return True


async def init_db(db_path: str = "./ptsc_demo.db"):
    async with aiosqlite.connect(db_path, uri=db_path.startswith("file:")) as db:
        await db.executescript(SCHEMA_DDL)

        # Static dimensions
        business_units = [
            ("BU-001", "OFF-A", "Khối Offshore A", "Offshore", "Nguyễn Văn Hải", "2012-01-01"),
            ("BU-002", "OFF-B", "Khối Offshore B", "Offshore", "Trần Minh Phúc", "2014-03-10"),
            ("BU-003", "ONS-A", "Khối Onshore A", "Onshore", "Lê Quang Đạt", "2011-06-12"),
            ("BU-004", "ONS-B", "Khối Onshore B", "Onshore", "Phạm Hải Nam", "2015-09-18"),
            ("BU-005", "MAR-A", "Khối Marine A", "Marine", "Hoàng Đức Anh", "2010-08-22"),
            ("BU-006", "MAR-B", "Khối Marine B", "Marine", "Võ Thanh Sơn", "2013-12-02"),
        ]
        await db.executemany(
            """
            INSERT OR IGNORE INTO dim_business_unit
            (business_unit_id, unit_code, unit_name, operation_zone, manager_name, established_date)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            business_units,
        )

        migrated_project_schema = await _ensure_dim_project_star_schema(db)
        if migrated_project_schema:
            print("Schema migration complete: dim_project now follows star schema with business_unit_id.")

        service_types = [
            ("SVT-001", "DRL", "Khoan khai thác", "Upstream"),
            ("SVT-002", "PIP", "Lắp đặt đường ống", "Offshore Construction"),
            ("SVT-003", "MNT", "Bảo dưỡng công trình biển", "Operations & Maintenance"),
            ("SVT-004", "EPC", "Tổng thầu EPC", "Project Delivery"),
            ("SVT-005", "SUB", "Dịch vụ tàu ngầm/ROV", "Marine Services"),
            ("SVT-006", "LOG", "Logistics ngoài khơi", "Support Services"),
            ("SVT-007", "INS", "Kiểm định kỹ thuật", "Engineering"),
            ("SVT-008", "COM", "Vận hành commissioning", "Engineering"),
        ]
        await db.executemany(
            """
            INSERT OR IGNORE INTO dim_service_type
            (service_type_id, service_code, service_name, category)
            VALUES (?, ?, ?, ?)
            """,
            service_types,
        )

        existing_customers = await _get_count(db, "dim_customer")
        existing_projects = await _get_count(db, "dim_project")
        existing_contracts = await _get_count(db, "dim_contract")
        existing_employees = await _get_count(db, "dim_employee")
        existing_vendors = await _get_count(db, "dim_vendor")
        existing_assets = await _get_count(db, "dim_asset")

        if (
            existing_customers >= TARGET_CUSTOMERS
            and existing_projects >= TARGET_PROJECTS
            and existing_contracts >= TARGET_CONTRACTS
            and existing_employees >= TARGET_EMPLOYEES
            and existing_vendors >= TARGET_VENDORS
            and existing_assets >= TARGET_ASSETS
        ):
            print("Schema ready. Seed data already enriched; skipping top-up.")
            return

        print("Schema ready. Enriching seed data...")

        inserted_customers = 0
        inserted_projects = 0
        inserted_finance = 0
        inserted_contracts = 0
        inserted_billing = 0
        inserted_employees = 0
        inserted_vendors = 0
        inserted_assets = 0
        inserted_work_packages = 0
        inserted_work_progress = 0
        inserted_purchase_orders = 0
        inserted_manpower = 0
        inserted_asset_util = 0

        # Employees
        max_employee_idx = await _get_max_index(db, "dim_employee", "employee_id", 4)
        for i in range(max_employee_idx + 1, max(TARGET_EMPLOYEES, max_employee_idx) + 1):
            title = random.choice(["Project Manager", "Lead Engineer", "QA Supervisor", "Cost Controller", "Planner"])
            dept = random.choice(["Engineering", "Operations", "Finance", "HSE", "Planning"])
            skill = random.choice(["L1", "L2", "L3", "L4"])
            hire_date = datetime(2015, 1, 1) + timedelta(days=random.randint(0, 3500))
            await db.execute(
                """
                INSERT INTO dim_employee (employee_id, full_name, title, department, hire_date, skill_band)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (f"EMP-{i:03d}", get_vietnamese_employee(i), title, dept, hire_date.strftime("%Y-%m-%d"), skill),
            )
            inserted_employees += 1

        # Vendors
        max_vendor_idx = await _get_max_index(db, "dim_vendor", "vendor_id", 4)
        for i in range(max_vendor_idx + 1, max(TARGET_VENDORS, max_vendor_idx) + 1):
            vtype = random.choice(["equipment", "sub-contractor", "services"])
            country = random.choice(["Việt Nam", "Singapore", "Malaysia", "Na Uy", "Mỹ"])
            rating = round(random.uniform(3.2, 4.9), 2)
            await db.execute(
                """
                INSERT INTO dim_vendor (vendor_id, vendor_name, vendor_type, country, rating)
                VALUES (?, ?, ?, ?, ?)
                """,
                (f"VND-{i:03d}", get_vendor_name(i), vtype, country, rating),
            )
            inserted_vendors += 1

        # Assets
        max_asset_idx = await _get_max_index(db, "dim_asset", "asset_id", 4)
        bu_pool = await _load_id_pool(db, "dim_business_unit", "business_unit_id")
        for i in range(max_asset_idx + 1, max(TARGET_ASSETS, max_asset_idx) + 1):
            asset_type = random.choice(["ROV", "FPSO", "Crane", "Compressor", "Pipeline", "Vessel", "Generator"])
            status = random.choice(["active", "active", "maintenance", "standby"])
            owner_department = random.choice(["Marine Ops", "Asset Integrity", "Drilling Support", "Logistics"])
            commissioning_date = datetime(2012, 1, 1) + timedelta(days=random.randint(0, 4500))
            await db.execute(
                """
                INSERT INTO dim_asset
                (asset_id, asset_name, asset_type, business_unit_id, commissioning_date, status, owner_department)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"AST-{i:03d}",
                    get_asset_name(i),
                    asset_type,
                    random.choice(bu_pool),
                    commissioning_date.strftime("%Y-%m-%d"),
                    status,
                    owner_department,
                ),
            )
            inserted_assets += 1

        # Customers
        max_customer_idx = await _get_max_index(db, "dim_customer", "customer_id", 5)
        customer_start = max_customer_idx + 1
        customer_end = max(TARGET_CUSTOMERS, max_customer_idx)
        for i in range(customer_start, customer_end + 1):
            ctype = "internal" if i % 3 == 0 else "external"
            segment = random.choice(["E&P", "Refinery", "Power", "Marine", "Industrial"])
            country = random.choice(["Việt Nam", "Singapore", "Malaysia", "UAE", "Brunei"])
            risk = random.choice(["low", "medium", "medium", "high"])
            await db.execute(
                """
                INSERT INTO dim_customer
                (customer_id, customer_name, customer_type, industry_segment, country, risk_tier)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (f"CUST-{i:03d}", get_vietnamese_customer(i), ctype, segment, country, risk),
            )
            inserted_customers += 1

        # Projects
        max_project_idx = await _get_max_index(db, "dim_project", "project_id", 4)
        employee_pool = await _load_id_pool(db, "dim_employee", "employee_id")
        project_has_manager = await _has_column(db, "dim_project", "project_manager_id")
        project_has_type = await _has_column(db, "dim_project", "project_type")

        bu_candidates_by_zone = {
            "offshore": ["BU-001", "BU-002"],
            "onshore": ["BU-003", "BU-004"],
            "marine": ["BU-005", "BU-006"],
        }
        zones = ["Offshore", "Onshore", "Marine"]
        project_start = max_project_idx + 1
        project_end = max(TARGET_PROJECTS, max_project_idx)
        for i in range(project_start, project_end + 1):
            start_date = datetime(2023, 1, 1) + timedelta(days=random.randint(0, 300))
            planned = random.uniform(0.5, 1.0)
            project_id = f"PRJ-{i:03d}"
            zone = random.choice(zones)
            zone_key = _normalize_label(zone)
            bu_candidates = bu_candidates_by_zone.get(zone_key, ["BU-001"])
            business_unit_id = random.choice(bu_candidates)
            await db.execute(
                """
                INSERT INTO dim_project
                (project_id, project_name, business_unit_id, start_date, end_date, planned_progress)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (project_id, get_vietnamese_project(i), business_unit_id, start_date.strftime("%Y-%m-%d"), None, planned),
            )
            inserted_projects += 1
            if project_has_manager:
                await db.execute(
                    "UPDATE dim_project SET project_manager_id = ? WHERE project_id = ?",
                    (random.choice(employee_pool), project_id),
                )
            if project_has_type:
                await db.execute(
                    "UPDATE dim_project SET project_type = ? WHERE project_id = ?",
                    (random.choice(["EPC", "O&M", "Feasibility", "Construction"]), project_id),
                )

            current = start_date.replace(day=1)
            month_count = random.randint(PROJECT_MONTH_MIN, PROJECT_MONTH_MAX)
            for _ in range(month_count):
                month = current.month
                season_factor = 1.5 if month in [10, 11, 12] else (0.8 if month in [1, 2, 3] else 1.0)
                rev = random.uniform(500000, 2000000) * season_factor
                cost = rev * random.uniform(0.6, 0.9)
                actual = planned - random.uniform(0.05, 0.2) if i % 4 == 0 else planned + random.uniform(-0.05, 0.05)

                await db.execute(
                    """
                    INSERT INTO fact_project_finance (project_id, date, revenue, cost, actual_progress)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (project_id, current.strftime("%Y-%m-01"), rev, cost, min(max(actual, 0), 1)),
                )
                inserted_finance += 1

                month += 1
                year = current.year
                if month > 12:
                    month = 1
                    year += 1
                current = current.replace(year=year, month=month, day=1)

        customer_pool = await _load_id_pool(db, "dim_customer", "customer_id")
        project_pool = await _load_id_pool(db, "dim_project", "project_id")
        service_type_pool = await _load_id_pool(db, "dim_service_type", "service_type_id")

        if not customer_pool or not project_pool:
            await db.commit()
            print("Seed enrichment stopped: missing customer/project pool.")
            return

        # Contracts + billing
        contract_has_service_type = await _has_column(db, "dim_contract", "service_type_id")
        contract_has_contract_type = await _has_column(db, "dim_contract", "contract_type")

        max_contract_idx = await _get_max_index(db, "dim_contract", "contract_id", 4)
        contract_start = max_contract_idx + 1
        contract_end = max(TARGET_CONTRACTS, max_contract_idx)
        for i in range(contract_start, contract_end + 1):
            status = random.choice(["active", "active", "completed", "pending"])
            val = random.uniform(1000000, 10000000)
            pid = random.choice(project_pool)
            cid = random.choice(customer_pool)
            signed = datetime(2023, 1, 1) + timedelta(days=random.randint(0, 300))
            contract_id = f"CTR-{i:03d}"
            await db.execute(
                """
                INSERT INTO dim_contract
                (contract_id, contract_name, project_id, customer_id, contract_value, signed_date, status)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (contract_id, get_vietnamese_contract(i), pid, cid, val, signed.strftime("%Y-%m-%d"), status),
            )
            inserted_contracts += 1

            if contract_has_service_type:
                await db.execute(
                    "UPDATE dim_contract SET service_type_id = ? WHERE contract_id = ?",
                    (random.choice(service_type_pool), contract_id),
                )
            if contract_has_contract_type:
                await db.execute(
                    "UPDATE dim_contract SET contract_type = ? WHERE contract_id = ?",
                    (random.choice(["EPC", "Supply", "Maintenance", "Consulting"]), contract_id),
                )

            billed_total = val * (0.5 if i % 5 == 0 else 0.95)
            installments = random.randint(CONTRACT_INSTALLMENT_MIN, CONTRACT_INSTALLMENT_MAX)
            weights = [random.uniform(0.8, 1.2) for _ in range(installments)]
            weight_sum = sum(weights)
            remaining = billed_total
            billing_date = signed.replace(day=15)

            for j, weight in enumerate(weights, start=1):
                if j < installments:
                    billed_value = round(billed_total * (weight / weight_sum), 2)
                    remaining -= billed_value
                else:
                    billed_value = round(remaining, 2)

                await db.execute(
                    """
                    INSERT INTO fact_contract_billing
                    (contract_id, billing_date, billed_value, invoice_number)
                    VALUES (?, ?, ?, ?)
                    """,
                    (contract_id, billing_date.strftime("%Y-%m-%d"), billed_value, f"INV-{i}-{j:02d}"),
                )
                inserted_billing += 1

                month = billing_date.month + 1
                year = billing_date.year
                if month > 12:
                    month = 1
                    year += 1
                billing_date = billing_date.replace(year=year, month=month, day=15)

        # Work packages + work progress
        contract_rows: list[tuple[str, str, float, str]] = []
        async with db.execute(
            "SELECT contract_id, project_id, contract_value, signed_date FROM dim_contract"
        ) as cursor:
            contract_rows = [
                (str(row[0]), str(row[1]), float(row[2]), str(row[3])) for row in await cursor.fetchall()
            ]

        existing_wp = await _get_count(db, "dim_work_package")
        if existing_wp == 0 and contract_rows:
            wp_counter = 1
            for contract_id, project_id, contract_value, signed_date in contract_rows:
                try:
                    base_date = datetime.strptime(signed_date, "%Y-%m-%d")
                except ValueError:
                    base_date = datetime(2023, 1, 1)
                wp_count = random.randint(WORK_PACKAGES_MIN, WORK_PACKAGES_MAX)
                weights = [random.uniform(0.8, 1.4) for _ in range(wp_count)]
                wsum = sum(weights)
                for k, weight in enumerate(weights, start=1):
                    wp_id = f"WP-{wp_counter:05d}"
                    planned_start = base_date + timedelta(days=15 * (k - 1))
                    planned_end = planned_start + timedelta(days=random.randint(150, 360))
                    wp_weight = round(weight / wsum, 4)
                    await db.execute(
                        """
                        INSERT INTO dim_work_package
                        (work_package_id, work_package_name, contract_id, project_id, wp_owner_id, planned_start_date, planned_end_date, weight)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            wp_id,
                            f"Gói công việc {k} - {contract_id}",
                            contract_id,
                            project_id,
                            random.choice(employee_pool),
                            planned_start.strftime("%Y-%m-%d"),
                            planned_end.strftime("%Y-%m-%d"),
                            wp_weight,
                        ),
                    )
                    inserted_work_packages += 1

                    months = random.randint(8, 18)
                    cumulative = 0.0
                    for m in range(months):
                        period = (planned_start.replace(day=1) + timedelta(days=32 * m)).replace(day=1)
                        increment = random.uniform(0.03, 0.12)
                        cumulative = min(1.0, cumulative + increment)
                        pct = round(cumulative, 4)
                        planned_pct = min(1.0, (m + 1) / months)
                        earned = contract_value * wp_weight * pct
                        planned_to_date = contract_value * wp_weight * planned_pct
                        await db.execute(
                            """
                            INSERT INTO fact_work_progress
                            (work_package_id, period_month, percent_complete, earned_value, planned_value_to_date)
                            VALUES (?, ?, ?, ?, ?)
                            """,
                            (wp_id, period.strftime("%Y-%m-01"), pct, earned, planned_to_date),
                        )
                        inserted_work_progress += 1
                    wp_counter += 1

        # Purchase orders
        vendor_pool = await _load_id_pool(db, "dim_vendor", "vendor_id")
        existing_po = await _get_count(db, "fact_purchase_order")
        if existing_po == 0 and contract_rows and vendor_pool:
            po_counter = 1
            for contract_id, _project_id, contract_value, signed_date in contract_rows:
                try:
                    base_date = datetime.strptime(signed_date, "%Y-%m-%d")
                except ValueError:
                    base_date = datetime(2023, 1, 1)
                po_count = random.randint(1, 3)
                for _ in range(po_count):
                    po_date = base_date + timedelta(days=random.randint(10, 240))
                    po_value = round(contract_value * random.uniform(0.08, 0.28), 2)
                    await db.execute(
                        """
                        INSERT INTO fact_purchase_order
                        (po_number, contract_id, vendor_id, po_date, po_value, po_status)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            f"PO-{po_counter:06d}",
                            contract_id,
                            random.choice(vendor_pool),
                            po_date.strftime("%Y-%m-%d"),
                            po_value,
                            random.choice(["issued", "approved", "delivered", "closed"]),
                        ),
                    )
                    inserted_purchase_orders += 1
                    po_counter += 1

        # Manpower records
        existing_manpower = await _get_count(db, "fact_manpower")
        if existing_manpower == 0 and project_pool and employee_pool:
            for pid in project_pool:
                member_count = random.randint(5, 12)
                members = random.sample(employee_pool, k=min(member_count, len(employee_pool)))
                for month_offset in range(0, 18):
                    period = (datetime(2023, 1, 1) + timedelta(days=32 * month_offset)).replace(day=1)
                    for emp_id in members:
                        man_days = round(random.uniform(6, 24), 2)
                        role = random.choice(["PM", "Planner", "Engineer", "QA", "HSE", "Field Supervisor"])
                        await db.execute(
                            """
                            INSERT INTO fact_manpower
                            (project_id, employee_id, period_month, man_days, role_on_project)
                            VALUES (?, ?, ?, ?, ?)
                            """,
                            (pid, emp_id, period.strftime("%Y-%m-01"), man_days, role),
                        )
                        inserted_manpower += 1

        # Asset utilization records
        asset_pool = await _load_id_pool(db, "dim_asset", "asset_id")
        existing_asset_util = await _get_count(db, "fact_asset_utilization")
        if existing_asset_util == 0 and asset_pool and project_pool:
            for asset_id in asset_pool:
                assigned_projects = random.sample(project_pool, k=min(random.randint(1, 3), len(project_pool)))
                for pid in assigned_projects:
                    for month_offset in range(0, 12):
                        period = (datetime(2023, 1, 1) + timedelta(days=32 * month_offset)).replace(day=1)
                        util = round(random.uniform(80, 260), 2)
                        downtime = round(random.uniform(5, 90), 2)
                        op_cost = round(util * random.uniform(120, 380), 2)
                        await db.execute(
                            """
                            INSERT INTO fact_asset_utilization
                            (asset_id, project_id, period_month, utilization_hours, downtime_hours, operating_cost)
                            VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            (asset_id, pid, period.strftime("%Y-%m-01"), util, downtime, op_cost),
                        )
                        inserted_asset_util += 1

        await db.commit()
        inserted_total = (
            inserted_customers
            + inserted_projects
            + inserted_finance
            + inserted_contracts
            + inserted_billing
            + inserted_employees
            + inserted_vendors
            + inserted_assets
            + inserted_work_packages
            + inserted_work_progress
            + inserted_purchase_orders
            + inserted_manpower
            + inserted_asset_util
        )
        print(
            "Seed enrichment complete. "
            f"Inserted rows: total={inserted_total}, "
            f"customers={inserted_customers}, projects={inserted_projects}, "
            f"finance={inserted_finance}, contracts={inserted_contracts}, billing={inserted_billing}, "
            f"employees={inserted_employees}, vendors={inserted_vendors}, assets={inserted_assets}, "
            f"work_packages={inserted_work_packages}, work_progress={inserted_work_progress}, "
            f"purchase_orders={inserted_purchase_orders}, manpower={inserted_manpower}, "
            f"asset_utilization={inserted_asset_util}."
        )
