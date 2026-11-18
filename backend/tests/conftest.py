import os

# 测试配置必须在导入 app 之前生效(Settings 的 database_url/密钥字段无默认值且拒绝空串)
# DATABASE_URL 与 docker-compose.dev.yml 一致(本地开发公开占位凭据,非机密)
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://acm:acm_dev_only@127.0.0.1:5433/acm")
os.environ.setdefault("JWT_SECRET", "test-jwt-secret-0123456789abcdef")
os.environ.setdefault("ADMIN_PASSWORD", "test-admin-password")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import create_app  # noqa: E402


@pytest.fixture(scope="session")
def app():
    return create_app()


@pytest.fixture(scope="session")
def client(app):
    with TestClient(app) as client:
        yield client
