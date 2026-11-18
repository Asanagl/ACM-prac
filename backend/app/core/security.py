"""鉴权安全原语:密码恒时比较 + JWT(HS256)签发/校验。

单管理员 MVP:密码来自环境变量(Settings.admin_password),没有用户表。
"""

import secrets
from datetime import UTC, datetime, timedelta

import jwt

from app.core.config import Settings

ALGORITHM = "HS256"
SUBJECT = "admin"


def verify_password(plain: str, settings: Settings) -> bool:
    """恒时比较防时序侧信道;encode 成 bytes 以支持任意 Unicode 输入。"""
    return secrets.compare_digest(plain.encode("utf-8"), settings.admin_password.encode("utf-8"))


def create_access_token(settings: Settings) -> tuple[str, datetime]:
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=settings.access_token_expire_minutes)
    payload = {"sub": SUBJECT, "iat": now, "exp": expires_at}
    token = jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)
    return token, expires_at


def decode_access_token(token: str, settings: Settings) -> dict | None:
    """校验成功返回 payload;签名错/过期/alg 不符/sub 不符一律返回 None(调用方统一 401)。

    algorithms 白名单只允许 HS256:杜绝 alg=none 与算法混淆攻击。
    """
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM])
    except jwt.InvalidTokenError:
        return None
    if payload.get("sub") != SUBJECT:
        return None
    return payload
