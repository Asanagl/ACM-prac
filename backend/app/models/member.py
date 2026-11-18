from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Member(Base):
    """成员。学号(student_no)= 全局唯一身份锚点(自然键,DB 级 UNIQUE)。

    软删:is_active=False,保留历史与后续外键引用;
    同学号重新导入 = 同一人 → 更新姓名/班级并复活(CLAUDE.md 决策 7/9)。
    """

    __tablename__ = "members"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_no: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    class_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
