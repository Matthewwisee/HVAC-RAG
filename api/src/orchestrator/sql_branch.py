"""
SQL branch: generates a PostgreSQL SELECT from a natural language query,
validates it, executes it, and returns structured results.

Generation uses LangChain + ChatOpenAI (gpt-4o-mini). Validation rejects
any query that is not a pure SELECT so nothing destructive can run.
All failures populate SQLResult.error rather than raising — the orchestrator
must be able to handle a failed branch gracefully.
"""
import logging
import re
from typing import Any

import asyncpg
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from shared.config import settings

logger = logging.getLogger(__name__)

# ── Schema description injected into the prompt ───────────────────────────────

_SCHEMA = """
Tables (PostgreSQL):

  work_orders(
    work_order_id   INTEGER PK,
    facility_id     INTEGER FK → facilities,
    asset_id        INTEGER FK → assets  (nullable),
    status_id       INTEGER FK → statuses (nullable),
    priority_id     INTEGER FK → priorities (nullable),
    task_name       TEXT,
    task_type       INTEGER,          -- 1=PM, 2=Work Order/Request, NULL=unknown
    created_at      TIMESTAMPTZ,
    completed_at    TIMESTAMPTZ,      -- NULL means still open
    description     TEXT,
    completion_notes TEXT,
    requestor_name  TEXT
  )

  statuses   (status_id INTEGER PK, name TEXT)
    -- name values: open, in_progress, on_hold, completed, cancelled, unknown

  priorities (priority_id INTEGER PK, name TEXT)
    -- name values: none, low, medium, high, critical

  facilities (facility_id INTEGER PK, facility_name TEXT)

  assets     (asset_id INTEGER PK, facility_id INTEGER FK,
              asset_name TEXT, asset_type TEXT)
    -- asset_type e.g. 'HVAC'

Key rules:
  - completed_at IS NULL  → work order is still open
  - JOIN statuses/priorities/facilities/assets when the question involves their names
  - All timestamps are TIMESTAMPTZ stored in UTC
""".strip()

_PROMPT = ChatPromptTemplate.from_messages([
    (
        "system",
        "You are a PostgreSQL expert for a facilities maintenance system.\n"
        "Generate a single SQL SELECT query that answers the user's question.\n"
        "Return ONLY the raw SQL — no markdown fences, no explanation, no commentary.\n\n"
        "Schema:\n{schema}",
    ),
    ("human", "{question}"),
])

# ── Danger-keyword check (compiled once) ─────────────────────────────────────

_DANGEROUS = re.compile(
    r'\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|GRANT|REVOKE|EXECUTE|COPY)\b',
    re.IGNORECASE,
)

# ── Lazy LLM singleton ────────────────────────────────────────────────────────

_llm: ChatOpenAI | None = None


def _get_llm() -> ChatOpenAI:
    global _llm
    if _llm is None:
        _llm = ChatOpenAI(
            model="gpt-4o-mini",
            temperature=0,
            api_key=settings.openai_api_key,
        )
    return _llm


# ── Result model ──────────────────────────────────────────────────────────────

class SQLResult(BaseModel):
    sql_query: str
    rows: list[dict[str, Any]]
    row_count: int
    error: str | None = None


# ── Helpers ───────────────────────────────────────────────────────────────────

def _extract_sql(text: str) -> str:
    """Strip markdown code fences if the LLM wrapped the query in them."""
    match = re.search(r'```(?:sql)?\s*(.*?)```', text, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    return text.strip()


def _validate(sql: str) -> str | None:
    """
    Returns an error message if the SQL is unsafe or not a SELECT.
    Returns None if the query is acceptable.
    """
    # Strip leading whitespace / opening parens (CTEs start with WITH, not SELECT)
    first_word = sql.strip().lstrip("( \t\n").upper()

    if not (first_word.startswith("SELECT") or first_word.startswith("WITH")):
        return f"Generated query is not a SELECT/WITH statement: {sql[:120]!r}"

    if _DANGEROUS.search(sql):
        match = _DANGEROUS.search(sql)
        return f"Generated query contains disallowed keyword {match.group()!r}"

    return None


# ── Public entry point ────────────────────────────────────────────────────────

async def run_sql_branch(query: str, conn: asyncpg.Connection) -> SQLResult:
    """
    Translate *query* to SQL, validate it, execute it, return structured results.
    Never raises — failures are reported in SQLResult.error.
    """
    # ── 1. Generate ───────────────────────────────────────────────────────────
    try:
        chain = _PROMPT | _get_llm() | StrOutputParser()
        raw = await chain.ainvoke({"schema": _SCHEMA, "question": query})
        sql = _extract_sql(raw)
        logger.debug("Generated SQL:\n%s", sql)
    except Exception as exc:
        logger.exception("SQL generation failed for query %r", query)
        return SQLResult(
            sql_query="",
            rows=[],
            row_count=0,
            error=f"SQL generation failed: {exc}",
        )

    # ── 2. Validate ───────────────────────────────────────────────────────────
    err = _validate(sql)
    if err:
        logger.warning("SQL validation rejected query: %s", err)
        return SQLResult(sql_query=sql, rows=[], row_count=0, error=err)

    # ── 3. Execute ────────────────────────────────────────────────────────────
    try:
        records = await conn.fetch(sql)
        rows = [dict(r) for r in records]
        return SQLResult(sql_query=sql, rows=rows, row_count=len(rows))
    except Exception as exc:
        logger.warning("SQL execution failed — query: %s\nerror: %s", sql, exc)
        return SQLResult(
            sql_query=sql,
            rows=[],
            row_count=0,
            error=f"SQL execution failed: {exc}",
        )
