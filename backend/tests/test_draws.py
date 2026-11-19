"""Phase 4 抽签测试:边界、独立复现、公平性、证据链不可变、抽签后禁止删场次。

核心验收(用户门禁重点:抽签公平性)分三层:
  1. 正确性边界:空池 409 / n 越界 422 / n=池全中不重复
  2. 可复查性:测试里【只用 hashlib】独立重算 —— 不 import 业务里的抽签函数,
     否则"用被测代码验证被测代码"毫无证明力
  3. 公平性:卡方检验各成员入选频次均匀(固定种子序列,结果确定,不会偶发红)
"""

import hashlib
import random

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db.session import get_session_factory
from app.models.draw import Draw, DrawResult

PASSWORD = "test-admin-password"  # 与 conftest.py 保持一致


@pytest.fixture()
def auth(client: TestClient) -> dict[str, str]:
    token = client.post("/api/auth/login", json={"password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _make_session_with_checkins(
    client: TestClient, auth: dict, count: int, prefix: str = "S"
) -> tuple[int, str, list]:
    """建 count 个成员 + 一个场次,全部签到。返回 (session_id, code, [student_no...])。

    prefix:学号前缀。单测试内需要多次调用(如多轮并发)时必须传不同前缀,
    否则第二次建成员会撞学号唯一约束(409)。默认 "S" 保持其它测试的既有行为不变。
    """
    students = [f"{prefix}{i:04d}" for i in range(1, count + 1)]
    for no in students:
        assert (
            client.post(
                "/api/members", headers=auth, json={"student_no": no, "name": f"成员{no}"}
            ).status_code
            == 201
        )
    sess = client.post("/api/sessions", headers=auth, json={"title": "抽签测试场"}).json()
    for no in students:
        r = client.post("/api/public/checkins", json={"code": sess["code"], "student_no": no})
        assert r.status_code == 200
    return sess["id"], sess["code"], students


def _draw(client: TestClient, auth: dict, sid: int, n):
    return client.post(f"/api/sessions/{sid}/draws", headers=auth, json={"n": n})


# ---------- 1. 正确性边界 ----------


def test_empty_pool_409(client: TestClient, auth: dict) -> None:
    sess = client.post("/api/sessions", headers=auth, json={"title": "没人签到"}).json()
    r = _draw(client, auth, sess["id"], 1)
    assert r.status_code == 409
    assert "没有人签到" in r.json()["detail"]
    with get_session_factory()() as db:  # 失败的抽签不得留下半条记录
        assert db.execute(select(func.count()).select_from(Draw)).scalar_one() == 0


def test_n_greater_than_pool_422(client: TestClient, auth: dict) -> None:
    sid, _code, _students = _make_session_with_checkins(client, auth, 3)
    r = _draw(client, auth, sid, 4)
    assert r.status_code == 422
    with get_session_factory()() as db:
        assert db.execute(select(func.count()).select_from(Draw)).scalar_one() == 0


@pytest.mark.parametrize("bad", [0, -1, "3", 2.5, None, True, 10_001])
def test_invalid_n_422(client: TestClient, auth: dict, bad) -> None:
    sid, _code, _students = _make_session_with_checkins(client, auth, 3)
    assert _draw(client, auth, sid, bad).status_code == 422


def test_missing_n_422(client: TestClient, auth: dict) -> None:
    sid, _code, _students = _make_session_with_checkins(client, auth, 3)
    r = client.post(f"/api/sessions/{sid}/draws", headers=auth, json={})
    assert r.status_code == 422


def test_session_not_found_404(client: TestClient, auth: dict) -> None:
    assert _draw(client, auth, 999999, 1).status_code == 404


def test_n_equals_pool_selects_everyone_without_duplicates(client: TestClient, auth: dict) -> None:
    sid, _code, students = _make_session_with_checkins(client, auth, 8)
    r = _draw(client, auth, sid, 8)
    assert r.status_code == 201
    body = r.json()
    got = [w["student_no"] for w in body["results"]]
    assert len(got) == len(set(got)) == 8  # 不重复
    assert set(got) == set(students)  # 全中
    assert [w["position"] for w in body["results"]] == list(range(1, 9))


def test_partial_draw_no_duplicates_and_subset_of_pool(client: TestClient, auth: dict) -> None:
    sid, _code, students = _make_session_with_checkins(client, auth, 20)
    body = _draw(client, auth, sid, 7).json()
    got = [w["student_no"] for w in body["results"]]
    assert len(got) == len(set(got)) == 7
    assert set(got) <= set(students)
    assert body["pool_size"] == 20 and body["n"] == 7


# ---------- 2. 可复查性:独立复现(只用 hashlib) ----------


def _independent_replay(seed: str, snapshot: list[dict], n: int) -> list[str]:
    """按 issue 里公开的算法规范,独立重算 —— 故意不 import 任何业务代码。"""
    scored = []
    for m in snapshot:
        digest = hashlib.sha256(f"{seed}|{m['student_no']}".encode()).hexdigest()
        scored.append((digest, m["student_no"]))
    scored.sort()
    return [no for _digest, no in scored[:n]]


def test_independent_replay_matches_stored_result(client: TestClient, auth: dict) -> None:
    sid, _code, _students = _make_session_with_checkins(client, auth, 30)
    created = _draw(client, auth, sid, 9).json()

    detail = client.get(f"/api/draws/{created['draw_id']}", headers=auth).json()
    assert detail["algorithm"] == "sha256-rank-v1"
    assert len(detail["seed"]) == 32  # 128 bit 十六进制
    assert detail["pool_size"] == len(detail["pool_snapshot"]) == 30

    replayed = _independent_replay(detail["seed"], detail["pool_snapshot"], detail["n"])
    stored = [w["student_no"] for w in detail["results"]]
    assert replayed == stored, "第三方按公开算法复现的名单必须与库中结果逐位一致"
    # 创建时返回的结果与复查视图一致
    assert [w["student_no"] for w in created["results"]] == stored


def test_pool_snapshot_is_sorted_by_student_no(client: TestClient, auth: dict) -> None:
    sid, _code, _students = _make_session_with_checkins(client, auth, 12)
    detail = client.get(
        f"/api/draws/{_draw(client, auth, sid, 3).json()['draw_id']}", headers=auth
    ).json()
    nos = [m["student_no"] for m in detail["pool_snapshot"]]
    assert nos == sorted(nos)
    assert all(set(m) == {"student_no", "name"} for m in detail["pool_snapshot"])  # 不泄漏内部 id


# ---------- seed 不可由客户端指定 ----------


@pytest.mark.parametrize("field", ["seed", "algorithm", "pool_size", "extra"])
def test_client_cannot_inject_extra_fields_including_seed(
    client: TestClient, auth: dict, field: str
) -> None:
    sid, _code, _students = _make_session_with_checkins(client, auth, 5)
    r = client.post(
        f"/api/sessions/{sid}/draws", headers=auth, json={"n": 2, field: "deadbeef" * 4}
    )
    assert r.status_code == 422, f"客户端不得传入 {field}:{r.status_code}"
    with get_session_factory()() as db:
        assert db.execute(select(func.count()).select_from(Draw)).scalar_one() == 0


def test_seed_is_unique_per_draw(client: TestClient, auth: dict) -> None:
    sid, _code, _students = _make_session_with_checkins(client, auth, 10)
    seeds = {_draw(client, auth, sid, 3).json()["seed"] for _ in range(20)}
    assert len(seeds) == 20, "服务端 CSPRNG 种子不应碰撞"


# ---------- 证据链不可变 / 多轮独立 ----------


def test_late_checkin_does_not_change_past_draw(client: TestClient, auth: dict) -> None:
    sid, code, _students = _make_session_with_checkins(client, auth, 6)
    created = _draw(client, auth, sid, 3).json()
    before = client.get(f"/api/draws/{created['draw_id']}", headers=auth).json()

    # 抽签之后又有 2 人补签
    for no in ("LATE1", "LATE2"):
        client.post("/api/members", headers=auth, json={"student_no": no, "name": no})
        client.post("/api/public/checkins", json={"code": code, "student_no": no})

    after = client.get(f"/api/draws/{created['draw_id']}", headers=auth).json()
    assert after == before
    assert after["pool_size"] == 6 and len(after["pool_snapshot"]) == 6
    # 且历史记录仍可被独立复现
    assert _independent_replay(after["seed"], after["pool_snapshot"], after["n"]) == [
        w["student_no"] for w in after["results"]
    ]


def test_soft_deleting_winner_keeps_history(client: TestClient, auth: dict) -> None:
    sid, _code, _students = _make_session_with_checkins(client, auth, 5)
    created = _draw(client, auth, sid, 5).json()
    members = client.get("/api/members", headers=auth, params={"size": 100}).json()["items"]
    for m in members:
        client.delete(f"/api/members/{m['id']}", headers=auth)
    after = client.get(f"/api/draws/{created['draw_id']}", headers=auth).json()
    assert [w["student_no"] for w in after["results"]] == [
        w["student_no"] for w in created["results"]
    ]


def test_multiple_rounds_are_independent(client: TestClient, auth: dict) -> None:
    sid, _code, _students = _make_session_with_checkins(client, auth, 15)
    a = _draw(client, auth, sid, 4).json()
    b = _draw(client, auth, sid, 4).json()
    assert a["draw_id"] != b["draw_id"] and a["seed"] != b["seed"]

    hist = client.get(f"/api/sessions/{sid}/draws", headers=auth).json()
    assert hist["total"] == 2
    assert [d["draw_id"] for d in hist["items"]] == [b["draw_id"], a["draw_id"]]  # 新的在前
    for item, src in zip(hist["items"], [b, a], strict=True):
        assert [w["student_no"] for w in item["results"]] == [
            w["student_no"] for w in src["results"]
        ]


def test_draw_detail_404(client: TestClient, auth: dict) -> None:
    assert client.get("/api/draws/999999", headers=auth).status_code == 404


# ---------- 抽签证据保护:有抽签记录的场次禁止删除(维护者决策,Phase 4 审阅 F1) ----------
# 背景:原先 DELETE /api/sessions/{id} 经 FK CASCADE 会抹除抽签证据,管理员可"抽到满意为止、
# 不满意就删场次",既拦不住也审计不到。现改为 draws.session_id ON DELETE RESTRICT。


def test_delete_session_with_draws_is_409_and_keeps_everything(
    client: TestClient, auth: dict
) -> None:
    sid, code, _students = _make_session_with_checkins(client, auth, 5)
    created = _draw(client, auth, sid, 2).json()

    r = client.delete(f"/api/sessions/{sid}", headers=auth)
    assert r.status_code == 409
    assert "抽签" in r.json()["detail"]

    # 一切原样保留:场次、签到、抽签证据(含可复查详情)、公开签到码
    assert client.get(f"/api/sessions/{sid}", headers=auth).status_code == 200
    assert client.get(f"/api/sessions/{sid}/checkins", headers=auth).json()["total"] == 5
    detail = client.get(f"/api/draws/{created['draw_id']}", headers=auth)
    assert detail.status_code == 200
    assert [w["student_no"] for w in detail.json()["results"]] == [
        w["student_no"] for w in created["results"]
    ]
    assert client.get(f"/api/public/sessions/{code}").status_code == 200  # 缓存也未被误清
    with get_session_factory()() as db:
        assert db.execute(select(func.count()).select_from(Draw)).scalar_one() == 1
        assert db.execute(select(func.count()).select_from(DrawResult)).scalar_one() == 2


def test_delete_session_without_draws_still_works_and_cascades_checkins(
    client: TestClient, auth: dict
) -> None:
    """未抽过签的场次仍可删除(压测/误建场次的清理路径不能被破坏),签到记录照旧级联。"""
    from app.models.checkin import Checkin

    sid, code, _students = _make_session_with_checkins(client, auth, 4)
    assert client.delete(f"/api/sessions/{sid}", headers=auth).status_code == 204
    assert client.get(f"/api/sessions/{sid}", headers=auth).status_code == 404
    assert client.get(f"/api/public/sessions/{code}").status_code == 404
    with get_session_factory()() as db:
        assert db.execute(select(func.count()).select_from(Checkin)).scalar_one() == 0


def test_database_itself_refuses_to_delete_session_with_draws(
    client: TestClient, auth: dict
) -> None:
    """【关键】绕过服务层,直接在数据库层删除:必须被外键 RESTRICT 拒绝。

    只靠服务层"先查有没有抽签再删"有竞态:检查之后、删除之前另一请求恰好抽了一次签,
    就会被级联抹掉。唯有数据库约束能挡住所有写入路径(含将来新增的任何代码路径、人工 SQL)。
    """
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    sid, _code, _students = _make_session_with_checkins(client, auth, 3)
    _draw(client, auth, sid, 1)
    with get_session_factory()() as db:
        with pytest.raises(IntegrityError):
            db.execute(text("DELETE FROM sessions WHERE id = :i"), {"i": sid})
            db.commit()
        db.rollback()
        assert db.execute(select(func.count()).select_from(Draw)).scalar_one() == 1


def test_unrelated_integrity_error_is_not_misreported_as_draw_block(
    client: TestClient, auth: dict, monkeypatch
) -> None:
    """翻译不能过宽:删除时遇到【与抽签无关】的完整性错误,不得被误报成"该场次已有抽签记录"。

    409 的文案会直接展示给管理员并驱动其决策。若把任意 IntegrityError 都说成"有抽签",
    真正的故障(如将来新增的其它外键)会被这句话掩盖,排查方向被带偏。
    只有约束名恰为 draws_session_id_fkey 的冲突才允许翻译,其余必须原样抛出。
    """
    from sqlalchemy.exc import IntegrityError

    from app.services import session_service

    sid, _code, _students = _make_session_with_checkins(client, auth, 3)  # 注意:没有抽签

    class _Diag:
        constraint_name = "some_other_table_fkey"  # 不是 draws_session_id_fkey

    class _Orig(Exception):
        diag = _Diag()

    real_commit = session_service.OrmSession.commit

    def fake_commit(self):  # 仅让删除这一次提交失败
        self.rollback()
        raise IntegrityError("DELETE ...", {}, _Orig())

    monkeypatch.setattr(session_service.OrmSession, "commit", fake_commit)
    from fastapi.testclient import TestClient as TC

    from app.main import create_app  # noqa: F401  (确保应用已构建;实际使用下方 safe 客户端)

    safe = TC(client.app, raise_server_exceptions=False)
    r = safe.delete(f"/api/sessions/{sid}", headers=auth)
    monkeypatch.setattr(session_service.OrmSession, "commit", real_commit)

    assert r.status_code == 500, f"无关的完整性错误应作为 500 暴露,实际 {r.status_code}"
    assert "抽签" not in r.text, "无关的完整性错误被误报成了『有抽签记录』"


def test_delete_and_draw_race_never_500_and_never_erases_evidence(
    app, client: TestClient, auth: dict
) -> None:
    """真并发(多轮):一边删场次、一边抽签,逐轮核对结局,必须同时满足两条不变式:

    1. **绝不 500**:抽签读池与写入之间场次被删,INSERT 违反外键 → IntegrityError。
       这条曾未被翻译而直接 500(Phase 4 修复 F1 时由本测试暴露,在 CASCADE 时代就已存在)
    2. **绝不出现『抽签成功但证据消失』**

    合法结局只有:
      ① 先抽后删 → 抽签 201,删除 409,证据在
      ② 先删后抽,抽签在删除前通过了场次存在性检查 → 删除 204,抽签 404 或 409:
         - 404:读池后写入前撞上删除,FK 违例被翻译为"场次不存在"
         - 409:删除已落地并级联清空签到,抽签读到的是空池("没有人签到")
         (两者都表示"无可抽取的内容",无任何抽签记录落库;结局集合由 60 轮并发实测归纳,
          最初漏列了 409 这一项 —— 属于对合法集合的遗漏,而非业务缺陷)
    用 raise_server_exceptions=False 的客户端,让 500 以状态码呈现而不是被吞成线程内异常。
    """
    import threading

    from fastapi.testclient import TestClient as TC

    safe = TC(app, raise_server_exceptions=False)
    bad: list[str] = []
    for i in range(25):
        sid, _code, _students = _make_session_with_checkins(
            client, auth, 3 + (i % 3), prefix=f"R{i:02d}x"
        )
        barrier = threading.Barrier(2)
        out: dict = {}

        def do_delete(sid=sid, barrier=barrier, out=out) -> None:
            barrier.wait(timeout=10)
            out["delete"] = safe.delete(f"/api/sessions/{sid}", headers=auth).status_code

        def do_draw(sid=sid, barrier=barrier, out=out) -> None:
            barrier.wait(timeout=10)
            r = safe.post(f"/api/sessions/{sid}/draws", headers=auth, json={"n": 1})
            out["draw"] = r.status_code
            out["draw_id"] = r.json().get("draw_id") if r.status_code == 201 else None

        ts = [threading.Thread(target=do_delete), threading.Thread(target=do_draw)]
        [t.start() for t in ts]
        [t.join(timeout=30) for t in ts]

        if out["draw"] == 201:
            ok = out["delete"] == 409 and (
                client.get(f"/api/draws/{out['draw_id']}", headers=auth).status_code == 200
            )
        else:
            ok = out["draw"] in (404, 409) and out["delete"] == 204
        if not ok:
            bad.append(f"第{i}轮 draw={out.get('draw')} delete={out.get('delete')}")
    assert not bad, "出现非法结局(500 或证据消失):" + "; ".join(bad)

    # 全局不变式:不存在"场次已不在、抽签记录却还在"的孤儿(RESTRICT 保证不会有)
    with get_session_factory()() as db:
        from app.models.session import Session as SessionModel

        orphans = db.execute(
            select(func.count())
            .select_from(Draw)
            .where(~Draw.session_id.in_(select(SessionModel.id)))
        ).scalar_one()
    assert orphans == 0, f"出现 {orphans} 条孤儿抽签记录"


# ---------- 3. 公平性:统计检验 ----------


def test_uniformity_chi_square_over_many_seeds() -> None:
    """用算法本身(纯函数,零 I/O)跑 N 次,检验各成员入选频次均匀。

    为什么直接测纯函数:公平性是算法属性,与 HTTP 无关;走 API 跑几千次既慢又无增益。
    seed 用固定的伪随机序列生成 → 结果完全确定,不会"偶发红";阈值取自 χ² 分布 99.9% 分位,
    即便换一条种子序列,误报概率也只有 0.1%。
    """
    from app.services.draw_algo import draw

    pool_size, k, trials = 12, 3, 6000
    pool = [{"student_no": f"P{i:03d}", "name": f"n{i}"} for i in range(pool_size)]
    rng = random.Random(20261118)  # 仅用于造测试种子,不影响被测算法
    hits = dict.fromkeys((m["student_no"] for m in pool), 0)
    for _ in range(trials):
        seed = f"{rng.getrandbits(128):032x}"
        for w in draw(pool, k, seed):
            hits[w["student_no"]] += 1

    expected = trials * k / pool_size  # 每人期望入选次数 = 1500
    chi2 = sum((c - expected) ** 2 / expected for c in hits.values())
    # 自由度 = pool_size-1 = 11;χ²(11) 的 99.9% 分位 ≈ 31.26
    assert chi2 < 31.26, f"入选频次显著偏离均匀:χ²={chi2:.2f} hits={hits}"


def test_position_has_no_bias_toward_low_student_no() -> None:
    """排名位置不应偏向学号小的人(排序 tie-break 或池顺序泄漏会造成这种偏置)。"""
    from app.services.draw_algo import draw

    pool_size, trials = 8, 4000
    pool = [{"student_no": f"Q{i:03d}", "name": f"n{i}"} for i in range(pool_size)]
    rng = random.Random(7)
    first_place = dict.fromkeys((m["student_no"] for m in pool), 0)
    for _ in range(trials):
        winner = draw(pool, 1, f"{rng.getrandbits(128):032x}")[0]
        first_place[winner["student_no"]] += 1
    expected = trials / pool_size
    chi2 = sum((c - expected) ** 2 / expected for c in first_place.values())
    assert chi2 < 24.32, f"首位分布显著偏离均匀:χ²={chi2:.2f} {first_place}"  # χ²(7) 99.9% ≈ 24.32


def test_algorithm_is_deterministic_and_pool_order_independent() -> None:
    """同 seed 同池 → 同结果;且与传入池的顺序无关(排序只由摘要决定)。"""
    from app.services.draw_algo import draw

    pool = [{"student_no": f"D{i:03d}", "name": f"n{i}"} for i in range(25)]
    seed = "0123456789abcdef0123456789abcdef"
    a = draw(pool, 6, seed)
    b = draw(list(reversed(pool)), 6, seed)
    shuffled = pool[:]
    random.Random(1).shuffle(shuffled)
    c = draw(shuffled, 6, seed)
    assert a == b == c
    assert draw(pool, 6, seed) == a  # 重复调用一致
    assert draw(pool, 6, "f" * 32) != a  # 换 seed 结果不同(25 选 6,碰撞概率可忽略)


def test_full_256bit_digest_is_used_for_ranking(monkeypatch) -> None:
    """锁住『排序依据必须是完整 SHA-256 摘要』这一结构性性质。

    背景:统计检验对"摘要被截断 → 大量并列 → 按学号 tie-break 偏向小学号"这类轻微偏置
    功效不足(实测截断到 8 bit 时 χ²=14,仍低于阈值 31)。所以另用确定性断言兜底:
    让摘要函数对所有成员返回【相同值】来强行制造全并列,此时排序必须退化为学号升序
    (这是文档承诺的唯一 tie-break),而【不能】出现其它隐含依赖。同时断言真实摘要为 64 位十六进制。
    """
    from app.services import draw_algo

    assert len(draw_algo.rank_digest("s", "S0001")) == 64  # 完整 256 bit,非截断

    monkeypatch.setattr(draw_algo, "rank_digest", lambda _seed, _no: "0" * 64)
    pool = [{"student_no": f"T{i:03d}", "name": "x"} for i in (5, 1, 9, 3, 7)]
    got = [m["student_no"] for m in draw_algo.draw(pool, 3, "any-seed")]
    assert got == ["T001", "T003", "T005"], "全并列时应严格按学号升序裁决"


# 黄金向量:下面的摘要由 bash `printf '%s|%s' SEED NO | sha256sum` 独立算出(不经过任何 Python 代码)。
# 它把规范里的编码细节钉死:UTF-8、学号原样、含 "|" 无歧义、NFC/NFD 视为不同学号。
# 以后任何人改了拼接格式、编码或归一化方式,这里立刻红。
_GOLDEN_SEED = "00112233445566778899aabbccddeeff"
_GOLDEN = {
    "S0001": "a737ed69882cb231ebee45da4068314b517b7cf06ceca4c3c8a3ce408e9c17ae",
    "学号甲": "6c91c3a9bc4c00671363eace52e793e75c159c486819fa6b33dceeee291ce504",
    "A|1": "d0268bf5fce2dc0cd52b56a9303e48d2e920ee7ff19fb76f33f1bef20fa52ce3",
    "é": "30cc1a14bbb83c92386c7ad7795365106190ef998dc5fa4dfca19ded72570fd4",
}


@pytest.mark.parametrize(("student_no", "expected"), list(_GOLDEN.items()))
def test_rank_digest_matches_independently_computed_golden_vectors(student_no, expected) -> None:
    from app.services.draw_algo import rank_digest

    assert rank_digest(_GOLDEN_SEED, student_no) == expected


def test_nfc_and_nfd_student_no_are_distinct_not_normalized() -> None:
    """规范声明『不做 Unicode 归一化』:NFC 与 NFD 的同形字符是两个不同学号。"""
    import unicodedata

    from app.services.draw_algo import rank_digest

    nfc, nfd = unicodedata.normalize("NFC", "é"), unicodedata.normalize("NFD", "é")
    assert nfc != nfd
    assert rank_digest(_GOLDEN_SEED, nfc) != rank_digest(_GOLDEN_SEED, nfd)
    assert rank_digest(_GOLDEN_SEED, nfc) == _GOLDEN["é"]  # 黄金向量用的是 NFC 形式


# ---------- 历史列表:分页 + 无 N+1(Phase 4 审阅 F3) ----------


def _many_draws(client: TestClient, auth: dict, rounds: int) -> tuple[int, list[int]]:
    sid, _code, _students = _make_session_with_checkins(client, auth, 6)
    ids = [_draw(client, auth, sid, 2).json()["draw_id"] for _ in range(rounds)]
    return sid, ids  # ids 为创建顺序(旧→新)


def test_draw_history_is_paginated_newest_first(client: TestClient, auth: dict) -> None:
    sid, ids = _many_draws(client, auth, 7)
    p1 = client.get(
        f"/api/sessions/{sid}/draws", headers=auth, params={"page": 1, "size": 3}
    ).json()
    p3 = client.get(
        f"/api/sessions/{sid}/draws", headers=auth, params={"page": 3, "size": 3}
    ).json()
    assert p1["total"] == p3["total"] == 7  # total 是总数,不是本页条数
    assert [d["draw_id"] for d in p1["items"]] == [ids[6], ids[5], ids[4]]  # 新的在前
    assert [d["draw_id"] for d in p3["items"]] == [ids[0]]  # 尾页只剩 1 条
    assert all(len(d["results"]) == 2 for d in p1["items"])  # 分页后每项仍带结果


@pytest.mark.parametrize(
    "params", [{"page": 0}, {"page": -1}, {"size": 0}, {"size": 101}, {"page": 10**19}]
)
def test_draw_history_pagination_params_validated(client: TestClient, auth: dict, params) -> None:
    sid, _ids = _many_draws(client, auth, 1)
    r = client.get(f"/api/sessions/{sid}/draws", headers=auth, params=params)
    assert r.status_code == 422, f"{params} → {r.status_code}"


def test_draw_history_default_page_size_bounds_response(client: TestClient, auth: dict) -> None:
    """不传分页参数时也必须有上限,否则管理员连点即可刷出无界响应。"""
    sid, _ids = _many_draws(client, auth, 25)
    body = client.get(f"/api/sessions/{sid}/draws", headers=auth).json()
    assert body["total"] == 25
    assert 0 < len(body["items"]) < 25, "默认页大小必须小于全部条数,响应才是有界的"


def test_draw_history_query_count_does_not_grow_with_rows(client: TestClient, auth: dict) -> None:
    """N+1 回归:历史列表的 SQL 条数必须与抽签次数无关。"""
    from sqlalchemy import event

    from app.db.session import get_engine

    sid, _ids = _many_draws(client, auth, 12)
    counter = {"n": 0}

    def _count(*_a, **_k) -> None:
        counter["n"] += 1

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", _count)
    try:
        r = client.get(f"/api/sessions/{sid}/draws", headers=auth, params={"size": 12})
    finally:
        event.remove(engine, "before_cursor_execute", _count)
    assert r.status_code == 200 and len(r.json()["items"]) == 12
    assert counter["n"] <= 6, f"12 条历史用了 {counter['n']} 条 SQL,疑似 N+1"
