"""
Normalizer: raw Limble task → NormalizedTask.

Returns None for templates. Applies all documented transformation rules so
the loader never has to think about raw Limble quirks.
"""
import logging
from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel

from src.limble.models import LimbleTask
from src.pipeline.text_utils import strip_html

logger = logging.getLogger(__name__)

# Known Limble priorityID → priority name in our priorities table.
# 51253 is the Limble default/no-priority ID. Unknown IDs default to "none".
_LIMBLE_PRIORITY_MAP: dict[int, str] = {
    51253: "none",
}


class NormalizedTask(BaseModel):
    """
    Cleaned task ready for the loader. FK IDs (status_id, priority_id) are
    NOT resolved here — the loader does those DB lookups. Instead we carry
    the name/raw-ID so the loader can upsert without extra API calls.
    """

    work_order_id: int
    facility_id: int
    asset_id: Optional[int]

    task_name: Optional[str]
    task_type: Optional[int]

    created_at: Optional[datetime]
    completed_at: Optional[datetime]

    description: Optional[str]           # HTML-stripped
    completion_notes: Optional[str]      # HTML-stripped
    requestor_name: Optional[str]
    requestor_description: Optional[str] # HTML-stripped

    # Kept for document_builder; not stored in work_orders table
    request_title: Optional[str]

    # Loader uses this to upsert the status row and get a status_id FK
    limble_status_id: int

    # Resolved from priorityID; loader looks up the priority_id PK by this name
    priority_name: str
    # Raw Limble priorityID — loader stores it if it has to insert a new priority row
    limble_priority_id: int


# ── Helpers ──────────────────────────────────────────────────────────────────

def _unix_to_utc(value: int | None) -> Optional[datetime]:
    """0 or None → None. Non-zero int → UTC-aware datetime."""
    if not value:
        return None
    return datetime.fromtimestamp(value, tz=timezone.utc)


def _normalize_type(value: int | str | None) -> Optional[int]:
    """int → keep as-is. Any string (including 'Unknown') → None."""
    if isinstance(value, int):
        return value
    return None


def _normalize_geo(value: str | None) -> Optional[str]:
    """None or the string 'null' → None. Actual GeoJSON string → pass through."""
    if value is None or value == "null":
        return None
    return value


def _zero_to_none(value: int) -> Optional[int]:
    return None if value == 0 else value


def _resolve_priority(limble_priority_id: int) -> str:
    return _LIMBLE_PRIORITY_MAP.get(limble_priority_id, "none")


# ── Public entry point ────────────────────────────────────────────────────────

def normalize_task(task: LimbleTask) -> Optional[NormalizedTask]:
    """
    Returns None if the task is a template (must be skipped by the caller).
    Otherwise returns a fully normalized NormalizedTask.
    """
    if task.template:
        logger.debug("Skipping template task %d", task.taskID)
        return None

    return NormalizedTask(
        work_order_id=task.taskID,
        facility_id=task.locationID,
        asset_id=_zero_to_none(task.assetID),
        task_name=task.name,
        task_type=_normalize_type(task.type),
        created_at=_unix_to_utc(task.createdDate),
        completed_at=_unix_to_utc(task.dateCompleted),
        description=strip_html(task.description),
        completion_notes=strip_html(task.completionNotes),
        requestor_name=task.requestorName,
        requestor_description=strip_html(task.requestorDescription),
        request_title=task.requestTitle,
        limble_status_id=task.statusID,
        priority_name=_resolve_priority(task.priorityID),
        limble_priority_id=task.priorityID,
    )
