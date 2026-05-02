"""
Standalone sample-data loader for development and pipeline testing.

Reads src/limble_tasks_sample.json (1000 Limble task objects), runs each
through the full enricher pipeline (normalize → load → notes → chunk → embed
→ index), then validates coverage via QA checks.

No Limble API access required — status names are resolved from a hardcoded map,
and instruction lists are empty (not present in the sample file).

Run inside the worker dev container:
    docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm worker python -m src.load_sample_data
"""
import asyncio
import json
import logging
import sys
from pathlib import Path

from shared.config import settings
from shared.db import close_pool, get_connection
from src.limble.models import LimbleTask
from src.pipeline import qa
from src.pipeline.enricher import enrich_task
from src.pipeline.normalizer import NormalizedTask, normalize_task

logger = logging.getLogger(__name__)

_SAMPLE_FILE = Path(__file__).parent / "limble_tasks_sample.json"
_FACILITY_ID = 57478
_FACILITY_NAME = "Sample Facility"

# Hardcoded status map — covers the IDs seen in the sample file.
# Any unknown ID falls back to "status_{id}" so the loader can still upsert.
_STATUS_MAP: dict[int, str] = {
    0: "unknown",
    1: "open",
    2: "completed",
    3: "on_hold",
    4: "in_progress",
    5: "cancelled",
}


async def _status_resolver(limble_status_id: int) -> str:
    return _STATUS_MAP.get(limble_status_id, f"status_{limble_status_id}")


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
    )

    # ── 1. Load and parse JSON ────────────────────────────────────────────────
    if not _SAMPLE_FILE.exists():
        logger.error("Sample file not found: %s", _SAMPLE_FILE)
        sys.exit(1)

    logger.info("Reading %s", _SAMPLE_FILE)
    with _SAMPLE_FILE.open() as fh:
        raw_list = json.load(fh)

    if not isinstance(raw_list, list):
        logger.error("Expected a JSON array at top level, got %s", type(raw_list).__name__)
        sys.exit(1)

    logger.info("Loaded %d raw objects from sample file", len(raw_list))

    # ── 2. Parse + normalize — collect valid tasks, count skipped ─────────────
    valid: list[NormalizedTask] = []
    skipped_parse = 0
    skipped_template = 0

    for raw in raw_list:
        try:
            limble_task = LimbleTask.model_validate(raw)
        except Exception as exc:
            logger.warning("Parse error (taskID=%s): %s — skipping", raw.get("taskID"), exc)
            skipped_parse += 1
            continue

        normalized = normalize_task(limble_task)
        if normalized is None:
            skipped_template += 1
        else:
            valid.append(normalized)

    logger.info(
        "%d valid tasks | %d templates skipped | %d parse errors",
        len(valid), skipped_template, skipped_parse,
    )

    if not valid:
        logger.error("No valid tasks to process — check sample file contents")
        sys.exit(1)

    # ── 3. Upsert facility row ────────────────────────────────────────────────
    async with get_connection() as conn:
        await conn.execute(
            """
            INSERT INTO facilities (facility_id, facility_name)
            VALUES ($1, $2)
            ON CONFLICT (facility_id)
                DO UPDATE SET facility_name = EXCLUDED.facility_name
            """,
            _FACILITY_ID,
            _FACILITY_NAME,
        )
    logger.info("Facility %d (%r) upserted", _FACILITY_ID, _FACILITY_NAME)

    # ── 4. Enrich all tasks concurrently ──────────────────────────────────────
    total = len(valid)
    completed = 0
    sem = asyncio.Semaphore(settings.embed_concurrency)

    async def process_one(task: NormalizedTask) -> dict:
        nonlocal completed
        async with sem:
            result = await enrich_task(task, [], _status_resolver)
        completed += 1
        if completed % 10 == 0 or completed == total:
            logger.info("Progress: %d/%d tasks complete", completed, total)
        return result

    raw_results = await asyncio.gather(
        *(process_one(t) for t in valid),
        return_exceptions=True,
    )

    # ── 5. Report outcomes ────────────────────────────────────────────────────
    successes = sum(1 for r in raw_results if isinstance(r, dict))
    failures = [r for r in raw_results if isinstance(r, BaseException)]
    for exc in failures:
        logger.error("Task failed: %s", exc, exc_info=exc)

    logger.info(
        "Enrichment complete — %d succeeded, %d failed (total %d)",
        successes, len(failures), total,
    )

    # ── 6. QA checks ─────────────────────────────────────────────────────────
    await qa.run_qa_checks(_FACILITY_ID)

    # ── 7. Cleanup ────────────────────────────────────────────────────────────
    await close_pool()


if __name__ == "__main__":
    asyncio.run(main())
