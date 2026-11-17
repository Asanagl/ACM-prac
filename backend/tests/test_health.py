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
