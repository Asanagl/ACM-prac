import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.core.config import Settings, get_settings
from app.core.deps import require_admin
from app.core.security import create_access_token, verify_password
from app.schemas.auth import LoginRequest, MeResponse, TokenResponse

logger = logging.getLogger("acm.auth")

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
def login(
    body: LoginRequest, request: Request, settings: Settings = Depends(get_settings)
) -> TokenResponse:
    if not verify_password(body.password, settings):
        # 审计线索:被爆破时可溯源。绝不记录密码本身。
        client_ip = request.client.host if request.client else "unknown"
        logger.warning("登录失败:密码错误,来源 IP=%s", client_ip)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="密码错误")
    token, expires_at = create_access_token(settings)
    return TokenResponse(access_token=token, expires_at=expires_at)


@router.get("/me", response_model=MeResponse, dependencies=[Depends(require_admin)])
def me() -> MeResponse:
    return MeResponse(username="admin")
