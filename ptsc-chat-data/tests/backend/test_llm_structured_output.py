import asyncio
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import llm as llm_module
from schemas import QueryPlan


class _FakeUsage:
    def model_dump(self) -> dict:
        return {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}


class _FakeResponse:
    def __init__(self, arguments: str) -> None:
        self.output_parsed = QueryPlan.model_validate(json.loads(arguments))
        self.output_text = arguments
        self.usage = _FakeUsage()
        self.model = "gpt-test"


class _FakeResponses:
    def __init__(self, response: _FakeResponse) -> None:
        self._response = response
        self.calls: list[dict] = []

    async def parse(self, **kwargs):
        self.calls.append(kwargs)
        return self._response


class _FakeClient:
    def __init__(self, response: _FakeResponse) -> None:
        self.responses = _FakeResponses(response)


def test_generate_structured_output_uses_openai_responses_parse() -> None:
    arguments = json.dumps(
        {
            "intent": "customer",
            "query_mode": "ranking",
            "strategy": "deterministic",
            "complexity": "low",
            "detail_level": "summary",
            "dimensions": ["customer_name"],
            "kpis": ["revenue"],
            "ranking_metric": "revenue",
            "requested_fields": ["customer_name", "revenue"],
            "coverage_profile": ["customer_name", "revenue"],
            "time_grain": "none",
            "limit": 5,
            "hard_reasoning": False,
            "rationale": "tool-call",
        },
        ensure_ascii=False,
    )
    fake_client = _FakeClient(_FakeResponse(arguments))
    original_get_client = llm_module.get_client

    llm_module.get_client = lambda: fake_client
    try:
        plan = asyncio.run(
            llm_module.generate_structured_output(
                kind="planner",
                system_prompt="system",
                user_prompt="user",
                model_type=QueryPlan,
                temperature=0.0,
                schema_name="query_plan",
            )
        )
    finally:
        llm_module.get_client = original_get_client

    assert plan.intent == "customer"
    assert plan.rationale == "tool-call"
    assert len(fake_client.responses.calls) == 1

    call = fake_client.responses.calls[0]
    assert call["text_format"] is QueryPlan
    assert call["input"][0] == {"role": "system", "content": "system"}
    assert call["input"][1] == {"role": "user", "content": "user"}
