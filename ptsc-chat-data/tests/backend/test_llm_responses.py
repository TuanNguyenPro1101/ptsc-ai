import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

from pydantic import BaseModel

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import llm


class _FakeAsyncResponses:
    def __init__(self, *, create_response=None, parse_response=None):
        self.create_response = create_response
        self.parse_response = parse_response
        self.create_kwargs = None
        self.parse_kwargs = None

    async def create(self, **kwargs):
        self.create_kwargs = kwargs
        return self.create_response

    async def parse(self, **kwargs):
        self.parse_kwargs = kwargs
        return self.parse_response


class _FakeAsyncClient:
    def __init__(self, responses):
        self.responses = responses


class _FakeSyncResponses:
    def __init__(self, *, create_response=None):
        self.create_response = create_response
        self.create_kwargs = None

    def create(self, **kwargs):
        self.create_kwargs = kwargs
        return self.create_response


class _FakeSyncClient:
    def __init__(self, responses):
        self.responses = responses


class _PlanModel(BaseModel):
    metric: str
    limit: int


def test_generate_sql_uses_responses_create(monkeypatch):
    responses = _FakeAsyncResponses(
        create_response=SimpleNamespace(
            model="gpt-5.4-mini-2026-03-17",
            output_text="```sql\nSELECT 1\n```",
            usage={"input_tokens": 12, "output_tokens": 4, "total_tokens": 16},
        )
    )
    monkeypatch.setattr(llm, "get_client", lambda: _FakeAsyncClient(responses))
    monkeypatch.setattr(llm, "_pii_mask", lambda text: text)

    result = asyncio.run(llm.generate_sql("You are SQL bot", "Doanh thu la gi?"))

    assert result == "SELECT 1"
    assert responses.create_kwargs["input"][0]["role"] == "system"
    assert responses.create_kwargs["input"][1]["role"] == "user"
    assert "messages" not in responses.create_kwargs


def test_generate_structured_output_uses_responses_parse(monkeypatch):
    responses = _FakeAsyncResponses(
        parse_response=SimpleNamespace(
            model="gpt-5.4-mini-2026-03-17",
            output_parsed=_PlanModel(metric="revenue", limit=5),
            output_text='{"metric":"revenue","limit":5}',
            usage={"input_tokens": 20, "output_tokens": 6, "total_tokens": 26},
        )
    )
    monkeypatch.setattr(llm, "get_client", lambda: _FakeAsyncClient(responses))
    monkeypatch.setattr(llm, "_pii_mask", lambda text: text)

    result = asyncio.run(
        llm.generate_structured_output(
            kind="planner",
            system_prompt="Return a plan",
            user_prompt="Lap ke hoach",
            model_type=_PlanModel,
            temperature=0.1,
            schema_name="plan",
        )
    )

    assert result.metric == "revenue"
    assert result.limit == 5
    assert responses.parse_kwargs["text_format"] is _PlanModel
    assert responses.parse_kwargs["input"][1]["content"] == "Lap ke hoach"


def test_generate_text_sync_uses_sync_responses_create(monkeypatch):
    responses = _FakeSyncResponses(
        create_response=SimpleNamespace(
            model="gpt-5.4-nano-2026-03-17",
            output_text="Van ban tu Responses API",
            usage={"input_tokens": 8, "output_tokens": 3, "total_tokens": 11},
        )
    )
    monkeypatch.setattr(llm, "get_sync_client", lambda: _FakeSyncClient(responses))

    result = llm.generate_text_sync(
        kind="unit_test",
        system_prompt="System",
        user_prompt="User",
        temperature=0.0,
        force_model="gpt-5.4-nano-2026-03-17",
        max_output_tokens=32,
    )

    assert result == "Van ban tu Responses API"
    assert responses.create_kwargs["model"] == "gpt-5.4-nano-2026-03-17"
    assert responses.create_kwargs["max_output_tokens"] == 32
