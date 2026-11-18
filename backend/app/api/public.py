"""公开端点(无鉴权):成员凭 签到码+学号 签到。安全边界:

- 限流(Redis 滑动窗口,IP+学号 5 次/分钟)挡在业务逻辑之前
- 防枚举:码无效/学号无效/学号已软删 → 同一 404 话术,不可区分
- 只回显最小必要信息(场次 title/status;签到回执)
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from sqlalchemy.orm import Session as OrmSession

from app.core.config import Settings, get_settings
from app.core.deps import request_client_ip
from app.db.session import get_db, releases_db_connection
from app.schemas.checkin import (
    PUBLIC_CODE_PATTERN,
    CheckinRequest,
    CheckinResponse,
    PublicSessionOut,
)
from app.services import checkin_service, session_service
from app.services.ratelimit import hit_rate_limit

router = APIRouter(prefix="/api/public", tags=["public"])

TOO_MANY = "操作过于频繁,请稍后再试"


def _enforce_ip_window(request: Request, settings: Settings) -> None:
    """按 IP 的全局窗口,先于任何业务逻辑与 DB 访问(公开端点共用)。"""
    if hit_rate_limit(
        f"acm:rl:public-ip:{request_client_ip(request)}",
        settings.public_ip_rate_limit,
        settings.rate_limit_window_seconds,
    ):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=TOO_MANY)


@router.get("/sessions/{code}", response_model=PublicSessionOut)
@releases_db_connection
def get_public_session(
    code: Annotated[str, Path(pattern=PUBLIC_CODE_PATTERN)],
    request: Request,
    db: OrmSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PublicSessionOut:
    _enforce_ip_window(request, settings)
    sess = session_service.resolve_public_session(db, code)
    if sess is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=checkin_service.NOT_FOUND_DETAIL
        )
    return PublicSessionOut(title=sess.title, status=sess.status)


@router.post("/checkins", response_model=CheckinResponse)
@releases_db_connection
def public_checkin(
    body: CheckinRequest,
    request: Request,
    db: OrmSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> CheckinResponse:
    _enforce_ip_window(request, settings)
    student_no = body.student_no  # schema 层已 strip + 禁控制字符
    if hit_rate_limit(
        f"acm:rl:checkin:{request_client_ip(request)}:{student_no}",
        settings.checkin_rate_limit,
        settings.rate_limit_window_seconds,
    ):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=TOO_MANY)
    result = checkin_service.public_checkin(db, body.code, student_no)
    return CheckinResponse(
        status=result.status,
        checked_in_at=result.checked_in_at,
        session_title=result.session_title,
    )
