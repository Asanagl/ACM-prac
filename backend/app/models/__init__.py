"""模型注册入口:alembic/env.py 导入本模块以感知全部表结构。

每个 Phase 新增模型必须在此导入,否则 autogenerate 会把该表判为"多余"而生成 drop 迁移。
"""

from app.models.checkin import Checkin
from app.models.draw import Draw, DrawResult
from app.models.member import Member
from app.models.session import Session

__all__ = ["Checkin", "Draw", "DrawResult", "Member", "Session"]
