from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
import asyncio
import time
import json
import os
import hashlib
import logging
from datetime import datetime
from statistics import mean

from config import settings
from schemas import LogsResponse, LogsSummary, QueryLogEntry, QueryRequest, QueryResponse, TaskRequest
from mock_data import init_db
from mdm import mdm_resolver
from sql_engine import run_pipeline
from conversation_context import SessionContextStore
from insight import generate_insight_payload, generate_chart_configs
from evals import get_latest_eval_result, run_all_evals
from observability import (
    abort_trace,
    activate_trace,
    begin_trace,
    finalize_trace,
    get_trace_summary,
    record_stage_latency,
    reset_trace,
)

logger = logging.getLogger(__name__)

app = FastAPI(title="PTSC Chat-to-Data API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DB_PATH = settings.DB_PATH
session_context_store = SessionContextStore()


def _map_runtime_error(detail: str) -> tuple[int, str]:
    lowered = detail.lower()
    if "insufficient_quota" in lowered or "exceeded your current quota" in lowered:
        return 429, "OpenAI quota exceeded. Please update billing/quota for OPENAI_API_KEY."
    if "invalid_api_key" in lowered or "incorrect api key" in lowered:
        return 401, "Invalid OPENAI_API_KEY. Please verify your API key."
    if "rate limit" in lowered:
        return 429, "OpenAI rate limit reached. Please retry shortly."
    return 502, "LLM service is unavailable. Please retry after checking API key/quota."


def _append_query_log(
    req: QueryRequest,
    tables_used: list[str],
    latency: int,
    cached: bool,
    query_mode: str | None = None,
    planner_profile: str | None = None,
    plan_violations: list[str] | None = None,
    correction_attempts: int = 0,
    correction_reasons: list[str] | None = None,
    sql_generation_attempts: int = 0,
    observability: dict | None = None,
) -> None:
    log_entry = {
        "ts": datetime.now().isoformat(),
        "question": req.question,
        "session_hash": hashlib.sha256(req.session_id.encode("utf-8")).hexdigest(),
        "question_hash": hashlib.sha256(req.question.strip().lower().encode("utf-8")).hexdigest(),
        "tables_used": tables_used,
        "latency_ms": latency,
        "cached": cached,
        "query_mode": query_mode,
        "planner_profile": planner_profile,
        "plan_violations": plan_violations or [],
        "correction_attempts": correction_attempts,
        "correction_reasons": correction_reasons or [],
        "sql_generation_attempts": sql_generation_attempts,
        "observability": observability,
    }
    with open(settings.LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(log_entry, ensure_ascii=False) + "\n")


def _sse_envelope(event: str, data: dict) -> str:
    payload = {"event": event, "data": data}
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _read_recent_logs(limit: int) -> list[dict]:
    if limit <= 0 or not os.path.exists(settings.LOG_FILE):
        return []
    try:
        with open(settings.LOG_FILE, "r", encoding="utf-8") as f:
            lines = [line for line in f.readlines() if line.strip()]
    except Exception:
        return []

    items: list[dict] = []
    for line in reversed(lines):
        try:
            parsed = json.loads(line)
            if isinstance(parsed, dict):
                items.append(parsed)
            if len(items) >= limit:
                break
        except Exception:
            continue
    return items


def _build_logs_summary(items: list[dict]) -> LogsSummary:
    if not items:
        return LogsSummary()

    latencies = [int(item.get("latency_ms", 0) or 0) for item in items]
    cached_hits = sum(1 for item in items if item.get("cached"))

    tokens: list[int] = []
    costs: list[float] = []
    for item in items:
        obs = item.get("observability") or {}
        tokens.append(int(obs.get("total_tokens", 0) or 0))
        costs.append(float(obs.get("estimated_cost_usd", 0.0) or 0.0))

    return LogsSummary(
        total_queries=len(items),
        avg_latency_ms=round(mean(latencies), 2),
        avg_tokens=round(mean(tokens), 2),
        avg_cost_usd=round(mean(costs), 8),
        cache_hit_ratio=round(cached_hits / max(len(items), 1), 4),
    )

@app.on_event("startup")
async def startup_event():
    settings.validate_required_settings()
    await init_db(DB_PATH)
    await mdm_resolver.load_from_db(DB_PATH)
    logger.info("Backend initialized and ready")

@app.get("/api/health")
async def health():
    return {"status": "ok", "message": "PTSC Data Engine running"}

@app.get("/api/suggestions")
async def suggestions():
    # Read query log or fallback
    if os.path.exists(settings.LOG_FILE):
        try:
            with open(settings.LOG_FILE, "r", encoding="utf-8") as f:
                lines = f.readlines()
                # Basic frequency
                freq = {}
                for l in lines:
                    try:
                        q = json.loads(l).get("question", "")
                        if q:
                            freq[q] = freq.get(q, 0) + 1
                    except Exception:
                        pass
                sorted_qs = sorted(freq.items(), key=lambda x: x[1], reverse=True)
                if sorted_qs:
                    return {"suggestions": [k for k, v in sorted_qs[:3]]}
        except Exception:
            pass

    return {
        "suggestions": [
            "Top 5 khách hàng theo doanh thu hiện tại",
            "Top 5 dự án có lợi nhuận cao nhất",
            "Hợp đồng nào có tiến độ billing chậm?"
        ]
    }


@app.get("/api/logs", response_model=LogsResponse)
async def get_logs(limit: int = 30):
    safe_limit = max(1, min(200, int(limit)))
    raw_items = _read_recent_logs(safe_limit)
    items: list[QueryLogEntry] = []

    for item in raw_items:
        try:
            items.append(QueryLogEntry(**item))
        except Exception:
            continue

    summary = _build_logs_summary([entry.model_dump() for entry in items])
    latest_eval = get_latest_eval_result()

    return LogsResponse(
        items=items,
        summary=summary,
        latest_eval=latest_eval,
    )


@app.post("/api/evals/run")
async def run_evals_endpoint():
    try:
        return await run_all_evals(DB_PATH)
    except RuntimeError as e:
        status_code, detail = _map_runtime_error(str(e))
        raise HTTPException(status_code=status_code, detail=detail)
    except Exception:
        logger.exception("Failed to run eval suites")
        raise HTTPException(status_code=500, detail="Could not run eval suites")

@app.post("/api/query", response_model=QueryResponse)
async def query(req: QueryRequest):
    start = time.time()
    trace_id = begin_trace(req.question, req.session_id)
    trace_token = activate_trace(trace_id)
    try:
        followup_context = session_context_store.get_followup_context(req.session_id, req.question)

        sql_started = time.perf_counter()
        res = await run_pipeline(req.question, DB_PATH, conversation_context=followup_context)
        record_stage_latency("sql_pipeline", int((time.perf_counter() - sql_started) * 1000))

        async def timed_stage(stage_name: str, coro):
            stage_started = time.perf_counter()
            value = await coro
            record_stage_latency(stage_name, int((time.perf_counter() - stage_started) * 1000))
            return value

        insight_task = asyncio.create_task(
            timed_stage(
                "insight_pipeline",
                generate_insight_payload(req.question, res["sql"], res["rows"], res["tables_used"]),
            )
        )
        chart_task = asyncio.create_task(
            timed_stage(
                "charts_pipeline",
                generate_chart_configs(
                    req.question,
                    res["sql"],
                    res["rows"],
                    res["columns"],
                    res.get("tables_used", []),
                ),
            )
        )
        insight, charts = await asyncio.gather(insight_task, chart_task)

        latency = int((time.time() - start) * 1000)
        observability = finalize_trace(trace_id, total_latency_ms=latency)

        response = QueryResponse(
            question=res["question"],
            sql=res["sql"],
            columns=res["columns"],
            rows=res["rows"],
            charts=charts,
            chart_config=charts[0] if charts else None,
            entity_resolutions=res["entity_resolutions"],
            cached=res.get("cached", False),
            latency_ms=latency,
            insight=insight,
            query_mode=res.get("query_mode"),
            planner=res.get("planner"),
            observability=observability,
        )

        session_context_store.record_turn(
            session_id=req.session_id,
            question=res["question"],
            sql=res["sql"],
            columns=res["columns"],
            rows=res["rows"],
        )

        _append_query_log(
            req,
            res.get("tables_used", []),
            latency,
            res.get("cached", False),
            query_mode=res.get("query_mode"),
            planner_profile=res.get("planner_profile"),
            plan_violations=res.get("plan_violations", []),
            correction_attempts=int(res.get("correction_attempts", 0) or 0),
            correction_reasons=res.get("correction_reasons", []),
            sql_generation_attempts=int(res.get("sql_generation_attempts", 0) or 0),
            observability=observability,
        )

        return response
    except ValueError as e:
        abort_trace(trace_id)
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        abort_trace(trace_id)
        status_code, detail = _map_runtime_error(str(e))
        logger.exception("LLM runtime failure while handling query")
        raise HTTPException(status_code=status_code, detail=detail)
    except Exception:
        abort_trace(trace_id)
        logger.exception("Unexpected error while handling query")
        raise HTTPException(status_code=500, detail="Internal server error")
    finally:
        reset_trace(trace_token)


@app.post("/api/query/stream")
async def query_stream(req: QueryRequest):
    async def event_generator():
        start = time.time()
        trace_id = begin_trace(req.question, req.session_id)
        trace_token = activate_trace(trace_id)
        try:
            followup_context = session_context_store.get_followup_context(req.session_id, req.question)

            sql_started = time.perf_counter()
            res = await run_pipeline(req.question, DB_PATH, conversation_context=followup_context)
            record_stage_latency("sql_pipeline", int((time.perf_counter() - sql_started) * 1000))
            sql_stage_latency = int((time.time() - start) * 1000)

            session_context_store.record_turn(
                session_id=req.session_id,
                question=res["question"],
                sql=res["sql"],
                columns=res["columns"],
                rows=res["rows"],
            )

            table_payload = {
                "question": res["question"],
                "sql": res["sql"],
                "columns": res["columns"],
                "rows": res["rows"],
                "entity_resolutions": res["entity_resolutions"],
                "cached": res.get("cached", False),
                "latency_ms": sql_stage_latency,
                "query_mode": res.get("query_mode"),
                "planner": res.get("planner"),
                "observability": get_trace_summary(trace_id, total_latency_ms=sql_stage_latency).model_dump(),
            }
            yield _sse_envelope("table", table_payload)

            async def timed_stage(stage_name: str, coro):
                stage_started = time.perf_counter()
                value = await coro
                record_stage_latency(stage_name, int((time.perf_counter() - stage_started) * 1000))
                return value

            insight_task = asyncio.create_task(
                timed_stage(
                    "insight_pipeline",
                    generate_insight_payload(req.question, res["sql"], res["rows"], res["tables_used"]),
                )
            )
            chart_task = asyncio.create_task(
                timed_stage(
                    "charts_pipeline",
                    generate_chart_configs(
                        req.question,
                        res["sql"],
                        res["rows"],
                        res["columns"],
                        res.get("tables_used", []),
                    ),
                )
            )

            insight = await insight_task
            yield _sse_envelope("insight", {"insight": insight.model_dump()})

            charts = await chart_task
            chart_payload = {
                "charts": [chart.model_dump() for chart in charts],
                "chart_config": charts[0].model_dump() if charts else None,
            }
            yield _sse_envelope("charts", chart_payload)

            latency = int((time.time() - start) * 1000)
            observability = finalize_trace(trace_id, total_latency_ms=latency)
            _append_query_log(
                req,
                res.get("tables_used", []),
                latency,
                res.get("cached", False),
                query_mode=res.get("query_mode"),
                planner_profile=res.get("planner_profile"),
                plan_violations=res.get("plan_violations", []),
                correction_attempts=int(res.get("correction_attempts", 0) or 0),
                correction_reasons=res.get("correction_reasons", []),
                sql_generation_attempts=int(res.get("sql_generation_attempts", 0) or 0),
                observability=observability,
            )

            done_response = QueryResponse(
                question=res["question"],
                sql=res["sql"],
                columns=res["columns"],
                rows=res["rows"],
                charts=charts,
                chart_config=charts[0] if charts else None,
                entity_resolutions=res["entity_resolutions"],
                cached=res.get("cached", False),
                latency_ms=latency,
                insight=insight,
                query_mode=res.get("query_mode"),
                planner=res.get("planner"),
                observability=observability,
            )
            yield _sse_envelope("done", {"response": done_response.model_dump()})
        except ValueError as e:
            abort_trace(trace_id)
            yield _sse_envelope("error", {"status_code": 400, "detail": str(e)})
        except RuntimeError as e:
            abort_trace(trace_id)
            status_code, detail = _map_runtime_error(str(e))
            logger.exception("LLM runtime failure while streaming query")
            yield _sse_envelope("error", {"status_code": status_code, "detail": detail})
        except Exception:
            abort_trace(trace_id)
            logger.exception("Unexpected error while streaming query")
            yield _sse_envelope("error", {"status_code": 500, "detail": "Internal server error"})
        finally:
            reset_trace(trace_token)

    return StreamingResponse(event_generator(), media_type="text/event-stream")

@app.post("/api/tasks")
async def create_task(req: TaskRequest):
    import uuid
    return {"task_id": str(uuid.uuid4())[:8], "status": "created", "message": f"Tạo task thành công: {req.action.title}"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=settings.BACKEND_PORT)
