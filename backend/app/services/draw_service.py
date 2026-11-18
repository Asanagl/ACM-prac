"""抽签业务:读签到池 → 纯算法抽签 → 一次事务落库(draws + draw_results)。

池取自 checkins 的学号/姓名【快照】而非 members 当前值:成员后来被软删或改名,
不影响"抽签那一刻谁在池里"这个事实,也保证与 pool_snapshot 一致。
"""

from fastapi import HTTPException, status
from sqlalchemy import select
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


def list_draws(db: OrmSession, session_id: int) -> DrawPage:
    session_service.get_session_or_404(db, session_id)
    draws = (
        db.execute(select(Draw).where(Draw.session_id == session_id).order_by(Draw.id.desc()))
        .scalars()
        .all()
    )
    return DrawPage(
        items=[
            DrawSummary(
                draw_id=d.id,
                n=d.n,
                pool_size=d.pool_size,
                algorithm=d.algorithm,
                created_at=d.created_at,
                results=_winners(db, d.id),
            )
            for d in draws
        ],
        total=len(draws),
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
