"""签到端信息(issue #15):入库列的构造、共用设备统计、一键清除。

【性质】这些都是客户端自报或可伪造的线索,不是证据:
- device_id 清缓存/隐私窗口即可换;UA 可随意伪造;定位可被工具伪造
- IP 取决于部署:Caddy 必须用直连地址覆盖 X-Forwarded-For,后端只信任反代网段,
  否则会全记成反代的地址或可被客户端伪造
"""

import logging

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session as OrmSession

from app.core.useragent import parse_user_agent, sanitize_user_agent
from app.models.checkin import Checkin
from app.schemas.checkin import ClientInfo

logger = logging.getLogger("acm.audit")  # 与 acm.auth / acm.sessions 同一命名约定

_CLIENT_COLUMNS = (
    "ip",
    "user_agent",
    "os",
    "browser",
    "device_id",
    "geo_lat",
    "geo_lng",
    "geo_accuracy_m",
    "geo_status",
)
_MAX_IP_LEN = 45  # IPv6 文本最长 45


def _clip(text: str | None, width: int) -> str | None:
    return None if text is None else text[:width]


def build_client_columns(client: ClientInfo | None, ip: str, raw_ua: str | None) -> dict:
    """签到入库时附带的客户端列。client 为 None(旧客户端/压测脚本)→ 空字典,什么都不记。"""
    if client is None:
        return {}
    parsed = parse_user_agent(raw_ua)
    return {
        # 每列都按列宽截断:解析结果来自不可信输入,任何一处超出列宽都会变成未处理 500
        "ip": ip[:_MAX_IP_LEN] if ip else None,
        "user_agent": sanitize_user_agent(raw_ua),
        "os": _clip(parsed.os, 32),
        "browser": _clip(parsed.browser, 48),
        "device_id": _clip(client.device_id, 36),
        # 4 位小数约 11 米:数据最小化,判断"是否在教室"不需要更高精度。四舍五入而非截断
        "geo_lat": None if client.geo_lat is None else round(client.geo_lat, 4),
        "geo_lng": None if client.geo_lng is None else round(client.geo_lng, 4),
        "geo_accuracy_m": (
            None if client.geo_accuracy_m is None else int(round(client.geo_accuracy_m))
        ),
        "geo_status": client.geo_status,
    }


def shared_counts(
    db: OrmSession, session_id: int, rows: list[Checkin]
) -> tuple[dict[str, int], dict[str, int]]:
    """给当前页的行算「共用」计数:在【整个场次】范围内、按【不同学号】数。

    不能只数当前页:分页后同一台设备的几次签到可能分在不同页。
    """
    device_ids = {r.device_id for r in rows if r.device_id}
    ips = {r.ip for r in rows if r.ip}
    by_device: dict[str, int] = {}
    by_ip: dict[str, int] = {}
    if device_ids:
        by_device = dict(
            db.execute(
                select(Checkin.device_id, func.count(func.distinct(Checkin.student_no)))
                .where(Checkin.session_id == session_id, Checkin.device_id.in_(device_ids))
                .group_by(Checkin.device_id)
            ).all()
        )
    if ips:
        by_ip = dict(
            db.execute(
                select(Checkin.ip, func.count(func.distinct(Checkin.student_no)))
                .where(Checkin.session_id == session_id, Checkin.ip.in_(ips))
                .group_by(Checkin.ip)
            ).all()
        )
    return by_device, by_ip


def clear_client_info(db: OrmSession, session_id: int) -> int:
    """把本场次所有签到的客户端信息置 NULL(签到记录本身保留)。返回受影响行数。

    只统计「原本有信息」的行,所以重复调用第二次返回 0。
    """
    any_set = [getattr(Checkin, c).is_not(None) for c in _CLIENT_COLUMNS]
    stmt = (
        update(Checkin)
        .where(Checkin.session_id == session_id)
        .where(or_(*any_set))
        .values({c: None for c in _CLIENT_COLUMNS})
        .execution_options(synchronize_session=False)
    )
    cleared = db.execute(stmt).rowcount
    db.commit()
    # 审计日志只记场次 id 与条数,绝不记 IP / 设备标识 / 坐标等个人信息。
    # 用 warning 而不是 info:应用没有配置 logging、root 级别是 WARNING,info 一条都不会输出
    # (审阅 M2;改用 info 需同时在启动时配置日志级别)
    logger.warning("client-info cleared: session_id=%s cleared=%s", session_id, cleared)
    return cleared
