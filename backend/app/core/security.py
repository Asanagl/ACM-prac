"""鉴权安全原语:密码恒时比较 + JWT(HS256)签发/校验。

单管理员 MVP:密码来自环境变量(Settings.admin_password),没有用户表。
JWT claims:sub/iss/aud/iat/exp 校验时全部必需 —— 杜绝无 exp 的"永不过期"token,
iss/aud 固定用途,为后续 Phase 可能出现的第二种 token(如成员签到令牌)预留区分能力。
"""

import secrets
from datetime import UTC, datetime, timedelta

import jwt

from app.core.config import Settings

ALGORITHM = "HS256"
SUBJECT = "admin"
ISSUER = "acm-training"
AUDIENCE = "acm-admin"
REQUIRED_CLAIMS = ["exp", "iat", "sub"]


def verify_password(plain: str, settings: Settings) -> bool:
    """恒时比较防时序侧信道;encode 成 bytes 以支持任意 Unicode 输入。"""
    return secrets.compare_digest(plain.encode("utf-8"), settings.admin_password.encode("utf-8"))


def create_access_token(settings: Settings) -> tuple[str, datetime]:
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=settings.access_token_expire_minutes)
    payload = {
        "sub": SUBJECT,
        "iss": ISSUER,
        "aud": AUDIENCE,
        "iat": now,
        "exp": expires_at,
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)
    return token, expires_at


def decode_access_token(token: str, settings: Settings) -> dict | None:
    """校验成功返回 payload;任何不合法一律返回 None(调用方统一 401,不提供失败原因 oracle)。

    - algorithms 白名单仅 HS256:杜绝 alg=none 与算法混淆攻击
    - options.require:缺 exp/iat/sub 的 token 直接拒绝
    - issuer/audience 精确校验:跨用途重放 fail-closed
    """
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[ALGORITHM],
            issuer=ISSUER,
            audience=AUDIENCE,
            options={"require": REQUIRED_CLAIMS},
        )
    except jwt.InvalidTokenError:
        return None
    if payload.get("sub") != SUBJECT:
        return None
    return payload
