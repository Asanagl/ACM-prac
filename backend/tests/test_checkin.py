"""Phase 3 公开签到测试:幂等、防枚举、关闭拒签、限流、真实并发(进程级)。

并发验收(用户指定必测):真实 uvicorn 子进程 + 60 并发同学号同场次
→ 全部 200(1 个 ok + 59 个 duplicate),DB 恰 1 行。
"""

import contextlib
import os
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.redis import get_redis
from app.db.session import get_session_factory
from app.models.checkin import Checkin
from app.services.ratelimit import hit_rate_limit

PASSWORD = "test-admin-password"  # 与 conftest.py 保持一致
STUDENT = "2023010199"


@pytest.fixture()
def auth(client: TestClient) -> dict[str, str]:
    token = client.post("/api/auth/login", json={"password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def member_and_session(client: TestClient, auth: dict) -> tuple[str, str, int]:
    """一个活跃成员 + 一个 open 场次 → (student_no, code, session_id)。"""
    resp = client.post(
        "/api/members",
        headers=auth,
        json={"student_no": STUDENT, "name": "签到测试", "class_name": "测试班"},
    )
    assert resp.status_code == 201
    sess = client.post("/api/sessions", headers=auth, json={"title": "签到测试场"}).json()
    return STUDENT, sess["code"], sess["id"]


def _checkin(client: TestClient, code: str, student_no: str):
    return client.post("/api/public/checkins", json={"code": code, "student_no": student_no})


def _db_checkin_count(session_id: int | None = None) -> int:
    with get_session_factory()() as db:
        stmt = select(func.count()).select_from(Checkin)
        if session_id is not None:
            stmt = stmt.where(Checkin.session_id == session_id)
        return db.execute(stmt).scalar_one()


# ---------- 幂等与状态 ----------


def test_checkin_ok_then_duplicate_idempotent(
    client: TestClient, member_and_session: tuple
) -> None:
    student, code, sid = member_and_session
    r1 = _checkin(client, code, student)
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["status"] == "ok"
    assert body1["session_title"] == "签到测试场"

    r2 = _checkin(client, code, student)
    assert r2.status_code == 200  # 幂等:重复签到仍 200
    body2 = r2.json()
    assert body2["status"] == "duplicate"
    assert body2["checked_in_at"] == body1["checked_in_at"]  # 回显首次签到时间
    assert _db_checkin_count(sid) == 1


def test_checkin_closed_session_409(
    client: TestClient, auth: dict, member_and_session: tuple
) -> None:
    student, code, sid = member_and_session
    client.patch(f"/api/sessions/{sid}", headers=auth, json={"status": "closed"})
    resp = _checkin(client, code, student)
    assert resp.status_code == 409
    assert _db_checkin_count(sid) == 0


# ---------- 防枚举(404 不可区分) ----------


def test_checkin_404_indistinguishable(
    client: TestClient, auth: dict, member_and_session: tuple
) -> None:
    student, code, _sid = member_and_session
    bad_code = _checkin(client, "NOSUCHCODE", student)
    bad_student = _checkin(client, code, "0000000000")
    assert bad_code.status_code == bad_student.status_code == 404
    assert bad_code.json() == bad_student.json()  # 响应体完全一致,不可区分


def test_checkin_soft_deleted_member_404_same_wording(
    client: TestClient, auth: dict, member_and_session: tuple
) -> None:
    student, code, _sid = member_and_session
    members = client.get("/api/members", headers=auth, params={"q": student}).json()["items"]
    assert client.delete(f"/api/members/{members[0]['id']}", headers=auth).status_code == 204
    resp = _checkin(client, code, student)
    assert resp.status_code == 404
    bad_code = _checkin(client, "NOSUCHCODE", student)
    assert resp.json() == bad_code.json()  # 与"码无效"同话术


# ---------- 限流 ----------


def test_hit_rate_limit_sliding_window() -> None:
    """限流器单元:窗口内超限拒绝,清空后恢复。"""
    key = "acm:rl:test-unit"
    assert hit_rate_limit(key, limit=2, window_seconds=60) is False
    assert hit_rate_limit(key, limit=2, window_seconds=60) is False
    assert hit_rate_limit(key, limit=2, window_seconds=60) is True
    get_redis().flushdb()
    assert hit_rate_limit(key, limit=2, window_seconds=60) is False


def test_checkin_rate_limit_429(client: TestClient, member_and_session, monkeypatch) -> None:
    student, code, _sid = member_and_session
    monkeypatch.setattr(get_settings(), "checkin_rate_limit", 3)
    codes = [_checkin(client, code, student).status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200]  # ok + duplicate + duplicate
    assert codes[3] == 429 and codes[4] == 429


def test_login_rate_limit_429(client: TestClient, monkeypatch) -> None:
    """登录限流(Phase 1 审阅决策落地):每 IP 窗口内超限 → 429。"""
    monkeypatch.setattr(get_settings(), "login_rate_limit", 3)
    codes = [
        client.post("/api/auth/login", json={"password": "wrong-pass"}).status_code
        for _ in range(5)
    ]
    assert codes[:3] == [401, 401, 401]
    assert codes[3] == 429 and codes[4] == 429


# ---------- 签到名单 ----------


def test_session_checkins_list(client: TestClient, auth: dict, member_and_session: tuple) -> None:
    student, code, sid = member_and_session
    client.post("/api/members", headers=auth, json={"student_no": "2023010200", "name": "李四"})
    assert _checkin(client, code, student).status_code == 200
    assert _checkin(client, code, "2023010200").status_code == 200

    body = client.get(f"/api/sessions/{sid}/checkins", headers=auth).json()
    assert body["total"] == 2
    assert {i["student_no"] for i in body["items"]} == {student, "2023010200"}
    assert all(i["name"] for i in body["items"])  # 姓名快照在列


# ---------- 真实并发(进程级,用户指定必测) ----------


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.contextmanager
def _run_uvicorn(extra_env: dict[str, str] | None = None):
    """真实 uvicorn 子进程(继承测试 env:测试库 / redis db15 / 放宽的限流),可叠加环境覆盖。"""
    port = _free_port()
    backend_dir = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env.update(extra_env or {})
    proc = subprocess.Popen(  # noqa: S603 -- 固定 argv(sys.executable + 常量参数),无不可信输入
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=backend_dir,
        env=env,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                httpx.get(base + "/api/health", timeout=0.5)
                break
            except httpx.TransportError:
                time.sleep(0.1)
        else:
            pytest.fail("uvicorn 子进程启动失败")
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.fixture()
def live_server():
    with _run_uvicorn() as base:
        yield base


@pytest.fixture()
def tiny_pool_server():
    """连接池容量仅 3(2+1)的真实服务:任何"持连接跨线程池边界"的写法都会在并发下卡死。"""
    with _run_uvicorn({"DB_POOL_SIZE": "2", "DB_MAX_OVERFLOW": "1"}) as base:
        yield base


def test_concurrent_same_student_single_row(
    live_server: str, client: TestClient, member_and_session: tuple
) -> None:
    """60 并发同学号同场次同时签到:全部 200、恰 1 个 ok、DB 恰 1 行。"""
    student, code, sid = member_and_session
    n = 60

    def hit(_: int):
        r = httpx.post(
            live_server + "/api/public/checkins",
            json={"code": code, "student_no": student},
            timeout=30,
        )
        return r.status_code, (r.json().get("status") if r.status_code == 200 else None)

    with ThreadPoolExecutor(max_workers=n) as pool:
        results = list(pool.map(hit, range(n)))

    statuses = [sc for sc, _ in results]
    assert set(statuses) == {200}, f"存在非 200 响应:{statuses}"
    kinds = [s for _, s in results]
    assert kinds.count("ok") == 1, f"首签应恰 1 次:{kinds.count('ok')}"
    assert kinds.count("duplicate") == n - 1
    assert _db_checkin_count(sid) == 1  # 不丢不重:数据库恰好一行


# ---------- 连接池/线程池死锁回归(审阅线索 → 本地复现的真缺陷) ----------


def _burst(n: int, call) -> list:
    """n 个线程在 Barrier 处就位后同时发起 call(i);异常(含超时)折算为 ("ERR", 类型名)。"""
    barrier = threading.Barrier(n)

    def run(i: int):
        barrier.wait(timeout=30)
        try:
            return call(i)
        except Exception as exc:  # noqa: BLE001 - 需统计一切失败形态(超时即死锁症状)
            return ("ERR", type(exc).__name__)

    with ThreadPoolExecutor(max_workers=n) as pool:
        return list(pool.map(run, range(n)))


def test_no_pool_deadlock_on_duplicate_checkin_path(
    tiny_pool_server: str, member_and_session: tuple
) -> None:
    """重复签到分支:80 并发(> anyio 默认 40 线程令牌)打容量仅 3 的连接池,必须全部 200。

    缺陷机理:该分支末尾的回查 SELECT 重新开启事务,连接被持有到响应序列化之后;而同步端点的
    响应校验还需再申请一个线程池令牌 —— 持连接者等令牌、持令牌者等连接,互相等死。
    """
    student, code, _sid = member_and_session
    url = tiny_pool_server + "/api/public/checkins"
    payload = {"code": code, "student_no": student}
    assert httpx.post(url, json=payload, timeout=20).json()["status"] == "ok"  # 之后全走 duplicate

    results = _burst(80, lambda _i: httpx.post(url, json=payload, timeout=20).status_code)
    assert results == [200] * 80, (
        f"出现非 200(死锁/超时症状):{[r for r in results if r != 200][:5]}"
    )


def test_no_pool_deadlock_on_admin_read_path(tiny_pool_server: str, auth: dict) -> None:
    """管理端只读端点同理:正常返回时事务不得保持打开。"""
    url = tiny_pool_server + "/api/members"
    results = _burst(80, lambda _i: httpx.get(url, headers=auth, timeout=20).status_code)
    assert results == [200] * 80, (
        f"出现非 200(死锁/超时症状):{[r for r in results if r != 200][:5]}"
    )


# ---------- Phase 3 审阅修复的回归测试 ----------


@pytest.mark.parametrize(
    "bad",
    ["ab\x00cd", "ab\u0000cd1234", "ſſſſſſſſ", "ＡＢＣＤ２３４５", "AB CD", "ab\ncd12", "<script>"],
)
def test_public_endpoints_reject_malformed_code_without_500(client: TestClient, bad: str) -> None:
    """NUL/控制字符/非 ASCII/空白的签到码:一律 4xx(绝不能 500),且不泄漏任何信息。"""
    r1 = client.post("/api/public/checkins", json={"code": bad, "student_no": "2023010101"})
    assert r1.status_code in (404, 422), f"POST code={bad!r} → {r1.status_code}"
    # 真实攻击者发的是百分号编码(%00、%0A);原始控制字符会被 httpx 客户端在发出前就拒掉,
    # 请求到不了服务端,测不到任何东西
    r2 = client.get(f"/api/public/sessions/{quote(bad, safe='')}")
    assert r2.status_code in (404, 422), f"GET code={bad!r} → {r2.status_code}"


@pytest.mark.parametrize("bad", ["20230\x0001", "2023\n0101", "\x00", "2023\x1b0101"])
def test_checkin_rejects_control_chars_in_student_no(
    client: TestClient, member_and_session: tuple, bad: str
) -> None:
    _student, code, _sid = member_and_session
    r = client.post("/api/public/checkins", json={"code": code, "student_no": bad})
    assert r.status_code in (404, 422), f"student_no={bad!r} → {r.status_code}"


def test_checkin_code_is_case_insensitive_but_ascii_only(
    client: TestClient, member_and_session: tuple
) -> None:
    """合法码允许小写(成员手输体验);修复不得误伤这一点。"""
    student, code, _sid = member_and_session
    r = client.post("/api/public/checkins", json={"code": code.lower(), "student_no": student})
    assert r.status_code == 200


def test_ip_level_rate_limit_catches_student_no_rotation(
    client: TestClient, member_and_session: tuple, monkeypatch
) -> None:
    """限流键含学号时,轮换学号可绕过;需再有一道按 IP 的全局窗口兜底。"""
    _student, code, _sid = member_and_session
    monkeypatch.setattr(get_settings(), "public_ip_rate_limit", 5)
    codes = [
        client.post(
            "/api/public/checkins", json={"code": code, "student_no": f"rot{i:04d}"}
        ).status_code
        for i in range(8)
    ]
    assert codes[:5] == [404] * 5  # 学号不存在 → 404,但已计入 IP 窗口
    assert codes[5:] == [429] * 3, f"轮换学号未被 IP 窗口拦截:{codes}"


def test_ip_level_rate_limit_covers_get_public_session(client: TestClient, monkeypatch) -> None:
    """GET 公开端点此前完全无限流,可无限试码。"""
    monkeypatch.setattr(get_settings(), "public_ip_rate_limit", 4)
    codes = [client.get("/api/public/sessions/NOSUCHCD").status_code for _ in range(7)]
    assert codes[:4] == [404] * 4
    assert codes[4:] == [429] * 3, f"GET 公开端点未限流:{codes}"


def test_sessions_blank_title_rejected(client: TestClient, auth: dict) -> None:
    """纯空白标题:min_length 在 strip 之前校验,曾得到 201 + 空标题。"""
    r = client.post("/api/sessions", headers=auth, json={"title": "   "})
    assert r.status_code == 422


def test_unicode_case_folding_does_not_alias_valid_code(
    client: TestClient, auth: dict, member_and_session: tuple
) -> None:
    """str.upper() 会把 'ſ'(U+017F)折叠成 'S':把合法码里的 S 换成 ſ 不应仍然有效。

    码熵不受影响,但「看起来不同的输入被当成同一个码」不是预期行为,
    且会让限流键/缓存键与用户所见不一致。
    """
    student, _code, sid = member_and_session
    # 造一个确定含 'S' 的码:换码直到含 S(码空间含 S,几次内必中)
    for _ in range(200):
        code = client.post(f"/api/sessions/{sid}/code:regenerate", headers=auth).json()["code"]
        if "S" in code:
            break
    else:
        pytest.skip("200 次换码未出现 S(概率极低)")
    aliased = code.replace("S", "ſ", 1)
    assert aliased != code
    r = client.post("/api/public/checkins", json={"code": aliased, "student_no": student})
    assert r.status_code in (404, 422), f"ſ 被折叠成 S 后仍命中合法码:{r.status_code}"
