from sqlalchemy import text

from app.db.session import get_engine


def test_database_reachable() -> None:
    """dev PostgreSQL(compose → 127.0.0.1:5433)必须可达;先 make dev-up。"""
    with get_engine().connect() as conn:
        assert conn.execute(text("SELECT 1")).scalar() == 1
