from typing import Literal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session as OrmSession

from app.core.deps import PgId, require_admin
from app.db.session import get_db, releases_db_connection
from app.models.checkin import Checkin
from app.schemas.session import (
    CheckinOut,
    CheckinPage,
    ClientInfoClearOut,
    SessionCreate,
    SessionOut,
    SessionPage,
    SessionPatch,
)
from app.services import client_info_service, session_service

router = APIRouter(
    prefix="/api/sessions",
    tags=["sessions"],
    # 路由级统一守卫:本前缀下所有端点都要求管理员 JWT
    dependencies=[Depends(require_admin)],
)


def _to_out(sess, count: int) -> SessionOut:
    return SessionOut(
        id=sess.id,
        title=sess.title,
        code=sess.code,
        status=sess.status,
        scheduled_at=sess.scheduled_at,
        created_at=sess.created_at,
        roster_size=sess.roster_size,
        checkin_count=count,
    )


@router.get("", response_model=SessionPage)
@releases_db_connection
def list_sessions(
    db: OrmSession = Depends(get_db),
    # page 上限防巨值 OFFSET 触发 PG bigint 溢出 → 500(Phase 2 审阅 L1 同类,预防性修复)
    page: int = Query(1, ge=1, le=1_000_000),
    size: int = Query(20, ge=1, le=100),
    # 可选状态过滤(看板「正在进行的签到」用 status=open)。Literal 使非法值(含大小写不符、
    # 空串、带空格、逗号拼接)一律 422,而不是悄悄当成"不过滤"。
    status_filter: Literal["open", "closed"] | None = Query(None, alias="status"),
) -> SessionPage:
    rows, total = session_service.list_sessions(db, page, size, status_filter)
    return SessionPage(items=[_to_out(s, c) for s, c in rows], total=total, page=page, size=size)


@router.post("", response_model=SessionOut, status_code=status.HTTP_201_CREATED)
@releases_db_connection
def create_session(body: SessionCreate, db: OrmSession = Depends(get_db)) -> SessionOut:
    return _to_out(session_service.create_session(db, body), 0)


@router.get("/{session_id}", response_model=SessionOut)
@releases_db_connection
def get_session(session_id: PgId, db: OrmSession = Depends(get_db)) -> SessionOut:
    sess = session_service.get_session_or_404(db, session_id)
    return _to_out(sess, session_service.checkin_count(db, sess.id))


@router.patch("/{session_id}", response_model=SessionOut)
@releases_db_connection
def patch_session(
    session_id: PgId, body: SessionPatch, db: OrmSession = Depends(get_db)
) -> SessionOut:
    sess = session_service.patch_session(db, session_id, body)
    return _to_out(sess, session_service.checkin_count(db, sess.id))


@router.post("/{session_id}/code:regenerate", response_model=SessionOut)
@releases_db_connection
def regenerate_code(session_id: PgId, db: OrmSession = Depends(get_db)) -> SessionOut:
    sess = session_service.regenerate_code(db, session_id)
    return _to_out(sess, session_service.checkin_count(db, sess.id))


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
@releases_db_connection
def delete_session(session_id: PgId, db: OrmSession = Depends(get_db)) -> None:
    session_service.delete_session(db, session_id)


@router.get("/{session_id}/checkins", response_model=CheckinPage)
@releases_db_connection
def list_checkins(
    session_id: PgId,
    db: OrmSession = Depends(get_db),
    page: int = Query(1, ge=1, le=1_000_000),  # 同 list_sessions:防巨值 OFFSET 500
    size: int = Query(50, ge=1, le=200),
) -> CheckinPage:
    session_service.get_session_or_404(db, session_id)
    total = db.execute(
        select(func.count()).select_from(Checkin).where(Checkin.session_id == session_id)
    ).scalar_one()
    rows = (
        db.execute(
            select(Checkin)
            .where(Checkin.session_id == session_id)
            .order_by(Checkin.created_at, Checkin.id)
            .offset((page - 1) * size)
            .limit(size)
        )
        .scalars()
        .all()
    )
    by_device, by_ip = client_info_service.shared_counts(db, session_id, list(rows))
    items = []
    for r in rows:
        item = CheckinOut.model_validate(r)
        item.shared_device_count = by_device.get(r.device_id) if r.device_id else None
        item.shared_ip_count = by_ip.get(r.ip) if r.ip else None
        items.append(item)
    return CheckinPage(items=items, total=total, page=page, size=size)


@router.post("/{session_id}/client-info:clear", response_model=ClientInfoClearOut)
@releases_db_connection
def clear_client_info(session_id: PgId, db: OrmSession = Depends(get_db)) -> ClientInfoClearOut:
    """一键清除本场次所有签到的设备/IP/位置信息(签到记录本身保留)。"""
    session_service.get_session_or_404(db, session_id)
    return ClientInfoClearOut(cleared=client_info_service.clear_client_info(db, session_id))
