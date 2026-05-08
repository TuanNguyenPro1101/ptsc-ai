from __future__ import annotations

import contextvars
import json
import os
import logging
from collections import deque
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from config import settings
from schemas import ObservabilitySummary, StageMetric

TRACE_ID = contextvars.ContextVar("ptsc_trace_id", default="")
logger = logging.getLogger(__name__)

MODEL_PRICING_PER_1M: dict[str, dict[str, float]] = {
    "gpt-5.4-mini-2026-03-17": {"input": 0.75, "cached_input": 0.075, "output": 4.5},
    "gpt-5.4-nano-2026-03-17": {"input": 0.2, "cached_input": 0.02, "output": 1.25},
    "gpt-5.4-mini": {"input": 0.75, "cached_input": 0.075, "output": 4.5},
    "gpt-5.4-nano": {"input": 0.2, "cached_input": 0.02, "output": 1.25},
}
DEFAULT_PRICING = {"input": 0.2, "cached_input": 0.02, "output": 0.8}


def _resolve_pricing(model: str | None) -> tuple[dict[str, float], str]:
    normalized = str(model or "").strip().lower()
    if not normalized:
        return DEFAULT_PRICING, "default_empty_model"

    direct = MODEL_PRICING_PER_1M.get(normalized)
    if direct:
        return direct, "exact"

    for known_model, pricing in MODEL_PRICING_PER_1M.items():
        known = str(known_model).strip().lower()
        if normalized.startswith(known) or known.startswith(normalized):
            return pricing, "prefix"

    return DEFAULT_PRICING, "default_unmapped_model"

class TraceStore:
    def begin(self, trace_id: str, question: str, session_id: str) -> None:
        raise NotImplementedError

    def get_active(self, trace_id: str) -> dict[str, Any] | None:
        raise NotImplementedError

    def abort(self, trace_id: str) -> None:
        raise NotImplementedError

    def append_recent(self, summary: dict[str, Any]) -> None:
        raise NotImplementedError

    def get_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        raise NotImplementedError


class InMemoryTraceStore(TraceStore):
    def __init__(self, *, max_recent: int = 300):
        self._active_traces: dict[str, dict[str, Any]] = {}
        self._recent_traces: deque[dict[str, Any]] = deque(maxlen=max_recent)

    def begin(self, trace_id: str, question: str, session_id: str) -> None:
        self._active_traces[trace_id] = {
            "trace_id": trace_id,
            "question": question,
            "session_id": session_id,
            "started_at": _utc_now_iso(),
            "stages": {},
        }

    def get_active(self, trace_id: str) -> dict[str, Any] | None:
        return self._active_traces.get(trace_id)

    def abort(self, trace_id: str) -> None:
        self._active_traces.pop(trace_id, None)

    def append_recent(self, summary: dict[str, Any]) -> None:
        self._recent_traces.append(summary)

    def get_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        if limit <= 0:
            return []
        return list(self._recent_traces)[-limit:][::-1]


class JsonlTraceStore(InMemoryTraceStore):
    def __init__(self, *, trace_log_file: str, max_recent: int = 300):
        super().__init__(max_recent=max_recent)
        self._trace_log_file = trace_log_file

    def append_recent(self, summary: dict[str, Any]) -> None:
        super().append_recent(summary)
        try:
            folder = os.path.dirname(self._trace_log_file)
            if folder:
                os.makedirs(folder, exist_ok=True)
            with open(self._trace_log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(summary, ensure_ascii=False) + "\n")
        except Exception:
            # Trace persistence should not break request path.
            return

    def get_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        if limit <= 0:
            return []
        in_memory = super().get_recent(limit=limit)
        if len(in_memory) >= limit:
            return in_memory[:limit]

        persisted: list[dict[str, Any]] = []
        if os.path.exists(self._trace_log_file):
            try:
                with open(self._trace_log_file, "r", encoding="utf-8") as f:
                    lines = [line for line in f.readlines() if line.strip()]
                for line in reversed(lines):
                    payload = json.loads(line)
                    if isinstance(payload, dict):
                        persisted.append(payload)
                    if len(persisted) >= limit:
                        break
            except Exception:
                persisted = []

        merged: list[dict[str, Any]] = []
        seen_trace_ids: set[str] = set()
        for item in in_memory + persisted:
            trace_id = str(item.get("trace_id", "")).strip()
            if trace_id and trace_id in seen_trace_ids:
                continue
            if trace_id:
                seen_trace_ids.add(trace_id)
            merged.append(item)
            if len(merged) >= limit:
                break
        return merged


def _build_trace_store() -> TraceStore:
    store_type = str(settings.TRACE_STORE or "").strip().lower()
    if store_type == "jsonl":
        return JsonlTraceStore(trace_log_file=settings.TRACE_LOG_FILE)
    return InMemoryTraceStore()


TRACE_STORE: TraceStore = _build_trace_store()


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _stage_bucket(trace: dict[str, Any], stage: str) -> dict[str, Any]:
    buckets = trace.setdefault("stages", {})
    if stage not in buckets:
        buckets[stage] = {
            "stage": stage,
            "latency_ms": 0,
            "input_tokens": 0,
            "cached_input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "estimated_cost_usd": 0.0,
            "llm_calls": 0,
            "models": set(),
            "llm_call_details": [],
            "pricing_source": "",
            "unit_price_used": {},
        }
    return buckets[stage]


def _estimate_cost_usd(model: str, input_tokens: int, cached_input_tokens: int, output_tokens: int) -> tuple[float, dict[str, float], str]:
    pricing, source = _resolve_pricing(model)
    cost = (
        ((input_tokens / 1_000_000) * pricing["input"])
        + ((cached_input_tokens / 1_000_000) * pricing["cached_input"])
        + ((output_tokens / 1_000_000) * pricing["output"])
    )
    return cost, pricing, source


def _extract_cached_input_tokens(usage: dict | None) -> int:
    payload = usage or {}
    details = payload.get("prompt_tokens_details") or payload.get("input_tokens_details") or {}
    cached_tokens = details.get("cached_tokens", payload.get("cached_prompt_tokens", 0))
    try:
        return max(int(cached_tokens or 0), 0)
    except (TypeError, ValueError):
        return 0


def begin_trace(question: str, session_id: str) -> str:
    trace_id = uuid4().hex
    TRACE_STORE.begin(trace_id, question, session_id)
    return trace_id


def activate_trace(trace_id: str):
    return TRACE_ID.set(trace_id)


def reset_trace(token: contextvars.Token) -> None:
    TRACE_ID.reset(token)


def abort_trace(trace_id: str) -> None:
    TRACE_STORE.abort(trace_id)


def record_stage_latency(stage: str, latency_ms: int) -> None:
    trace_id = TRACE_ID.get()
    if not trace_id:
        return
    trace = TRACE_STORE.get_active(trace_id)
    if not trace:
        return

    bucket = _stage_bucket(trace, stage)
    bucket["latency_ms"] += max(int(latency_ms), 0)


def record_llm_usage(kind: str, model: str, usage: dict | None, duration_ms: int | None) -> None:
    trace_id = TRACE_ID.get()
    if not trace_id:
        return
    trace = TRACE_STORE.get_active(trace_id)
    if not trace:
        return

    stage = f"llm_{kind}"
    bucket = _stage_bucket(trace, stage)

    input_tokens = int((usage or {}).get("prompt_tokens", 0) or 0)
    cached_input_tokens = _extract_cached_input_tokens(usage)
    if cached_input_tokens > input_tokens:
        cached_input_tokens = input_tokens
    uncached_input_tokens = max(input_tokens - cached_input_tokens, 0)
    output_tokens = int((usage or {}).get("completion_tokens", 0) or 0)
    total_tokens = int((usage or {}).get("total_tokens", input_tokens + output_tokens) or 0)

    bucket["input_tokens"] += input_tokens
    bucket["cached_input_tokens"] += cached_input_tokens
    bucket["output_tokens"] += output_tokens
    bucket["total_tokens"] += total_tokens
    cost_usd, pricing, pricing_source = _estimate_cost_usd(model, uncached_input_tokens, cached_input_tokens, output_tokens)
    bucket["estimated_cost_usd"] += cost_usd
    bucket["llm_calls"] += 1
    if duration_ms:
        bucket["latency_ms"] += max(int(duration_ms), 0)
    if model:
        bucket["models"].add(model)
    bucket["llm_call_details"].append(
        {
            "model": model or "",
            "latency_ms": max(int(duration_ms or 0), 0),
            "input_tokens": input_tokens,
            "cached_input_tokens": cached_input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": total_tokens,
            "estimated_cost_usd": round(float(cost_usd), 8),
            "pricing_source": pricing_source,
            "unit_price_used": dict(pricing),
        }
    )
    bucket["pricing_source"] = pricing_source
    bucket["unit_price_used"] = dict(pricing)
    if pricing_source.startswith("default"):
        logger.warning("Observability pricing fallback used for model '%s' (source=%s)", model, pricing_source)


def _serialize_stage(bucket: dict[str, Any]) -> StageMetric:
    return StageMetric(
        stage=bucket["stage"],
        latency_ms=int(bucket["latency_ms"]),
        input_tokens=int(bucket["input_tokens"]),
        cached_input_tokens=int(bucket["cached_input_tokens"]),
        output_tokens=int(bucket["output_tokens"]),
        total_tokens=int(bucket["total_tokens"]),
        estimated_cost_usd=round(float(bucket["estimated_cost_usd"]), 8),
        llm_calls=int(bucket["llm_calls"]),
        models=sorted(bucket["models"]),
        llm_call_details=list(bucket.get("llm_call_details", []) or []),
        pricing_source=str(bucket.get("pricing_source", "") or ""),
        unit_price_used=dict(bucket.get("unit_price_used", {}) or {}),
    )


def get_trace_summary(trace_id: str, total_latency_ms: int | None = None) -> ObservabilitySummary:
    trace = TRACE_STORE.get_active(trace_id)
    if not trace:
        return ObservabilitySummary(trace_id=trace_id)

    stages = [_serialize_stage(stage) for stage in trace.get("stages", {}).values()]
    stages.sort(key=lambda s: s.stage)

    input_tokens = sum(stage.input_tokens for stage in stages)
    cached_input_tokens = sum(stage.cached_input_tokens for stage in stages)
    output_tokens = sum(stage.output_tokens for stage in stages)
    total_tokens = sum(stage.total_tokens for stage in stages)
    estimated_cost_usd = round(sum(stage.estimated_cost_usd for stage in stages), 8)

    return ObservabilitySummary(
        trace_id=trace_id,
        total_latency_ms=int(total_latency_ms) if total_latency_ms is not None else sum(stage.latency_ms for stage in stages),
        input_tokens=input_tokens,
        cached_input_tokens=cached_input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        estimated_cost_usd=estimated_cost_usd,
        stage_metrics=stages,
    )


def finalize_trace(trace_id: str, total_latency_ms: int) -> dict[str, Any]:
    summary = get_trace_summary(trace_id, total_latency_ms=total_latency_ms)
    serialized = summary.model_dump()
    serialized["ts"] = _utc_now_iso()
    TRACE_STORE.append_recent(serialized)
    TRACE_STORE.abort(trace_id)
    return serialized


def get_recent_traces(limit: int = 50) -> list[dict[str, Any]]:
    return TRACE_STORE.get_recent(limit=limit)


def configure_trace_store(*, store_type: str, trace_log_file: str | None = None) -> None:
    global TRACE_STORE
    normalized = str(store_type or "").strip().lower()
    if normalized == "jsonl":
        path = str(trace_log_file or settings.TRACE_LOG_FILE).strip()
        TRACE_STORE = JsonlTraceStore(trace_log_file=path)
        return
    TRACE_STORE = InMemoryTraceStore()
