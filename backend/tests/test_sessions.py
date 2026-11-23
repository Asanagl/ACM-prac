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


# ---------- status 过滤(看板「正在进行的签到」,issue #13) ----------
# 为什么在后端过滤而不是前端拉最近 N 个再自己筛 open:忘记关闭的老场次一旦掉出最新 N 个
# 就会从看板悄悄消失,且没有任何报错。后端过滤让结果永远正确。


def _mixed(client: TestClient, auth: dict, n_open: int, n_closed: int) -> tuple[list, list]:
    """造 n_open 个 open、n_closed 个 closed 场次,穿插创建(排序不能碰巧让过滤看起来对)。"""
    opens, closeds = [], []
    for i in range(max(n_open, n_closed)):
        if i < n_closed:
            s = _create_session(client, auth, title=f"closed-{i}")
            client.patch(f"/api/sessions/{s['id']}", headers=auth, json={"status": "closed"})
            closeds.append(s["id"])
        if i < n_open:
            opens.append(_create_session(client, auth, title=f"open-{i}")["id"])
    return opens, closeds


def _list(client: TestClient, auth: dict, **params):
    return client.get("/api/sessions", headers=auth, params=params)


def test_status_open_returns_only_open(client: TestClient, auth: dict) -> None:
    opens, _closeds = _mixed(client, auth, n_open=3, n_closed=3)
    body = _list(client, auth, status="open").json()
    assert {i["id"] for i in body["items"]} == set(opens)
    assert all(i["status"] == "open" for i in body["items"])
    assert body["total"] == 3


def test_status_closed_returns_only_closed(client: TestClient, auth: dict) -> None:
    _opens, closeds = _mixed(client, auth, n_open=2, n_closed=4)
    body = _list(client, auth, status="closed").json()
    assert {i["id"] for i in body["items"]} == set(closeds)
    assert body["total"] == 4


def test_no_status_param_still_returns_everything(client: TestClient, auth: dict) -> None:
    """既有行为不变:不传 status 返回全部。"""
    _mixed(client, auth, n_open=2, n_closed=3)
    body = _list(client, auth).json()
    assert body["total"] == 5 and len(body["items"]) == 5


def test_total_counts_filtered_rows_not_all_rows(client: TestClient, auth: dict) -> None:
    """【最易漏】total 必须按过滤后计数。若 total 仍是全表计数,前端会算出错误的页数。"""
    _mixed(client, auth, n_open=2, n_closed=7)
    body = _list(client, auth, status="open").json()
    assert body["total"] == 2, f"total 应为过滤后的 2,实际 {body['total']}(疑似按全表 9 计数)"


def test_pagination_applies_after_filter(client: TestClient, auth: dict) -> None:
    opens, _ = _mixed(client, auth, n_open=5, n_closed=5)
    p1 = _list(client, auth, status="open", page=1, size=2).json()
    p2 = _list(client, auth, status="open", page=2, size=2).json()
    p3 = _list(client, auth, status="open", page=3, size=2).json()
    assert p1["total"] == p2["total"] == p3["total"] == 5
    assert (len(p1["items"]), len(p2["items"]), len(p3["items"])) == (2, 2, 1)  # 尾页只剩 1 个
    seen = [i["id"] for p in (p1, p2, p3) for i in p["items"]]
    assert sorted(seen) == sorted(opens)  # 三页拼起来恰好是全部 open,无遗漏无重复
    assert all(i["status"] == "open" for p in (p1, p2, p3) for i in p["items"])


def test_status_filter_newest_first(client: TestClient, auth: dict) -> None:
    opens, _ = _mixed(client, auth, n_open=3, n_closed=2)
    ids = [i["id"] for i in _list(client, auth, status="open").json()["items"]]
    assert ids == sorted(opens, reverse=True)  # 新的在前,与不过滤时一致


def test_status_filter_no_match_is_empty_not_404(client: TestClient, auth: dict) -> None:
    _mixed(client, auth, n_open=0, n_closed=2)
    r = _list(client, auth, status="open")
    assert r.status_code == 200
    assert r.json()["items"] == [] and r.json()["total"] == 0


def test_old_open_session_is_not_dropped_by_pagination(client: TestClient, auth: dict) -> None:
    """【为什么必须后端过滤】最老的 open 场次被 5 个更新的 closed 场次"顶出"第一页。
    前端「拉最近 N 个再自己筛」会在 N 小于它的位置时漏掉它;后端过滤则必然返回。"""
    old_open = _create_session(client, auth, title="忘记关的老场次")["id"]
    for i in range(5):
        s = _create_session(client, auth, title=f"新-{i}")
        client.patch(f"/api/sessions/{s['id']}", headers=auth, json={"status": "closed"})
    unfiltered_first_page = _list(client, auth, page=1, size=3).json()["items"]
    assert old_open not in [i["id"] for i in unfiltered_first_page]  # 不过滤时它确实被顶出去了
    filtered = _list(client, auth, status="open", page=1, size=3).json()["items"]
    assert [i["id"] for i in filtered] == [old_open]


@pytest.mark.parametrize("bad", ["banana", "", "OPEN", "Open", "open ", "open,closed", "1"])
def test_status_invalid_is_422(client: TestClient, auth: dict, bad: str) -> None:
    assert _list(client, auth, status=bad).status_code == 422


def test_status_filter_reflects_status_changes_immediately(client: TestClient, auth: dict) -> None:
    sid = _create_session(client, auth)["id"]
    assert _list(client, auth, status="open").json()["total"] == 1
    client.patch(f"/api/sessions/{sid}", headers=auth, json={"status": "closed"})
    assert _list(client, auth, status="open").json()["total"] == 0
    client.patch(f"/api/sessions/{sid}", headers=auth, json={"status": "open"})
    assert _list(client, auth, status="open").json()["total"] == 1
