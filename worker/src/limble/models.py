"""
Raw Pydantic models for Limble API v2 responses.
These mirror the wire format exactly — no normalization happens here.
Zero values that are semantically null (assetID=0, etc.) are preserved as-is.
"""
from typing import Any, Optional, Union

from pydantic import BaseModel, ConfigDict


class TaskMeta(BaseModel):
    """URL templates returned in the task meta envelope."""

    model_config = ConfigDict(extra="allow")

    invoices: Optional[str] = None
    labor: Optional[str] = None
    partsUsage: Optional[str] = None
    instructions: Optional[str] = None
    status: Optional[str] = None


class LimbleTask(BaseModel):
    """
    All 46 fields returned by GET /v2/tasks/.
    Field names match the API exactly (camelCase) so the normalizer can map
    them by name without an alias layer.
    """

    model_config = ConfigDict(extra="allow")

    meta: Optional[TaskMeta] = None

    taskID: int
    name: Optional[str] = None

    # 0 = unassigned / no team — normalizer converts to None
    userID: int = 0
    teamID: int = 0

    locationID: int

    # template=True tasks must be filtered before any further processing
    template: bool = False

    # Unix timestamps — 0 means absent; normalizer converts to UTC datetime
    createdDate: int = 0
    startDate: int = 0
    scheduledStart: Optional[int] = None
    scheduledEnd: Optional[int] = None
    due: int = 0
    dateCompleted: int = 0
    lastEdited: int = 0

    lastEditedByUser: int = 0
    # 0 = not yet completed
    completedByUser: int = 0

    # 0 = no linked asset
    assetID: int = 0

    completedUserWage: float = 0.0
    priority: int = 0          # always 0 in observed data — ignored by normalizer
    estimatedTime: int = 0     # minutes
    priorityID: int = 0        # 51253 = default/none
    downtime: int = 0          # minutes

    # Text fields — may contain HTML; normalizer strips tags
    description: Optional[str] = None
    completionNotes: Optional[str] = None
    requestorDescription: Optional[str] = None

    # Work request fields
    requestorName: Optional[str] = None
    requestorEmail: Optional[str] = None
    requestorPhone: Optional[str] = None
    requestTitle: Optional[str] = None

    # Custom request fields — often empty strings
    requestField1: Optional[str] = None
    requestField2: Optional[str] = None
    requestField3: Optional[str] = None
    requestDropdown1: Optional[str] = None
    requestDropdown2: Optional[str] = None
    requestDropdown3: Optional[str] = None

    # Always null in observed data
    meta1: Optional[Any] = None
    meta2: Optional[Any] = None
    meta3: Optional[Any] = None

    statusID: int = 0          # 0 only on templates; real tasks have statusID > 0

    # Three possible values: None (JSON null) | "null" (string) | GeoJSON string
    geoLocation: Optional[str] = None

    # CAN be int (1=PM, 2=WO/Request, 4/5/6=unknown) or string "Unknown"
    type: Optional[Union[int, str]] = None

    associatedTaskID: int = 0

    customTags: list[str] = []

    # 0 = template/unset, 1 = real task
    status: int = 0

    poIDs: list = []
    image: list = []
