"""约定守卫:凡带 `db` 参数的路由必须套 @releases_db_connection。

背景见 app/db/session.py 中 releases_db_connection 的文档:get_db 的清理发生在响应序列化之后,
同步端点的响应序列化又要再申请一个 anyio 线程池令牌,并发超过线程池容量时会"持连接者等令牌、
持令牌者等连接"互相等死。本测试遍历真实路由树,防止未来新增端点忘记套装饰器后悄悄复发。
"""

import inspect

from fastapi import FastAPI
from fastapi.routing import APIRoute


def _iter_api_routes(routes):
    """递归展开路由树(兼容 FastAPI 0.16x 的 _IncludedRouter 惰性包装与 Mount)。"""
    for r in routes:
        inner = getattr(r, "original_router", None)
        if inner is not None:
            yield from _iter_api_routes(inner.routes)
            continue
        sub = getattr(r, "routes", None)
        if sub:
            yield from _iter_api_routes(sub)
            continue
        if isinstance(r, APIRoute):
            yield r


def test_every_db_endpoint_releases_connection(app: FastAPI) -> None:
    checked = 0
    offenders = []
    for route in _iter_api_routes(app.routes):
        endpoint = route.endpoint
        # functools.wraps 会让 signature 跟随被包装函数,因此仍能看到 db 参数
        if "db" not in inspect.signature(endpoint).parameters:
            continue
        checked += 1
        if not getattr(endpoint, "__releases_db__", False):
            offenders.append(f"{sorted(route.methods)} {route.path}")
    assert checked >= 10, f"遍历器可能失效:只发现 {checked} 个带 db 的端点"
    assert not offenders, "以下端点缺少 @releases_db_connection(并发下可能连接池死锁):" + str(
        offenders
    )


def test_releases_db_decorator_fails_fast_when_param_renamed() -> None:
    """装饰器在『装饰时』就检查签名:db 参数改名会让 kwargs.get('db') 静默取空、修复悄悄失效。"""
    import pytest

    from app.db.session import releases_db_connection

    with pytest.raises(TypeError, match="db"):

        @releases_db_connection
        def endpoint(session):  # 参数名不是 db
            return None


def test_every_endpoint_depending_on_get_db_is_decorated(app: FastAPI) -> None:
    """依赖链(含子依赖)里出现 get_db 的路由,都必须带标记 —— 覆盖『改名』与『经子依赖拿会话』。"""
    from app.db.session import get_db

    def uses_get_db(dependant) -> bool:
        return any(d.call is get_db or uses_get_db(d) for d in dependant.dependencies)

    checked, offenders = 0, []
    for route in _iter_api_routes(app.routes):
        if not uses_get_db(route.dependant):
            continue
        checked += 1
        if not getattr(route.endpoint, "__releases_db__", False):
            offenders.append(f"{sorted(route.methods)} {route.path}")
    assert checked >= 10, f"遍历器可能失效:只发现 {checked} 个依赖 get_db 的端点"
    assert not offenders, f"依赖 get_db 却未套 @releases_db_connection:{offenders}"
