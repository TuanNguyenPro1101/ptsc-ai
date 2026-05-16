from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import Iterator


@dataclass(frozen=True)
class RequestContext:
    org_id: str = "default"
    user_id: str = "anonymous"
    role: str = ""
    department: str = ""


_REQUEST_CONTEXT: ContextVar[RequestContext] = ContextVar(
    "request_context",
    default=RequestContext(),
)


def get_request_context() -> RequestContext:
    return _REQUEST_CONTEXT.get()


def set_request_context(ctx: RequestContext) -> Token[RequestContext]:
    return _REQUEST_CONTEXT.set(ctx)


def reset_request_context(token: Token[RequestContext]) -> None:
    _REQUEST_CONTEXT.reset(token)


def get_current_org_id(default: str = "default") -> str:
    org_id = str(get_request_context().org_id or "").strip()
    return org_id or default


def get_current_user_id(default: str = "anonymous") -> str:
    user_id = str(get_request_context().user_id or "").strip()
    return user_id or default


def get_current_user_role(default: str = "") -> str:
    role = str(get_request_context().role or "").strip()
    return role or default


@contextmanager
def request_context_scope(ctx: RequestContext) -> Iterator[RequestContext]:
    token = set_request_context(ctx)
    try:
        yield ctx
    finally:
        reset_request_context(token)
