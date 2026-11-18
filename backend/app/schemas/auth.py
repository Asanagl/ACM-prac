from datetime import datetime

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105 -- OAuth2 标准字段名,值是协议常量而非凭据
    expires_at: datetime


class MeResponse(BaseModel):
    username: str
