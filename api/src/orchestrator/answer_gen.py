"""
Answer generator: takes a MergedContext and the original query, calls
gpt-4o-mini to compose a prose answer, and returns an AnswerResult.

Number integrity rule (enforced in the hybrid prompt):
  All counts, totals, and numeric facts MUST come from SQL results only.
  Chunk text provides explanation and context — never a source of numbers.

All failures populate AnswerResult.error rather than raising.
"""
import logging
from typing import Any

from openai import AsyncOpenAI
from pydantic import BaseModel

from src.orchestrator.merger import MergedContext
from shared.config import settings

logger = logging.getLogger(__name__)

# ── Lazy OpenAI client singleton ──────────────────────────────────────────────

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(api_key=settings.openai_api_key)
    return _client


# ── Result model ──────────────────────────────────────────────────────────────

class AnswerResult(BaseModel):
    answer: str
    route_used: str   # "sql" | "vector" | "hybrid" | "error"
    error: str | None = None


# ── System prompts ─────────────────────────────────────────────────────────────

_SYS_SQL = (
    "You are a facilities maintenance assistant answering questions using "
    "structured database results.\n"
    "Present numbers and facts clearly and directly. Be concise and factual. "
    "Do not speculate beyond what the data shows."
)

_SYS_VECTOR = (
    "You are a facilities maintenance assistant synthesizing patterns from "
    "technician notes and work order descriptions.\n"
    "Summarize themes, recurring issues, and common causes based on the "
    "provided evidence. Do not state specific counts or totals — your source "
    "is descriptive text only, not authoritative figures."
)

_SYS_HYBRID = (
    "You are a facilities maintenance assistant with access to both structured "
    "database results and supporting evidence from technician notes.\n\n"
    "CRITICAL RULE: All numbers, counts, and totals in your answer MUST come "
    "from the SQL results only. The supporting evidence chunks provide context "
    "and explanation only. Never invent or infer counts from chunk text.\n\n"
    "Use SQL results for factual claims. Use chunk evidence to explain patterns, "
    "causes, and context."
)


# ── Formatting helpers ────────────────────────────────────────────────────────

def _format_sql_rows(rows: list[dict[str, Any]], max_rows: int = 50) -> str:
    if not rows:
        return "  (no rows)"
    display = rows[:max_rows]
    parts: list[str] = []
    for i, row in enumerate(display, 1):
        pairs = "\n".join(f"  {k}: {v}" for k, v in row.items())
        parts.append(f"Row {i}:\n{pairs}")
    suffix = f"\n... ({len(rows) - max_rows} more rows not shown)" if len(rows) > max_rows else ""
    return "\n\n".join(parts) + suffix


def _format_chunks(ctx: MergedContext, max_chunks: int = 10) -> str:
    display = ctx.chunks[:max_chunks]
    parts: list[str] = []
    for i, chunk in enumerate(display, 1):
        header = (
            f"[Evidence {i}] "
            f"similarity={chunk.similarity:.2f}  "
            f"work_order={chunk.work_order_id}  "
            f"task={chunk.task_name or 'N/A'}  "
            f"facility={chunk.facility_name}"
        )
        parts.append(f"{header}\n{chunk.chunk_text}")
    return "\n\n".join(parts)


# ── Prompt assembly ───────────────────────────────────────────────────────────

def _build_user_message(query: str, ctx: MergedContext) -> str:
    sections: list[str] = [f"Question: {query}"]

    if ctx.has_sql:
        sections.append(
            f"SQL query used:\n{ctx.sql_query}\n\n"
            f"SQL results ({len(ctx.sql_rows)} row(s)):\n"
            + _format_sql_rows(ctx.sql_rows)
        )

    if ctx.has_vector:
        sections.append(
            f"Supporting evidence ({len(ctx.chunks)} chunk(s)):\n"
            + _format_chunks(ctx)
        )

    return "\n\n---\n\n".join(sections)


# ── Public entry point ────────────────────────────────────────────────────────

async def generate_answer(query: str, ctx: MergedContext) -> AnswerResult:
    """
    Compose a prose answer from *ctx* for the original *query*.
    Never raises — failures are reported in AnswerResult.error.
    """
    # ── No data from either branch ────────────────────────────────────────────
    if not ctx.has_sql and not ctx.has_vector:
        error_detail = f" ({'; '.join(ctx.errors)})" if ctx.errors else ""
        return AnswerResult(
            answer=(
                "I wasn't able to find relevant data to answer your question. "
                "Try rephrasing, or check that the relevant work orders have "
                "been ingested."
            ),
            route_used="error",
            error=f"No data available{error_detail}" if ctx.errors else None,
        )

    # ── Select system prompt and route label ──────────────────────────────────
    if ctx.has_sql and ctx.has_vector:
        system_prompt = _SYS_HYBRID
        route = "hybrid"
    elif ctx.has_sql:
        system_prompt = _SYS_SQL
        route = "sql"
    else:
        system_prompt = _SYS_VECTOR
        route = "vector"

    user_message = _build_user_message(query, ctx)

    # ── Call the LLM ──────────────────────────────────────────────────────────
    try:
        response = await _get_client().chat.completions.create(
            model="gpt-4o-mini",
            temperature=0,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user",   "content": user_message},
            ],
        )
        answer = response.choices[0].message.content or ""
        logger.debug("Answer generated (%d chars, route=%s)", len(answer), route)
        return AnswerResult(answer=answer, route_used=route)
    except Exception as exc:
        logger.exception("LLM call failed for query %r", query)
        return AnswerResult(
            answer="An error occurred while generating the answer.",
            route_used="error",
            error=f"LLM call failed: {exc}",
        )
