import os
import re

# 测试配置必须在导入 app 之前生效。
# 独立测试库,永不触碰 dev 库;库名可用 ACM_TEST_DB 覆盖(Phase 2 审阅 L4a):
# 并行 pytest 会话(如审阅探针与开发迭代同跑)请使用不同库名,避免互清数据。
_TEST_DB = os.environ.get("ACM_TEST_DB", "acm_test")
if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", _TEST_DB):
    raise RuntimeError(f"ACM_TEST_DB 非法(仅允许标识符字符):{_TEST_DB!r}")
os.environ["DATABASE_URL"] = f"postgresql+psycopg://acm:acm_dev_only@127.0.0.1:5433/{_TEST_DB}"
# 独立 Redis db:限流窗口/签到码缓存互不污染 dev 数据;并行会话可用 ACM_TEST_REDIS_DB 错开
_TEST_REDIS_DB = os.environ.get("ACM_TEST_REDIS_DB", "15")
if not _TEST_REDIS_DB.isdigit():
    raise RuntimeError(f"ACM_TEST_REDIS_DB 非法(须为数字):{_TEST_REDIS_DB!r}")
os.environ["REDIS_URL"] = f"redis://127.0.0.1:6379/{_TEST_REDIS_DB}"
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
    """每个 pytest 会话重建测试库(DROP WITH (FORCE) + CREATE),再用 Alembic 建 schema。

    一次性语义(Phase 2 审阅 L4b/L4c):跨分支切换后库被 stamp「未来」迁移版本、
    或上次会话崩溃残留脏数据,都随重建解决;迁移链仍经 alembic upgrade head
    真实执行,保留对迁移可用性的验证。
    """
    server_engine = create_engine(
        TEST_DB_URL.rsplit("/", 1)[0] + "/postgres", isolation_level="AUTOCOMMIT"
    )
    with server_engine.connect() as conn:
        # _TEST_DB 已在模块顶部校验为合法标识符;FORCE 仅作用于本测试库自身
        conn.execute(text(f'DROP DATABASE IF EXISTS "{_TEST_DB}" WITH (FORCE)'))
        conn.execute(text(f'CREATE DATABASE "{_TEST_DB}"'))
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
