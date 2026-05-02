"""
Scoped loader: ingests all tasks for a single facility filtered by asset type.

Intended as a one-shot run (RUN_MODE=scoped) to seed the DB from Limble
for the target facility before the API goes live.

Concurrency model (two independent layers):
  - scoped_loader Semaphore(embed_concurrency * 2): gates how many tasks are
    in-flight at once (Limble instruction fetches + full enrich pipeline).
    Sized at 2× so instruction fetches are not starved waiting for embedding
    slots — Limble calls are cheap; OpenAI calls are the real bottleneck.
  - Embedder internal Semaphore(embed_concurrency): gates concurrent OpenAI
    embedding API calls specifically. Lives inside the Embedder so it is
    honoured even if enrich_task is called from other code paths.
  The outer sem controls Limble throughput; the inner sem controls OpenAI
  throughput. They are deliberately sized differently.
"""
import asyncio
import logging

from shared.config import settings
from shared.db import get_connection
from src.limble.client import LimbleClient
from src.pipeline import qa
from src.pipeline.enricher import enrich_task
from src.pipeline.normalizer import NormalizedTask, normalize_task

logger = logging.getLogger(__name__)


async def run() -> None:
    settings.require_limble()

    raw_fid = settings.scoped_facility_id
    if not raw_fid or not raw_fid.strip().isdigit():
        raise RuntimeError(
            f"SCOPED_FACILITY_ID must be a numeric Limble location ID, got: {raw_fid!r}"
        )
    facility_id = int(raw_fid)

    async with LimbleClient() as client:

        # ── 1. Resolve facility → upsert with real name ───────────────────────
        facility_name = await _upsert_facility(client, facility_id)

        # ── 2. Load HVAC assets → upsert → collect IDs ───────────────────────
        asset_ids = await _upsert_assets(client, facility_id)
        logger.info(
            "Found %d %s asset(s) for facility %d (%s)",
            len(asset_ids), settings.scoped_asset_type, facility_id, facility_name,
        )

        # ── 3. Build status resolver (in-memory cache + Limble API on miss) ───
        _status_cache: dict[int, str] = {}

        async def status_resolver(limble_status_id: int) -> str:
            if limble_status_id not in _status_cache:
                _status_cache[limble_status_id] = await client.get_status(limble_status_id)
            return _status_cache[limble_status_id]

        # ── 4. Collect all non-template tasks ─────────────────────────────────
        tasks_to_process: list[tuple[NormalizedTask, int]] = []
        async for limble_task in client.list_tasks(facility_id, asset_ids):
            normalized = normalize_task(limble_task)
            if normalized is not None:
                tasks_to_process.append((normalized, limble_task.taskID))

        total = len(tasks_to_process)
        logger.info("Collected %d tasks to process (templates excluded)", total)

        if not tasks_to_process:
            logger.warning(
                "No tasks found — verify SCOPED_FACILITY_ID=%d and SCOPED_ASSET_TYPE=%s",
                facility_id, settings.scoped_asset_type,
            )
            return

        # ── 5. Process concurrently ───────────────────────────────────────────
        sem = asyncio.Semaphore(settings.embed_concurrency * 2)
        completed = 0

        async def process_one(normalized: NormalizedTask, task_id: int) -> dict:
            nonlocal completed
            async with sem:
                raw_instructions = await client.get_task_instructions(task_id)
                result = await enrich_task(normalized, raw_instructions, status_resolver)
            completed += 1
            if completed % 10 == 0 or completed == total:
                logger.info("Progress: %d/%d tasks complete", completed, total)
            return result

        raw_results = await asyncio.gather(
            *(process_one(norm, tid) for norm, tid in tasks_to_process),
            return_exceptions=True,
        )

    # ── 6. Report failures ────────────────────────────────────────────────────
    successes = sum(1 for r in raw_results if isinstance(r, dict))
    failures = [r for r in raw_results if isinstance(r, BaseException)]
    for exc in failures:
        logger.error("Task failed: %s", exc, exc_info=exc)

    logger.info(
        "Load complete — %d succeeded, %d failed (total %d)",
        successes, len(failures), total,
    )

    # ── 7. Post-run QA ────────────────────────────────────────────────────────
    await qa.run_qa_checks(facility_id)


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _upsert_facility(client: LimbleClient, facility_id: int) -> str:
    """Find the location in Limble, upsert the facilities row, return its name."""
    async for location in client.list_locations():
        loc_id = location.get("locationID") or location.get("id")
        if loc_id != facility_id:
            continue

        name: str = (
            location.get("name")
            or location.get("locationName")
            or f"Facility {facility_id}"
        )
        async with get_connection() as conn:
            await conn.execute(
                """
                INSERT INTO facilities (facility_id, facility_name)
                VALUES ($1, $2)
                ON CONFLICT (facility_id)
                    DO UPDATE SET facility_name = EXCLUDED.facility_name
                """,
                facility_id,
                name,
            )
        logger.info("Facility resolved: %r (id=%d)", name, facility_id)
        return name

    raise RuntimeError(
        f"Location {facility_id} not found in Limble — verify SCOPED_FACILITY_ID"
    )


async def _upsert_assets(client: LimbleClient, facility_id: int) -> list[int]:
    """Fetch assets, filter by SCOPED_ASSET_TYPE, upsert rows, return IDs."""
    target = (settings.scoped_asset_type or "HVAC").lower()
    asset_ids: list[int] = []

    async with get_connection() as conn:
        async for raw in client.list_assets(facility_id):
            raw_type = str(raw.get("type") or raw.get("assetType") or "").lower()
            if target not in raw_type:
                continue

            asset_id = raw.get("assetID") or raw.get("id")
            if not asset_id:
                logger.warning("Asset skipped — no ID field found. Keys: %s", list(raw.keys()))
                continue

            asset_name = raw.get("name") or raw.get("assetName")
            asset_type = raw.get("type") or raw.get("assetType")

            await conn.execute(
                """
                INSERT INTO assets (asset_id, facility_id, asset_name, asset_type)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (asset_id) DO UPDATE SET
                    asset_name = EXCLUDED.asset_name,
                    asset_type = EXCLUDED.asset_type
                """,
                asset_id,
                facility_id,
                asset_name,
                asset_type,
            )
            asset_ids.append(asset_id)

    return asset_ids
