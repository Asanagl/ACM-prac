from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Draw(Base):
    """一次抽签。seed + algorithm + pool_snapshot 构成完整证据链,第三方可独立复现结果。

    pool_snapshot 是抽签【那一刻】的签到池(按学号升序的 [{student_no, name}, ...]),
    之后有人补签、成员被改名/软删,都不影响这条历史记录。
    """

    __tablename__ = "draws"

    id: Mapped[int] = mapped_column(primary_key=True)
    # RESTRICT 而非 CASCADE(维护者决策,Phase 4 审阅 F1):有抽签记录的场次不可删除。
    # 抽签的公平性靠"证据可复查"支撑,若删场次能级联抹掉证据,管理员就能"抽到满意为止、
    # 不满意就删场次",既拦不住也审计不到。必须落在数据库约束而非服务层检查:
    # 检查与删除之间另一请求可能恰好抽了一次签 → 被级联抹掉;约束能挡住所有写入路径。
    session_id: Mapped[int] = mapped_column(
        ForeignKey("sessions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    n: Mapped[int] = mapped_column(Integer, nullable=False)
    seed: Mapped[str] = mapped_column(String(64), nullable=False)
    algorithm: Mapped[str] = mapped_column(String(32), nullable=False)
    pool_size: Mapped[int] = mapped_column(Integer, nullable=False)
    pool_snapshot: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DrawResult(Base):
    """抽中名单。student_no/name 为快照(CLAUDE.md 决策 9);position 从 1 开始,即摘要排名。"""

    __tablename__ = "draw_results"
    __table_args__ = (UniqueConstraint("draw_id", "position", name="uq_draw_result_position"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    draw_id: Mapped[int] = mapped_column(
        ForeignKey("draws.id", ondelete="CASCADE"), nullable=False, index=True
    )
    member_id: Mapped[int | None] = mapped_column(
        ForeignKey("members.id", ondelete="SET NULL"), nullable=True
    )
    student_no: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
