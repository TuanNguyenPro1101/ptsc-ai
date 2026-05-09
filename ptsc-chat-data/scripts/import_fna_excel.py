from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fna_excel_importer import import_fna_excel


def main() -> int:
    parser = argparse.ArgumentParser(description="Import Phase 2 F&A pilot Excel/CSV data into a runtime SQLite DB.")
    parser.add_argument("--source", required=True, help="Path to .xlsx/.xlsm, a table CSV, or a directory of table CSV files.")
    parser.add_argument("--db-path", default=str(ROOT_DIR / "ptsc_pilot_fna.db"), help="Output SQLite DB path.")
    parser.add_argument("--append", action="store_true", help="Append rows instead of replacing pilot tables.")
    parser.add_argument("--no-backup", action="store_true", help="Do not create a timestamped DB backup before import.")
    args = parser.parse_args()

    result = import_fna_excel(
        args.source,
        args.db_path,
        replace=not args.append,
        backup=not args.no_backup,
    )
    print(json.dumps(result.__dict__, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
