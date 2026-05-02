"""
Loader: writes a NormalizedTask to the database in a single transaction.

Status resolution is injected as a callable so the loader stays testable
without an HTTP client. The caller (scoped_loader) provides a closure that
wraps the Limble client.

    async def resolve_status(limble_status_id: int) -> str:
        ...  # call GET /v2/statuses/?statuses={id}, return name string

    work_order_id = await load_task(conn, task, resolve_status, facility_name)
"""
import logging
from typing import Awaitable, Callable

import asyncpg

from src.pipeline.normalizer import NormalizedTask

logger = logging.getLogger(__name__)

StatusResolver = Callable[[int], Awaitable[str]]


async def load_task(
    conn: asyncpg.Connection,
    task: NormalizedTask,
    status_resolver: StatusResolver,
    facility_name: str = "",
) -> int:
    """
    Upserts all rows for one work order and records the ingestion timestamp.
    Returns work_order_id on success; raises on any DB or resolution failure.
    """
    async with conn.transaction():

        # ── 1. Facility ───────────────────────────────────────────────────────
        await conn.execute(
            """
            INSERT INTO facilities (facility_id, facility_name)
            VALUES ($1, $2)
            ON CONFLICT (facility_id) DO NOTHING
            """,
            task.facility_id,
            facility_name,
        )

        # ── 2. Asset (placeholder row if not yet inserted by scoped_loader) ───
        if task.asset_id is not None:
            await conn.execute(
                """
                INSERT INTO assets (asset_id, facility_id, asset_name, asset_type)
                VALUES ($1, $2, NULL, NULL)
                ON CONFLICT (asset_id) DO NOTHING
                """,
                task.asset_id,
                task.facility_id,
            )

        # ── 3. Status — resolve name via injected resolver, then upsert ───────
        status_id: int | None = None
        if task.limble_status_id != 0:
            status_name = await status_resolver(task.limble_status_id)
            status_id = await conn.fetchval(
                """
                INSERT INTO statuses (name, limble_status_id)
                VALUES ($1, $2)
                ON CONFLICT (name)
                    DO UPDATE SET limble_status_id =
                        COALESCE(statuses.limble_status_id, EXCLUDED.limble_status_id)
                RETURNING status_id
                """,
                status_name,
                task.limble_status_id,
            )
        else:
            logger.warning(
                "work_order_id=%d has statusID=0 but template=False — assigning 'unknown'",
                task.work_order_id,
            )
            status_id = await conn.fetchval(
                """
                INSERT INTO statuses (name)
                VALUES ('unknown')
                ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name
                RETURNING status_id
                """,
            )

        # ── 4. Priority — seed data covers known names; insert if novel ────────
        priority_id: int | None = await conn.fetchval(
            "SELECT priority_id FROM priorities WHERE name = $1",
            task.priority_name,
        )
        if priority_id is None:
            logger.warning(
                "Unknown priority name %r (limble_priority_id=%d) — inserting",
                task.priority_name,
                task.limble_priority_id,
            )
            priority_id = await conn.fetchval(
                """
                INSERT INTO priorities (name, limble_priority_id)
                VALUES ($1, $2)
                ON CONFLICT (name)
                    DO UPDATE SET limble_priority_id =
                        COALESCE(priorities.limble_priority_id, EXCLUDED.limble_priority_id)
                RETURNING priority_id
                """,
                task.priority_name,
                task.limble_priority_id,
            )

        # ── 5. Work order ─────────────────────────────────────────────────────
        await conn.execute(
            """
            INSERT INTO work_orders (
                work_order_id, facility_id, asset_id, category_id,
                status_id, priority_id,
                task_name, task_type,
                created_at, completed_at,
                description, completion_notes,
                requestor_name, requestor_description
            ) VALUES (
                $1, $2, $3, $4,
                $5, $6,
                $7, $8,
                $9, $10,
                $11, $12,
                $13, $14
            )
            ON CONFLICT (work_order_id) DO UPDATE SET
                facility_id          = EXCLUDED.facility_id,
                asset_id             = EXCLUDED.asset_id,
                category_id          = EXCLUDED.category_id,
                status_id            = EXCLUDED.status_id,
                priority_id          = EXCLUDED.priority_id,
                task_name            = EXCLUDED.task_name,
                task_type            = EXCLUDED.task_type,
                created_at           = EXCLUDED.created_at,
                completed_at         = EXCLUDED.completed_at,
                description          = EXCLUDED.description,
                completion_notes     = EXCLUDED.completion_notes,
                requestor_name       = EXCLUDED.requestor_name,
                requestor_description = EXCLUDED.requestor_description
            """,
            task.work_order_id,
            task.facility_id,
            task.asset_id,
            None,  # category_id — future enhancement
            status_id,
            priority_id,
            task.task_name,
            task.task_type,
            task.created_at,
            task.completed_at,
            task.description,
            task.completion_notes,
            task.requestor_name,
            task.requestor_description,
        )

        # ── 6. Ingestion log ──────────────────────────────────────────────────
        await conn.execute(
            """
            INSERT INTO ingestion_log (work_order_id, last_ingested_at)
            VALUES ($1, NOW())
            ON CONFLICT (work_order_id)
                DO UPDATE SET last_ingested_at = NOW()
            """,
            task.work_order_id,
        )

    logger.debug("Loaded work_order_id=%d", task.work_order_id)
    return task.work_order_id
