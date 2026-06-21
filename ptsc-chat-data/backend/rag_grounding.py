from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_CITATION_REF_RE = re.compile(r"\[(\d+)\]")
_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_])[-+]?\d[\d\s,\.]{0,18}%?")
_RATIO_KEY_RE = re.compile(r"(pct|percent|percentage|ratio|margin|rate|ty_le|tỷ_lệ|phan_tram|phần_trăm)", re.IGNORECASE)


@dataclass
class GroundingCheck:
    ok: bool
    invalid_citations: list[str]
    unknown_numbers: list[str]
    issues: list[str]


def _canonical_number_token(raw: str) -> str | None:
    token = str(raw or "").strip().strip(".,;:()[]{}")
    if not token:
        return None
    percent = token.endswith("%")
    body = token[:-1] if percent else token
    body = body.strip().replace(" ", "")
    if body.count(",") == 1 and body.count(".") == 0 and len(body.split(",")[-1]) in {1, 2}:
        body = body.replace(",", ".")
    else:
        body = body.replace(",", "")
    if body.count(".") > 1:
        body = body.replace(".", "")
    try:
        value = float(body)
    except ValueError:
        return None
    normalized = f"{value:.6f}".rstrip("0").rstrip(".")
    return "0" if normalized in {"-0", ""} else normalized


def _material_number_tokens(text: str) -> list[str]:
    scrubbed = _CITATION_REF_RE.sub(" ", str(text or ""))
    tokens: list[str] = []
    seen: set[str] = set()
    for match in _NUMBER_RE.finditer(scrubbed):
        raw = match.group(0).strip()
        if sum(ch.isdigit() for ch in raw) < 2:
            continue
        canonical = _canonical_number_token(raw)
        if not canonical or canonical in seen:
            continue
        seen.add(canonical)
        tokens.append(canonical)
    return tokens


def _allowed_doc_numbers(hits: list[dict[str, Any]]) -> set[str]:
    allowed: set[str] = set()
    for hit in hits:
        for field in ("content", "citation", "title", "section"):
            allowed.update(_material_number_tokens(str(hit.get(field) or "")))
    return allowed


def _allowed_sql_numbers(sql_answer: dict[str, Any] | None) -> set[str]:
    allowed: set[str] = set()
    rows = (sql_answer or {}).get("rows") or (sql_answer or {}).get("data") or []
    for row in rows:
        if not isinstance(row, dict):
            continue
        for key, value in row.items():
            canonical = _canonical_number_token(str(value))
            if canonical:
                allowed.add(canonical)
                if _RATIO_KEY_RE.search(str(key)) and canonical not in {"0"}:
                    try:
                        scaled = float(canonical) * 100.0
                    except ValueError:
                        scaled = None
                    if scaled is not None:
                        allowed.add(f"{scaled:.6f}".rstrip("0").rstrip("."))
            elif isinstance(value, str):
                allowed.update(_material_number_tokens(value))
    return allowed


def _invalid_citations(text: str, *, source_count: int) -> list[str]:
    invalid: list[str] = []
    for match in _CITATION_REF_RE.findall(str(text or "")):
        try:
            idx = int(match)
        except ValueError:
            invalid.append(match)
            continue
        if idx < 1 or idx > source_count:
            invalid.append(match)
    return invalid


def _verify_answer(
    text: str,
    *,
    source_count: int,
    allowed_numbers: set[str],
) -> GroundingCheck:
    invalid_citations = _invalid_citations(text, source_count=source_count)
    observed_numbers = _material_number_tokens(text)
    unknown_numbers = [token for token in observed_numbers if token not in allowed_numbers]
    issues: list[str] = []
    if invalid_citations:
        issues.append("invalid_citations")
    if unknown_numbers:
        issues.append("unknown_numbers")
    return GroundingCheck(
        ok=not issues,
        invalid_citations=invalid_citations,
        unknown_numbers=unknown_numbers,
        issues=issues,
    )


def verify_rag_answer(answer: str, hits: list[dict[str, Any]]) -> GroundingCheck:
    return _verify_answer(
        answer,
        source_count=len(hits),
        allowed_numbers=_allowed_doc_numbers(hits),
    )


def verify_hybrid_answer(
    answer: str,
    *,
    rag_hits: list[dict[str, Any]],
    sql_answer: dict[str, Any] | None,
) -> GroundingCheck:
    allowed_numbers = _allowed_doc_numbers(rag_hits)
    allowed_numbers.update(_allowed_sql_numbers(sql_answer))
    return _verify_answer(
        answer,
        source_count=len(rag_hits),
        allowed_numbers=allowed_numbers,
    )
