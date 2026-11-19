"""抽签业务:读签到池 → 纯算法抽签 → 一次事务落库(draws + draw_results)。

池取自 checkins 的学号/姓名【快照】而非 members 当前值:成员后来被软删或改名,
不影响"抽签那一刻谁在池里"这个事实,也保证与 pool_snapshot 一致。
"""

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as OrmSession

from app.models.checkin import Checkin
from app.models.draw import Draw, DrawResult
from app.schemas.draw import DrawDetail, DrawOut, DrawPage, DrawSummary, DrawWinner
from app.services import draw_algo, session_service


def _load_pool(db: OrmSession, session_id: int) -> list[dict]:
    rows = db.execute(
        select(Checkin.member_id, Checkin.student_no, Checkin.name)
        .where(Checkin.session_id == session_id)
        .order_by(Checkin.student_no)  # 固化为学号升序,pool_snapshot 的确定性来源
    ).all()
    return [{"member_id": r.member_id, "student_no": r.student_no, "name": r.name} for r in rows]


def create_draw(db: OrmSession, session_id: int, n: int) -> DrawOut:
    session_service.get_session_or_404(db, session_id)  # 404 优先于池校验

    pool = _load_pool(db, session_id)
    if not pool:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="该场次还没有人签到,无法抽签")
    if n > len(pool):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"抽取人数 {n} 超过已签到人数 {len(pool)}",
        )

    seed = draw_algo.new_seed()
    winners = draw_algo.draw(
        [{"student_no": m["student_no"], "name": m["name"]} for m in pool], n, seed
    )
    member_by_no = {m["student_no"]: m["member_id"] for m in pool}

    draw = Draw(
        session_id=session_id,
        n=n,
        seed=seed,
        algorithm=draw_algo.ALGORITHM,
        pool_size=len(pool),
        # 快照只存算法与复查所需的字段,不含内部 member_id
        pool_snapshot=[{"student_no": m["student_no"], "name": m["name"]} for m in pool],
    )
    try:
        db.add(draw)
        db.flush()  # 取得 draw.id
        db.add_all(
            DrawResult(
                draw_id=draw.id,
                member_id=member_by_no[w["student_no"]],
                student_no=w["student_no"],
                name=w["name"],
                position=i,
            )
            for i, w in enumerate(winners, start=1)
        )
        db.commit()  # draws 与 draw_results 同一事务:要么都在,要么都不在
    except IntegrityError:
        # 读池与写入之间,场次被并发删除 → draws.session_id 外键违例。
        # 此时本次抽签没有任何记录落库(同一事务整体回滚),对调用方等价于"场次不存在"。
        # (原先未翻译而直接 500;在 CASCADE 时代就存在,修复 F1 的并发测试把它暴露出来)
        db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="场次不存在") from None
    db.refresh(draw)
    return DrawOut(
        draw_id=draw.id,
        session_id=session_id,
        n=n,
        seed=seed,
        algorithm=draw.algorithm,
        pool_size=draw.pool_size,
        created_at=draw.created_at,
        results=[
            DrawWinner(position=i, student_no=w["student_no"], name=w["name"])
            for i, w in enumerate(winners, start=1)
        ],
    )


def _winners(db: OrmSession, draw_id: int) -> list[DrawWinner]:
    rows = (
        db.execute(
            select(DrawResult).where(DrawResult.draw_id == draw_id).order_by(DrawResult.position)
        )
        .scalars()
        .all()
    )
    return [DrawWinner(position=r.position, student_no=r.student_no, name=r.name) for r in rows]


DEFAULT_PAGE_SIZE = 20


def list_draws(db: OrmSession, session_id: int, page: int, size: int) -> DrawPage:
    """抽签历史(新的在前),分页。

    SQL 条数与页内行数无关:1 次 count + 1 次取 draws + 1 次按 draw_id IN (...) 批量取结果
    (此前对每条 draw 单独查一次结果,即 N+1)。
    """
    session_service.get_session_or_404(db, session_id)
    total = db.execute(
        select(func.count()).select_from(Draw).where(Draw.session_id == session_id)
    ).scalar_one()
    draws = (
        db.execute(
            select(Draw)
            .where(Draw.session_id == session_id)
            .order_by(Draw.id.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
        .scalars()
        .all()
    )
    winners_by_draw: dict[int, list[DrawWinner]] = {d.id: [] for d in draws}
    if draws:
        rows = (
            db.execute(
                select(DrawResult)
                .where(DrawResult.draw_id.in_(winners_by_draw))
                .order_by(DrawResult.draw_id, DrawResult.position)
            )
            .scalars()
            .all()
        )
        for r in rows:
            winners_by_draw[r.draw_id].append(
                DrawWinner(position=r.position, student_no=r.student_no, name=r.name)
            )
    return DrawPage(
        items=[
            DrawSummary(
                draw_id=d.id,
                n=d.n,
                pool_size=d.pool_size,
                algorithm=d.algorithm,
                created_at=d.created_at,
                results=winners_by_draw[d.id],
            )
            for d in draws
        ],
        total=total,
        page=page,
        size=size,
    )


def get_draw_detail(db: OrmSession, draw_id: int) -> DrawDetail:
    d = db.get(Draw, draw_id)
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="抽签记录不存在")
    return DrawDetail(
        draw_id=d.id,
        session_id=d.session_id,
        n=d.n,
        seed=d.seed,
        algorithm=d.algorithm,
        pool_size=d.pool_size,
        created_at=d.created_at,
        results=_winners(db, d.id),
        pool_snapshot=d.pool_snapshot,
    )
