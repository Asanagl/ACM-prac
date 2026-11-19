"""Phase 5 看板测试:排行聚合正确性(用户指定必测)+ 签到率口径回归。

方法:先手算已知种子数据的期望值写进测试,再验证实现 —— 不用被测聚合去验证被测聚合。

种子数据(5 名成员 × 4 场次)的签到矩阵(✓=签到):
            S1  S2  S3  S4  S5
  场次 A     ✓   ✓   ✓   ✓   .
  场次 B     ✓   ✓   ✓   .   .
  场次 C     ✓   ✓   .   .   .
  场次 D     ✓   .   .   .   .
手算排行(次数降序、学号升序):
  S1=4, S2=3, S3=2, S4=1, S5=0(未签过到不上榜)
手算每场签到数:A=4 B=3 C=2 D=1;创建时 5 名成员全活跃 → roster_size=5
手算签到率:A=0.8 B=0.6 C=0.4 D=0.2
"""

import pytest
from fastapi.testclient import TestClient

PASSWORD = "test-admin-password"
MATRIX = {"A": ["S1", "S2", "S3", "S4"], "B": ["S1", "S2", "S3"], "C": ["S1", "S2"], "D": ["S1"]}


@pytest.fixture()
def auth(client: TestClient) -> dict[str, str]:
    token = client.post("/api/auth/login", json={"password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _seed(client: TestClient, auth: dict, matrix: dict[str, list[str]] = MATRIX) -> dict[str, int]:
    """按矩阵造数据,返回 {场次名: session_id}。成员 S1..S5 先于所有场次创建。"""
    for i in range(1, 6):
        client.post("/api/members", headers=auth, json={"student_no": f"S{i}", "name": f"成员{i}"})
    ids: dict[str, int] = {}
    for name, students in matrix.items():
        sess = client.post("/api/sessions", headers=auth, json={"title": f"场次{name}"}).json()
        ids[name] = sess["id"]
        for no in students:
            r = client.post("/api/public/checkins", json={"code": sess["code"], "student_no": no})
            assert r.status_code == 200
    return ids


def _board(client: TestClient, auth: dict, **params):
    return client.get("/api/dashboard/leaderboard", headers=auth, params=params)


def _rates(client: TestClient, auth: dict, **params):
    return client.get("/api/dashboard/sessions", headers=auth, params=params)


# ---------- 排行:聚合正确性 ----------


def test_leaderboard_exact_order_and_counts(client: TestClient, auth: dict) -> None:
    _seed(client, auth)
    rows = _board(client, auth).json()
    assert [(r["rank"], r["student_no"], r["count"]) for r in rows] == [
        (1, "S1", 4),
        (2, "S2", 3),
        (3, "S3", 2),
        (4, "S4", 1),
    ], "S5 从未签到,不应上榜"
    assert rows[0]["name"] == "成员1"


def test_leaderboard_ties_broken_by_student_no_ascending(client: TestClient, auth: dict) -> None:
    """并列时按学号升序,保证每次请求顺序完全确定(否则分页/截断会抖动)。"""
    _seed(client, auth, {"A": ["S3", "S1", "S2"]})  # 三人都是 1 次
    rows = _board(client, auth).json()
    assert [r["student_no"] for r in rows] == ["S1", "S2", "S3"]
    assert [r["count"] for r in rows] == [1, 1, 1]
    # 并列的名次:rank 是位置序号(1,2,3),不是并列名次 —— 与"按学号排序"的确定性一致
    assert [r["rank"] for r in rows] == [1, 2, 3]


def test_leaderboard_tie_order_is_deterministic_for_many_ties(
    client: TestClient, auth: dict
) -> None:
    """并列顺序必须是学号升序,而不是 GROUP BY 的偶然顺序。

    3 个并列者(上一个测试)偶然排对的概率不低,变异验证实测【没能抓住】"去掉学号排序"。
    这里用 12 名并列者且故意乱序签到:去掉 ORDER BY student_no 后实测顺序是哈希分组的
    随机排列(如 T7,T4,T6,T2,...),恰好等于学号升序的概率 ≈ 1/12! —— 可靠地区分两种实现。
    """
    nos = [f"T{i:02d}" for i in range(1, 13)]
    for no in nos:
        client.post("/api/members", headers=auth, json={"student_no": no, "name": f"n{no}"})
    sess = client.post("/api/sessions", headers=auth, json={"title": "多并列"}).json()
    scrambled = [nos[i] for i in (7, 2, 10, 0, 5, 11, 3, 8, 1, 6, 9, 4)]  # 固定的乱序
    assert scrambled != nos
    for no in scrambled:
        client.post("/api/public/checkins", json={"code": sess["code"], "student_no": no})
    got = [r["student_no"] for r in _board(client, auth).json()]
    assert got == nos, f"并列者应按学号升序,实际:{got}"


def test_leaderboard_limit(client: TestClient, auth: dict) -> None:
    _seed(client, auth)
    assert [r["student_no"] for r in _board(client, auth, limit=2).json()] == ["S1", "S2"]
    assert len(_board(client, auth, limit=100).json()) == 4


@pytest.mark.parametrize("bad", [0, -1, 101, "x", 10**19])
def test_leaderboard_limit_validated(client: TestClient, auth: dict, bad) -> None:
    assert _board(client, auth, limit=bad).status_code == 422


def test_leaderboard_empty_is_empty_list_not_error(client: TestClient, auth: dict) -> None:
    r = _board(client, auth)
    assert r.status_code == 200 and r.json() == []


def test_soft_deleted_member_history_still_counts(client: TestClient, auth: dict) -> None:
    """成员被软删后,其历史签到仍应计入排行(checkins 存了学号/姓名快照)。"""
    _seed(client, auth)
    members = client.get("/api/members", headers=auth, params={"size": 100}).json()["items"]
    s1 = next(m for m in members if m["student_no"] == "S1")
    assert client.delete(f"/api/members/{s1['id']}", headers=auth).status_code == 204
    rows = _board(client, auth).json()
    assert rows[0]["student_no"] == "S1" and rows[0]["count"] == 4


def test_renamed_member_is_one_row_with_latest_name(client: TestClient, auth: dict) -> None:
    """排行以学号为身份锚点(CLAUDE.md 决策 9)。成员改名后,同一个人不得被拆成两行,
    姓名取最近一次签到的快照。改名通过 CSV 重新导入(同学号 = 同一人,更新姓名)。"""
    client.post("/api/members", headers=auth, json={"student_no": "R1", "name": "旧名"})
    s1 = client.post("/api/sessions", headers=auth, json={"title": "改名前"}).json()
    client.post("/api/public/checkins", json={"code": s1["code"], "student_no": "R1"})

    csv_bytes = "学号,姓名\nR1,新名\n".encode()
    r = client.post(
        "/api/members/import",
        headers=auth,
        files={"file": ("m.csv", csv_bytes, "text/csv")},
    )
    assert r.json()["updated"] == 1
    s2 = client.post("/api/sessions", headers=auth, json={"title": "改名后"}).json()
    client.post("/api/public/checkins", json={"code": s2["code"], "student_no": "R1"})

    rows = _board(client, auth).json()
    assert len(rows) == 1, f"改名后被拆成了 {len(rows)} 行:{rows}"
    assert rows[0]["count"] == 2 and rows[0]["name"] == "新名"


# ---------- 每场签到率:手算期望 + 口径回归 ----------


def test_session_rates_exact(client: TestClient, auth: dict) -> None:
    ids = _seed(client, auth)
    rows = {r["title"]: r for r in _rates(client, auth).json()}
    expected = {"场次A": (4, 0.8), "场次B": (3, 0.6), "场次C": (2, 0.4), "场次D": (1, 0.2)}
    for title, (checked, rate) in expected.items():
        assert rows[title]["checked_in"] == checked
        assert rows[title]["roster_size"] == 5
        assert rows[title]["rate"] == pytest.approx(rate)
    assert rows["场次A"]["session_id"] == ids["A"]


def test_session_rates_newest_first_and_limited(client: TestClient, auth: dict) -> None:
    _seed(client, auth)
    titles = [r["title"] for r in _rates(client, auth).json()]
    assert titles == ["场次D", "场次C", "场次B", "场次A"]  # 创建时间倒序
    assert [r["title"] for r in _rates(client, auth, limit=2).json()] == ["场次D", "场次C"]


def test_rate_unchanged_after_soft_deleting_checked_in_members(
    client: TestClient, auth: dict
) -> None:
    """【口径回归】此前朴素口径(分母=今天的活跃成员数)下,软删已签到成员会让历史场次
    签到率变成 250%(5/2)。现分母在创建时固化,历史场次签到率必须不变。"""
    _seed(client, auth)
    before = {r["title"]: r["rate"] for r in _rates(client, auth).json()}
    members = client.get("/api/members", headers=auth, params={"size": 100}).json()["items"]
    for m in members[:3]:
        client.delete(f"/api/members/{m['id']}", headers=auth)
    after = {r["title"]: r["rate"] for r in _rates(client, auth).json()}
    assert after == before
    assert all(v <= 1.0 for v in after.values()), f"软删成员不应让签到率超过 100%:{after}"


def test_rate_unchanged_after_adding_members_later(client: TestClient, auth: dict) -> None:
    """事后新增成员不得稀释历史场次的签到率。"""
    _seed(client, auth)
    before = {r["title"]: r["rate"] for r in _rates(client, auth).json()}
    for i in range(10, 20):
        client.post("/api/members", headers=auth, json={"student_no": f"N{i}", "name": f"n{i}"})
    assert {r["title"]: r["rate"] for r in _rates(client, auth).json()} == before


def test_rate_is_null_when_roster_is_zero(client: TestClient, auth: dict) -> None:
    """没有任何成员时创建的场次:应到人数 0 → 签到率为 null,而不是除零或 0%。"""
    client.post("/api/sessions", headers=auth, json={"title": "空名册场"})
    rows = _rates(client, auth).json()
    assert rows[0]["roster_size"] == 0 and rows[0]["checked_in"] == 0
    assert rows[0]["rate"] is None


def test_rate_not_clamped_when_checkins_exceed_roster(client: TestClient, auth: dict) -> None:
    """创建后新增成员并签到,分子可能大于分母。不截断到 100%,如实暴露(避免掩盖数据异常)。"""
    client.post("/api/members", headers=auth, json={"student_no": "E1", "name": "e1"})
    sess = client.post("/api/sessions", headers=auth, json={"title": "超员"}).json()  # roster=1
    for i in range(2, 5):  # 创建之后再来 3 个成员,都签到
        client.post("/api/members", headers=auth, json={"student_no": f"E{i}", "name": f"e{i}"})
    for no in ("E1", "E2", "E3", "E4"):
        client.post("/api/public/checkins", json={"code": sess["code"], "student_no": no})
    row = _rates(client, auth).json()[0]
    assert (row["checked_in"], row["roster_size"]) == (4, 1)
    assert row["rate"] == pytest.approx(4.0), "不应被截断到 1.0"


def test_session_with_no_checkins_has_zero_rate(client: TestClient, auth: dict) -> None:
    for i in range(3):
        client.post("/api/members", headers=auth, json={"student_no": f"Z{i}", "name": "z"})
    client.post("/api/sessions", headers=auth, json={"title": "没人来"})
    row = _rates(client, auth).json()[0]
    assert (row["checked_in"], row["roster_size"], row["rate"]) == (0, 3, 0.0)


@pytest.mark.parametrize("bad", [0, -1, 101, "x"])
def test_session_rates_limit_validated(client: TestClient, auth: dict, bad) -> None:
    assert _rates(client, auth, limit=bad).status_code == 422


def test_dashboard_empty_state(client: TestClient, auth: dict) -> None:
    assert _board(client, auth).json() == [] and _rates(client, auth).json() == []


# ---------- 性能与结构 ----------


def test_dashboard_sql_count_does_not_grow_with_rows(client: TestClient, auth: dict) -> None:
    """聚合必须在数据库完成:SQL 条数与场次数/签到数无关(防 N+1,也防拉全表到 Python)。"""
    from sqlalchemy import event

    from app.db.session import get_engine

    _seed(client, auth)
    counter = {"n": 0}

    def _count(*_a, **_k) -> None:
        counter["n"] += 1

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", _count)
    try:
        assert _board(client, auth).status_code == 200
        board_n = counter["n"]
        counter["n"] = 0
        assert _rates(client, auth).status_code == 200
        rates_n = counter["n"]
    finally:
        event.remove(engine, "before_cursor_execute", _count)
    assert board_n <= 2, f"排行用了 {board_n} 条 SQL"
    assert rates_n <= 2, f"签到率用了 {rates_n} 条 SQL"
