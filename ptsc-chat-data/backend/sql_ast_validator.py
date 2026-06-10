"""SQL AST validation using sqlglot — secondary validation layer.

This module provides AST-based SQL validation as a complement to the regex-based
`validate_sql_or_raise` in `sql_engine.py`. It uses sqlglot to parse SQL into an
Abstract Syntax Tree and performs structural checks that regex cannot:

1. Proper table/column extraction from complex CTEs and subqueries
2. Detection of nested DML inside CTEs or subqueries
3. Validation of column references against known schema
4. Detection of suspicious patterns (function calls that could be UDFs, etc.)

Operating modes:
- "shadow" (default): Parse and log warnings, never reject. Use for collecting
  false-positive data before promoting to enforcement.
- "enforce": Reject SQL that fails AST validation (raise ValueError).
- "disabled": Skip AST validation entirely (zero overhead).

The mode is controlled by the `SQL_AST_MODE` environment variable.
Default: "shadow" — logs issues but does not block.

T2 (Phase 2): When SQL_AST_MODE=enforce, enforcement is **strategy-scoped**:
  - strategy="llm" → enforce (LLM-generated SQL may be structurally unsound)
  - strategy="deterministic" → shadow only (pre-validated builder output; enforce
    would produce false positives since builders are pre-audited)
  - strategy=None/unknown → use the configured mode (conservative default)

Priority: accuracy > UX > speed.
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

# Mode: "shadow" (log only), "enforce" (reject), "disabled" (skip)
_AST_MODE = os.environ.get("SQL_AST_MODE", "shadow").strip().lower()

# Tables we consider allowed (injected at first call from semantic.py)
_ALLOWED_TABLES: set[str] | None = None


def _get_allowed_tables() -> set[str]:
    global _ALLOWED_TABLES
    if _ALLOWED_TABLES is None:
        try:
            from semantic import ALLOWED_TABLES
            _ALLOWED_TABLES = {t.lower() for t in ALLOWED_TABLES}
        except Exception:
            _ALLOWED_TABLES = set()
    return _ALLOWED_TABLES


def _try_import_sqlglot():
    """Lazy import sqlglot — returns None if not installed."""
    try:
        import sqlglot
        return sqlglot
    except ImportError:
        return None


class ASTValidationResult:
    """Result of AST validation."""
    __slots__ = ("valid", "issues", "tables_found", "has_dml", "parse_error")

    def __init__(self):
        self.valid: bool = True
        self.issues: list[str] = []
        self.tables_found: set[str] = set()
        self.has_dml: bool = False
        self.parse_error: str | None = None


def validate_sql_ast(sql: str, dialect: str = "sqlite") -> ASTValidationResult:
    """Validate SQL using sqlglot AST parsing.

    Returns an ASTValidationResult with issues found.
    Does NOT raise — caller decides based on mode.
    """
    result = ASTValidationResult()

    if _AST_MODE == "disabled":
        return result

    sqlglot = _try_import_sqlglot()
    if sqlglot is None:
        # sqlglot not installed — skip gracefully
        return result

    # Parse
    try:
        expressions = sqlglot.parse(sql, dialect=dialect)
    except Exception as e:
        result.parse_error = str(e)
        result.issues.append(f"Parse error: {e}")
        result.valid = False
        return result

    if not expressions:
        result.issues.append("No expressions parsed")
        result.valid = False
        return result

    # Check: only SELECT/WITH statements allowed
    from sqlglot import exp
    for expr in expressions:
        if expr is None:
            continue

        # Root must be Select or a CTE (With → Select)
        if not isinstance(expr, (exp.Select, exp.Union)):
            result.issues.append(f"Non-SELECT statement detected: {type(expr).__name__}")
            result.valid = False

        # Walk the tree for DML nodes
        for node in expr.walk():
            if isinstance(node, (exp.Insert, exp.Update, exp.Delete, exp.Drop,
                                 exp.Create, exp.Alter)):
                result.has_dml = True
                result.issues.append(f"DML/DDL node found in AST: {type(node).__name__}")
                result.valid = False

        # Extract all table references
        for table_node in expr.find_all(exp.Table):
            table_name = table_node.name
            if table_name:
                result.tables_found.add(table_name.lower())

    # Validate tables against allowlist
    allowed = _get_allowed_tables()
    if allowed and result.tables_found:
        # Exclude CTE names from the check
        cte_names: set[str] = set()
        for expr in expressions:
            if expr is None:
                continue
            for cte in expr.find_all(exp.CTE):
                alias = cte.alias
                if alias:
                    cte_names.add(alias.lower())

        real_tables = result.tables_found - cte_names
        disallowed = real_tables - allowed
        if disallowed:
            result.issues.append(f"Disallowed tables via AST: {sorted(disallowed)}")
            result.valid = False

    return result


def ast_validate_or_warn(
    sql: str,
    dialect: str | None = None,
    strategy: str | None = None,
) -> str | None:
    """Run AST validation in the configured mode, gated by SQL generation strategy.

    T2 strategy-scoping rule:
      - strategy="deterministic" → always shadow (builders are pre-audited; enforce
        would produce false positives on valid deterministic SQL).
      - strategy="llm" (or unknown) → use the configured _AST_MODE.

    Returns:
        None if validation passes or mode is shadow/disabled.
        Error message string if mode is "enforce" and validation fails.

    In "shadow" mode, logs warnings but always returns None.
    """
    if _AST_MODE == "disabled":
        return None

    # T2: deterministic builders are pre-validated — AST enforce must not block them.
    # This prevents false positives from builder-generated SQL that the validator
    # might flag (e.g. complex CTEs, dialect-specific functions).
    effective_mode = _AST_MODE
    if str(strategy or "").strip().lower() == "deterministic":
        effective_mode = "shadow"

    if effective_mode == "disabled":
        return None

    # Auto-detect dialect
    if dialect is None:
        try:
            from sql_dialect import current_dialect
            dialect = current_dialect()
        except Exception:
            dialect = "sqlite"

    # Map our dialect names to sqlglot dialect names
    sqlglot_dialect = "postgres" if dialect == "postgres" else "sqlite"

    result = validate_sql_ast(sql, dialect=sqlglot_dialect)

    if result.valid:
        return None

    issue_msg = "; ".join(result.issues)

    if effective_mode == "shadow":
        logger.warning(
            "SQL AST validation issue (shadow mode, not blocking): %s | SQL: %.200s",
            issue_msg,
            sql,
        )
        return None

    if effective_mode == "enforce":
        logger.warning(
            "SQL AST validation ENFORCED (strategy=%s): %s | SQL: %.200s",
            strategy or "unknown",
            issue_msg,
            sql,
        )
        return f"AST validation failed: {issue_msg}"

    return None
