# HVAC RAG — Hybrid Retrieval-Augmented Generation for Facilities Maintenance

A hybrid RAG decision-support system for facilities maintenance and capital planning. The system ingests work order data from Limble CMMS and answers natural language queries by routing them through SQL, vector search, or both — depending on the type of question being asked.

---

## Table of Contents

1. [Project Overview](#project-overview)
2. [Architecture](#architecture)
3. [Technology Stack](#technology-stack)
4. [Project Structure](#project-structure)
5. [Prerequisites](#prerequisites)
6. [Environment Setup](#environment-setup)
7. [Running the System](#running-the-system)
8. [Ingesting Work Order Data](#ingesting-work-order-data)
9. [Querying the System](#querying-the-system)
10. [API Reference](#api-reference)
11. [Configuration](#configuration)
12. [Database Schema](#database-schema)
13. [Query Pipeline](#query-pipeline)
14. [Known Issues & Edge Cases](#known-issues--edge-cases)
15. [Development Notes](#development-notes)
16. [Project Status](#project-status)

---

## Project Overview

This system answers two fundamentally different types of questions about work orders:

- **Numerical queries** — "How many HVAC work orders were completed in Q3?" → answered by SQL against structured data
- **Semantic queries** — "What problems keep recurring with the HVAC system in Rogers Hall?" → answered by vector similarity search over embedded technician notes and descriptions

The core design principle is **evidence separation**:

| Branch | Used for | Source |
|--------|----------|--------|
| SQL | Counts, totals, dates, status summaries | PostgreSQL relational tables |
| Vector | Patterns, recurring issues, qualitative insights | pgvector similarity search |
| Hybrid | Queries needing both (count + explanation) | Both branches, merged |

> **Critical rule:** Numbers in the final answer always come from SQL. Vector chunks provide context and explanation only. The language model is explicitly instructed never to derive counts from chunk text.

---

## Architecture

The system runs as three Docker containers managed by Docker Compose:

```
┌─────────────────────────────────────────────────────────┐
│ Docker Compose Environment                              │
│                                                         │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  │
│  │    Worker    │  │   Database   │  │  API Service │  │
│  │  (ingestion) │  │ PostgreSQL17 │  │   FastAPI    │  │
│  │              │─►│  + pgvector  │◄─│ orchestrator │  │
│  └──────────────┘  └──────────────┘  └──────────────┘  │
└─────────────────────────────────────────────────────────┘
         ▲                                      ▲
    Limble CMMS                           OpenAI API
   (work orders)                    (embeddings + LLM)
```

**Worker** — one-shot ingestion pipeline. Runs on demand to fetch, normalize, chunk, embed, and index work orders. Exits when complete.

**Database** — persistent PostgreSQL 17 with pgvector extension. Stores both structured relational data (work orders, statuses, facilities) and vector embeddings (document chunks).

**API service** — persistent FastAPI application. Accepts natural language queries, orchestrates the retrieval pipeline, and returns prose answers.

---

## Technology Stack

| Component | Technology |
|-----------|------------|
| Language | Python 3.12 |
| Database | PostgreSQL 17 + pgvector |
| Containerization | Docker + Docker Compose |
| API framework | FastAPI + Uvicorn |
| LLM | OpenAI gpt-4o-mini |
| Embeddings | OpenAI text-embedding-3-small (1536 dims) |
| LLM orchestration | LangChain |
| Async DB driver | asyncpg |
| Data validation | Pydantic v2 |

---

## Project Structure

```
hvac-rag/
├── docker-compose.yml           # Production config
├── docker-compose.dev.yml       # Development overlay
├── .env                         # Environment variables (not in git)
├── .env.example                 # Template — copy to .env and fill in
│
├── db/
│   ├── Dockerfile
│   └── init/
│       ├── 01_schema.sql        # Table definitions and indexes
│       └── 02_seed.sql          # Reference data
│
├── shared/                      # Python package shared by worker and API
│   ├── setup.py
│   ├── config.py                # Pydantic settings (reads from .env)
│   └── src/
│       └── models/
│           ├── limble.py        # Raw Limble API models
│           └── normalized.py   # Internal normalized models
│
├── worker/                      # Ingestion pipeline
│   ├── Dockerfile
│   ├── requirements.txt
│   └── src/
│       ├── intake/
│       │   ├── limble_client.py     # Limble API client with rate limiting
│       │   └── file_loader.py       # Local JSON file loader
│       ├── pipeline/
│       │   ├── normalizer.py        # Raw Limble → NormalizedTask
│       │   ├── loader.py            # SQL upsert logic
│       │   ├── enricher.py          # Assembles semantic document
│       │   ├── chunker.py           # Splits into 500-token chunks
│       │   ├── embedder.py          # OpenAI embedding calls
│       │   ├── indexer.py           # Writes chunks to pgvector
│       │   └── qa.py                # Post-ingestion validation checks
│       ├── load_sample_data.py      # Main ingestion entry point
│       └── limble_tasks_sample.json # Sample data (1000 tasks)
│
├── api/                         # Query orchestrator
│   ├── Dockerfile
│   ├── requirements.txt
│   └── src/
│       ├── main.py              # FastAPI app + lifespan (connection pool)
│       ├── api/
│       │   └── routes.py        # POST /query endpoint
│       └── orchestrator/
│           ├── classifier.py    # Routes query to sql/vector/hybrid
│           ├── sql_branch.py    # LLM-generated SQL + execution
│           ├── vector_branch.py # Embedding + cosine similarity search
│           ├── merger.py        # Combines branch results
│           └── answer_gen.py    # LLM prose answer generation
│
└── scripts/
    └── chat.py                  # Interactive terminal chat client
```

---

## Prerequisites

- Docker Desktop (or Docker Engine + Docker Compose v2)
- WSL2 if running on Windows (project was developed in WSL)
- OpenAI API key
- Limble API key (only required for live API ingestion — not needed for sample data)

---

## Environment Setup

Copy the example environment file and fill in your keys:

```bash
cp .env.example .env
```

Required values in `.env`:

```bash
# Database
POSTGRES_USER=hvac
POSTGRES_PASSWORD=hvac_password
POSTGRES_DB=hvac_rag
PGVECTOR_DIMS=1536

# OpenAI
OPENAI_API_KEY=sk-...

# Limble (only needed for live API ingestion)
LIMBLE_API_KEY=your_limble_key

# Vector search tuning
VECTOR_SIMILARITY_THRESHOLD=0.30
VECTOR_TOP_K=10

# Environment
ENVIRONMENT=development
```

> **Note on VECTOR_SIMILARITY_THRESHOLD:** Real query-to-chunk cosine similarities for this dataset are in the 0.46–0.51 range. The threshold must be set below this value or the vector branch will return no results. 0.30 is a permissive starting point — tune upward once you have observed score distributions from real queries.

---

## Running the System

**Start the database:**
```bash
docker compose up -d db
```

**Run the ingestion pipeline (from local JSON file):**
```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm \
  worker python -m src.load_sample_data
```

**Start the API:**
```bash
docker compose up -d api
```

**Check all containers are running:**
```bash
docker compose ps
```

**View API logs:**
```bash
docker compose logs api -f
```

**Full reset (destroys all data and rebuilds from scratch):**
```bash
docker compose down -v
docker compose up -d db
# wait ~5 seconds for DB to initialize
docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm \
  worker python -m src.load_sample_data
docker compose up -d api
```

---

## Ingesting Work Order Data

### From the sample JSON file

The sample file at `worker/src/limble_tasks_sample.json` contains 1000 tasks (787 real, 213 templates). This is the default source for development:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm \
  worker python -m src.load_sample_data
```

### From the Limble API

Set `LIMBLE_API_KEY` in `.env`, then:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm \
  worker python -m src.load_sample_data --source api --facility 57478
```

### Expected output

```
QA Check Results
──────────────────────────────────────────────────────────
  ✓ work_orders_loaded       774 work order(s) loaded
  ✓ no_null_status           0 row(s) with NULL status_id
  ✓ no_null_embeddings       0 chunk(s) missing embedding
  ✓ all_wo_have_chunks       0 work order(s) have zero chunks
  ✓ ingestion_log_coverage   774/774 work orders in ingestion_log
──────────────────────────────────────────────────────────
  Overall: PASS
```

---

## Querying the System

### Interactive terminal chat

```bash
python3 scripts/chat.py
```

Append `explain` to any question to see the route decision and generated SQL:

```
> how many work orders are still open? explain
> what problems keep coming up with HVAC in Rogers Hall?
> how many work orders were completed and what were the common issues?
```

### Direct API calls

```bash
# Basic query
curl -s -X POST http://localhost:8000/query \
  -H "Content-Type: application/json" \
  -d '{"query": "How many work orders were completed?"}' | python3 -m json.tool

# With explain mode (shows route and SQL)
curl -s -X POST http://localhost:8000/query \
  -H "Content-Type: application/json" \
  -d '{"query": "How many open work orders are there?", "explain": true}' | python3 -m json.tool
```

### Health check

```bash
curl http://localhost:8000/health
# {"status": "ok"}
```

---

## API Reference

### POST /query

**Request:**
```json
{
  "query": "How many HVAC work orders were completed last month?",
  "explain": false
}
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| query | string | yes | Natural language question |
| explain | bool | no | If true, includes route_used and sql_query in response |

**Response:**
```json
{
  "answer": "There were 42 HVAC work orders completed last month.",
  "route_used": "sql",
  "sql_query": "SELECT COUNT(*) FROM work_orders ...",
  "error": null
}
```

| Field | Description |
|-------|-------------|
| answer | Prose answer from the LLM |
| route_used | sql, vector, hybrid, or error |
| sql_query | Generated SQL (only populated if explain=true) |
| error | Error message if something failed, otherwise null |

### GET /health

Returns `{"status": "ok"}` when the service is running.

---

## Configuration

All configuration is managed through `shared/config.py` via Pydantic settings. Values are read from environment variables with the following defaults:

| Setting | Default | Description |
|---------|---------|-------------|
| `openai_embedding_model` | `text-embedding-3-small` | Embedding model |
| `openai_embedding_dimensions` | `1536` | Vector dimensions |
| `llm_model` | `gpt-4o-mini` | LLM for SQL generation and answer synthesis |
| `vector_similarity_threshold` | `0.30` | Minimum cosine similarity for chunk retrieval |
| `vector_top_k` | `10` | Maximum chunks returned per vector search |
| `chunk_size` | `800` | Chunk size in tokens |
| `chunk_overlap` | `100` | Overlap between consecutive chunks in tokens |

---

## Database Schema

### Relational tables

```sql
facilities   (facility_id, facility_name)
work_orders  (work_order_id, facility_id, asset_id, status_id,
              priority_id, task_name, task_type, created_at,
              completed_at, description, completion_notes,
              requestor_name, requestor_description)
statuses     (status_id, name, limble_status_id)
priorities   (priority_id, name, limble_priority_id)
assets       (asset_id, facility_id, asset_name, asset_type)
ingestion_log (work_order_id, last_ingested_at)
```

### Vector table

```sql
document_chunks (chunk_id, work_order_id, chunk_text,
                 embedding vector(1536), metadata)
```

### Useful verification queries

```bash
docker compose exec db psql -U hvac -d hvac_rag
```

```sql
-- Check row counts
SELECT COUNT(*) FROM work_orders;
SELECT COUNT(*) FROM document_chunks;

-- Check for data quality issues
SELECT work_order_id, task_name FROM work_orders WHERE status_id IS NULL;

-- Check similarity score distribution (useful for tuning threshold)
SELECT 1 - (embedding <=> (SELECT embedding FROM document_chunks LIMIT 1))
AS similarity FROM document_chunks ORDER BY similarity DESC LIMIT 10;
```

---

## Query Pipeline

When a query arrives at POST /query it travels through this pipeline:

```
1. Classify     — keyword matching routes to sql | vector | hybrid
2. SQL branch   — gpt-4o-mini generates SELECT, validates, executes
3. Vector branch — query embedded, cosine search returns top-k chunks
4. Merge        — SQLResult + VectorResult → MergedContext
5. Generate     — gpt-4o-mini composes prose answer from evidence
6. Respond      — QueryResponse returned to client
```

Routing keyword examples:

- **SQL triggers:** how many, count, total, when, what date, oldest, newest
- **Vector triggers:** pattern, recurring, common, cause, why, what kind, technician notes
- **Hybrid:** queries containing triggers from both sets

---

## Known Issues & Edge Cases

### statusID=0 on non-template tasks

Two work orders in the sample data (`work_order_id` 1557 and 1436) have `statusID=0` with `template=false`. This is a Limble data inconsistency — normally `statusID=0` only appears on templates. The loader maps these to the `unknown` status rather than leaving `status_id` NULL.

### Duplicate taskIDs in sample data

The sample file contains 13 duplicate `taskID` values (787 tasks → 774 unique work orders). The loader uses `ON CONFLICT (work_order_id) DO UPDATE` so duplicates are handled correctly via last-write-wins upsert.

### Vector similarity threshold sensitivity

The `VECTOR_SIMILARITY_THRESHOLD` environment variable must be set correctly or the vector branch returns no results. If all queries return "I wasn't able to find relevant data", check this value first — it should be below the typical query similarity range of 0.46–0.51 for this dataset.

### Hybrid SQL generation

The SQL branch generates queries by searching for literal keywords in work order fields. Queries like "recurring issues" may produce SQL that searches `description ILIKE '%recurring%'` — which returns no results because technicians don't use that exact word. In these cases the system falls back to vector-only results. Improving hybrid SQL generation through better prompt engineering is a known future enhancement.

---

## Development Notes

### Docker commands reference

```bash
# Rebuild a single container after code changes
docker compose build api
docker compose build worker

# Restart API without rebuild (picks up .env changes)
docker compose up -d api

# Connect to database
docker compose exec db psql -U hvac -d hvac_rag

# View real-time logs
docker compose logs api -f
docker compose logs worker -f

# Full teardown (deletes all data)
docker compose down -v
```

### Adding new query routes

The classifier in `api/src/orchestrator/classifier.py` uses keyword sets. To improve routing accuracy, add terms to `_SQL_TRIGGERS` or `_VECTOR_TRIGGERS`. The default route for unmatched queries is `vector`.

### Switching LLM providers

The SQL branch (`sql_branch.py`) uses `ChatOpenAI` from `langchain-openai`. The answer generator (`answer_gen.py`) uses `AsyncOpenAI` directly. To switch providers, replace these clients and update `llm_model` in `shared/config.py`. Note that `shared/config.py` already has a `llm_model` field — the hardcoded model strings in both files should be replaced with `settings.llm_model` as part of any provider switch.

### Running the QA checker in isolation

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm \
  worker python -c "
import asyncio
from src.pipeline.qa import run_qa_checks
import asyncpg, os
async def main():
    conn = await asyncpg.connect(os.environ['DATABASE_URL'])
    results = await run_qa_checks(conn)
    print(results)
asyncio.run(main())
"
```

---

## Project Status

| Phase | Description | Status |
|-------|-------------|--------|
| Phase 1 | Database schema + Docker setup | ✅ Complete |
| Phase 2 | Shared models + Pydantic validation | ✅ Complete |
| Phase 3 | Worker ingestion pipeline | ✅ Complete |
| Phase 4 | API query orchestrator | ✅ Complete |

### Suggested next steps for incoming developer

1. **Tune the similarity threshold** — log similarity scores from real queries and find the natural gap between relevant and irrelevant results
2. **Improve hybrid SQL generation** — prompt engineer the SQL branch to handle semantic concepts like "recurring" without requiring literal keyword matches
3. **Add query logging** — persist every query, route decision, SQL, and answer to the `queries` table for auditing and analysis
4. **Load real Limble data** — replace the sample JSON with a live API pull using `--source api`
5. **Add facility and asset filtering** — allow users to scope queries to a specific building or equipment type via query parameters
6. **Consider switching answer generation to Claude** — Anthropic's models have stronger instruction-following which may better enforce the "no numbers from chunks" constraint

---

## Acknowledgements

Developed as part of academic research into hybrid retrieval architectures for facilities management decision support. Work order data provided by the University of North Alabama facilities department via Limble CMMS.
