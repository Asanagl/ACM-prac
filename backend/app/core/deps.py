"""FastAPI 公共依赖:管理端路由守卫。"""

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import Settings, get_settings
from app.core.security import decode_access_token

# auto_error=False:缺凭据时由本模块统一抛 401(FastAPI 默认抛 403,会与伪 token 的 401 形成可区分信号)
_bearer = HTTPBearer(auto_error=False)

_UNAUTHORIZED = dict(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="未认证或凭据已失效",
    headers={"WWW-Authenticate": "Bearer"},
)


def require_admin(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    settings: Settings = Depends(get_settings),
) -> str:
    """管理端守卫:缺失/伪造/过期/篡改 token 一律同话术 401,不提供失败原因 oracle。

    用法:路由加 `dependencies=[Depends(require_admin)]`,依赖先于 body 校验执行,
    未带 token 的请求即便 body 非法也先收到 401(越权矩阵测试依赖此行为)。
    返回值为审计预留(暂未接入审计日志;登录失败已在 auth 路由记 warning)。
    """
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(**_UNAUTHORIZED)
    payload = decode_access_token(credentials.credentials, settings)
    if payload is None:
        raise HTTPException(**_UNAUTHORIZED)
    return str(payload["sub"])
