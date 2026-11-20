"""Phase 3 场次管理测试:CRUD、签到码、状态开关、缓存失效、级联删除。"""

import pytest
from fastapi.testclient import TestClient

from app.services.session_service import _CODE_ALPHABET

PASSWORD = "test-admin-password"  # 与 conftest.py 保持一致


@pytest.fixture()
def auth(client: TestClient) -> dict[str, str]:
    token = client.post("/api/auth/login", json={"password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _create_session(client: TestClient, auth: dict, title: str = "周三训练") -> dict:
    resp = client.post("/api/sessions", headers=auth, json={"title": title})
    assert resp.status_code == 201
    return resp.json()


# ---------- CRUD ----------


def test_create_session_201_code_format(client: TestClient, auth: dict) -> None:
    sess = _create_session(client, auth)
    assert sess["title"] == "周三训练"
    assert sess["status"] == "open"
    assert len(sess["code"]) == 8
    assert all(c in _CODE_ALPHABET for c in sess["code"])  # 无易混淆字符 I O 0 1
    assert sess["checkin_count"] == 0


def test_list_sessions_paginated(client: TestClient, auth: dict) -> None:
    for i in range(3):
        _create_session(client, auth, title=f"场次{i}")
    body = client.get("/api/sessions", headers=auth, params={"page": 1, "size": 2}).json()
    assert body["total"] == 3
    assert len(body["items"]) == 2
    # 新场次在前(created_at desc)
    assert body["items"][0]["title"] == "场次2"


def test_get_session_detail_and_404(client: TestClient, auth: dict) -> None:
    sess = _create_session(client, auth)
    got = client.get(f"/api/sessions/{sess['id']}", headers=auth)
    assert got.status_code == 200
    assert got.json()["code"] == sess["code"]
    assert client.get("/api/sessions/999999", headers=auth).status_code == 404


def test_patch_title_and_status(client: TestClient, auth: dict) -> None:
    sess = _create_session(client, auth)
    resp = client.patch(
        f"/api/sessions/{sess['id']}", headers=auth, json={"title": "改名", "status": "closed"}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["title"] == "改名" and body["status"] == "closed"


def test_patch_invalid_status_422(client: TestClient, auth: dict) -> None:
    sess = _create_session(client, auth)
    resp = client.patch(f"/api/sessions/{sess['id']}", headers=auth, json={"status": "banana"})
    assert resp.status_code == 422


def test_regenerate_code(client: TestClient, auth: dict) -> None:
    sess = _create_session(client, auth)
    old_code = sess["code"]
    resp = client.post(f"/api/sessions/{sess['id']}/code:regenerate", headers=auth)
    assert resp.status_code == 200
    new_code = resp.json()["code"]
    assert new_code != old_code
    # 旧码即刻失效(缓存已主动失效),新码可用
    assert client.get(f"/api/public/sessions/{old_code}").status_code == 404
    assert client.get(f"/api/public/sessions/{new_code}").status_code == 200


def test_delete_session_cascades_checkins(client: TestClient, auth: dict) -> None:
    # 造成员 + 场次 + 一条签到
    client.post("/api/members", headers=auth, json={"student_no": "2023010101", "name": "张三"})
    sess = _create_session(client, auth)
    r = client.post("/api/public/checkins", json={"code": sess["code"], "student_no": "2023010101"})
    assert r.status_code == 200 and r.json()["status"] == "ok"

    assert client.delete(f"/api/sessions/{sess['id']}", headers=auth).status_code == 204
    assert client.get(f"/api/sessions/{sess['id']}", headers=auth).status_code == 404
    assert client.get(f"/api/public/sessions/{sess['code']}").status_code == 404
    assert client.delete(f"/api/sessions/{sess['id']}", headers=auth).status_code == 404

    # 签到记录被 FK CASCADE 级联清理
    from sqlalchemy import func, select

    from app.db.session import get_session_factory
    from app.models.checkin import Checkin

    with get_session_factory()() as db:
        count = db.execute(select(func.count()).select_from(Checkin)).scalar_one()
    assert count == 0


# ---------- 公开查询与缓存失效 ----------


def test_public_session_reflects_patch_immediately(client: TestClient, auth: dict) -> None:
    """PATCH 主动失效缓存 → 公开端点立即可见新值(TTL 语义不掩盖变更)。"""
    sess = _create_session(client, auth)
    # 先触发一次缓存写入
    pub = client.get(f"/api/public/sessions/{sess['code']}").json()
    assert pub == {"title": "周三训练", "status": "open"}
    # 改名 + 关场后再查
    client.patch(
        f"/api/sessions/{sess['id']}", headers=auth, json={"title": "新标题", "status": "closed"}
    )
    pub = client.get(f"/api/public/sessions/{sess['code']}").json()
    assert pub == {"title": "新标题", "status": "closed"}


def test_public_session_invalid_code_404(client: TestClient) -> None:
    resp = client.get("/api/public/sessions/NOSUCHCODE")
    assert resp.status_code == 404


# ---------- roster_size:创建时固化应到人数(Phase 5 口径决策) ----------


def _member(client: TestClient, auth: dict, no: str) -> int:
    return client.post("/api/members", headers=auth, json={"student_no": no, "name": no}).json()[
        "id"
    ]


def test_roster_size_is_frozen_at_creation(client: TestClient, auth: dict) -> None:
    """创建时刻的活跃成员数被固化;之后成员增删都不得改变它。"""
    ids = [_member(client, auth, f"RS{i}") for i in range(4)]
    sess = client.post("/api/sessions", headers=auth, json={"title": "固化"}).json()
    assert sess["roster_size"] == 4

    # 事后软删 2 人、新增 3 人:历史场次的应到人数必须不变
    for mid in ids[:2]:
        client.delete(f"/api/members/{mid}", headers=auth)
    for i in range(10, 13):
        _member(client, auth, f"RS{i}")
    again = client.get(f"/api/sessions/{sess['id']}", headers=auth).json()
    assert again["roster_size"] == 4, "应到人数应在创建时固化,不得随成员增删而变"


def test_roster_size_counts_only_active_members(client: TestClient, auth: dict) -> None:
    ids = [_member(client, auth, f"AC{i}") for i in range(5)]
    for mid in ids[:2]:
        client.delete(f"/api/members/{mid}", headers=auth)  # 软删的不算应到
    assert (
        client.post("/api/sessions", headers=auth, json={"title": "t"}).json()["roster_size"] == 3
    )


def test_roster_size_zero_when_no_members(client: TestClient, auth: dict) -> None:
    assert (
        client.post("/api/sessions", headers=auth, json={"title": "空名册"}).json()["roster_size"]
        == 0
    )


def test_roster_size_not_changed_by_patch_or_regenerate(client: TestClient, auth: dict) -> None:
    for i in range(3):
        _member(client, auth, f"PT{i}")
    sess = client.post("/api/sessions", headers=auth, json={"title": "t"}).json()
    _member(client, auth, "PT99")  # 创建后新增
    patched = client.patch(
        f"/api/sessions/{sess['id']}", headers=auth, json={"title": "改名", "status": "closed"}
    ).json()
    regen = client.post(f"/api/sessions/{sess['id']}/code:regenerate", headers=auth).json()
    assert patched["roster_size"] == regen["roster_size"] == 3
