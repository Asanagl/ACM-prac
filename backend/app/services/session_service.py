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
    db: OrmSession, page: int, size: int
) -> tuple[list[tuple[SessionModel, int]], int]:
    count_sub = (
        select(func.count(Checkin.id))
        .where(Checkin.session_id == SessionModel.id)
        .correlate(SessionModel)
        .scalar_subquery()
    )
    total = db.execute(select(func.count()).select_from(SessionModel)).scalar_one()
    rows = db.execute(
        select(SessionModel, count_sub)
        .order_by(SessionModel.created_at.desc(), SessionModel.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    ).all()
    return [(s, c or 0) for s, c in rows], total


def create_session(db: OrmSession, data: SessionCreate) -> SessionModel:
    for _ in range(5):  # 码空间 32^8,冲突概率可忽略;仍做有限重试保证鲁棒
        sess = SessionModel(
            title=data.title.strip(),
            code=generate_code(),
            status="open",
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
    db.commit()
    db.refresh(sess)
    invalidate_code_cache(sess.code)  # 主动失效:公开路径立即可见变更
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


def delete_session(db: OrmSession, session_id: int) -> None:
    """硬删场次(checkins 由 FK ON DELETE CASCADE 级联清理)。

    用途:管理员清理误建场次 + 压测数据经应用层清理(红线:禁止直接操作生产库)。
    """
    sess = get_session_or_404(db, session_id)
    code = sess.code
    db.delete(sess)
    db.commit()
    invalidate_code_cache(code)
