"""Optional LLM-based intent classifier for ambiguous query routing.

Regex safety, greeting, strong analytics, and clear document rules remain
authoritative in ``request_intent.py``. This module is only called for the
ambiguous middle where a single LLM call can improve routing.

Enabled via ENABLE_LLM_INTENT_CLASSIFIER=true in config.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from config import settings
from llm import generate_text_sync
from pii import mask as _pii_mask
from prompts.intent import (  # noqa: F401
    INTENT_CLASSIFIER_PROMPT_VERSION,
    INTENT_CLASSIFIER_SYSTEM_PROMPT as _INTENT_SYSTEM_PROMPT,
)

logger = logging.getLogger(__name__)

def classify_intent_llm(
    question: str,
    template_slug: str | None = None,
) -> dict[str, Any] | None:
    """Classify question intent using LLM.

    Returns dict with keys {intent, confidence, reason, hybrid_mode} on success,
    or None on failure (caller should fall back to regex classification).
    """
    if not settings.ENABLE_LLM_INTENT_CLASSIFIER:
        return None
    if not str(getattr(settings, "OPENAI_API_KEY", "") or "").strip().startswith("sk-"):
        return None

    try:
        context_hint = f" (workspace: {template_slug})" if template_slug else ""
        user_prompt = f"Câu hỏi{context_hint}: {_pii_mask(question)}"

        raw = generate_text_sync(
            kind="intent_classifier",
            system_prompt=_INTENT_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            temperature=0.0,
            force_model=settings.LLM_INTENT_MODEL,
            max_output_tokens=100,
            timeout=settings.LLM_INTENT_TIMEOUT_SECONDS,
        ).strip()

        # Parse JSON from response (handle markdown code blocks)
        if "```" in raw:
            raw = raw.split("```")[1].lstrip("json").strip()
        # Handle case where response has trailing text after JSON
        if raw.startswith("{"):
            end = raw.rfind("}") + 1
            raw = raw[:end]

        result = json.loads(raw)
        if not isinstance(result, dict) or "intent" not in result:
            return None

        intent = str(result["intent"]).strip().lower()
        confidence = float(result.get("confidence", 0.8))
        reason = str(result.get("reason", "")).strip()

        valid_intents = {
            "analytics_query", "document_lookup", "hybrid",
            "greeting_or_help", "out_of_scope",
        }
        if intent not in valid_intents:
            return None

        return {
            "intent": intent,
            "confidence": min(max(confidence, 0.0), 1.0),
            "reason": reason or "llm_classification",
            "hybrid_mode": intent == "hybrid",
        }

    except Exception as exc:
        logger.debug("LLM intent classification failed, falling back to regex: %s", exc)
        return None
