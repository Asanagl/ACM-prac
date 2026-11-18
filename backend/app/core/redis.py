"""Redis 客户端(同步,与全栈同步选型一致)。

用途严格限定两个(CLAUDE.md 决策 2/3):限流滑动窗口、签到码→场次缓存。
短超时:Redis 故障时快速失败,由调用方 fail-open,不拖死请求线程。
"""

import redis

from app.core.config import get_settings
from app.core.singleton import singleton


@singleton
def get_redis() -> redis.Redis:
    return redis.Redis.from_url(
        get_settings().redis_url,
        decode_responses=True,
        socket_timeout=1.0,
        socket_connect_timeout=1.0,
    )
