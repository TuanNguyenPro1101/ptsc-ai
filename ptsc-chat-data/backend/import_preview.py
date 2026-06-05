from __future__ import annotations

from pathlib import Path
from typing import Any

from import_inspector import inspect_import_source


def preview_import_source(
    *,
    source_path: str | Path,
    template: str,
    file_name: str,
    file_size_bytes: int,
    plan: str,
    existing_reference_values: dict[str, set[str]] | None = None,
) -> dict[str, Any]:
    return inspect_import_source(
        source_path=source_path,
        template=template,
        file_name=file_name,
        file_size_bytes=file_size_bytes,
        plan=plan,
        existing_reference_values=existing_reference_values,
    )
