from fastapi import APIRouter, Depends, HTTPException, status

from app.core.config import Settings, get_settings
from app.core.deps import require_admin
from app.core.security import create_access_token, verify_password
from app.schemas.auth import LoginRequest, MeResponse, TokenResponse

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, settings: Settings = Depends(get_settings)) -> TokenResponse:
    if not verify_password(body.password, settings):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="密码错误")
    token, expires_at = create_access_token(settings)
    return TokenResponse(access_token=token, expires_at=expires_at)


@router.get("/me", response_model=MeResponse, dependencies=[Depends(require_admin)])
def me() -> MeResponse:
    return MeResponse(username="admin")
