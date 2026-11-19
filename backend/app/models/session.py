from datetime import datetime

from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Session(Base):
    """训练/比赛场次。code 为对外签到码(8 位大写字母数字,secrets 生成,DB 级 UNIQUE)。

    status 仅两态:open(可签到)/ closed(拒签 409)。
    """

    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    code: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="open")
    # 应到人数 = 场次【创建时刻】的活跃成员数,创建后不再变动。
    # 签到率 = 签到数 / roster_size。若分母用"今天的活跃成员数",软删已签到成员后历史场次
    # 签到率会超过 100%(实测 5/2=250%),事后新增成员又会把历史场次稀释;固化后历史场次可复现。
    roster_size: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
