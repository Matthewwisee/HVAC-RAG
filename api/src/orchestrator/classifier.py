"""
Rule-based query classifier.

Routes a natural language query to the correct execution branch without
any LLM calls. Matching is case-insensitive substring search, so
multi-word triggers like "how many" and "number of" work without
tokenisation.

Default route (no keyword match) is 'vector'. Semantic search degrades
gracefully on ambiguous queries; a misdirected SQL branch would error.
"""
from typing import Literal

RouteType = Literal["sql", "vector", "hybrid"]

# Signals that the query needs authoritative counts, totals, or dates from SQL.
_SQL_TRIGGERS: frozenset[str] = frozenset({
    "how many",
    "how often",
    "number of",
    "count",
    "total",
    "sum",
    "average",
    "when",
    "what date",
    "oldest",
    "newest",
    "most recent",
    "last",
    "first",
    "frequency",
    "per month",
    "per week",
    "per year",
    "since",
    "between",
    "breakdown",
})

# Signals that the query needs semantic understanding of work-order text.
_VECTOR_TRIGGERS: frozenset[str] = frozenset({
    "pattern",
    "patterns",
    "issue",
    "issues",
    "problem",
    "problems",
    "recurring",
    "recur",
    "common",
    "typical",
    "typically",
    "usually",
    "often",
    "frequently",
    "similar",
    "describe",
    "described",
    "notes",
    "technician wrote",
    "technician said",
    "cause",
    "causes",
    "caused",
    "why",
    "what kind",
    "what type",
    "what are the",
    "complaint",
    "complaints",
    "symptom",
    "symptoms",
    "report",
    "reported",
    "found",
})


def classify(query: str) -> RouteType:
    """
    Classify a natural language query into a routing decision.

    Returns:
        "sql"    — query needs authoritative facts only (counts, dates, totals)
        "vector" — query needs semantic understanding only (patterns, descriptions)
        "hybrid" — query needs both (e.g. "how many recurring HVAC issues and why")
    """
    q = query.lower()

    has_sql = any(trigger in q for trigger in _SQL_TRIGGERS)
    has_vector = any(trigger in q for trigger in _VECTOR_TRIGGERS)

    if has_sql and has_vector:
        return "hybrid"
    if has_sql:
        return "sql"
    if has_vector:
        return "vector"
    return "vector"
