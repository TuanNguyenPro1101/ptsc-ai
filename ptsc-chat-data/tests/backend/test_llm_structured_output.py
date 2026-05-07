import asyncio
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import llm as llm_module
from schemas import QueryPlan


class _FakeFunction:
    def __init__(self, arguments: str) -> None:
        self.arguments = arguments


class _FakeToolCall:
    def __init__(self, arguments: str) -> None:
        self.function = _FakeFunction(arguments)


class _FakeMessage:
    def __init__(self, arguments: str) -> None:
        self.tool_calls = [_FakeToolCall(arguments)]
        self.content = None


class _FakeChoice:
    def __init__(self, arguments: str) -> None:
        self.message = _FakeMessage(arguments)


class _FakeUsage:
    def model_dump(self) -> dict:
        return {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}


class _FakeResponse:
    def __init__(self, arguments: str) -> None:
        self.choices = [_FakeChoice(arguments)]
        self.usage = _FakeUsage()
        self.model = "gpt-test"


class _FakeCompletions:
    def __init__(self, response: _FakeResponse) -> None:
        self._response = response
        self.calls: list[dict] = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._response


class _FakeChat:
    def __init__(self, response: _FakeResponse) -> None:
        self.completions = _FakeCompletions(response)


class _FakeClient:
    def __init__(self, response: _FakeResponse) -> None:
        self.chat = _FakeChat(response)


def test_generate_structured_output_uses_openai_function_calling() -> None:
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
    assert len(fake_client.chat.completions.calls) == 1

    call = fake_client.chat.completions.calls[0]
    assert call["tool_choice"] == {"type": "function", "function": {"name": "query_plan"}}
    assert call["tools"][0]["type"] == "function"
    assert call["tools"][0]["function"]["name"] == "query_plan"