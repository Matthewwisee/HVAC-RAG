"""
Query route: POST /query

Orchestrates the full pipeline:
  classify → (sql_branch | vector_branch | both) → merge → generate_answer
"""
import asyncio
import logging

import asyncpg
from fastapi import APIRouter, Request
from pydantic import BaseModel

from src.orchestrator.answer_gen import generate_answer
from src.orchestrator.classifier import classify
from src.orchestrator.merger import merge
from src.orchestrator.sql_branch import SQLResult, run_sql_branch
from src.orchestrator.vector_branch import VectorResult, run_vector_branch

logger = logging.getLogger(__name__)

router = APIRouter()


# ── Request / response models ─────────────────────────────────────────────────

class QueryRequest(BaseModel):
    query: str
    explain: bool = False


class QueryResponse(BaseModel):
    answer: str
    route_used: str
    sql_query: str | None = None
    error: str | None = None


# ── Route ─────────────────────────────────────────────────────────────────────

@router.post("/query", response_model=QueryResponse)
async def query_endpoint(request: Request, body: QueryRequest) -> QueryResponse:
    try:
        route = classify(body.query)
        logger.info("Query classified as %r: %s", route, body.query)

        pool: asyncpg.Pool = request.app.state.pool
        sql_result: SQLResult | None = None
        vector_result: VectorResult | None = None

        if route == "sql":
            async with pool.acquire() as conn:
                sql_result = await run_sql_branch(body.query, conn)

        elif route == "vector":
            async with pool.acquire() as conn:
                vector_result = await run_vector_branch(body.query, conn)

        else:  # hybrid — run both branches concurrently on separate connections
            async with pool.acquire() as conn1, pool.acquire() as conn2:
                sql_result, vector_result = await asyncio.gather(
                    run_sql_branch(body.query, conn1),
                    run_vector_branch(body.query, conn2),
                )

        ctx = merge(sql_result, vector_result)

        if ctx.errors:
            logger.warning("Branch errors for query %r: %s", body.query, ctx.errors)

        answer_result = await generate_answer(body.query, ctx)

        return QueryResponse(
            answer=answer_result.answer,
            route_used=answer_result.route_used,
            sql_query=ctx.sql_query if body.explain else None,
            error=answer_result.error,
        )

    except Exception as exc:
        logger.exception("Unhandled error for query %r", body.query)
        return QueryResponse(
            answer="An unexpected error occurred while processing your query.",
            route_used="error",
            error=str(exc),
        )
