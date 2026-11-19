from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

# 先 strip 再校验长度:纯空白标题不再得到 201 + 空标题
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]


class SessionCreate(BaseModel):
    title: Title
    scheduled_at: datetime | None = None


class SessionPatch(BaseModel):
    title: Title | None = None
    status: Literal["open", "closed"] | None = None


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    code: str
    status: str
    scheduled_at: datetime | None
    created_at: datetime
    roster_size: int = 0  # 应到人数:创建时刻的活跃成员数,创建后固定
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
