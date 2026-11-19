"""健壮性:任何畸形输入都不得让服务返回 500(尤其是未认证可触达的公开端点)。

两类曾被审阅/探针实证的 500:
1. 路径参数超出 PG int4 范围(如 2147483648)→ NumericValueOutOfRange → 500
2. 孤立代理字符(JSON 里的 \\ud800)通过了字段校验,但 FastAPI 默认的 422 处理器会把请求原始
   输入回显进错误体,JSONResponse 以 ensure_ascii=False + utf-8 编码时抛 UnicodeEncodeError → 500。
   这不是某个字段缺校验的问题 —— 任何会触发 422 的字符串字段都中招,所以必须在一处统一修,
   而不是逐字段打补丁。
"""

import json

import pytest
from fastapi.testclient import TestClient

PASSWORD = "test-admin-password"


@pytest.fixture()
def auth(client: TestClient) -> dict[str, str]:
    token = client.post("/api/auth/login", json={"password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def safe(app) -> TestClient:
    """500 以状态码呈现而不是抛回测试进程,这样才能断言『不是 500』。"""
    return TestClient(app, raise_server_exceptions=False)


def _raw_post(client: TestClient, path: str, body: str, headers: dict | None = None):
    """直接发原始 JSON 字节:孤立代理字符无法经 Python 的 str→utf-8 编码发出,
    必须以 JSON 转义序列(\\ud800)的形式送达,由服务端 JSON 解析器还原。"""
    h = {"Content-Type": "application/json", **(headers or {})}
    return client.post(path, content=body.encode("ascii"), headers=h)


# ---------- 1. 路径参数溢出 ----------

OVERFLOW_IDS = ["2147483648", "9223372036854775808", "99999999999999999999"]


@pytest.mark.parametrize("bad", OVERFLOW_IDS)
@pytest.mark.parametrize(
    ("method", "tpl"),
    [
        ("GET", "/api/draws/{}"),
        ("GET", "/api/sessions/{}"),
        ("PATCH", "/api/sessions/{}"),
        ("DELETE", "/api/sessions/{}"),
        ("POST", "/api/sessions/{}/code:regenerate"),
        ("GET", "/api/sessions/{}/checkins"),
        ("GET", "/api/sessions/{}/draws"),
        ("POST", "/api/sessions/{}/draws"),
        ("DELETE", "/api/members/{}"),
    ],
)
def test_overflow_path_param_is_4xx_not_500(safe, auth, method, tpl, bad) -> None:
    body = {"n": 1} if tpl.endswith("/draws") and method == "POST" else {}
    r = safe.request(method, tpl.format(bad), headers=auth, json=body if method != "GET" else None)
    assert r.status_code in (404, 422), f"{method} {tpl.format(bad)} → {r.status_code}"


def test_int4_boundary_still_404_not_422(safe, auth) -> None:
    """边界内的合法大整数仍应走正常的 404(不存在),不能被新约束误伤成 422。"""
    assert safe.get("/api/draws/2147483647", headers=auth).status_code == 404
    assert safe.get("/api/sessions/2147483647", headers=auth).status_code == 404


# ---------- 2. 孤立代理字符 ----------

LONE_SURROGATE_JSON = '"\\ud800x"'  # JSON 文本:\ud800 转义 → 服务端还原为孤立代理字符


def _obj(**fields: str) -> str:
    """拼 JSON 对象文本:值已是 JSON 文本(带引号/转义)的原样插入,其余按字符串 dumps。"""
    parts = []
    for k, v in fields.items():
        parts.append(
            f"{json.dumps(k)}:{v if v.startswith(chr(34)) and chr(92) in v else json.dumps(v)}"
        )
    return "{" + ",".join(parts) + "}"


def test_public_checkin_lone_surrogate_student_no_not_500(safe) -> None:
    """未认证可触达:这是最该守住的一条。"""
    body = _obj(code="ABCD2345", student_no=LONE_SURROGATE_JSON)
    r = _raw_post(safe, "/api/public/checkins", body)
    assert r.status_code in (404, 422), f"→ {r.status_code}"


def test_public_checkin_lone_surrogate_code_not_500(safe) -> None:
    body = _obj(code=LONE_SURROGATE_JSON, student_no="S1")
    assert _raw_post(safe, "/api/public/checkins", body).status_code in (404, 422)


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/members", _obj(student_no=LONE_SURROGATE_JSON, name="n")),
        ("/api/members", _obj(student_no="OKNO1", name=LONE_SURROGATE_JSON)),
        ("/api/sessions", _obj(title=LONE_SURROGATE_JSON)),
    ],
)
def test_admin_post_lone_surrogate_not_500(safe, auth, path, body) -> None:
    r = _raw_post(safe, path, body, auth)
    assert r.status_code < 500, f"{path} → {r.status_code}"


def test_validation_error_body_is_valid_json_and_does_not_echo_raw_input(safe) -> None:
    """422 错误体必须是合法 JSON;且不再把请求原始输入原样回显(回显既是崩溃根因,
    也是不必要的信息放大:攻击者提交的内容被服务端原样反射)。"""
    body = _obj(code="AB", student_no=LONE_SURROGATE_JSON)
    r = _raw_post(safe, "/api/public/checkins", body)
    assert r.status_code == 422
    parsed = json.loads(r.content)  # 必须能解析
    assert "detail" in parsed
    assert all("input" not in err for err in parsed["detail"]), "422 不应回显原始输入"
    assert all({"loc", "msg", "type"} <= set(err) for err in parsed["detail"]), "保留定位所需字段"


def test_normal_422_still_informative(safe, auth) -> None:
    """统一处理不得损伤前端依赖的错误信息:apiErrorDetail 读取 detail[].msg。"""
    r = safe.post("/api/sessions", headers=auth, json={"title": ""})
    assert r.status_code == 422
    assert any(isinstance(e.get("msg"), str) and e["msg"] for e in r.json()["detail"])
