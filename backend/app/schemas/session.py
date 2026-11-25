from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

# 先 strip 再校验长度:纯空白标题不再得到 201 + 空标题
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]


# 应到人数:strict 拒绝 true/1.5/"3";上限为 PG int4,超出会在入库时 500(同 PgId 的防护思路)
RosterSize = Annotated[int, Field(ge=0, le=2_147_483_647, strict=True)]


class SessionCreate(BaseModel):
    title: Title
    scheduled_at: datetime | None = None
    # 不传 → 取创建时刻的活跃成员数(既有行为)。显式传入(含 0)则覆盖。
    roster_size: RosterSize | None = None


class SessionPatch(BaseModel):
    """PATCH 语义:字段【未出现】= 不改。

    roster_size 显式传 null 会被拒绝(422):它不是"清除"。0 是合法值(声明"应到 0"),
    服务层必须用 `is not None` 判断而不是真值判断,否则 0 会被当成"没传"。
    """

    title: Title | None = None
    status: Literal["open", "closed"] | None = None
    roster_size: RosterSize | None = None

    @model_validator(mode="after")
    def _reject_explicit_null_roster(self) -> "SessionPatch":
        # None 既是默认值也是显式 null 的结果,靠 model_fields_set 区分「没传」与「传了 null」
        if "roster_size" in self.model_fields_set and self.roster_size is None:
            raise ValueError("roster_size 不能为 null(不传表示不修改)")
        return self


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
    # ---- 签到端信息(issue #15):仅管理端返回;全部是客户端自报/可伪造的线索 ----
    ip: str | None = None
    user_agent: str | None = None
    os: str | None = None
    browser: str | None = None
    device_id: str | None = None
    geo_lat: float | None = None
    geo_lng: float | None = None
    geo_accuracy_m: int | None = None
    geo_status: str | None = None
    # 同一场次内,与本行使用同一 device_id / 同一 ip 的【不同学号】数(含本人);无该信息时为 None
    shared_device_count: int | None = None
    shared_ip_count: int | None = None


class ClientInfoClearOut(BaseModel):
    cleared: int


class CheckinPage(BaseModel):
    items: list[CheckinOut]
    total: int
    page: int
    size: int
