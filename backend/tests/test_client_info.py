"""issue #15:签到端信息记录 + 强制电脑签到 + 共用设备标记 + 一键清除。

来源 IP:默认所有 testclient 请求都来自 "testclient";需要不同 IP 时用
`TestClient(app, client=("10.1.1.1", 1111))` 单独构造(Starlette 支持 client 参数)。
"""

import json
import logging
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.config import get_settings
from app.db.session import get_session_factory
from app.models.checkin import Checkin

PASSWORD = "test-admin-password"
DESKTOP = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)
IPHONE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
)
ANDROID_TABLET = (
    "Mozilla/5.0 (Linux; Android 13; SM-X710) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)
MOBILE_DETAIL = "请使用电脑签到"
CLIENT_FIELDS = (
    "ip",
    "user_agent",
    "os",
    "browser",
    "device_id",
    "geo_lat",
    "geo_lng",
    "geo_accuracy_m",
    "geo_status",
)


@pytest.fixture()
def auth(client: TestClient) -> dict[str, str]:
    token = client.post("/api/auth/login", json={"password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _member(client: TestClient, auth: dict, no: str) -> None:
    r = client.post(
        "/api/members",
        headers=auth,
        json={"student_no": no, "name": f"成员{no}", "class_name": "班"},
    )
    assert r.status_code == 201


def _session(client: TestClient, auth: dict, title: str = "场次") -> tuple[str, int]:
    s = client.post("/api/sessions", headers=auth, json={"title": title}).json()
    return s["code"], s["id"]


def _client_info(**over) -> dict:
    base = {"device_id": str(uuid.uuid4()), "geo_status": "denied"}
    base.update(over)
    return base


def _checkin(client: TestClient, code: str, no: str, ua: str = DESKTOP, info: dict | None = None):
    body: dict = {"code": code, "student_no": no}
    if info is not None:
        body["client"] = info
    return client.post("/api/public/checkins", json=body, headers={"User-Agent": ua})


def _rows(client: TestClient, auth: dict, sid: int, size: int = 50) -> list[dict]:
    r = client.get(f"/api/sessions/{sid}/checkins?size={size}", headers=auth)
    assert r.status_code == 200
    return r.json()["items"]


def _db_count(sid: int | None = None) -> int:
    with get_session_factory()() as db:
        stmt = select(func.count()).select_from(Checkin)
        if sid is not None:
            stmt = stmt.where(Checkin.session_id == sid)
        return db.execute(stmt).scalar_one()


@pytest.fixture()
def one(client: TestClient, auth: dict) -> tuple[str, str, int]:
    _member(client, auth, "9000001")
    code, sid = _session(client, auth)
    return "9000001", code, sid


# ---------- 入库 ----------


def test_client_info_is_stored_and_visible_to_admin(client, auth, one) -> None:
    no, code, sid = one
    did = str(uuid.uuid4())
    info = _client_info(
        device_id=did,
        geo_status="granted",
        geo_lat=31.230416,
        geo_lng=121.473701,
        geo_accuracy_m=35.6,
    )
    assert _checkin(client, code, no, info=info).status_code == 200
    row = _rows(client, auth, sid)[0]
    assert row["device_id"] == did
    assert row["os"] == "Windows"
    assert row["browser"] == "Chrome 130"
    assert row["user_agent"] == DESKTOP
    assert row["ip"]  # 服务端看到的来源地址,具体值取决于部署
    assert row["geo_status"] == "granted"
    assert row["geo_lat"] == 31.2304  # 只存 4 位小数(约 11 米)
    assert row["geo_lng"] == 121.4737
    assert row["geo_accuracy_m"] == 36


def test_coordinates_are_rounded_to_four_decimals_not_truncated(client, auth, one) -> None:
    no, code, sid = one
    # 121.473751 截断得 121.4737,四舍五入得 121.4738:用它区分「舍入」与「截断」
    info = _client_info(
        geo_status="granted", geo_lat=31.230449, geo_lng=121.473751, geo_accuracy_m=1
    )
    assert _checkin(client, code, no, info=info).status_code == 200
    row = _rows(client, auth, sid)[0]
    assert row["geo_lat"] == 31.2304
    assert row["geo_lng"] == 121.4738


def test_without_client_object_nothing_is_recorded(client, auth, one) -> None:
    """旧客户端 / 压测脚本不带 client:签到照常成功,所有客户端字段为 NULL(未告知就不记)。"""
    no, code, sid = one
    assert _checkin(client, code, no, info=None).status_code == 200
    row = _rows(client, auth, sid)[0]
    for f in CLIENT_FIELDS:
        assert row[f] is None, f
    assert row["shared_device_count"] is None
    assert row["shared_ip_count"] is None


def test_denied_location_still_checks_in_and_records_status(client, auth, one) -> None:
    no, code, sid = one
    assert _checkin(client, code, no, info=_client_info(geo_status="denied")).status_code == 200
    row = _rows(client, auth, sid)[0]
    assert row["geo_status"] == "denied"
    assert row["geo_lat"] is None and row["geo_lng"] is None and row["geo_accuracy_m"] is None


@pytest.mark.parametrize("status_", ["denied", "unavailable", "timeout", "unsupported"])
def test_every_non_granted_status_is_accepted(client, auth, status_) -> None:
    _member(client, auth, "9000002")
    code, sid = _session(client, auth)
    r = _checkin(client, code, "9000002", info=_client_info(geo_status=status_))
    assert r.status_code == 200
    assert _rows(client, auth, sid)[0]["geo_status"] == status_


def test_duplicate_checkin_does_not_overwrite_first_client_info(client, auth, one) -> None:
    no, code, sid = one
    first = _client_info(geo_status="denied")
    assert _checkin(client, code, no, info=first).json()["status"] == "ok"
    second = _client_info(geo_status="timeout")
    assert _checkin(client, code, no, ua="curl/8", info=second).json()["status"] == "duplicate"
    row = _rows(client, auth, sid)[0]
    assert row["device_id"] == first["device_id"]
    assert row["geo_status"] == "denied"
    assert row["user_agent"] == DESKTOP


def test_unknown_user_agent_is_recorded_without_made_up_labels(client, auth, one) -> None:
    no, code, sid = one
    assert _checkin(client, code, no, ua="curl/8.5.0", info=_client_info()).status_code == 200
    row = _rows(client, auth, sid)[0]
    assert row["user_agent"] == "curl/8.5.0"
    assert row["os"] is None and row["browser"] is None


# ---------- 强制电脑 ----------


@pytest.mark.parametrize("ua", [IPHONE, ANDROID_TABLET])
def test_mobile_and_tablet_are_rejected_with_403_and_nothing_stored(client, auth, one, ua) -> None:
    no, code, sid = one
    r = _checkin(client, code, no, ua=ua, info=_client_info())
    assert r.status_code == 403
    assert r.json() == {"detail": MOBILE_DETAIL}
    assert _db_count(sid) == 0


def test_mobile_rejection_is_identical_for_valid_and_invalid_code_and_student(
    client, auth, one
) -> None:
    """403 与签到码/学号是否有效无关:不构成枚举侧信道(逐字节一致)。"""
    no, code, _ = one
    bodies = {
        _checkin(client, c, n, ua=IPHONE).content
        for c, n in [(code, no), ("ZZZZZZZZ", no), (code, "no-such-student"), ("ZZZZZZZZ", "x")]
    }
    assert len(bodies) == 1


def test_desktop_mode_phone_is_not_blocked_known_limitation(client, auth, one) -> None:
    """已知无法拦截(UA 可伪造 / 请求桌面版 / iPadOS):放行,这是承诺范围之外的,不是遗漏。"""
    no, code, _ = one
    macintosh = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
        "(KHTML, like Gecko) Version/17.5 Safari/605.1.15"
    )
    assert _checkin(client, code, no, ua=macintosh, info=_client_info()).status_code == 200


def test_missing_user_agent_header_is_allowed(client, auth, one) -> None:
    """无 UA(压测脚本、curl)放行。"""
    no, code, _ = one
    r = client.post(
        "/api/public/checkins",
        json={"code": code, "student_no": no},
        headers={"User-Agent": ""},
    )
    assert r.status_code == 200


def test_get_public_session_is_not_blocked_for_mobile(client, auth, one) -> None:
    """只拦签到动作:手机能打开页面看到「请使用电脑」的提示,而不是一个 403 空白页。"""
    _, code, _ = one
    r = client.get(f"/api/public/sessions/{code}", headers={"User-Agent": IPHONE})
    assert r.status_code == 200


# ---------- 入参校验 ----------


@pytest.mark.parametrize(
    "bad",
    [
        {"device_id": "not-a-uuid"},
        {"device_id": "x" * 500},
        {"device_id": "\x00" * 36},
        {"device_id": str(uuid.uuid4()).upper() + "\n"},
        {"geo_status": "banana"},
        {"geo_status": "GRANTED"},
        {"geo_status": "granted"},  # granted 必须带坐标
        {"geo_status": "denied", "geo_lat": 1.0, "geo_lng": 1.0},  # 非 granted 不得带坐标
        {"geo_status": "granted", "geo_lat": 91, "geo_lng": 0, "geo_accuracy_m": 1},
        {"geo_status": "granted", "geo_lat": -91, "geo_lng": 0, "geo_accuracy_m": 1},
        {"geo_status": "granted", "geo_lat": 0, "geo_lng": 181, "geo_accuracy_m": 1},
        {"geo_status": "granted", "geo_lat": 0, "geo_lng": -181, "geo_accuracy_m": 1},
        {"geo_status": "granted", "geo_lat": 0, "geo_accuracy_m": 1},  # 缺 lng
        {"geo_status": "granted", "geo_lat": 0, "geo_lng": 0, "geo_accuracy_m": -1},
        {"geo_status": "granted", "geo_lat": 0, "geo_lng": 0, "geo_accuracy_m": 1e9},
        {"geo_status": "granted", "geo_lat": "1.5", "geo_lng": 0, "geo_accuracy_m": 1},
        {"geo_status": "granted", "geo_lat": True, "geo_lng": 0, "geo_accuracy_m": 1},
        {"unexpected": "field"},
    ],
)
def test_invalid_client_payload_is_422(client, auth, one, bad) -> None:
    no, code, sid = one
    info = _client_info()
    info.update(bad)
    r = _checkin(client, code, no, info=info)
    assert r.status_code == 422, bad
    assert _db_count(sid) == 0


def _raw_post(client, payload: dict, replace: dict[str, str] | None = None):
    """用原始字符串发 JSON:有些非法值(NaN / 孤立代理字符)json= 参数发不出去。"""
    raw = json.dumps(payload, ensure_ascii=True)
    for old, new in (replace or {}).items():
        raw = raw.replace(old, new)
    return client.post(
        "/api/public/checkins",
        content=raw,
        headers={"Content-Type": "application/json", "User-Agent": DESKTOP},
    )


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
def test_nan_and_infinity_coordinates_are_422(client, auth, one, literal) -> None:
    no, code, sid = one
    info = _client_info(geo_status="granted", geo_lat="__X__", geo_lng=0, geo_accuracy_m=1)
    r = _raw_post(client, {"code": code, "student_no": no, "client": info}, {'"__X__"': literal})
    assert r.status_code == 422
    assert _db_count(sid) == 0


def test_lone_surrogate_in_client_payload_is_422_not_500(client, auth, one) -> None:
    no, code, _ = one
    info = {"device_id": "__S__", "geo_status": "denied"}
    r = _raw_post(client, {"code": code, "student_no": no, "client": info}, {"__S__": "\\ud800"})
    assert r.status_code == 422


def test_boundary_coordinates_are_accepted(client, auth) -> None:
    for i, (lat, lng) in enumerate([(90, 180), (-90, -180), (0, 0)]):
        no = f"91000{i}"
        _member(client, auth, no)
        code, _ = _session(client, auth, f"边界{i}")
        info = _client_info(geo_status="granted", geo_lat=lat, geo_lng=lng, geo_accuracy_m=0)
        assert _checkin(client, code, no, info=info).status_code == 200, (lat, lng)


# ---------- 公开接口不泄漏 ----------


def test_public_responses_never_contain_client_fields(client, auth, one) -> None:
    no, code, _ = one
    r = _checkin(client, code, no, info=_client_info(geo_status="denied"))
    assert set(r.json()) == {"status", "checked_in_at", "session_title"}
    dup = _checkin(client, code, no, info=_client_info())
    assert set(dup.json()) == {"status", "checked_in_at", "session_title"}
    pub = client.get(f"/api/public/sessions/{code}")
    assert set(pub.json()) == {"title", "status"}
    text = r.text + dup.text + pub.text
    for needle in ("device_id", "user_agent", "geo_", "Chrome", "Windows", "testclient"):
        assert needle not in text, needle


# ---------- 共用设备标记 ----------


def test_same_device_for_two_students_is_flagged(client, auth) -> None:
    for no in ("9100001", "9100002"):
        _member(client, auth, no)
    code, sid = _session(client, auth)
    did = str(uuid.uuid4())
    assert _checkin(client, code, "9100001", info=_client_info(device_id=did)).status_code == 200
    assert _checkin(client, code, "9100002", info=_client_info(device_id=did)).status_code == 200
    rows = _rows(client, auth, sid)
    assert [r["shared_device_count"] for r in rows] == [2, 2]


def test_same_ip_different_devices_is_not_a_shared_device(client, auth) -> None:
    """校园网 NAT 下同 IP 是常态:只增加「同 IP 人数」,不得算作共用设备(否则满屏误报)。"""
    for no in ("9100011", "9100012"):
        _member(client, auth, no)
    code, sid = _session(client, auth)
    for no in ("9100011", "9100012"):
        assert _checkin(client, code, no, info=_client_info()).status_code == 200
    rows = _rows(client, auth, sid)
    assert [r["shared_device_count"] for r in rows] == [1, 1]
    assert [r["shared_ip_count"] for r in rows] == [2, 2]


def test_shared_count_is_computed_over_whole_session_not_just_the_page(client, auth) -> None:
    nos = ["9100021", "9100022", "9100023"]
    for no in nos:
        _member(client, auth, no)
    code, sid = _session(client, auth)
    did = str(uuid.uuid4())
    for no in nos:
        assert _checkin(client, code, no, info=_client_info(device_id=did)).status_code == 200
    first_page = client.get(f"/api/sessions/{sid}/checkins?size=1&page=1", headers=auth).json()
    assert len(first_page["items"]) == 1
    assert first_page["items"][0]["shared_device_count"] == 3  # 不是 1
    assert first_page["items"][0]["shared_ip_count"] == 3


def test_same_device_across_different_sessions_is_not_shared(client, auth) -> None:
    """同一台电脑每周都来签到是正常的:共用设备只在【同一场次内】判定。"""
    _member(client, auth, "9100031")
    _member(client, auth, "9100032")
    did = str(uuid.uuid4())
    code1, sid1 = _session(client, auth, "周一")
    code2, sid2 = _session(client, auth, "周三")
    assert _checkin(client, code1, "9100031", info=_client_info(device_id=did)).status_code == 200
    assert _checkin(client, code2, "9100032", info=_client_info(device_id=did)).status_code == 200
    assert _rows(client, auth, sid1)[0]["shared_device_count"] == 1
    assert _rows(client, auth, sid2)[0]["shared_device_count"] == 1


def test_same_student_twice_on_same_device_is_not_shared(client, auth, one) -> None:
    """同一学号在同一台设备上重复签到不算「共用」。

    注:UNIQUE(session_id, member_id) 保证同一学号在一个场次只有一行,所以 count(distinct 学号)
    与 count(*) 恒等——把前者改成后者的变异是【等价变异】,测不出来也不需要测。
    这条测试守的是「重复签到走 duplicate、不产生第二行」这一前提没被破坏。"""
    no, code, sid = one
    did = str(uuid.uuid4())
    assert _checkin(client, code, no, info=_client_info(device_id=did)).status_code == 200
    assert _checkin(client, code, no, info=_client_info(device_id=did)).status_code == 200
    assert _rows(client, auth, sid)[0]["shared_device_count"] == 1


# ---------- 一键清除 ----------


def _fill(
    client: TestClient, auth: dict, nos: list[str], code: str, did: str | None = None
) -> None:
    """每人一条带【完整坐标】的签到:清除测试必须覆盖坐标列(最敏感的一项),
    只用 denied(无坐标)会让「清除漏掉 geo_lat」这类缺陷悄悄通过。"""
    for no in nos:
        _member(client, auth, no)
        info = _client_info(
            device_id=did or str(uuid.uuid4()),
            geo_status="granted",
            geo_lat=31.2304,
            geo_lng=121.4737,
            geo_accuracy_m=25,
        )
        assert _checkin(client, code, no, info=info).status_code == 200


def test_clear_nulls_all_client_fields_but_keeps_checkins(client, auth) -> None:
    code, sid = _session(client, auth)
    did = str(uuid.uuid4())
    _fill(client, auth, ["9100041", "9100042"], code, did)
    before = _rows(client, auth, sid)
    assert [r["shared_device_count"] for r in before] == [2, 2]
    assert all(
        r["geo_lat"] == 31.2304 and r["geo_lng"] == 121.4737 for r in before
    )  # 前提:确有坐标

    r = client.post(f"/api/sessions/{sid}/client-info:clear", headers=auth)
    assert r.status_code == 200
    assert r.json() == {"cleared": 2}

    after = _rows(client, auth, sid)
    assert len(after) == 2  # 签到记录本身保留
    assert [x["student_no"] for x in after] == [x["student_no"] for x in before]
    assert [x["created_at"] for x in after] == [x["created_at"] for x in before]
    for row in after:
        for f in CLIENT_FIELDS:
            assert row[f] is None, f
        assert row["shared_device_count"] is None  # 标记随之消失
        assert row["shared_ip_count"] is None
    assert _db_count(sid) == 2
    s = client.get(f"/api/sessions/{sid}", headers=auth).json()
    assert s["checkin_count"] == 2


def test_clear_only_affects_the_given_session(client, auth) -> None:
    code1, sid1 = _session(client, auth, "甲")
    code2, sid2 = _session(client, auth, "乙")
    _fill(client, auth, ["9100051"], code1)
    assert _checkin(client, code2, "9100051", info=_client_info()).status_code == 200
    client.post(f"/api/sessions/{sid1}/client-info:clear", headers=auth)
    assert _rows(client, auth, sid1)[0]["device_id"] is None
    assert _rows(client, auth, sid2)[0]["device_id"] is not None


def test_clear_is_idempotent_and_counts_only_rows_that_had_info(client, auth) -> None:
    code, sid = _session(client, auth)
    _member(client, auth, "9100061")
    _member(client, auth, "9100062")
    assert _checkin(client, code, "9100061", info=_client_info()).status_code == 200
    assert _checkin(client, code, "9100062", info=None).status_code == 200  # 本来就没记
    first = client.post(f"/api/sessions/{sid}/client-info:clear", headers=auth)
    assert first.json() == {"cleared": 1}
    second = client.post(f"/api/sessions/{sid}/client-info:clear", headers=auth)
    assert second.status_code == 200
    assert second.json() == {"cleared": 0}


def test_clear_unknown_session_is_404(client, auth) -> None:
    assert client.post("/api/sessions/999999/client-info:clear", headers=auth).status_code == 404


def test_clear_rejects_out_of_range_id_with_422(client, auth) -> None:
    r = client.post("/api/sessions/99999999999999999999/client-info:clear", headers=auth)
    assert r.status_code == 422


def test_clear_requires_admin(client, auth) -> None:
    code, sid = _session(client, auth)
    assert client.post(f"/api/sessions/{sid}/client-info:clear").status_code == 401
    bad = {"Authorization": "Bearer not-a-token"}
    assert client.post(f"/api/sessions/{sid}/client-info:clear", headers=bad).status_code == 401


def test_clear_audit_log_has_session_id_and_count_but_no_personal_data(
    client, auth, caplog
) -> None:
    code, sid = _session(client, auth)
    did = str(uuid.uuid4())
    _fill(client, auth, ["9100071"], code, did)
    with caplog.at_level(logging.INFO):
        client.post(f"/api/sessions/{sid}/client-info:clear", headers=auth)
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert str(sid) in text
    assert "1" in text
    for needle in (did, "9100071", "Chrome", "Windows", "testclient"):
        assert needle not in text, needle


def test_deleting_a_session_still_works_with_client_info_present(client, auth) -> None:
    code, sid = _session(client, auth)
    _fill(client, auth, ["9100081"], code)
    assert client.delete(f"/api/sessions/{sid}", headers=auth).status_code == 204
    assert _db_count(sid) == 0


def test_client_info_survives_json_roundtrip_of_listing(client, auth, one) -> None:
    """名单接口可被 JSON 序列化(Decimal / None 等不会让序列化 500)。"""
    no, code, sid = one
    info = _client_info(geo_status="granted", geo_lat=1.5, geo_lng=2.5, geo_accuracy_m=10)
    assert _checkin(client, code, no, info=info).status_code == 200
    r = client.get(f"/api/sessions/{sid}/checkins", headers=auth)
    json.loads(r.text)


def test_device_id_is_stored_lowercase_so_case_does_not_split_one_device(client, auth) -> None:
    """同一个 UUID 大小写不同不能被算成两台设备(否则共用设备标记被大小写绕过)。"""
    for no in ("9100091", "9100092"):
        _member(client, auth, no)
    code, sid = _session(client, auth)
    did = str(uuid.uuid4())
    assert _checkin(client, code, "9100091", info=_client_info(device_id=did)).status_code == 200
    assert (
        _checkin(client, code, "9100092", info=_client_info(device_id=did.upper())).status_code
        == 200
    )
    rows = _rows(client, auth, sid)
    assert {r["device_id"] for r in rows} == {did}
    assert [r["shared_device_count"] for r in rows] == [2, 2]


# ---------- 审阅 PR #17 回归:M1 / M2 / M4 ----------


def test_long_browser_version_does_not_500(client, auth, one) -> None:
    """构造的 UA 可以让解析出的 browser 超过列宽(48):不能因此给公开端点 500。

    500 还会成为「学号是否存在/活跃」的旁路信号(有效码+无效学号=404,有效码+有效学号=500)。
    """
    no, code, sid = one
    ua = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/" + "9" * 60 + " Safari/537.36"
    )
    r = _checkin(client, code, no, ua=ua, info=_client_info())
    assert r.status_code == 200
    row = _rows(client, auth, sid)[0]
    assert row["browser"] is not None
    assert len(row["browser"]) <= 48
    # 已签到后用同一个 UA 重试:仍然是 200 duplicate,而不是 500
    assert _checkin(client, code, no, ua=ua, info=_client_info()).status_code == 200
    # 有效码 + 不存在的学号仍然是 404(不能被 500 取代,否则成为枚举旁路)
    assert _checkin(client, code, "no-such-student", ua=ua, info=_client_info()).status_code == 404


def test_very_long_user_agent_is_truncated_not_500(client, auth, one) -> None:
    """2KB 的 UA 必须被截断到列宽 512,而不是 DataError → 500(变异 B20 证明 sanitize 是必需的)。"""
    no, code, sid = one
    ua = DESKTOP + " " + "A" * 2000
    assert _checkin(client, code, no, ua=ua, info=_client_info()).status_code == 200
    row = _rows(client, auth, sid)[0]
    assert len(row["user_agent"]) == 512


def test_mobile_403_does_not_consume_per_student_checkin_quota(
    client, auth, one, monkeypatch
) -> None:
    """被拒的手机请求不消耗「IP+学号」签到额度(否则一台手机把同 IP 电脑用户的额度挤掉)。

    conftest 把默认限流调到 1000,所以这里必须显式调小,否则测试空转(审阅 M4)。
    """
    s = get_settings()
    monkeypatch.setattr(s, "checkin_rate_limit", 2)
    monkeypatch.setattr(s, "public_ip_rate_limit", 1000)
    no, code, _ = one
    for _ in range(10):
        assert _checkin(client, code, no, ua=IPHONE).status_code == 403
    assert _checkin(client, code, no, info=_client_info()).status_code == 200


def test_mobile_403_counts_toward_global_ip_window(client, auth, one, monkeypatch) -> None:
    """被拒的手机请求【计入】全局 IP 窗口:否则手机 UA 成了不限量的请求/解析通道。

    代价是同 NAT 下手机误操作会消耗少量共享额度;默认 120/min 下可接受(取舍见 README)。
    """
    s = get_settings()
    monkeypatch.setattr(s, "checkin_rate_limit", 1000)
    monkeypatch.setattr(s, "public_ip_rate_limit", 3)
    no, code, _ = one
    for _ in range(3):
        assert _checkin(client, code, no, ua=IPHONE).status_code == 403
    assert _checkin(client, code, no, info=_client_info()).status_code == 429


def test_clear_audit_log_is_emitted_with_default_logging(client, auth, caplog) -> None:
    """清除的审计日志必须在【默认日志配置】下真的输出。

    此前用 logger.info,而应用没有 logging 配置、root 级别是 WARNING,日志一条都不落盘;
    测试却用 caplog.at_level(INFO) 人为抬高级别,因而空转(审阅 M2)。
    """
    code, sid = _session(client, auth)
    _fill(client, auth, ["9100201"], code)
    caplog.clear()
    assert client.post(f"/api/sessions/{sid}/client-info:clear", headers=auth).status_code == 200
    audit = [r for r in caplog.records if r.name == "acm.audit"]
    assert audit, "默认日志级别下没有输出 acm.audit 的清除审计日志"
    assert str(sid) in audit[0].getMessage()


def test_different_client_ips_are_stored_and_not_shared(app, client) -> None:
    """来源 IP 能真正区分(此前注释声称无法构造,导致这一维度没有测试)。"""
    from fastapi.testclient import TestClient

    c1 = TestClient(app, client=("10.1.1.1", 1111))
    c2 = TestClient(app, client=("10.2.2.2", 2222))
    tok = c1.post("/api/auth/login", json={"password": PASSWORD}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    for no in ("9100101", "9100102"):
        assert (
            c1.post(
                "/api/members",
                headers=h,
                json={"student_no": no, "name": "甲", "class_name": "班"},
            ).status_code
            == 201
        )
    sess = c1.post("/api/sessions", headers=h, json={"title": "IP 维度"}).json()
    for c, no in ((c1, "9100101"), (c2, "9100102")):
        r = c.post(
            "/api/public/checkins",
            json={"code": sess["code"], "student_no": no, "client": _client_info()},
            headers={"User-Agent": DESKTOP},
        )
        assert r.status_code == 200
    rows = c1.get(f"/api/sessions/{sess['id']}/checkins", headers=h).json()["items"]
    assert {r["ip"] for r in rows} == {"10.1.1.1", "10.2.2.2"}
    assert [r["shared_ip_count"] for r in rows] == [1, 1]


def test_long_client_host_is_truncated_to_column_width(app) -> None:
    """来源地址来自反代头/连接信息,同样不可信:超过 45 字符必须截断,不能 500。"""
    from fastapi.testclient import TestClient

    c = TestClient(app, client=("H" * 2000, 1111))
    tok = c.post("/api/auth/login", json={"password": PASSWORD}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    assert (
        c.post(
            "/api/members",
            headers=h,
            json={"student_no": "9100301", "name": "甲", "class_name": "班"},
        ).status_code
        == 201
    )
    sess = c.post("/api/sessions", headers=h, json={"title": "长 host"}).json()
    r = c.post(
        "/api/public/checkins",
        json={"code": sess["code"], "student_no": "9100301", "client": _client_info()},
        headers={"User-Agent": DESKTOP},
    )
    assert r.status_code == 200
    row = c.get(f"/api/sessions/{sess['id']}/checkins", headers=h).json()["items"][0]
    assert len(row["ip"]) == 45
