import rapidfuzz
import aiosqlite
from typing import Optional
from schemas import EntityResolution

ENTITY_ALIASES = {
    "bm": "Dự án Năng lượng Bình Minh",
    "bình minh": "Dự án Năng lượng Bình Minh",
    "dự án bình minh": "Dự án Năng lượng Bình Minh",
    "cá voi": "Dự án Cá Voi Xanh",
    "pvep": "Tổng công ty Thăm dò Khai thác Dầu khí",
    "đông nam": "Dự án Phát triển Giếng khoan Đông Nam",
    "tây nam": "Dự án Phát triển Giếng khoan Tây Nam",
    "biển đông": "Dự án Biển Đông",
    "onshore": "Onshore",
    "offshore": "Offshore",
    "marine": "Marine"
}

class MDMResolver:
    def __init__(self):
        self.known_projects = []
        self.known_customers = []
        self.known_contracts = []
        self.known_assets = []
        self.loaded_db_path = ""
    
    async def load_from_db(self, db_path: str = "./ptsc_demo.db"):
        if self.loaded_db_path == db_path and (
            self.known_projects or self.known_customers or self.known_contracts or self.known_assets
        ):
            return
        try:
            async with aiosqlite.connect(db_path, uri=db_path.startswith("file:")) as db:
                async with db.execute("SELECT project_name FROM dim_project") as cursor:
                    self.known_projects = [row[0] for row in await cursor.fetchall()]
                async with db.execute("SELECT customer_name FROM dim_customer") as cursor:
                    self.known_customers = [row[0] for row in await cursor.fetchall()]
                async with db.execute("SELECT contract_name FROM dim_contract") as cursor:
                    self.known_contracts = [row[0] for row in await cursor.fetchall()]
                async with db.execute("SELECT asset_name FROM dim_asset") as cursor:
                    self.known_assets = [row[0] for row in await cursor.fetchall()]
                self.loaded_db_path = db_path
        except Exception as e:
            print(f"MDM Load skipped: {e}")

    async def resolve_entity(self, raw: str) -> Optional[EntityResolution]:
        raw_lower = raw.lower()

        # Check org_memory entity_alias entries first (tenant-scoped)
        try:
            from org_memory_store import get_approved
            from request_context import get_current_org_id
            tenant = get_current_org_id("default")
            org_aliases = get_approved(tenant_id=tenant, category="entity_alias")
            for entry in org_aliases:
                entry_key = str(entry.get("key", "")).lower()
                entry_aliases = entry.get("aliases", [])
                all_match_keys = [entry_key] + [a.lower() for a in entry_aliases]
                if raw_lower in all_match_keys:
                    return EntityResolution(
                        raw_input=raw,
                        canonical=entry.get("value", entry.get("key", raw)),
                        entity_type="project",
                        confidence=1.0,
                        resolution_method="org_memory_alias",
                    )
        except Exception:
            pass

        if raw_lower in ENTITY_ALIASES:
            return EntityResolution(
                raw_input=raw,
                canonical=ENTITY_ALIASES[raw_lower],
                entity_type="project", # Default to project for aliases, fuzzy logic gets specific
                confidence=1.0,
                resolution_method="alias"
            )
        
        best_match = None
        best_score = 0
        best_type = None

        if self.known_projects:
            res = rapidfuzz.process.extractOne(raw, self.known_projects)
            if res and res[1] > best_score:
                best_match, best_score, best_type = res[0], res[1], "project"

        if self.known_customers:
            res = rapidfuzz.process.extractOne(raw, self.known_customers)
            if res and res[1] > best_score:
                best_match, best_score, best_type = res[0], res[1], "customer"

        if self.known_contracts:
            res = rapidfuzz.process.extractOne(raw, self.known_contracts)
            if res and res[1] > best_score:
                best_match, best_score, best_type = res[0], res[1], "contract"

        if self.known_assets:
            res = rapidfuzz.process.extractOne(raw, self.known_assets)
            if res and res[1] > best_score:
                best_match, best_score, best_type = res[0], res[1], "asset"

        if best_match and best_score >= 75.0:
            return EntityResolution(
                raw_input=raw,
                canonical=best_match,
                entity_type=best_type,
                confidence=best_score / 100.0,
                resolution_method="fuzzy"
            )

        return None

mdm_resolver = MDMResolver()
