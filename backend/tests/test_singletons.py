"""进程级单例的并发首次调用安全性。

背景:`functools.lru_cache` 对并发的『首次调用』不加锁 —— 冷进程里 N 个线程同时第一次调用,
会各自执行函数体并产出 N 个不同对象(实测 40 线程 → 40 个 engine),其中只有一个被缓存,其余
成为无人引用却仍握着连接的孤儿。每个 engine 自带 pool_size+max_overflow 的连接池,于是
`workers × (pool+overflow) ≤ PG max_connections` 这条容量公式在冷启动洪峰下被击穿
(实测:4 workers 理论上限 60 连接,压测期间峰值 93,触发 "too many clients" 500)。
"""

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]

# 每个探针在【全新子进程】里运行:当前 pytest 进程里这些单例早已初始化,测不出冷启动竞态
_PROBE = textwrap.dedent(
    """
    import os, threading
    # DATABASE_URL / REDIS_URL 由父进程(conftest)传入,与当前 pytest 会话使用同一套隔离资源,
    # 不在此硬编码库名:否则并行会话会互相踩到共享的 acm_test
    os.environ.update(
        JWT_SECRET="probe-jwt-secret-0123456789abcdef", ADMIN_PASSWORD="probe-admin-password",
    )
    from {module} import {name} as fn
    N = 40
    barrier = threading.Barrier(N)
    ids = []
    def run():
        barrier.wait()
        ids.append(id(fn()))
    ts = [threading.Thread(target=run) for _ in range(N)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    print(len(set(ids)))
    """
)


@pytest.mark.parametrize(
    ("module", "name"),
    [
        ("app.db.session", "get_engine"),
        ("app.db.session", "get_session_factory"),
        ("app.core.config", "get_settings"),
        ("app.core.redis", "get_redis"),
    ],
)
def test_singleton_created_exactly_once_under_cold_start_race(module: str, name: str) -> None:
    out = subprocess.run(  # noqa: S603 -- 固定 argv,无不可信输入
        [sys.executable, "-I", "-c", _PROBE.format(module=module, name=name)],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env={
            "PYTHONPATH": str(BACKEND_DIR),
            "PATH": "/usr/bin:/bin",
            "DATABASE_URL": os.environ["DATABASE_URL"],
            "REDIS_URL": os.environ["REDIS_URL"],
        },
    )
    assert out.returncode == 0, out.stderr[-800:]
    distinct = int(out.stdout.strip().splitlines()[-1])
    assert distinct == 1, f"{module}.{name} 冷启动并发首次调用产生了 {distinct} 个不同对象(应为 1)"
