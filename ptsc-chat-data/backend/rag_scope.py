from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable


@dataclass(frozen=True)
class RagScope:
    department: str = ""
    project_ids: tuple[str, ...] = ()
    blocked: bool = False


def _normalized_project_ids(values: Iterable[Any] | None) -> tuple[str, ...]:
    seen: set[str] = set()
    normalized: list[str] = []
    for value in values or ():
        item = str(value or "").strip()
        if not item or item in seen:
            continue
        seen.add(item)
        normalized.append(item)
    return tuple(normalized)


def resolve_rag_scope(
    access_context: dict[str, Any] | None,
    *,
    requested_department: str = "",
    requested_project_ids: Iterable[str] | None = None,
) -> RagScope:
    """Resolve the effective RAG permission scope from server policy first.

    Client-provided department/project filters may narrow the server scope via
    intersection, but never widen it. When a client requests only out-of-scope
    departments/projects, the result is marked blocked so callers can fail
    closed with zero hits.
    """

    department = ""
    project_ids: tuple[str, ...] = ()
    if isinstance(access_context, dict):
        department = str(access_context.get("department") or "").strip()
        policy = access_context.get("policy") if isinstance(access_context.get("policy"), dict) else {}
        if isinstance(policy, dict):
            project_ids = _normalized_project_ids(policy.get("project"))

    requested_department = str(requested_department or "").strip()
    requested_projects = _normalized_project_ids(requested_project_ids)

    blocked = False
    effective_department = department
    if requested_department:
        if department:
            if requested_department != department:
                blocked = True
            else:
                effective_department = requested_department
        else:
            effective_department = requested_department

    effective_projects = project_ids
    if requested_projects:
        if project_ids:
            allowed_projects = tuple(project for project in requested_projects if project in set(project_ids))
            if not allowed_projects:
                blocked = True
                effective_projects = ()
            else:
                effective_projects = allowed_projects
        else:
            effective_projects = requested_projects

    return RagScope(
        department=effective_department,
        project_ids=effective_projects,
        blocked=blocked,
    )
