"""
QA checks run after a scoped load to verify data coverage and integrity.
All checks query the DB directly; no Limble API calls are made.
"""
import logging

from shared.db import get_connection

logger = logging.getLogger(__name__)

_ICON = {"pass": "✓", "fail": "✗", "warn": "!"}


async def run_qa_checks(expected_facility_id: int) -> dict[str, dict]:
    """
    Run all checks and return a dict of {check_name: {status, detail}}.
    Also prints a formatted summary table.
    Status values: "pass" | "fail" | "warn"
    """
    results: dict[str, dict] = {}

    async with get_connection() as conn:

        # a) work_orders count > 0
        wo_count: int = await conn.fetchval(
            "SELECT COUNT(*) FROM work_orders WHERE facility_id = $1",
            expected_facility_id,
        )
        results["work_orders_loaded"] = {
            "status": "pass" if wo_count > 0 else "fail",
            "detail": f"{wo_count} work order(s) loaded",
        }

        # b) No work_orders with status_id IS NULL
        null_status: int = await conn.fetchval(
            """
            SELECT COUNT(*)
            FROM work_orders
            WHERE facility_id = $1
              AND status_id IS NULL
            """,
            expected_facility_id,
        )
        results["no_null_status"] = {
            "status": "pass" if null_status == 0 else "fail",
            "detail": f"{null_status} row(s) with NULL status_id",
        }

        # c) No document_chunks rows with embedding IS NULL
        null_embed: int = await conn.fetchval(
            """
            SELECT COUNT(*)
            FROM document_chunks dc
            JOIN work_orders wo ON dc.work_order_id = wo.work_order_id
            WHERE wo.facility_id = $1
              AND dc.embedding IS NULL
            """,
            expected_facility_id,
        )
        results["no_null_embeddings"] = {
            "status": "pass" if null_embed == 0 else "fail",
            "detail": f"{null_embed} chunk(s) missing embedding",
        }

        # d) Every work_order has >= 1 document_chunk (warn — short tasks can legitimately have zero)
        wo_no_chunks: int = await conn.fetchval(
            """
            SELECT COUNT(*)
            FROM work_orders wo
            WHERE wo.facility_id = $1
              AND NOT EXISTS (
                  SELECT 1
                  FROM document_chunks dc
                  WHERE dc.work_order_id = wo.work_order_id
              )
            """,
            expected_facility_id,
        )
        results["all_wo_have_chunks"] = {
            "status": "warn" if wo_no_chunks > 0 else "pass",
            "detail": f"{wo_no_chunks} work order(s) have zero chunks",
        }

        # e) ingestion_log row count matches work_orders count
        log_count: int = await conn.fetchval(
            """
            SELECT COUNT(*)
            FROM ingestion_log il
            JOIN work_orders wo ON il.work_order_id = wo.work_order_id
            WHERE wo.facility_id = $1
            """,
            expected_facility_id,
        )
        results["ingestion_log_coverage"] = {
            "status": "pass" if log_count == wo_count else "fail",
            "detail": f"{log_count}/{wo_count} work orders in ingestion_log",
        }

    _print_summary(results)
    return results


def _print_summary(results: dict[str, dict]) -> None:
    width = 62
    print("\n" + "─" * width)
    print("  QA Check Results")
    print("─" * width)

    for name, outcome in results.items():
        icon = _ICON.get(outcome["status"], "?")
        label = f"{icon} {name}"
        detail = outcome.get("detail", "")
        print(f"  {label:<40}  {detail}")

    statuses = [r["status"] for r in results.values()]
    overall = "FAIL" if "fail" in statuses else ("WARN" if "warn" in statuses else "PASS")

    print("─" * width)
    print(f"  Overall: {overall}")
    print("─" * width + "\n")
