"""R2 backfill: populate content_search for existing document_chunks.

Run after deploying the W2 RAG changes to backfill content_search for all
chunks that were ingested before the segmentation migration.

Usage:
    DATABASE_URL=postgresql://... python scripts/backfill_rag_content_search.py

Idempotent: skips chunks where content_search IS NOT NULL.
Batch size: 500 rows per commit to avoid long transactions.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from document_store import _segment_for_search
from postgres_pool import acquire

_BATCH_SIZE = 500


def backfill(database_url: str) -> None:
    print(f"Connecting to {database_url[:40]}...")
    with acquire(database_url) as conn:
        total_row = conn.execute(
            "SELECT COUNT(*) AS n FROM document_chunks WHERE content_search IS NULL"
        ).fetchone()
        total = int((total_row or {}).get("n") or 0)
        print(f"Chunks to backfill: {total}")
        if total == 0:
            print("Nothing to do.")
            return

    processed = 0
    while True:
        with acquire(database_url) as conn:
            rows = conn.execute(
                "SELECT chunk_id, content FROM document_chunks "
                "WHERE content_search IS NULL LIMIT %s",
                (_BATCH_SIZE,),
            ).fetchall()
            if not rows:
                break
            for row in rows:
                segmented = _segment_for_search(str(row["content"] or ""))
                conn.execute(
                    "UPDATE document_chunks SET content_search = %s WHERE chunk_id = %s",
                    (segmented, row["chunk_id"]),
                )
            processed += len(rows)
            print(f"  backfilled {processed}/{total} chunks...")

    print(f"Done. {processed} chunks updated.")


if __name__ == "__main__":
    db_url = os.environ.get("DATABASE_URL", "").strip()
    if not db_url:
        print("ERROR: DATABASE_URL not set", file=sys.stderr)
        sys.exit(1)
    backfill(db_url)
