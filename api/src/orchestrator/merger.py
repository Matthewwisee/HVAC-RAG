"""
Merger: combines a SQLResult and a VectorResult into a single MergedContext
that the answer generator can consume without knowing which branches ran.

Either argument may be None (branch skipped or errored). All fields have
safe defaults so downstream code never has to guard against missing branches.
"""
from pydantic import BaseModel

from src.orchestrator.sql_branch import SQLResult
from src.orchestrator.vector_branch import VectorChunk, VectorResult


class MergedContext(BaseModel):
    sql_rows: list[dict] = []
    sql_query: str = ""
    chunks: list[VectorChunk] = []
    has_sql: bool = False
    has_vector: bool = False
    errors: list[str] = []


def merge(
    sql_result: SQLResult | None,
    vector_result: VectorResult | None,
) -> MergedContext:
    sql_rows: list[dict] = []
    sql_query: str = ""
    chunks: list[VectorChunk] = []
    errors: list[str] = []

    if sql_result is not None:
        if sql_result.error:
            errors.append(f"SQL: {sql_result.error}")
        else:
            sql_rows = sql_result.rows
            sql_query = sql_result.sql_query

    if vector_result is not None:
        if vector_result.error:
            errors.append(f"Vector: {vector_result.error}")
        else:
            chunks = vector_result.chunks

    return MergedContext(
        sql_rows=sql_rows,
        sql_query=sql_query,
        chunks=chunks,
        has_sql=len(sql_rows) > 0,
        has_vector=len(chunks) > 0,
        errors=errors,
    )
