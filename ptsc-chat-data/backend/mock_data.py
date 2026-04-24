import aiosqlite
import random
from semantic import SCHEMA_DDL
from datetime import datetime, timedelta

TARGET_CUSTOMERS = 30
TARGET_PROJECTS = 45
TARGET_CONTRACTS = 120

PROJECT_MONTH_MIN = 24
PROJECT_MONTH_MAX = 36
CONTRACT_INSTALLMENT_MIN = 4
CONTRACT_INSTALLMENT_MAX = 8

def get_vietnamese_project(idx: int) -> str:
    parts = ["Dự án", "Phát triển", "Giếng khoan", "Lắp đặt", "Thi công", "Năng lượng", "Sửa chữa"]
    names = ["Đông Nam", "Tây Nam", "Bình Minh", "Biển Đông", "Cá Voi Xanh", "Sao Vàng", "Đại Nguyệt", "Lô B", "Thái Bình", "Sơn Sói"]
    return f"{random.choice(parts)} {random.choice(names)} {idx}"

def get_vietnamese_contract(idx: int) -> str:
    parts = ["Hợp đồng EPC", "Hợp đồng Cung cấp", "Hợp đồng Vận hành", "Hợp đồng Bảo dưỡng"]
    return f"{random.choice(parts)} {idx}"

def get_vietnamese_customer(idx: int) -> str:
    names = ["Tổng công ty Thăm dò Khai thác Dầu khí", "Liên doanh Việt - Nga Vietsovpetro", "Công ty TNHH Lọc hóa dầu Nghi Sơn", "PTSC Marine", "PTSC CGGV"]
    return f"{names[idx % len(names)]} {idx}"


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

async def init_db(db_path: str = "./ptsc_demo.db"):
    async with aiosqlite.connect(db_path, uri=db_path.startswith("file:")) as db:
        await db.executescript(SCHEMA_DDL)

        existing_customers = await _get_count(db, "dim_customer")
        existing_projects = await _get_count(db, "dim_project")
        existing_contracts = await _get_count(db, "dim_contract")

        if (
            existing_customers >= TARGET_CUSTOMERS
            and existing_projects >= TARGET_PROJECTS
            and existing_contracts >= TARGET_CONTRACTS
        ):
            print("Schema ready. Seed data already enriched; skipping top-up.")
            return

        print("Schema ready. Enriching seed data...")

        inserted_customers = 0
        inserted_projects = 0
        inserted_finance = 0
        inserted_contracts = 0
        inserted_billing = 0

        max_customer_idx = await _get_max_index(db, "dim_customer", "customer_id", 5)
        max_project_idx = await _get_max_index(db, "dim_project", "project_id", 4)
        max_contract_idx = await _get_max_index(db, "dim_contract", "contract_id", 4)

        customer_start = max_customer_idx + 1
        customer_end = max(TARGET_CUSTOMERS, max_customer_idx)
        for i in range(customer_start, customer_end + 1):
            ctype = "internal" if i % 3 == 0 else "external"
            await db.execute("INSERT INTO dim_customer VALUES (?, ?, ?)", 
                             (f"CUST-{i:03d}", get_vietnamese_customer(i), ctype))
            inserted_customers += 1

        bus = ["Offshore", "Onshore", "Marine"]
        project_start = max_project_idx + 1
        project_end = max(TARGET_PROJECTS, max_project_idx)
        for i in range(project_start, project_end + 1):
            start_date = datetime(2023, 1, 1) + timedelta(days=random.randint(0, 300))
            planned = random.uniform(0.5, 1.0)
            await db.execute("INSERT INTO dim_project VALUES (?, ?, ?, ?, ?, ?)",
                             (f"PRJ-{i:03d}", get_vietnamese_project(i), random.choice(bus), 
                              start_date.strftime("%Y-%m-%d"), None, planned))
            inserted_projects += 1

            current = start_date.replace(day=1)
            month_count = random.randint(PROJECT_MONTH_MIN, PROJECT_MONTH_MAX)
            for _ in range(month_count):
                month = current.month
                season_factor = 1.5 if month in [10, 11, 12] else (0.8 if month in [1, 2, 3] else 1.0)
                rev = random.uniform(500000, 2000000) * season_factor
                cost = rev * random.uniform(0.6, 0.9)
                actual = planned - random.uniform(0.05, 0.2) if i % 4 == 0 else planned + random.uniform(-0.05, 0.05)
                
                await db.execute("INSERT INTO fact_project_finance (project_id, date, revenue, cost, actual_progress) VALUES (?, ?, ?, ?, ?)",
                                 (f"PRJ-{i:03d}", current.strftime("%Y-%m-01"), rev, cost, min(max(actual, 0), 1)))
                inserted_finance += 1
                
                month += 1
                year = current.year
                if month > 12: month = 1; year += 1
                current = current.replace(year=year, month=month, day=1)

        customer_pool = await _load_id_pool(db, "dim_customer", "customer_id")
        project_pool = await _load_id_pool(db, "dim_project", "project_id")

        if not customer_pool or not project_pool:
            await db.commit()
            print("Seed enrichment stopped: missing customer/project pool.")
            return

        contract_start = max_contract_idx + 1
        contract_end = max(TARGET_CONTRACTS, max_contract_idx)
        for i in range(contract_start, contract_end + 1):
            status = random.choice(["active", "active", "completed", "pending"])
            val = random.uniform(1000000, 10000000)
            pid = random.choice(project_pool)
            cid = random.choice(customer_pool)
            signed = datetime(2023, 1, 1) + timedelta(days=random.randint(0, 300))
            await db.execute("INSERT INTO dim_contract VALUES (?, ?, ?, ?, ?, ?, ?)",
                             (f"CTR-{i:03d}", get_vietnamese_contract(i), pid, cid, val, signed.strftime("%Y-%m-%d"), status))
            inserted_contracts += 1
            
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
                    "INSERT INTO fact_contract_billing (contract_id, billing_date, billed_value, invoice_number) VALUES (?, ?, ?, ?)",
                    (f"CTR-{i:03d}", billing_date.strftime("%Y-%m-%d"), billed_value, f"INV-{i}-{j:02d}")
                )
                inserted_billing += 1

                month = billing_date.month + 1
                year = billing_date.year
                if month > 12:
                    month = 1
                    year += 1
                billing_date = billing_date.replace(year=year, month=month, day=15)
            
        await db.commit()
        inserted_total = (
            inserted_customers
            + inserted_projects
            + inserted_finance
            + inserted_contracts
            + inserted_billing
        )
        print(
            "Seed enrichment complete. "
            f"Inserted rows: total={inserted_total}, "
            f"customers={inserted_customers}, projects={inserted_projects}, "
            f"finance={inserted_finance}, contracts={inserted_contracts}, billing={inserted_billing}."
        )
