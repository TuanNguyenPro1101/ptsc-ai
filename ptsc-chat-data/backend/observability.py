from __future__ import annotations

import contextvars
from collections import deque
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from schemas import ObservabilitySummary, StageMetric

TRACE_ID = contextvars.ContextVar("ptsc_trace_id", default="")

MODEL_PRICING_PER_1M: dict[str, dict[str, float]] = {
    "gpt-5.4-mini-2026-03-17": {"input": 0.45, "output": 1.8},
    "gpt-5.4-nano-2026-03-17": {"input": 0.08, "output": 0.32},
}
DEFAULT_PRICING = {"input": 0.2, "output": 0.8}

_ACTIVE_TRACES: dict[str, dict[str, Any]] = {}
_RECENT_TRACES: deque[dict[str, Any]] = deque(maxlen=300)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _stage_bucket(trace: dict[str, Any], stage: str) -> dict[str, Any]:
    buckets = trace.setdefault("stages", {})
    if stage not in buckets:
        buckets[stage] = {
            "stage": stage,
            "latency_ms": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "estimated_cost_usd": 0.0,
            "llm_calls": 0,
            "models": set(),
        }
    return buckets[stage]


def _estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    pricing = MODEL_PRICING_PER_1M.get(model, DEFAULT_PRICING)
    return ((input_tokens / 1_000_000) * pricing["input"]) + ((output_tokens / 1_000_000) * pricing["output"])


def begin_trace(question: str, session_id: str) -> str:
    trace_id = uuid4().hex
    _ACTIVE_TRACES[trace_id] = {
        "trace_id": trace_id,
        "question": question,
        "session_id": session_id,
        "started_at": _utc_now_iso(),
        "stages": {},
    }
    return trace_id


def activate_trace(trace_id: str):
    return TRACE_ID.set(trace_id)


def reset_trace(token: contextvars.Token) -> None:
    TRACE_ID.reset(token)


def abort_trace(trace_id: str) -> None:
    _ACTIVE_TRACES.pop(trace_id, None)


def record_stage_latency(stage: str, latency_ms: int) -> None:
    trace_id = TRACE_ID.get()
    if not trace_id:
        return
    trace = _ACTIVE_TRACES.get(trace_id)
    if not trace:
        return

    bucket = _stage_bucket(trace, stage)
    bucket["latency_ms"] += max(int(latency_ms), 0)


def record_llm_usage(kind: str, model: str, usage: dict | None, duration_ms: int | None) -> None:
    trace_id = TRACE_ID.get()
    if not trace_id:
        return
    trace = _ACTIVE_TRACES.get(trace_id)
    if not trace:
        return

    stage = f"llm_{kind}"
    bucket = _stage_bucket(trace, stage)

    input_tokens = int((usage or {}).get("prompt_tokens", 0) or 0)
    output_tokens = int((usage or {}).get("completion_tokens", 0) or 0)
    total_tokens = int((usage or {}).get("total_tokens", input_tokens + output_tokens) or 0)

    bucket["input_tokens"] += input_tokens
    bucket["output_tokens"] += output_tokens
    bucket["total_tokens"] += total_tokens
    bucket["estimated_cost_usd"] += _estimate_cost_usd(model, input_tokens, output_tokens)
    bucket["llm_calls"] += 1
    if duration_ms:
        bucket["latency_ms"] += max(int(duration_ms), 0)
    if model:
        bucket["models"].add(model)


def _serialize_stage(bucket: dict[str, Any]) -> StageMetric:
    return StageMetric(
        stage=bucket["stage"],
        latency_ms=int(bucket["latency_ms"]),
        input_tokens=int(bucket["input_tokens"]),
        output_tokens=int(bucket["output_tokens"]),
        total_tokens=int(bucket["total_tokens"]),
        estimated_cost_usd=round(float(bucket["estimated_cost_usd"]), 8),
        llm_calls=int(bucket["llm_calls"]),
        models=sorted(bucket["models"]),
    )


def get_trace_summary(trace_id: str, total_latency_ms: int | None = None) -> ObservabilitySummary:
    trace = _ACTIVE_TRACES.get(trace_id)
    if not trace:
        return ObservabilitySummary(trace_id=trace_id)

    stages = [_serialize_stage(stage) for stage in trace.get("stages", {}).values()]
    stages.sort(key=lambda s: s.stage)

    input_tokens = sum(stage.input_tokens for stage in stages)
    output_tokens = sum(stage.output_tokens for stage in stages)
    total_tokens = sum(stage.total_tokens for stage in stages)
    estimated_cost_usd = round(sum(stage.estimated_cost_usd for stage in stages), 8)

    return ObservabilitySummary(
        trace_id=trace_id,
        total_latency_ms=int(total_latency_ms) if total_latency_ms is not None else sum(stage.latency_ms for stage in stages),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        estimated_cost_usd=estimated_cost_usd,
        stage_metrics=stages,
    )


def finalize_trace(trace_id: str, total_latency_ms: int) -> dict[str, Any]:
    summary = get_trace_summary(trace_id, total_latency_ms=total_latency_ms)
    serialized = summary.model_dump()
    serialized["ts"] = _utc_now_iso()
    _RECENT_TRACES.append(serialized)
    _ACTIVE_TRACES.pop(trace_id, None)
    return serialized


def get_recent_traces(limit: int = 50) -> list[dict[str, Any]]:
    if limit <= 0:
        return []
    return list(_RECENT_TRACES)[-limit:][::-1]
