"""Phase 1 鉴权测试:登录、JWT 攻击面、越权矩阵。

密码常量必须与 conftest.py 的 ADMIN_PASSWORD setdefault 一致。

越权矩阵(Phase 1 交叉审阅后加固):
- 路由全集 = OpenAPI 契约 ∪ 真实路由树递归遍历,杜绝三类实测盲区:
  include_in_schema=False、Mount 子应用、_IncludedRouter 惰性包装
- 白名单只用精确路径 + 以 / 结尾的目录前缀(防 /api/docs-admin-only 蹭 /api/docs 前缀溜过)
- 哨兵断言:已知管理端点必须在受检集合内(SENTINELS 随 Phase 扩展路由时手动追加)
- 遍历器自身有 self-test(test_walker_sees_hidden_mounted_and_included_routes)
"""

import base64
import json
from datetime import UTC, datetime, timedelta

import jwt as pyjwt
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.security import AUDIENCE, ISSUER, SUBJECT

PASSWORD = "test-admin-password"

# 公开白名单:精确路径(开放前缀会放过 /api/healthcheck-admin 这类蹭前缀路由)
PUBLIC_EXACT = {
    "/api/health",
    "/api/health/ready",  # 就绪探针:只回 db/redis 的 ok/error,不含敏感信息
    "/api/auth/login",
    "/api/openapi.json",
    "/api/docs",
}
# 目录前缀必须以 / 结尾(/api/public/* 为 Phase 3 起的成员签到面)
PUBLIC_PREFIXES = ("/api/public/",)
HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")

# 哨兵:矩阵必须覆盖的已知管理端点(每 Phase 新增管理路由时在此追加)
SENTINELS: tuple[tuple[str, str], ...] = (
    ("GET", "/api/auth/me"),
    ("GET", "/api/members"),
    ("POST", "/api/members"),
    ("POST", "/api/members/import"),
    ("DELETE", "/api/members/{member_id}"),
    ("GET", "/api/sessions"),
    ("POST", "/api/sessions"),
    ("GET", "/api/sessions/{session_id}"),
    ("PATCH", "/api/sessions/{session_id}"),
    ("POST", "/api/sessions/{session_id}/code:regenerate"),
    ("DELETE", "/api/sessions/{session_id}"),
    ("GET", "/api/sessions/{session_id}/checkins"),
    ("POST", "/api/sessions/{session_id}/draws"),
    ("GET", "/api/sessions/{session_id}/draws"),
    ("GET", "/api/draws/{draw_id}"),
    ("GET", "/api/dashboard/leaderboard"),
    ("GET", "/api/dashboard/sessions"),
)


def _login(client: TestClient, password: str = PASSWORD):
    return client.post("/api/auth/login", json={"password": password})


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _sign(claims: dict | None = None, secret: str | None = None) -> str:
    """签发含全部合法 claims 的 token;claims 覆盖默认值,用于构造过期/篡改/错 aud 样本。"""
    now = datetime.now(UTC)
    payload: dict = {
        "sub": SUBJECT,
        "iss": ISSUER,
        "aud": AUDIENCE,
        "iat": now,
        "exp": now + timedelta(hours=1),
    }
    payload.update(claims or {})
    key = secret if secret is not None else get_settings().jwt_secret
    return pyjwt.encode(payload, key, algorithm="HS256")


def _b64url(obj: dict) -> str:
    return (
        base64.urlsafe_b64encode(json.dumps(obj, separators=(",", ":")).encode())
        .rstrip(b"=")
        .decode()
    )


# ---------- 路由树遍历器(矩阵安全网的基础设施) ----------


def _walk_routes(routes, prefix: str = ""):
    """递归展开真实路由树:_IncludedRouter(惰性 include)、Mount(子应用)、Route/APIRoute。"""
    for r in routes:
        inner = getattr(r, "original_router", None)  # FastAPI 0.16x _IncludedRouter
        if inner is not None:
            yield from _walk_routes(inner.routes, prefix)
            continue
        path = prefix + getattr(r, "path", "")
        sub = getattr(r, "routes", None)  # Mount/子应用
        if sub:
            yield from _walk_routes(sub, path)
            continue
        for m in getattr(r, "methods", None) or ():
            yield m.upper(), path


def _collect_admin_entries(app: FastAPI) -> set[tuple[str, str]]:
    """管理路由全集 = OpenAPI 契约 ∪ 路由树遍历,再减去公开白名单。"""
    entries: set[tuple[str, str]] = set()
    for path, methods in app.openapi()["paths"].items():
        for m in methods:
            entries.add((m.upper(), path))
    entries.update(_walk_routes(app.routes))

    admin = set()
    for method, path in entries:
        if not path.startswith("/api/") or method not in HTTP_METHODS:
            continue
        if path in PUBLIC_EXACT or any(path.startswith(p) for p in PUBLIC_PREFIXES):
            continue
        admin.add((method, path))
    return admin


def test_walker_sees_hidden_mounted_and_included_routes() -> None:
    """安全网自测:审阅实证的三类矩阵盲区必须都被遍历器看见。"""
    demo = FastAPI()
    demo.post("/api/hidden", include_in_schema=False)(lambda: {"ok": True})
    sub = FastAPI()
    sub.get("/inner")(lambda: {"ok": True})
    demo.mount("/api/panel", sub)
    lazy = APIRouter(prefix="/api/sub")
    lazy.get("/deep", include_in_schema=False)(lambda: {"ok": True})
    demo.include_router(lazy)

    walked = set(_walk_routes(demo.routes))
    assert ("POST", "/api/hidden") in walked, "include_in_schema=False 盲区"
    assert ("GET", "/api/panel/inner") in walked, "Mount 子应用盲区"
    assert ("GET", "/api/sub/deep") in walked, "_IncludedRouter + hidden 双盲区"
    # 对照:仅靠 openapi 契约会漏掉前两者之外的隐藏路由 → 证明遍历层必不可少
    schema_paths = set(demo.openapi()["paths"])
    assert "/api/hidden" not in schema_paths
    assert "/api/sub/deep" not in schema_paths


# ---------- 登录 ----------


def test_login_success_returns_valid_jwt(client: TestClient) -> None:
    resp = _login(client)
    assert resp.status_code == 200
    data = resp.json()
    assert data["token_type"] == "bearer"
    payload = pyjwt.decode(
        data["access_token"],
        get_settings().jwt_secret,
        algorithms=["HS256"],
        issuer=ISSUER,
        audience=AUDIENCE,
    )
    assert payload["sub"] == SUBJECT
    assert payload["exp"] > payload["iat"]


def test_login_wrong_password_401(client: TestClient) -> None:
    assert _login(client, "wrong-password").status_code == 401


def test_login_empty_password_422(client: TestClient) -> None:
    # min_length=1 → 参数校验 422,不进入密码比较逻辑
    assert _login(client, "").status_code == 422


# ---------- /api/auth/me 与 JWT 攻击面 ----------


def test_me_with_valid_token(client: TestClient) -> None:
    token = _login(client).json()["access_token"]
    resp = client.get("/api/auth/me", headers=_auth(token))
    assert resp.status_code == 200
    assert resp.json() == {"username": "admin"}


def test_me_without_token_401(client: TestClient) -> None:
    resp = client.get("/api/auth/me")
    assert resp.status_code == 401
    assert resp.headers.get("WWW-Authenticate") == "Bearer"


def test_me_forged_signature_401(client: TestClient) -> None:
    forged = _sign(secret="attacker-secret-that-is-long-enough")
    assert client.get("/api/auth/me", headers=_auth(forged)).status_code == 401


def test_me_expired_token_401(client: TestClient) -> None:
    expired = _sign({"exp": datetime.now(UTC) - timedelta(seconds=1)})
    assert client.get("/api/auth/me", headers=_auth(expired)).status_code == 401


def test_me_tampered_subject_401(client: TestClient) -> None:
    tampered = _sign({"sub": "not-admin"})
    assert client.get("/api/auth/me", headers=_auth(tampered)).status_code == 401


def test_me_wrong_audience_401(client: TestClient) -> None:
    wrong_aud = _sign({"aud": "acm-member-checkin"})
    assert client.get("/api/auth/me", headers=_auth(wrong_aud)).status_code == 401


def test_me_wrong_issuer_401(client: TestClient) -> None:
    wrong_iss = _sign({"iss": "some-other-app"})
    assert client.get("/api/auth/me", headers=_auth(wrong_iss)).status_code == 401


def test_me_missing_exp_rejected_401(client: TestClient) -> None:
    """正确密钥签发的"永不过期"token(缺 exp)必须被 require 校验拒绝。"""
    now = datetime.now(UTC)
    token = pyjwt.encode(
        {"sub": SUBJECT, "iss": ISSUER, "aud": AUDIENCE, "iat": now},
        get_settings().jwt_secret,
        algorithm="HS256",
    )
    assert client.get("/api/auth/me", headers=_auth(token)).status_code == 401


def test_me_missing_iat_rejected_401(client: TestClient) -> None:
    now = datetime.now(UTC)
    token = pyjwt.encode(
        {"sub": SUBJECT, "iss": ISSUER, "aud": AUDIENCE, "exp": now + timedelta(hours=1)},
        get_settings().jwt_secret,
        algorithm="HS256",
    )
    assert client.get("/api/auth/me", headers=_auth(token)).status_code == 401


def test_me_alg_none_attack_401(client: TestClient) -> None:
    # 手工构造 alg=none 的空签名 token,decode 的 algorithms 白名单必须拒绝
    token = (
        _b64url({"alg": "none", "typ": "JWT"})
        + "."
        + _b64url({"sub": SUBJECT, "iss": ISSUER, "aud": AUDIENCE, "exp": 9999999999})
        + "."
    )
    assert client.get("/api/auth/me", headers=_auth(token)).status_code == 401


def test_me_malformed_scheme_401(client: TestClient) -> None:
    token = _login(client).json()["access_token"]
    resp = client.get("/api/auth/me", headers={"Authorization": f"Basic {token}"})
    assert resp.status_code == 401


# ---------- 越权矩阵(自动随后续 Phase 的路由扩张) ----------


def _fill_params(path: str) -> str:
    for name in ("id", "session_id", "member_id", "draw_id"):
        path = path.replace("{" + name + "}", "1")
    return path.replace("{code}", "XXXXXXXX")


def test_admin_matrix_unauthenticated_all_401(client: TestClient, app: FastAPI) -> None:
    admin_entries = _collect_admin_entries(app)

    # 哨兵保险丝:已知管理端点必须在受检集合内(白名单被改宽时立刻炸)
    for sentinel in SENTINELS:
        assert sentinel in admin_entries, f"矩阵盲区:哨兵 {sentinel} 不在受检集合"

    # FastAPI 依赖先于 body 校验执行 → 空/非法 body 不影响断言
    for method, path in sorted(admin_entries):
        resp = client.request(
            method,
            _fill_params(path),
            json={} if method in ("POST", "PUT", "PATCH") else None,
        )
        assert resp.status_code == 401, (
            f"越权漏洞:{method} {path} 未带 token 返回 {resp.status_code}"
        )
