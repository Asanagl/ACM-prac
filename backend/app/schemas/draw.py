from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class DrawRequest(BaseModel):
    """抽签请求。刻意只有 n:seed 只能由服务端生成,禁止客户端传入(extra=forbid 直接 422)。"""

    model_config = ConfigDict(extra="forbid")

    n: int = Field(ge=1, le=10_000, strict=True)


class DrawWinner(BaseModel):
    position: int
    student_no: str
    name: str


class DrawOut(BaseModel):
    """抽签结果(创建时返回)。"""

    draw_id: int
    session_id: int
    n: int
    seed: str
    algorithm: str
    pool_size: int
    created_at: datetime
    results: list[DrawWinner]


class DrawDetail(DrawOut):
    """复查视图:在 DrawOut 基础上附带当时的完整池快照,第三方据此可独立复现。"""

    pool_snapshot: list[dict[str, Any]]


class DrawSummary(BaseModel):
    """历史列表项(不含池快照,避免列表过大)。"""

    draw_id: int
    n: int
    pool_size: int
    algorithm: str
    created_at: datetime
    results: list[DrawWinner]


class DrawPage(BaseModel):
    items: list[DrawSummary]
    total: int
    page: int
    size: int
