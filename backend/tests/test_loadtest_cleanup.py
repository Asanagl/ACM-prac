"""loadtest cleanup 的两个缺陷回归:误删真实成员、翻页遍历时漏删。

对着真实应用(TestClient 经 ASGI)跑,验证的是脚本的真实行为而不是它的实现细节。
"""

import importlib.util
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

PASSWORD = "test-admin-password"
_SPEC = importlib.util.spec_from_file_location(
    "loadtest", Path(__file__).resolve().parents[1] / "scripts" / "loadtest.py"
)
loadtest = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(loadtest)


@pytest.fixture()
def auth(client: TestClient) -> dict[str, str]:
    token = client.post("/api/auth/login", json={"password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _active(client: TestClient, auth: dict) -> list[dict]:
    out, page = [], 1
    while True:
        body = client.get("/api/members", headers=auth, params={"page": page, "size": 100}).json()
        out += body["items"]
        if page * 100 >= body["total"]:
            return out
        page += 1


def test_cleanup_members_only_soft_deletes_synthetic_and_deletes_all(
    client: TestClient, auth: dict
) -> None:
    # 真实成员:学号不带 LT- 前缀,但【姓名】含 "LT-"(后端 q 同时匹配学号和姓名 → 旧脚本会误删)
    client.post("/api/members", headers=auth, json={"student_no": "2023999001", "name": "LT-Chen"})
    # 250 个合成成员:超过一页(size=100),旧脚本边删边翻页会漏删
    rows = "".join(f"LT-{i:06d},压测成员{i},loadtest\n" for i in range(1, 251))
    r = client.post(
        "/api/members/import",
        headers=auth,
        files={"file": ("lt.csv", ("学号,姓名,班级\n" + rows).encode(), "text/csv")},
    )
    assert r.json()["imported"] == 250

    deleted = loadtest.cleanup_synthetic_members(client, "", auth)

    remaining = _active(client, auth)
    assert [m["student_no"] for m in remaining] == ["2023999001"], "真实成员被误删或合成成员残留"
    assert deleted == 250
