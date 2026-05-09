"""RAG embedding backends.

Three backends are supported, selectable via `settings.RAG_EMBEDDING_MODEL`:

- `local-hash-v1`           — 256-dim deterministic token hash. Offline, no
  external dependency. Used as the default test/dev backend and as the safe
  fallback when neither OpenAI nor sentence-transformers is available. Vietnamese
  morphology recall is weak — only suitable for unit tests and tiny corpora.

- `text-embedding-3-small`  — 1536-dim OpenAI embeddings. Production target for
  Phase 2 *once gating decision #5 (LLM-on-prod-data policy) is approved*.
  Sends raw text to OpenAI, so contract / regulatory documents must be cleared
  first by Compliance.

- `multilingual-e5-base`    — 768-dim local `sentence-transformers` model
  (`intfloat/multilingual-e5-base`). Scaffolded as the offline fallback if
  Compliance rejects OpenAI. Loads the model lazily on first embed call.

The vector dimension changes per backend, so swapping the model requires a
matching pgvector column migration (see `infra/postgres/init/004_rag_embedding_dim.sql`).
"""

from __future__ import annotations

import threading
from typing import Iterable

from config import settings
from learning_store import local_text_embedding as _local_hash_floats

_LOCAL_DIM = 256
_OPENAI_DIM = 1536
_E5_DIM = 768

_DIMS = {
    "local-hash-v1": _LOCAL_DIM,
    "text-embedding-3-small": _OPENAI_DIM,
    "multilingual-e5-base": _E5_DIM,
}

_e5_model_lock = threading.Lock()
_e5_model = None
_openai_client_lock = threading.Lock()
_openai_client = None


def embedding_model_name() -> str:
    return str(settings.RAG_EMBEDDING_MODEL or "local-hash-v1").strip().lower()


def embedding_dim() -> int:
    name = embedding_model_name()
    return _DIMS.get(name, _LOCAL_DIM)


def _embed_local_hash(texts: Iterable[str]) -> list[list[float]]:
    return [_local_hash_floats(str(t or "")) for t in texts]


def _get_openai_client():
    global _openai_client
    with _openai_client_lock:
        if _openai_client is None:
            try:
                from openai import OpenAI
            except ImportError as exc:
                raise RuntimeError(
                    "RAG_EMBEDDING_MODEL=text-embedding-3-small requires the openai SDK."
                ) from exc
            api_key = (settings.OPENAI_API_KEY or "").strip()
            if not api_key:
                raise RuntimeError(
                    "RAG_EMBEDDING_MODEL=text-embedding-3-small requires OPENAI_API_KEY."
                )
            _openai_client = OpenAI(api_key=api_key)
        return _openai_client


def _embed_openai(texts: list[str]) -> list[list[float]]:
    client = _get_openai_client()
    batch_size = max(int(settings.RAG_EMBEDDING_BATCH_SIZE or 64), 1)
    out: list[list[float]] = []
    for start in range(0, len(texts), batch_size):
        batch = [t or " " for t in texts[start : start + batch_size]]
        response = client.embeddings.create(model="text-embedding-3-small", input=batch)
        out.extend(item.embedding for item in response.data)
    return out


def _get_e5_model():
    global _e5_model
    with _e5_model_lock:
        if _e5_model is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                raise RuntimeError(
                    "RAG_EMBEDDING_MODEL=multilingual-e5-base requires `sentence-transformers`. "
                    "Install with `pip install sentence-transformers`."
                ) from exc
            _e5_model = SentenceTransformer("intfloat/multilingual-e5-base")
        return _e5_model


def _embed_e5(texts: list[str]) -> list[list[float]]:
    # multilingual-e5 expects a `passage:` / `query:` prefix; we use `passage:`
    # for ingest-time and `query:` for search. This module always treats the
    # input as passage text — search-time callers should prepend `query: ` themselves.
    model = _get_e5_model()
    prefixed = [f"passage: {t or ''}" for t in texts]
    embeddings = model.encode(prefixed, normalize_embeddings=True, batch_size=int(settings.RAG_EMBEDDING_BATCH_SIZE or 64))
    return [list(map(float, e)) for e in embeddings]


def embed_texts(texts: list[str]) -> list[list[float]]:
    name = embedding_model_name()
    if name == "local-hash-v1":
        return _embed_local_hash(texts)
    if name == "text-embedding-3-small":
        return _embed_openai(texts)
    if name == "multilingual-e5-base":
        return _embed_e5(texts)
    raise RuntimeError(f"Unsupported RAG_EMBEDDING_MODEL: {name!r}")


def embed_one(text: str) -> list[float]:
    return embed_texts([text])[0]


def embed_query(text: str) -> list[float]:
    """Embed a search query. For e5 models this prepends `query:` instead of
    the default `passage:`; other backends are symmetric so we delegate.
    """
    if embedding_model_name() == "multilingual-e5-base":
        model = _get_e5_model()
        out = model.encode([f"query: {text or ''}"], normalize_embeddings=True)
        return list(map(float, out[0]))
    return embed_one(text)


def to_pgvector(vec: list[float]) -> str:
    return "[" + ",".join(f"{float(v):.6f}" for v in vec) + "]"
