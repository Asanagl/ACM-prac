"""线程安全的进程级单例缓存(替代 functools.lru_cache 用于『构造即占资源』的对象)。

为什么不用 lru_cache:它对并发的【首次调用】不加锁。冷进程里 N 个线程同时第一次调用,会各自执行
函数体并产出 N 个不同对象,只有一个被缓存,其余成为无人引用却仍握着资源的孤儿。对 SQLAlchemy
engine / redis 客户端而言,每个对象自带一整个连接池 —— 实测 40 线程冷启动 → 40 个 engine,
4 workers 的 PG 连接峰值 93(设计上限 60),触发 "too many clients"。

实现:双重检查锁。热路径(已初始化)只做一次无锁读,零额外开销;仅冷启动时串行化一次。
"""

import functools
import threading
from collections.abc import Callable


def singleton[T](fn: Callable[[], T]) -> Callable[[], T]:
    """把无参工厂函数变成进程内只执行一次的线程安全单例。

    附带 `.cache_clear()`,与 lru_cache 的测试用法保持兼容。
    """
    lock = threading.Lock()
    state: dict[str, T] = {}

    @functools.wraps(fn)
    def wrapper() -> T:
        if "v" in state:  # 热路径:无锁快速返回(dict 读在 CPython 下原子)
            return state["v"]
        with lock:
            if "v" not in state:  # 双重检查:等锁期间可能已被别的线程初始化
                state["v"] = fn()
            return state["v"]

    def cache_clear() -> None:
        with lock:
            state.clear()

    wrapper.cache_clear = cache_clear  # type: ignore[attr-defined]
    return wrapper
