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
    # 应到人数:管理员可修正的【声明值】,默认取场次创建时刻的活跃成员数。
    # 签到率 = 签到数 / roster_size。默认值不能保证正确 —— 签到要求学号是活跃成员,所以签到总发生在
    # 名册导入之后:"先建场次、再导入新生名册"时创建那一刻的名册是空的/偏小的;CSV 导入也从不停用
    # 名单外成员,毕业者不手动删就会让分母偏大。因此必须允许修正(PATCH /api/sessions/{id})。
    # 不用"今天的活跃成员数"做实时分母,是因为软删已签到成员后历史场次会超过 100%(实测 5/2=250%)。
    roster_size: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
