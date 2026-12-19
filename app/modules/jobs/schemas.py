from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.jobs.enums import JobStatus


class JobCreate(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    user_id: int
    type_id: int
    status_id: JobStatus = JobStatus.PENDING
    meta: dict[str, Any] = Field(default_factory=dict)


class JobUpdate(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    status_id: JobStatus | None = None
    meta: dict[str, Any] | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


class JobResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True, from_attributes=True)

    external_id: UUID
    type_id: int
    status_id: JobStatus
    meta: dict[str, Any]
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
