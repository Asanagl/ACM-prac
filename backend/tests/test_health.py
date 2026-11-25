from fastapi.testclient import TestClient


def test_health(client: TestClient) -> None:
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_openapi_available(client: TestClient) -> None:
    """OpenAPI 契约在 /api/openapi.json 可达(README 承诺的 /api/docs 依赖它)。"""
    resp = client.get("/api/openapi.json")
    assert resp.status_code == 200
    assert resp.json()["info"]["title"] == "ACM 训练管理系统"


def test_readiness_ok_when_db_and_redis_up(client: TestClient) -> None:
    resp = client.get("/api/health/ready")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "db": "ok", "redis": "ok"}


def test_readiness_degrades_when_redis_down(client: TestClient, monkeypatch) -> None:
    """Redis 故障必须让就绪探针失败 —— 否则部署验收看不到它。"""
    import app.main as main_module

    class Broken:
        def ping(self):
            raise ConnectionError("redis down")

    monkeypatch.setattr(main_module, "get_redis", lambda: Broken())
    resp = client.get("/api/health/ready")
    assert resp.status_code == 503
    assert resp.json() == {"status": "degraded", "db": "ok", "redis": "error"}


def test_readiness_degrades_when_db_down(client: TestClient, monkeypatch) -> None:
    import app.main as main_module

    class BrokenEngine:
        def connect(self):
            raise ConnectionError("db down")

    monkeypatch.setattr(main_module, "get_engine", lambda: BrokenEngine())
    resp = client.get("/api/health/ready")
    assert resp.status_code == 503
    assert resp.json() == {"status": "degraded", "db": "error", "redis": "ok"}


def test_readiness_does_not_leak_error_details(client: TestClient, monkeypatch) -> None:
    import app.main as main_module

    class Broken:
        def ping(self):
            raise ConnectionError("postgresql://acm:secret@host/db")

    monkeypatch.setattr(main_module, "get_redis", lambda: Broken())
    body = client.get("/api/health/ready").text
    assert "secret" not in body
    assert "postgresql" not in body
