"""FastAPI 公共依赖:管理端路由守卫。"""

from typing import Annotated

from fastapi import Depends, HTTPException, Path, Request, status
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


def request_client_ip(request: Request) -> str:
    """客户端 IP(限流键使用)。

    生产环境:uvicorn 以 --proxy-headers 启动、--forwarded-allow-ips 限定为反代地址
    (Caddy 经 Docker 发布端口,对端是 172.x 网段),才能从 X-Forwarded-For 解析真实 IP。
    """
    return request.client.host if request.client else "unknown"


# 路径参数里的数据库主键:限定在 PG int4 正数范围。
# 超出范围的值(如 2147483648、99999999999999999999)交给 PG 会抛 NumericValueOutOfRange → 500;
# 在入口按 422 拒绝。ge=1 同时拒掉 0/负数(本就不可能存在)。范围内的合法大整数
# (如 2147483647)仍走正常的 404「不存在」,不会被误伤。
# 所有带主键路径参数的路由统一用 PgId,而不是各自写 int —— 防止新路由忘记而复发。
PG_INT4_MAX = 2_147_483_647
PgId = Annotated[int, Path(ge=1, le=PG_INT4_MAX)]
