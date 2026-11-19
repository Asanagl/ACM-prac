from datetime import datetime

from pydantic import BaseModel


class LeaderboardRow(BaseModel):
    rank: int  # 位置序号(1..N),并列者按学号升序依次排开,不做并列名次
    student_no: str
    name: str  # 该学号最近一次签到时的姓名快照
    count: int


class SessionRateRow(BaseModel):
    session_id: int
    title: str
    scheduled_at: datetime | None
    created_at: datetime
    checked_in: int
    roster_size: int  # 应到人数:场次创建时刻的活跃成员数,创建后固定
    # 签到率 = checked_in / roster_size。roster_size == 0 时为 None(而非除零或 0%)。
    # 不截断到 1.0:创建后新增成员并签到可使分子大于分母,如实暴露而不掩盖数据异常。
    rate: float | None
