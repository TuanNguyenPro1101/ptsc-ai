from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import time
import json
import os
import hashlib
import logging
from datetime import datetime

from config import settings
from schemas import QueryRequest, QueryResponse, TaskRequest
from mock_data import init_db
from mdm import mdm_resolver
from sql_engine import run_pipeline
from insight import generate_insight_payload, generate_chart_configs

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
                    return {"suggestions": [k for k, v in sorted_qs[:6]]}
        except Exception:
            pass

    return {
        "suggestions": [
            "Top dự án lợi nhuận cao nhất quý 1 năm 2024",
            "Dự án nào đang trễ tiến độ?",
            "Hợp đồng nào có billing chậm nhất?",
            "So sánh doanh thu các đơn vị kinh doanh",
            "Tỷ suất lợi nhuận theo tháng năm 2024",
            "Dự án nào có chi phí vượt ngân sách?"
        ]
    }

@app.post("/api/query", response_model=QueryResponse)
async def query(req: QueryRequest):
    start = time.time()
    try:
        res = await run_pipeline(req.question, DB_PATH)
        insight = await generate_insight_payload(req.question, res["sql"], res["rows"], res["tables_used"])
        charts = await generate_chart_configs(
            req.question,
            res["sql"],
            res["rows"],
            res["columns"],
            res.get("tables_used", []),
        )
        latency = int((time.time() - start) * 1000)
        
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
            insight=insight
        )

        # Log
        log_entry = {
            "ts": datetime.now().isoformat(),
            "session_hash": hashlib.sha256(req.session_id.encode("utf-8")).hexdigest(),
            "question_hash": hashlib.sha256(req.question.strip().lower().encode("utf-8")).hexdigest(),
            "tables_used": res.get("tables_used", []),
            "latency_ms": latency,
            "cached": res.get("cached", False)
        }
        with open(settings.LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(log_entry, ensure_ascii=False) + "\n")

        return response
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        detail = str(e)
        lowered = detail.lower()
        if "insufficient_quota" in lowered or "exceeded your current quota" in lowered:
            raise HTTPException(status_code=429, detail="OpenAI quota exceeded. Please update billing/quota for OPENAI_API_KEY.")
        if "invalid_api_key" in lowered or "incorrect api key" in lowered:
            raise HTTPException(status_code=401, detail="Invalid OPENAI_API_KEY. Please verify your API key.")
        if "rate limit" in lowered:
            raise HTTPException(status_code=429, detail="OpenAI rate limit reached. Please retry shortly.")
        logger.exception("LLM runtime failure while handling query")
        raise HTTPException(status_code=502, detail="LLM service is unavailable. Please retry after checking API key/quota.")
    except Exception:
        logger.exception("Unexpected error while handling query")
        raise HTTPException(status_code=500, detail="Internal server error")

@app.post("/api/tasks")
async def create_task(req: TaskRequest):
    import uuid
    return {"task_id": str(uuid.uuid4())[:8], "status": "created", "message": f"Tạo task thành công: {req.action.title}"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=settings.BACKEND_PORT)
