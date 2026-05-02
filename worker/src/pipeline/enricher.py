"""
Enricher: full pipeline for a single work order.

Ties together loader → notes insert → document_builder → chunker →
embedder → indexer. Returns a small result dict so the caller can
aggregate progress without inspecting DB state.

DB connections are acquired from the pool in two separate windows:
  1. load + notes  (before embedding API call)
  2. index         (after embedding API call)
This releases the connection back to the pool during the OpenAI round-trip.
"""
import logging

from shared.db import get_connection
from src.pipeline.document_builder import build_document
from src.pipeline.chunker import chunk_document
from src.pipeline.embedder import Embedder
from src.pipeline.indexer import index_chunks
from src.pipeline.intake import extract_instruction_text
from src.pipeline.loader import StatusResolver, load_task
from src.pipeline.normalizer import NormalizedTask

logger = logging.getLogger(__name__)

# One shared Embedder so its semaphore is honoured across concurrent enrich calls.
_embedder = Embedder()


async def enrich_task(
    task: NormalizedTask,
    raw_instructions: list[dict],
    status_resolver: StatusResolver,
) -> dict:
    """
    Run the full pipeline for one work order.

    Returns:
        {"work_order_id": int, "chunk_count": int, "note_count": int}
    """
    # ── Extract instruction texts ─────────────────────────────────────────────
    instruction_texts: list[str] = [
        text
        for raw in raw_instructions
        if (text := extract_instruction_text(raw)) is not None
    ]
    note_count = len(instruction_texts)

    # ── Window 1: load work order + replace notes ────────────────────────────
    async with get_connection() as conn:
        work_order_id = await load_task(conn, task, status_resolver)

        # Always delete first so re-ingestion doesn't accumulate duplicates.
        await conn.execute(
            "DELETE FROM work_order_notes WHERE work_order_id = $1",
            work_order_id,
        )

        if instruction_texts:
            await conn.executemany(
                """
                INSERT INTO work_order_notes (work_order_id, note_text)
                VALUES ($1, $2)
                """,
                [(work_order_id, text) for text in instruction_texts],
            )

    # ── Build document and chunk ──────────────────────────────────────────────
    combined_text = build_document(task, instruction_texts)
    chunks = chunk_document(combined_text)

    if not chunks:
        logger.info(
            "work_order_id=%d: no chunks produced (task text too short or empty)",
            work_order_id,
        )
        return {"work_order_id": work_order_id, "chunk_count": 0, "note_count": note_count}

    # ── Embed (releases DB connection during API round-trip) ──────────────────
    chunk_texts = [text for _, text in chunks]
    embeddings = await _embedder.embed_batch(chunk_texts)

    # ── Window 2: index chunks ────────────────────────────────────────────────
    async with get_connection() as conn:
        await index_chunks(
            conn,
            work_order_id=work_order_id,
            chunks=chunks,
            embeddings=embeddings,
            source_type="combined",
        )

    return {
        "work_order_id": work_order_id,
        "chunk_count": len(chunks),
        "note_count": note_count,
    }
