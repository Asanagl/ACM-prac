import os

# 测试配置必须在导入 app 之前生效;测试固定使用独立测试库/独立 Redis db,永不触碰 dev 数据
os.environ["DATABASE_URL"] = "postgresql+psycopg://acm:acm_dev_only@127.0.0.1:5433/acm_test"
os.environ["REDIS_URL"] = "redis://127.0.0.1:6379/15"
# 常规用例默认放宽限流(同 IP 的密集测试会互相干扰);限流专项用例用 monkeypatch 单独收紧
os.environ["CHECKIN_RATE_LIMIT"] = "1000"
os.environ["LOGIN_RATE_LIMIT"] = "1000"
os.environ.setdefault("JWT_SECRET", "test-jwt-secret-0123456789abcdef")
os.environ.setdefault("ADMIN_PASSWORD", "test-admin-password")

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from app.core.redis import get_redis  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import get_engine  # noqa: E402
from app.main import create_app  # noqa: E402

TEST_DB_URL = os.environ["DATABASE_URL"]


@pytest.fixture(scope="session", autouse=True)
def _prepare_test_database():
    """幂等创建 acm_test 测试库,并用 Alembic 建 schema(顺带验证迁移链可用)。"""
    server_engine = create_engine(
        TEST_DB_URL.rsplit("/", 1)[0] + "/postgres", isolation_level="AUTOCOMMIT"
    )
    with server_engine.connect() as conn:
        exists = conn.execute(text("SELECT 1 FROM pg_database WHERE datname = 'acm_test'")).scalar()
        if not exists:
            conn.execute(text("CREATE DATABASE acm_test"))
    server_engine.dispose()

    cfg = Config("alembic.ini")  # 需在 backend/ 目录下运行(make test 已保证)
    command.upgrade(cfg, "head")
    yield


@pytest.fixture(autouse=True)
def _clean_redis():
    """每个用例开始前清空测试 Redis db(限流窗口/签到码缓存),保证用例隔离。"""
    get_redis().flushdb()
    yield


@pytest.fixture(autouse=True)
def _clean_tables():
    """每个测试结束后清空全部表(CASCADE + 重置自增),保证用例间隔离。"""
    yield
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    if tables:
        with get_engine().begin() as conn:
            # 表名来自本项目模型的 metadata 常量(非用户输入),无注入面
            conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))  # noqa: S608


@pytest.fixture(scope="session")
def app(_prepare_test_database):
    # 显式依赖建库 fixture,保证 schema 先于任何测试会话就绪
    return create_app()


@pytest.fixture(scope="session")
def client(app):
    with TestClient(app) as client:
        yield client
