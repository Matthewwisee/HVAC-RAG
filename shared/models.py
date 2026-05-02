from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict


class Facility(BaseModel):
    facility_id: int
    facility_name: str


class Asset(BaseModel):
    asset_id: int
    facility_id: int
    asset_name: Optional[str] = None
    asset_type: Optional[str] = None


class WorkOrder(BaseModel):
    work_order_id: int
    facility_id: int
    asset_id: Optional[int] = None
    category_id: Optional[int] = None
    status_id: Optional[int] = None
    priority_id: Optional[int] = None
    task_name: Optional[str] = None
    task_type: Optional[int] = None
    created_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    description: Optional[str] = None
    completion_notes: Optional[str] = None
    requestor_name: Optional[str] = None
    requestor_description: Optional[str] = None


class WorkOrderNote(BaseModel):
    note_id: int
    work_order_id: int
    note_text: str
    created_at: datetime


class DocumentChunk(BaseModel):
    # embedding is a pgvector type; asyncpg returns it as a numpy array after
    # codec registration, so we allow arbitrary types here.
    model_config = ConfigDict(arbitrary_types_allowed=True)

    chunk_id: int
    work_order_id: int
    chunk_index: int
    chunk_text: str
    embedding: Optional[Any] = None
    source_type: str
    source_note_id: Optional[int] = None
    created_at: datetime


class IngestionLog(BaseModel):
    work_order_id: int
    last_ingested_at: datetime
    webhook_event_type: Optional[str] = None
