"""场次域:CRUD + 签到码生成 + Redis 缓存(code→{id,title,status},TTL 60s,变更主动失效)。

缓存价值(诚实评估):公开签到高频路径省掉 code→sessions 的 DB 查询;
closed 场次可在 Redis 层直接拒绝(零 DB 往返);并发洪峰下避免全部请求
竞争 sessions 同一行。缓存故障一律降级回 DB(fail-open),正确性不受影响。
"""

import json
import logging
import secrets
from dataclasses import dataclass

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as OrmSession

from app.core.redis import get_redis
from app.models.checkin import Checkin
from app.models.member import Member
from app.models.session import Session as SessionModel
from app.schemas.session import SessionCreate, SessionPatch

logger = logging.getLogger("acm.sessions")

CACHE_TTL_SECONDS = 60
# 去除易混淆字符 I O 0 1(签到码需口头传达/手输)
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_CODE_LENGTH = 8


@dataclass
class ResolvedSession:
    """公开路径使用的最小场次信息(可完全来自缓存,零 DB 往返)。"""

    id: int
    title: str
    status: str


def generate_code(length: int = _CODE_LENGTH) -> str:
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(length))


def _cache_key(code: str) -> str:
    return f"acm:session:code:{code}"


def invalidate_code_cache(code: str) -> None:
    try:
        get_redis().delete(_cache_key(code))
    except Exception as exc:
        logger.warning("签到码缓存失效失败(等待 TTL 自然过期)code=%r err=%r", code, exc)


def resolve_public_session(db: OrmSession, code: str) -> ResolvedSession | None:
    """签到码 → 最小场次信息。缓存命中零 DB;未命中回源并写缓存;Redis 故障直接走 DB。"""
    code = code.strip().upper()
    try:
        cached = get_redis().get(_cache_key(code))
        if cached:
            data = json.loads(cached)
            return ResolvedSession(id=data["id"], title=data["title"], status=data["status"])
    except Exception as exc:
        logger.warning("签到码缓存读取失败,回源 DB code=%r err=%r", code, exc)

    sess = db.execute(select(SessionModel).where(SessionModel.code == code)).scalar_one_or_none()
    if sess is None:
        return None
    try:
        payload = json.dumps({"id": sess.id, "title": sess.title, "status": sess.status})
        get_redis().set(_cache_key(code), payload, ex=CACHE_TTL_SECONDS)
    except Exception as exc:
        logger.warning("签到码缓存写入失败(忽略)code=%r err=%r", code, exc)
    return ResolvedSession(id=sess.id, title=sess.title, status=sess.status)


# ---------- 管理侧 ----------


def get_session_or_404(db: OrmSession, session_id: int) -> SessionModel:
    sess = db.get(SessionModel, session_id)
    if sess is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="场次不存在")
    return sess


def checkin_count(db: OrmSession, session_id: int) -> int:
    return db.execute(
        select(func.count()).select_from(Checkin).where(Checkin.session_id == session_id)
    ).scalar_one()


def list_sessions(
    db: OrmSession, page: int, size: int, status_filter: str | None = None
) -> tuple[list[tuple[SessionModel, int]], int]:
    """场次列表(新的在前)。status_filter 为 None 时不过滤(既有行为)。

    过滤条件在 total 计数与主查询里用【同一个】条件列表,而不是各写一遍:
    若两处各自写条件,漏改任何一处都会让 total 与实际行数对不上,前端据此算出错误的页数。
    """
    conditions = [SessionModel.status == status_filter] if status_filter is not None else []
    count_sub = (
        select(func.count(Checkin.id))
        .where(Checkin.session_id == SessionModel.id)
        .correlate(SessionModel)
        .scalar_subquery()
    )
    total = db.execute(
        select(func.count()).select_from(SessionModel).where(*conditions)
    ).scalar_one()
    rows = db.execute(
        select(SessionModel, count_sub)
        .where(*conditions)
        .order_by(SessionModel.created_at.desc(), SessionModel.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).all()
    return [(s, c or 0) for s, c in rows], total


def create_session(db: OrmSession, data: SessionCreate) -> SessionModel:
    # 固化应到人数 = 创建时刻的活跃成员数(见 SessionModel.roster_size 的口径说明)。
    # 在重试循环外只取一次:码冲突重试不应让应到人数在同一次请求里变化。
    if data.roster_size is not None:  # 注意用 is not None:显式传 0 是合法值,不能当成"没传"
        roster_size = data.roster_size
    else:
        roster_size = db.execute(
            select(func.count()).select_from(Member).where(Member.is_active.is_(True))
        ).scalar_one()
    for _ in range(5):  # 码空间 32^8,冲突概率可忽略;仍做有限重试保证鲁棒
        sess = SessionModel(
            title=data.title.strip(),
            code=generate_code(),
            status="open",
            roster_size=roster_size,
            scheduled_at=data.scheduled_at,
        )
        db.add(sess)
        try:
            db.commit()
            db.refresh(sess)
            return sess
        except IntegrityError:
            db.rollback()
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="签到码生成冲突,请重试"
    )


def patch_session(db: OrmSession, session_id: int, data: SessionPatch) -> SessionModel:
    sess = get_session_or_404(db, session_id)
    if data.title is not None:
        sess.title = data.title.strip()
    if data.status is not None:
        sess.status = data.status
    if data.roster_size is not None:  # is not None 而非真值判断:0 是合法值
        sess.roster_size = data.roster_size
    db.commit()
    db.refresh(sess)
    # 主动失效:公开路径立即可见 title/status 的变更。roster_size 不在缓存内(缓存只有
    # id/title/status),所以只改它时失效缓存是多余但无害的,不为此增加分支。
    invalidate_code_cache(sess.code)
    return sess


def regenerate_code(db: OrmSession, session_id: int) -> SessionModel:
    sess = get_session_or_404(db, session_id)
    old_code = sess.code
    for _ in range(5):
        sess.code = generate_code()
        try:
            db.commit()
            db.refresh(sess)
            invalidate_code_cache(old_code)
            invalidate_code_cache(sess.code)
            return sess
        except IntegrityError:
            db.rollback()
            sess = get_session_or_404(db, session_id)  # rollback 后重新加载
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="签到码生成冲突,请重试"
    )


# draws.session_id 外键的约束名(PG 默认命名,迁移里显式固定)。按它精确识别「被抽签记录阻止」,
# 而不是匹配错误消息字符串 —— 消息随语言/版本变化,且会把无关的外键冲突误报成这个原因。
_DRAWS_FK = "draws_session_id_fkey"


def delete_session(db: OrmSession, session_id: int) -> None:
    """硬删场次。签到记录由 FK ON DELETE CASCADE 级联清理;**有抽签记录的场次禁止删除**。

    抽签的公平性靠"证据可复查"支撑(seed + 名单快照 + 结果)。若删场次能级联抹掉证据,管理员就能
    "抽到满意为止、不满意就删场次",既拦不住也审计不到(Phase 4 审阅 F1,维护者选方案 1)。

    拒绝由数据库约束完成(draws.session_id ON DELETE RESTRICT),本函数只负责把冲突翻译成 409。
    刻意不在这里"先查有没有抽签再删":检查与删除之间另一个请求可能恰好抽了一次签,
    会被级联抹掉;只有数据库约束能挡住所有写入路径。

    用途:清理误建场次 + 压测数据经应用层清理(红线:禁止直接操作生产库)。
    压测场次不会被抽签,因此仍可正常清理。
    """
    sess = get_session_or_404(db, session_id)
    code = sess.code
    db.delete(sess)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) == _DRAWS_FK:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail="该场次已有抽签记录,为保证抽签结果可复查,不允许删除",
            ) from None
        raise  # 其它外键/完整性错误不是本函数该吞的,交给全局处理暴露出来
    invalidate_code_cache(code)  # 仅在删除确实成功后才清缓存
