from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Checkin(Base):
    """签到记录。并发不丢不重的根基 = UniqueConstraint(session_id, member_id):

    写入路径只用 INSERT ... ON CONFLICT DO NOTHING(见 checkin_service),
    数据库约束是唯一事实来源,不依赖应用层锁。

    student_no/name 为冗余快照:成员被软删或(未来)硬删后,历史与排行不丢
    (member_id ON DELETE SET NULL 保引用弹性)。
    """

    __tablename__ = "checkins"
    __table_args__ = (
        UniqueConstraint("session_id", "member_id", name="uq_checkin_session_member"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    member_id: Mapped[int | None] = mapped_column(
        ForeignKey("members.id", ondelete="SET NULL"), nullable=True, index=True
    )
    student_no: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
