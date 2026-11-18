"""Phase 2 成员管理测试:CRUD、CSV 导入(脏行/编码/upsert)、学号唯一并发。

学号 = 自然键(CLAUDE.md 决策 9):重复学号的并发写入必须恰好一行存活,
唯一性由 DB UNIQUE 约束保证(服务层只翻译 IntegrityError → 409)。
"""

import csv
import io
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db.session import get_session_factory
from app.models.member import Member
from app.services.member_service import MAX_IMPORT_ROWS

PASSWORD = "test-admin-password"  # 与 conftest.py 保持一致


@pytest.fixture()
def auth(client: TestClient) -> dict[str, str]:
    token = client.post("/api/auth/login", json={"password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _csv_bytes(
    rows: list[list], header: tuple[str, ...] | None = ("学号", "姓名", "班级"), encoding="utf-8"
) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    if header is not None:
        writer.writerow(header)
    writer.writerows(rows)
    return buf.getvalue().encode(encoding)


def _import(client: TestClient, auth: dict, data: bytes):
    return client.post(
        "/api/members/import", headers=auth, files={"file": ("members.csv", data, "text/csv")}
    )


def _create(
    client: TestClient, auth: dict, student_no="2023010101", name="张三", class_name="计科2301"
):
    return client.post(
        "/api/members",
        headers=auth,
        json={"student_no": student_no, "name": name, "class_name": class_name},
    )


# ---------- CRUD ----------


def test_create_member_201(client: TestClient, auth: dict) -> None:
    resp = _create(client, auth)
    assert resp.status_code == 201
    data = resp.json()
    assert data["student_no"] == "2023010101"
    assert data["name"] == "张三"
    assert data["class_name"] == "计科2301"
    assert data["is_active"] is True
    assert data["id"] > 0


def test_create_duplicate_student_no_409(client: TestClient, auth: dict) -> None:
    assert _create(client, auth).status_code == 201
    resp = _create(client, auth, name="李四")
    assert resp.status_code == 409
    assert "学号已存在" in resp.json()["detail"]


def test_create_blank_student_no_422(client: TestClient, auth: dict) -> None:
    # 纯空白绕过 schema min_length,由服务层 strip 后拦截
    assert _create(client, auth, student_no="   ").status_code == 422


def test_list_pagination_and_search(client: TestClient, auth: dict) -> None:
    for i in range(5):
        _create(client, auth, student_no=f"202301010{i}", name=f"成员{i}")

    body = client.get("/api/members", headers=auth, params={"page": 1, "size": 2}).json()
    assert body["total"] == 5
    assert len(body["items"]) == 2
    assert body["page"] == 1 and body["size"] == 2

    body = client.get("/api/members", headers=auth, params={"page": 3, "size": 2}).json()
    assert len(body["items"]) == 1  # 尾页

    body = client.get("/api/members", headers=auth, params={"q": "成员3"}).json()
    assert body["total"] == 1 and body["items"][0]["name"] == "成员3"

    body = client.get("/api/members", headers=auth, params={"q": "2023010104"}).json()
    assert body["total"] == 1  # 学号搜索


def test_soft_delete(client: TestClient, auth: dict) -> None:
    member_id = _create(client, auth).json()["id"]
    assert client.delete(f"/api/members/{member_id}", headers=auth).status_code == 204
    assert client.get("/api/members", headers=auth).json()["total"] == 0  # 列表不再出现
    assert client.delete(f"/api/members/{member_id}", headers=auth).status_code == 404  # 重复删
    with get_session_factory()() as db:  # 行仍在(软删,保历史)
        row = db.execute(select(Member).where(Member.id == member_id)).scalar_one()
        assert row.is_active is False


def test_delete_nonexistent_404(client: TestClient, auth: dict) -> None:
    assert client.delete("/api/members/999999", headers=auth).status_code == 404


# ---------- CSV 导入 ----------


def test_import_clean_csv(client: TestClient, auth: dict) -> None:
    data = _csv_bytes([["2023010101", "张三", "计科2301"], ["2023010102", "李四", "计科2302"]])
    resp = _import(client, auth, data)
    assert resp.status_code == 200
    report = resp.json()
    assert report["imported"] == 2
    assert report["updated"] == 0 and report["skipped"] == 0 and report["errors"] == []
    assert client.get("/api/members", headers=auth).json()["total"] == 2


def test_import_dirty_rows(client: TestClient, auth: dict) -> None:
    data = _csv_bytes(
        [
            ["2023010101", "张三", "计科2301"],  # 行2 正常
            ["", "无学号", "x"],  # 行3 缺学号
            ["2023010103", "", "x"],  # 行4 缺姓名
            ["9" * 33, "超长学号", "x"],  # 行5 学号超长
            [],  # 行6 整行空白 → skipped
            ["2023010101", "文件内重复", "x"],  # 行7 文件内学号重复
            ["2023010104", "王五", None],  # 行8 正常(班级可空)
        ]
    )
    report = _import(client, auth, data).json()
    assert report["imported"] == 2
    assert report["skipped"] == 1
    assert [e["row"] for e in report["errors"]] == [3, 4, 5, 7]
    assert "缺少学号" in report["errors"][0]["reason"]
    assert "文件内学号重复" in report["errors"][3]["reason"]
    assert client.get("/api/members", headers=auth).json()["total"] == 2


def test_import_existing_updates_and_revives(client: TestClient, auth: dict) -> None:
    """已存在学号 = 同一人:更新姓名/班级、复活软删,计 updated(维护者决策)。"""
    member_id = _create(client, auth, name="旧名", class_name="旧班").json()["id"]
    assert client.delete(f"/api/members/{member_id}", headers=auth).status_code == 204

    report = _import(client, auth, _csv_bytes([["2023010101", "新名", "新班"]])).json()
    assert report["imported"] == 0 and report["updated"] == 1

    items = client.get("/api/members", headers=auth, params={"q": "2023010101"}).json()["items"]
    assert len(items) == 1
    assert items[0]["name"] == "新名" and items[0]["class_name"] == "新班"
    assert items[0]["is_active"] is True
    with get_session_factory()() as db:  # 没有新增行(自然键去重)
        assert db.execute(select(func.count()).select_from(Member)).scalar_one() == 1


def test_import_gbk_and_utf8_bom(client: TestClient, auth: dict) -> None:
    gbk = _csv_bytes([["2023010101", "张三", "计科2301"]], encoding="gbk")
    assert _import(client, auth, gbk).json()["imported"] == 1
    bom = b"\xef\xbb\xbf" + _csv_bytes([["2023010102", "李四", "计科2302"]])
    assert _import(client, auth, bom).json()["imported"] == 1


def test_import_column_order_and_extra_columns(client: TestClient, auth: dict) -> None:
    """表头列序不限、未识别列忽略、「班级」列可缺省。"""
    text = "邮箱,姓名,学号\na@b.c,张三,2023010101\n"
    report = _import(client, auth, text.encode("utf-8")).json()
    assert report["imported"] == 1
    items = client.get("/api/members", headers=auth, params={"q": "2023010101"}).json()["items"]
    assert items[0]["name"] == "张三"
    assert items[0]["class_name"] is None


def test_import_missing_header_400(client: TestClient, auth: dict) -> None:
    resp = _import(client, auth, _csv_bytes([["1", "2", "3"]], header=("a", "b", "c")))
    assert resp.status_code == 400
    assert "表头" in resp.json()["detail"]


def test_import_too_large_413(client: TestClient, auth: dict) -> None:
    big = _csv_bytes([[f"2023{i:07d}", f"成员{i}", "计科2301"] for i in range(150000)])
    assert len(big) > 2 * 1024 * 1024  # 确保确实越过上限
    assert _import(client, auth, big).status_code == 413


# ---------- 学号唯一约束:并发 ----------


def test_concurrent_create_same_student_no(client: TestClient, auth: dict) -> None:
    """16 线程同学号并发创建(Barrier 保证同时触发,审阅建议强化:排除碰巧串行化通过)。

    → 恰 1 个 201、其余 409、DB 恰 1 行。
    """
    n = 16
    barrier = threading.Barrier(n)

    def attempt(_: int) -> int:
        barrier.wait(timeout=10)  # 全部就位后同时发起
        return client.post(
            "/api/members",
            headers=auth,
            json={"student_no": "2023999999", "name": "并发", "class_name": None},
        ).status_code

    with ThreadPoolExecutor(max_workers=n) as pool:
        codes = list(pool.map(attempt, range(n)))

    assert codes.count(201) == 1, f"并发下应恰好 1 个成功,实际:{codes}"
    assert codes.count(409) == n - 1
    with get_session_factory()() as db:
        count = db.execute(
            select(func.count()).select_from(Member).where(Member.student_no == "2023999999")
        ).scalar_one()
    assert count == 1


# ---------- Phase 2 审阅修复的回归测试 ----------


def test_list_members_page_cap_422(client: TestClient, auth: dict) -> None:
    """L1:巨值 page 被参数上限拦截(422),不再穿透到 OFFSET bigint 溢出 → 500。"""
    resp = client.get("/api/members", headers=auth, params={"page": 10**19})
    assert resp.status_code == 422


def test_import_row_limit_400(client: TestClient, auth: dict) -> None:
    """L3:字节数未超 2MB 但行数超上限 → 400(N+1 导入成本必须有界)。"""
    over = MAX_IMPORT_ROWS + 1
    data = _csv_bytes([[f"S{i:08d}", f"成员{i}", "x"] for i in range(over)])
    assert len(data) < 2 * 1024 * 1024  # 前提:未触发字节上限,命中的是行数上限
    resp = _import(client, auth, data)
    assert resp.status_code == 400
    assert "行数超过上限" in resp.json()["detail"]


def test_import_mid_loop_conflict_409_not_500(client: TestClient, auth: dict) -> None:
    """M1 回归:并发事务在导入中途提交同一学号 → autoflush 冲突被捕获,返回 409 而非 500。

    机制:blocker 线程先 flush 未提交的冲突行并持有行锁;导入文件第 3 行的 SELECT
    触发对第 2 行 pending INSERT 的 autoflush → 阻塞在 blocker 的行锁上;blocker
    提交后唯一键冲突在循环中途(而非末尾 commit 处)爆出 —— 即审阅复现的 M1 场景。
    """
    ready = threading.Event()

    def blocker() -> None:
        with get_session_factory()() as s2:
            s2.add(Member(student_no="RACE000001", name="并发提交者"))
            s2.flush()  # 持有行锁,未提交
            ready.set()
            time.sleep(1.5)  # 等导入事务进入中途阻塞
            s2.commit()  # 提交 → 导入事务的 INSERT 撞唯一键

    t = threading.Thread(target=blocker, daemon=True)
    t.start()
    assert ready.wait(timeout=5)
    data = _csv_bytes([["A0000001", "第一行"], ["RACE000001", "第二行"], ["A0000003", "第三行"]])
    resp = _import(client, auth, data)
    t.join(timeout=5)
    assert resp.status_code == 409, f"M1:中途冲突应 409,实际 {resp.status_code}"
    # 整文件事务回滚:第一行也不留半状态;库中仅 blocker 提交的 1 行
    with get_session_factory()() as db:
        count = db.execute(select(func.count()).select_from(Member)).scalar_one()
    assert count == 1
