"""
Vector branch: embeds the query, retrieves the most similar document_chunks
from pgvector, and returns enriched chunk records with metadata.

Similarity is cosine (1 − cosine_distance). Chunks below
settings.vector_similarity_threshold are excluded. At most
settings.vector_top_k chunks are returned.

All failures populate VectorResult.error rather than raising — the
orchestrator must handle a failed branch gracefully.
"""
import logging
from typing import Any

import asyncpg
from openai import AsyncOpenAI

from shared.config import settings

logger = logging.getLogger(__name__)

# ── Lazy OpenAI client singleton ──────────────────────────────────────────────

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(api_key=settings.openai_api_key)
    return _client


# ── Result models ─────────────────────────────────────────────────────────────

from pydantic import BaseModel


class VectorChunk(BaseModel):
    chunk_id: int
    chunk_text: str
    similarity: float
    work_order_id: int
    task_name: str | None
    facility_name: str
    asset_name: str | None


class VectorResult(BaseModel):
    chunks: list[VectorChunk]
    chunk_count: int
    error: str | None = None


# ── SQL ───────────────────────────────────────────────────────────────────────

_SEARCH_SQL = """
SELECT
    dc.chunk_id,
    dc.chunk_text,
    1 - (dc.embedding <=> $1::vector)  AS similarity,
    wo.work_order_id,
    wo.task_name,
    f.facility_name,
    a.asset_name
FROM document_chunks dc
JOIN work_orders wo ON wo.work_order_id = dc.work_order_id
JOIN facilities   f  ON f.facility_id   = wo.facility_id
LEFT JOIN assets  a  ON a.asset_id      = wo.asset_id
WHERE 1 - (dc.embedding <=> $1::vector) >= $2
ORDER BY dc.embedding <=> $1::vector
LIMIT $3
""".strip()


# ── Public entry point ────────────────────────────────────────────────────────

async def run_vector_branch(query: str, conn: asyncpg.Connection) -> VectorResult:
    """
    Embed *query* and retrieve the top-k most similar document_chunks.
    Never raises — failures are reported in VectorResult.error.
    """
    # ── 1. Embed the query ────────────────────────────────────────────────────
    try:
        response = await _get_client().embeddings.create(
            model=settings.openai_embedding_model,
            input=query,
            dimensions=settings.openai_embedding_dimensions,
        )
        embedding: list[float] = response.data[0].embedding
        logger.debug("Embedded query (%d dims)", len(embedding))
    except Exception as exc:
        logger.exception("Query embedding failed for query %r", query)
        return VectorResult(
            chunks=[],
            chunk_count=0,
            error=f"Query embedding failed: {exc}",
        )

    # ── 2. Search ─────────────────────────────────────────────────────────────
    try:
        records = await conn.fetch(
            _SEARCH_SQL,
            embedding,
            settings.vector_similarity_threshold,
            settings.vector_top_k,
        )
        chunks = [
            VectorChunk(
                chunk_id=r["chunk_id"],
                chunk_text=r["chunk_text"],
                similarity=float(r["similarity"]),
                work_order_id=r["work_order_id"],
                task_name=r["task_name"],
                facility_name=r["facility_name"],
                asset_name=r["asset_name"],
            )
            for r in records
        ]
        logger.debug(
            "Vector search returned %d chunks (threshold=%.2f, top_k=%d)",
            len(chunks),
            settings.vector_similarity_threshold,
            settings.vector_top_k,
        )
        return VectorResult(chunks=chunks, chunk_count=len(chunks))
    except Exception as exc:
        logger.exception("Vector search failed for query %r", query)
        return VectorResult(
            chunks=[],
            chunk_count=0,
            error=f"Vector search failed: {exc}",
        )
