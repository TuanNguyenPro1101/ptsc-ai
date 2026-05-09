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
from document_store import ingest_document


def _split_csv(value: str) -> list[str]:
    return [item.strip() for item in str(value or "").split(",") if item.strip()]


def _iter_files(source: Path) -> list[Path]:
    if source.is_file():
        return [source]
    supported = {".txt", ".md", ".pdf", ".docx"}
    return sorted(path for path in source.rglob("*") if path.is_file() and path.suffix.lower() in supported)


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest PTSC business documents into Postgres/pgvector RAG store.")
    parser.add_argument("--source", required=True, help="Document file or directory.")
    parser.add_argument("--database-url", default="", help="Override RAG_DATABASE_URL.")
    parser.add_argument("--doc-type", default="", help="contract|policy|regulation|official_letter|audit|document. Auto-inferred if omitted.")
    parser.add_argument("--department", default="", help="Comma-separated allowed departments. Empty means visible to all.")
    parser.add_argument("--project-ids", default="", help="Comma-separated project ids. Empty means not project-scoped.")
    args = parser.parse_args()

    if args.database_url:
        settings.RAG_DATABASE_URL = args.database_url
    source = Path(args.source)
    results = []
    for path in _iter_files(source):
        ingested = ingest_document(
            path,
            doc_type=args.doc_type or None,
            allowed_departments=_split_csv(args.department),
            project_ids=_split_csv(args.project_ids),
        )
        results.append(ingested.__dict__)
    print(json.dumps({"count": len(results), "documents": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
