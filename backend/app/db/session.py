import functools
import inspect
from collections.abc import Callable, Iterator
from typing import Any

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.singleton import singleton


@singleton
def get_engine() -> Engine:
    settings = get_settings()
    return create_engine(
        settings.database_url,
        # pool_pre_ping:连接被 PG/防火墙断开后自动重连,避免开发环境隔夜后首个请求报错
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
    )


@singleton
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI 依赖:每请求一个独立 Session,请求结束必关。"""
    db = get_session_factory()()
    try:
        yield db
    finally:
        db.close()


def releases_db_connection[F: Callable[..., Any]](fn: F) -> F:
    """端点装饰器:在【端点函数体内、返回之前】关闭注入的会话,立刻把连接还给池。

    为什么必须有:get_db 的 finally 要等到响应序列化之后才执行(FastAPI 0.163 实测,
    Depends(scope="function") 也不改变这一点),而同步端点的响应序列化还要再向 anyio 线程池
    (默认 40 令牌)申请一次线程。并发超过 40 时就会出现"持连接者等线程令牌、持令牌者等连接"的
    互相等死 —— 实测单 worker、默认池 5+10 时 C=100 成功率 8%、C=200 为 0%。
    提前归还后,持有连接者不会再等任何线程令牌,死锁链断裂。

    约定:凡是带 `db` 参数的路由函数必须套本装饰器(位于 @router.xxx 之下);
    tests/test_db_release.py 会遍历全部路由强制检查。端点返回前须已把 ORM 对象转成
    响应模型(会话 expire_on_commit=False,已加载的列在 detached 后仍可读)。
    """

    # 装饰时检查:参数若被改名,下面的 kwargs.get("db") 会静默取空 → 连接不会提前归还,
    # 死锁修复悄悄失效(Phase 3 审阅实证)。宁可在导入期就炸,也不要运行期无声退化。
    if "db" not in inspect.signature(fn).parameters:
        raise TypeError(
            f"@releases_db_connection 要求被装饰函数有名为 'db' 的参数:{fn.__qualname__}"
        )

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        finally:
            db = kwargs.get("db")
            if db is not None:
                db.close()

    wrapper.__releases_db__ = True  # type: ignore[attr-defined]
    return wrapper  # type: ignore[return-value]
