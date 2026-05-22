"""Excel connector — thin adapter over data_uploader.py.

Config keys:
  - file_path (str, required): path to the .xlsx or .csv file
  - db_path   (str, required): SQLite database to import into
  - template  (str, default 'heavy_industry'): ORCA template slug

The heavy lifting is in data_uploader.import_excel and
data_uploader.read_import_source; this connector just wraps them behind the
standard ConnectorBase interface so the UI/pipeline treats Excel like any
other source.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from connectors.base import ConnectorBase, ConnectorDocument, ConnectorError, ConnectorScope


class ExcelConnector(ConnectorBase):
    source_type = "excel"

    def __init__(self, config: dict[str, Any]) -> None:
        super().__init__(config)
        self._file_path = str(config.get("file_path") or "").strip()
        self._db_path = str(config.get("db_path") or "").strip()
        self._template = str(config.get("template") or "heavy_industry").strip()

    def test_connection(self) -> dict[str, Any]:
        if not self._file_path:
            return {"ok": False, "message": "file_path not configured"}
        p = Path(self._file_path)
        if not p.exists():
            return {"ok": False, "message": f"File not found: {self._file_path}"}
        return {"ok": True, "message": f"File exists ({p.suffix})", "size_bytes": p.stat().st_size}

    def introspect(self) -> dict[str, Any]:
        from import_reader import read_import_source_details
        try:
            parsed = read_import_source_details(self._file_path, template=self._template)
            row_counts_by_sheet = {}
            for name, parsed_table in parsed.parsed_tables.items():
                real_rows = parsed.tables.get(name, [])
                row_counts_by_sheet[name] = len(real_rows) if real_rows else len(parsed_table.rows)
            return {
                "source_type": self.source_type,
                "file_path": self._file_path,
                "template": self._template,
                "sheets": sorted(parsed.parsed_tables.keys()),
                "row_count_estimate": sum(row_counts_by_sheet.values()),
                "row_counts_by_sheet": row_counts_by_sheet,
            }
        except Exception as exc:
            raise ConnectorError(f"Excel introspect failed: {exc}") from exc

    def list_documents(self) -> list[ConnectorDocument]:
        p = Path(self._file_path)
        if not p.exists():
            return []
        return [
            ConnectorDocument(
                doc_id=str(p.resolve()),
                name=p.name,
                mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" if p.suffix == ".xlsx" else "text/csv",
                size_bytes=p.stat().st_size,
                path=str(p),
            )
        ]

    def fetch(self, scope: ConnectorScope | None = None) -> list[dict[str, Any]]:
        """Flatten all sheets' rows into a single list, tagging each row with `_sheet`.

        If `scope.doc_id` is set, treat it as a single sheet/table name and return only that one.
        """
        from import_reader import read_import_source_details
        try:
            parsed = read_import_source_details(self._file_path, template=self._template)
            target_sheet = (scope.doc_id if scope and scope.doc_id else None)
            rows: list[dict[str, Any]] = []
            for name, parsed_table in parsed.parsed_tables.items():
                if target_sheet and name != target_sheet:
                    continue
                effective_rows = parsed.tables.get(name, []) or [dict(row.values) for row in parsed_table.rows]
                for r in effective_rows:
                    row = dict(r)
                    row.setdefault("_sheet", name)
                    rows.append(row)
            if scope and scope.max_rows:
                rows = rows[: scope.max_rows]
            return rows
        except Exception as exc:
            raise ConnectorError(f"Excel fetch failed: {exc}") from exc

    def import_to_db(self, *, replace: bool = True, backup: bool = True) -> dict[str, Any]:
        """Full import into the configured SQLite database."""
        from data_uploader import import_excel
        if not self._db_path:
            raise ConnectorError("db_path not configured for import")
        return import_excel(
            self._file_path,
            self._db_path,
            template=self._template,
            replace=replace,
            backup=backup,
        )
