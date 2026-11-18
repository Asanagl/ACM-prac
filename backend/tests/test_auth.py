"""Phase 1 鉴权测试:登录、JWT 攻击面、越权矩阵。

密码常量必须与 conftest.py 的 ADMIN_PASSWORD setdefault 一致。
"""

import base64
import json
from datetime import UTC, datetime, timedelta

import jwt as pyjwt
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import get_settings

PASSWORD = "test-admin-password"

# 公开路由白名单:越权矩阵跳过这些前缀(健康检查、登录本身、公开签到、OpenAPI 文档)
PUBLIC_PREFIXES = (
    "/api/health",
    "/api/auth/login",
    "/api/public/",
    "/api/openapi.json",
    "/api/docs",
)


def _login(client: TestClient, password: str = PASSWORD):
    return client.post("/api/auth/login", json={"password": password})


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _b64url(obj: dict) -> str:
    return (
        base64.urlsafe_b64encode(json.dumps(obj, separators=(",", ":")).encode())
        .rstrip(b"=")
        .decode()
    )


# ---------- 登录 ----------


def test_login_success_returns_valid_jwt(client: TestClient) -> None:
    resp = _login(client)
    assert resp.status_code == 200
    data = resp.json()
    assert data["token_type"] == "bearer"
    payload = pyjwt.decode(data["access_token"], get_settings().jwt_secret, algorithms=["HS256"])
    assert payload["sub"] == "admin"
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
    forged = pyjwt.encode(
        {"sub": "admin", "exp": datetime.now(UTC) + timedelta(hours=1)},
        "attacker-secret-that-is-long-enough",
        algorithm="HS256",
    )
    assert client.get("/api/auth/me", headers=_auth(forged)).status_code == 401


def test_me_expired_token_401(client: TestClient) -> None:
    expired = pyjwt.encode(
        {"sub": "admin", "exp": datetime.now(UTC) - timedelta(seconds=1)},
        get_settings().jwt_secret,
        algorithm="HS256",
    )
    assert client.get("/api/auth/me", headers=_auth(expired)).status_code == 401


def test_me_tampered_subject_401(client: TestClient) -> None:
    tampered = pyjwt.encode(
        {"sub": "not-admin", "exp": datetime.now(UTC) + timedelta(hours=1)},
        get_settings().jwt_secret,
        algorithm="HS256",
    )
    assert client.get("/api/auth/me", headers=_auth(tampered)).status_code == 401


def test_me_alg_none_attack_401(client: TestClient) -> None:
    # 手工构造 alg=none 的空签名 token,decode 的 algorithms 白名单必须拒绝
    token = (
        _b64url({"alg": "none", "typ": "JWT"})
        + "."
        + _b64url({"sub": "admin", "exp": 9999999999})
        + "."
    )
    assert client.get("/api/auth/me", headers=_auth(token)).status_code == 401


def test_me_malformed_scheme_401(client: TestClient) -> None:
    token = _login(client).json()["access_token"]
    resp = client.get("/api/auth/me", headers={"Authorization": f"Basic {token}"})
    assert resp.status_code == 401


# ---------- 越权矩阵(自动随后续 Phase 的路由扩张) ----------


def _iter_admin_routes(app: FastAPI):
    """以 OpenAPI 契约为路由全集;依赖 require_admin 的路由未带 token 时必须 401。

    注意:FastAPI 0.16x 的 include_router 产生 _IncludedRouter 惰性包装对象,
    直接遍历 app.routes 顶层看不到被 include 的路由 —— 矩阵必须基于 app.openapi()
    (它恰好也是对外公布的契约本身,路由遗漏即契约遗漏)。
    FastAPI 依赖先于 body 校验执行 → 空/非法 body 不影响本矩阵断言。
    """
    for path, methods in app.openapi()["paths"].items():
        if any(path.startswith(p) for p in PUBLIC_PREFIXES):
            continue
        for method in sorted(methods):
            if method.upper() in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                yield method.upper(), path


def test_admin_matrix_unauthenticated_all_401(client: TestClient, app: FastAPI) -> None:
    checked = 0
    for method, path in _iter_admin_routes(app):
        # 常见路径参数填哑值;未覆盖的参数名会让请求 404/405,由下方断言暴露
        real_path = (
            path.replace("{id}", "1").replace("{session_id}", "1").replace("{member_id}", "1")
        )
        real_path = real_path.replace("{draw_id}", "1").replace("{code}", "XXXXXXXX")
        resp = client.request(
            method, real_path, json={} if method in ("POST", "PUT", "PATCH") else None
        )
        assert resp.status_code == 401, (
            f"越权漏洞:{method} {path} 未带 token 返回 {resp.status_code}"
        )
        checked += 1
    assert checked >= 1, "越权矩阵未覆盖任何路由(白名单或路由注册可能出错)"
