from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SessionCreate(BaseModel):
    title: str = Field(min_length=1, max_length=128)
    scheduled_at: datetime | None = None


class SessionPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=128)
    status: Literal["open", "closed"] | None = None


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    code: str
    status: str
    scheduled_at: datetime | None
    created_at: datetime
    checkin_count: int = 0


class SessionPage(BaseModel):
    items: list[SessionOut]
    total: int
    page: int
    size: int


class CheckinOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    student_no: str
    name: str
    created_at: datetime


class CheckinPage(BaseModel):
    items: list[CheckinOut]
    total: int
    page: int
    size: int
