from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from config import settings
from document_store import search_documents


def main() -> int:
    parser = argparse.ArgumentParser(description="Search PTSC RAG document store.")
    parser.add_argument("question")
    parser.add_argument("--database-url", default="")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--doc-type", action="append", default=[])
    parser.add_argument("--department", default="")
    args = parser.parse_args()
    if args.database_url:
        settings.RAG_DATABASE_URL = args.database_url
    hits = search_documents(args.question, top_k=args.top_k, doc_types=args.doc_type, department=args.department)
    print(json.dumps({"question": args.question, "hits": hits}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
