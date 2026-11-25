"""公开签到核心:幂等 + 并发安全。

并发不丢不重的唯一事实来源 = DB 约束 UNIQUE(session_id, member_id):
写入只用 INSERT ... ON CONFLICT DO NOTHING RETURNING,拿到行 = 首签(ok),
拿不到 = 已签过(duplicate,回查首次时间)。两种情况都返回 200(幂等语义)。
不使用任何应用层锁 / SELECT FOR UPDATE。
"""

from datetime import datetime

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as OrmSession

from app.models.checkin import Checkin
from app.models.member import Member
from app.services import session_service

# 统一话术:签到码无效与学号无效不可区分(防枚举,CLAUDE.md 决策 10)
NOT_FOUND_DETAIL = "签到码或学号无效"
CLOSED_DETAIL = "该场次已结束,签到已关闭"


class CheckinResult:
    __slots__ = ("status", "checked_in_at", "session_title")

    def __init__(self, status_: str, checked_in_at: datetime, session_title: str):
        self.status = status_
        self.checked_in_at = checked_in_at
        self.session_title = session_title


def public_checkin(
    db: OrmSession, code: str, student_no: str, client_columns: dict | None = None
) -> CheckinResult:
    sess = session_service.resolve_public_session(db, code)
    if sess is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NOT_FOUND_DETAIL)
    if sess.status != "open":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=CLOSED_DETAIL)

    student_no = student_no.strip()
    member = db.execute(
        select(Member).where(Member.student_no == student_no, Member.is_active.is_(True))
    ).scalar_one_or_none()
    if member is None:
        # 学号不存在与已软删同话术:与"码无效"不可区分
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NOT_FOUND_DETAIL)

    stmt = (
        pg_insert(Checkin)
        .values(
            session_id=sess.id,
            member_id=member.id,
            student_no=member.student_no,  # 冗余快照(CLAUDE.md 决策 9)
            name=member.name,
            # 客户端信息只随【成功入库的这一次】写入;重复签到走 ON CONFLICT DO NOTHING,
            # 不会覆盖首次记录(issue #15)
            **(client_columns or {}),
        )
        .on_conflict_do_nothing(
            constraint="uq_checkin_session_member",
        )
        .returning(Checkin.id, Checkin.created_at)
    )
    try:
        row = db.execute(stmt).fetchone()
    except IntegrityError:
        # 极端竞态:场次在缓存命中后被删除(FK 失败)→ 统一 404 话术
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=NOT_FOUND_DETAIL
        ) from None

    if row is not None:
        db.commit()
        return CheckinResult("ok", row.created_at, sess.title)

    db.rollback()  # ON CONFLICT 未插入,结束事务后回查首签时间
    first_at = db.execute(
        select(Checkin.created_at).where(
            Checkin.session_id == sess.id, Checkin.member_id == member.id
        )
    ).scalar_one()
    return CheckinResult("duplicate", first_at, sess.title)
