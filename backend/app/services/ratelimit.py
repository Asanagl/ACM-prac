"""Redis 滑动窗口限流(ZSET 实现,pipeline 原子执行)。

fail-open 策略:Redis 任何故障 → 放行 + warning 日志。限流是防滥用层,
可用性优先——签到/登录不因缓存层故障整体中断(权衡已记录于阶段报告)。
"""

import logging
import secrets
import time

from app.core.redis import get_redis

logger = logging.getLogger("acm.ratelimit")


def hit_rate_limit(key: str, limit: int, window_seconds: int) -> bool:
    """记录一次命中并判断滑动窗口内是否超限。返回 True = 应拒绝(429)。

    窗口内计数包含被拒请求(越界后持续拒绝直到最早命中滑出窗口,防爆破场景更严格)。
    member 带随机后缀:同微秒并发命中不会互相覆盖。
    """
    now = time.time()
    window_start = now - window_seconds
    member = f"{now:.6f}-{secrets.token_hex(4)}"
    try:
        pipe = get_redis().pipeline()  # redis-py pipeline 默认 MULTI/EXEC,原子执行
        pipe.zremrangebyscore(key, 0, window_start)
        pipe.zcard(key)
        pipe.zadd(key, {member: now})
        pipe.expire(key, window_seconds + 1)
        count = pipe.execute()[1]
    except Exception as exc:
        logger.warning("限流器不可用(Redis 故障),fail-open 放行 key=%r err=%r", key, exc)
        return False
    return int(count) >= limit
