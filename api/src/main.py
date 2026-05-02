"""
FastAPI application entry point.

Lifespan creates an asyncpg connection pool (with pgvector codec registered
on every connection) and stores it on app.state for routes to consume.
"""
import logging
from contextlib import asynccontextmanager
from typing import AsyncGenerator

import asyncpg
from fastapi import FastAPI
from pgvector.asyncpg import register_vector

from shared.config import settings
from src.api.routes import router

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def _init_connection(conn: asyncpg.Connection) -> None:
    await register_vector(conn)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    dsn = (
        f"postgresql://{settings.postgres_user}:{settings.postgres_password}"
        f"@{settings.postgres_host}:{settings.postgres_port}/{settings.postgres_db}"
    )
    logger.info("Creating connection pool → %s:%s/%s", settings.postgres_host, settings.postgres_port, settings.postgres_db)
    app.state.pool = await asyncpg.create_pool(dsn, init=_init_connection)
    logger.info("Connection pool ready")
    try:
        yield
    finally:
        await app.state.pool.close()
        logger.info("Connection pool closed")


app = FastAPI(
    title="HVAC RAG API",
    description="Hybrid SQL + vector search over facilities maintenance work orders.",
    lifespan=lifespan,
)

app.include_router(router)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}
