"""看板聚合。全部在数据库完成(GROUP BY / COUNT),不拉全表到 Python;
SQL 条数与场次数、签到数无关(tests/test_dashboard.py 断言)。

口径(Phase 5 issue #9,实测依据:朴素口径软删已签到成员后同一场次签到率会变成 250%):
- 排行:以【学号】为身份锚点(CLAUDE.md 决策 9)。数据来自 checkins 的快照,成员被软删后历史不丢;
  姓名取该学号【最近一次】签到时的快照,避免改名后同一个人被拆成两行
- 签到率:签到数 / 场次创建时固化的 roster_size,不用"今天的活跃成员数"
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session as OrmSession

from app.models.checkin import Checkin
from app.models.session import Session as SessionModel
from app.schemas.dashboard import LeaderboardRow, SessionRateRow


def leaderboard(db: OrmSession, limit: int) -> list[LeaderboardRow]:
    # 取每个学号【最近一次】签到的姓名:窗口函数按 student_no 分区、按时间倒序编号,取第 1 行。
    # 不能用 MAX(name) 这类聚合——那会按字典序取而不是按时间。
    latest = (
        select(
            Checkin.student_no,
            Checkin.name,
            func.row_number()
            .over(
                partition_by=Checkin.student_no,
                order_by=(Checkin.created_at.desc(), Checkin.id.desc()),
            )
            .label("rn"),
        )
    ).subquery()
    latest_name = select(latest.c.student_no, latest.c.name).where(latest.c.rn == 1).subquery()
    counts = (
        select(Checkin.student_no, func.count().label("cnt"))
        .group_by(Checkin.student_no)
        .subquery()
    )
    rows = db.execute(
        select(counts.c.student_no, latest_name.c.name, counts.c.cnt)
        .join(latest_name, latest_name.c.student_no == counts.c.student_no)
        .order_by(counts.c.cnt.desc(), counts.c.student_no.asc())  # 并列按学号升序:顺序完全确定
        .limit(limit)
    ).all()
    return [
        LeaderboardRow(rank=i, student_no=r.student_no, name=r.name, count=r.cnt)
        for i, r in enumerate(rows, start=1)
    ]


def session_rates(db: OrmSession, limit: int) -> list[SessionRateRow]:
    checked = (
        select(Checkin.session_id, func.count().label("cnt"))
        .group_by(Checkin.session_id)
        .subquery()
    )
    rows = db.execute(
        select(SessionModel, func.coalesce(checked.c.cnt, 0).label("checked_in"))
        .outerjoin(checked, checked.c.session_id == SessionModel.id)  # 没人签到的场次也要出现
        .order_by(SessionModel.created_at.desc(), SessionModel.id.desc())
        .limit(limit)
    ).all()
    return [
        SessionRateRow(
            session_id=s.id,
            title=s.title,
            scheduled_at=s.scheduled_at,
            created_at=s.created_at,
            checked_in=n,
            roster_size=s.roster_size,
            rate=(n / s.roster_size) if s.roster_size > 0 else None,
        )
        for s, n in rows
    ]
