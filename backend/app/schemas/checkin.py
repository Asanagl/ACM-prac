from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class PublicSessionOut(BaseModel):
    """公开场次查询:只回显最小信息(防枚举,CLAUDE.md 决策 10)。"""

    title: str
    status: str


class CheckinRequest(BaseModel):
    code: str = Field(min_length=4, max_length=16)
    student_no: str = Field(min_length=1, max_length=32)


class CheckinResponse(BaseModel):
    status: Literal["ok", "duplicate"]
    checked_in_at: datetime
    session_title: str
