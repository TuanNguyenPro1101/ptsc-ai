"""Centralized LLM prompts for ORCA.

Each module owns one prompt constant + one version constant. The version is
part of the cache key wherever the prompt is consumed; bump it whenever the
prompt text changes (see ADR-001).

Modules:
    prompts.planner — query planning + routing system prompt
    prompts.insight — narrative insight system prompt + persona/evidence append
    prompts.charts  — chart recommendation system prompt
    prompts.sql     — SQL generation system prompt (Vietnamese question → SQL)
    prompts.rag     — RAG reranking system + user prompts

Importers should always pull from this package — never inline a prompt string
in a domain module. Domain modules are free to compose prompts (e.g., append
context, format placeholders), but the base text lives here.
"""

from prompts.charts import CHART_PROMPT_VERSION, CHART_SYSTEM_PROMPT
from prompts.insight import (
    INSIGHT_EVIDENCE_APPEND,
    INSIGHT_PROMPT_VERSION,
    INSIGHT_SYSTEM_PROMPT,
)
from prompts.planner import PLANNER_PROMPT_VERSION, PLANNER_SYSTEM_PROMPT
from prompts.rag import (
    RAG_RERANK_PROMPT_VERSION,
    RAG_RERANK_SYSTEM_PROMPT,
    RAG_RERANK_USER_PROMPT,
)
from prompts.sql import SQL_PROMPT_VERSION, SQL_SYSTEM_PROMPT

__all__ = [
    "CHART_PROMPT_VERSION",
    "CHART_SYSTEM_PROMPT",
    "INSIGHT_EVIDENCE_APPEND",
    "INSIGHT_PROMPT_VERSION",
    "INSIGHT_SYSTEM_PROMPT",
    "PLANNER_PROMPT_VERSION",
    "PLANNER_SYSTEM_PROMPT",
    "RAG_RERANK_PROMPT_VERSION",
    "RAG_RERANK_SYSTEM_PROMPT",
    "RAG_RERANK_USER_PROMPT",
    "SQL_PROMPT_VERSION",
    "SQL_SYSTEM_PROMPT",
]
