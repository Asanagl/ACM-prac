from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """所有 ORM 模型的基类;Alembic autogenerate 以 Base.metadata 为准。

    后续 Phase 的模型(members/sessions/checkins/draws/draw_results)都从这里继承,
    并在 alembic/env.py 中通过导入本模块的 metadata 感知。
    """
