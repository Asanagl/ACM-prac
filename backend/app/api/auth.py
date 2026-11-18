import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.core.config import Settings, get_settings
from app.core.deps import request_client_ip, require_admin
from app.core.security import create_access_token, verify_password
from app.schemas.auth import LoginRequest, MeResponse, TokenResponse
from app.services.ratelimit import hit_rate_limit

logger = logging.getLogger("acm.auth")

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
def login(
    body: LoginRequest, request: Request, settings: Settings = Depends(get_settings)
) -> TokenResponse:
    client_ip = request_client_ip(request)
    # 登录限流(Phase 1 审阅决策):每 IP 滑动窗口,先于密码比较,爆破在入口被截
    if hit_rate_limit(
        f"acm:rl:login:{client_ip}",
        settings.login_rate_limit,
        settings.rate_limit_window_seconds,
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="尝试过于频繁,请稍后再试"
        )
    if not verify_password(body.password, settings):
        # 审计线索:被爆破时可溯源。绝不记录密码本身。
        logger.warning("登录失败:密码错误,来源 IP=%s", client_ip)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="密码错误")
    token, expires_at = create_access_token(settings)
    return TokenResponse(access_token=token, expires_at=expires_at)


@router.get("/me", response_model=MeResponse, dependencies=[Depends(require_admin)])
def me() -> MeResponse:
    return MeResponse(username="admin")
