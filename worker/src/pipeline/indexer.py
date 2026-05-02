"""
Indexer: writes document chunks and their embeddings to document_chunks.

Deletes existing chunks for the work order before inserting so re-ingestion
is always clean. Uses executemany for the bulk insert; the pgvector asyncpg
codec (registered in shared/db.py) handles list[float] → vector encoding.
"""
import logging

import asyncpg

logger = logging.getLogger(__name__)


async def index_chunks(
    conn: asyncpg.Connection,
    work_order_id: int,
    chunks: list[tuple[int, str]],
    embeddings: list[list[float]],
    source_type: str = "combined",
) -> None:
    """
    Delete-then-insert all chunks for a work order in a single transaction.

    Args:
        conn:          DB connection with pgvector codec already registered.
        work_order_id: FK into work_orders.
        chunks:        (chunk_index, chunk_text) tuples from chunker.
        embeddings:    Embedding vectors in the same order as chunks.
        source_type:   'description' | 'note' | 'combined' (default).
    """
    if len(chunks) != len(embeddings):
        raise ValueError(
            f"chunks length ({len(chunks)}) != embeddings length ({len(embeddings)})"
        )

    if not chunks:
        logger.debug("No chunks to index for work_order_id=%d", work_order_id)
        return

    rows = [
        (work_order_id, chunk_index, chunk_text, embedding, source_type, None)
        for (chunk_index, chunk_text), embedding in zip(chunks, embeddings)
    ]

    async with conn.transaction():
        deleted = await conn.execute(
            "DELETE FROM document_chunks WHERE work_order_id = $1",
            work_order_id,
        )
        logger.debug(
            "work_order_id=%d: deleted %s existing chunk(s)",
            work_order_id, deleted.split()[-1],
        )

        await conn.executemany(
            """
            INSERT INTO document_chunks
                (work_order_id, chunk_index, chunk_text, embedding, source_type, source_note_id)
            VALUES ($1, $2, $3, $4, $5, $6)
            """,
            rows,
        )

    logger.debug(
        "work_order_id=%d: indexed %d chunk(s) (source_type=%r)",
        work_order_id, len(chunks), source_type,
    )
