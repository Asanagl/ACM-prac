"""User-Agent 的清洗与粗粒度解析(issue #15)。

UA 是客户端可随意伪造的输入,这里只回答两个粗问题:
  1. 设备类:desktop / mobile / tablet / unknown(用于「强制电脑签到」)
  2. 系统与浏览器大致是什么(仅作管理端展示线索,不是证据)

不引入第三方 UA 解析库:需求只要粗分类,自写 ~60 行可被测试完整覆盖,
也避免给项目再增加一个需要审计的依赖。代价是对少见浏览器识别不全,
此时一律返回 unknown / None 并放行,而不是臆造标签。

【局限,如实记录】
- 手机浏览器的「请求桌面版网站」与 iPadOS 13+ 的 Safari 默认发送的就是电脑 UA,无法识别
- 伪造 UA 即可绕过
"""

import re
from dataclasses import dataclass
from typing import Literal

DeviceClass = Literal["desktop", "mobile", "tablet", "unknown"]

# 与 models.checkin.user_agent 的列宽一致
MAX_UA_LEN = 512

# 控制字符(含 NUL):PG 拒收含 \x00 的文本,曾使未认证请求得到 500;换行会造成日志注入
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

# 顺序敏感:Android 的 UA 里也有 "Linux",iPad/iPhone 的 UA 里也有 "Mac OS X",
# 必须先判移动端,否则会把安卓平板、iPhone 当成电脑放行。
# "Tablet PC" 是 Windows PC 上的旧 IE 组件名,整机是电脑 → 用负向前瞻排除
_IPAD = re.compile(r"iPad|Tablet(?! PC)|PlayBook|Silk/|Kindle")
_PHONE = re.compile(
    r"iPhone|iPod|Windows Phone|IEMobile|BlackBerry|BB10|Opera Mini|Mobi|Sailfish", re.I
)
_ANDROID = re.compile(r"Android")
_DESKTOP = re.compile(r"Windows NT|Macintosh|X11|CrOS|Linux|FreeBSD|OpenBSD|NetBSD")


@dataclass(frozen=True, slots=True)
class ParsedUA:
    os: str | None
    browser: str | None
    device: DeviceClass


def sanitize_user_agent(raw: str | None) -> str | None:
    """去控制字符与孤立代理字符、限长;清洗后为空返回 None。"""
    if not raw:
        return None
    # errors="ignore":孤立代理字符(\ud800)无法编码为 UTF-8,留着会让 psycopg 写库失败
    text = raw.encode("utf-8", errors="ignore").decode("utf-8")
    text = _CONTROL.sub("", text).strip()
    return text[:MAX_UA_LEN] or None


def _device_class(ua: str) -> DeviceClass:
    if _IPAD.search(ua):
        return "tablet"
    if _PHONE.search(ua):
        return "mobile"
    if _ANDROID.search(ua):
        # Android 且 UA 不含 "Mobi":安卓平板
        return "tablet"
    if _DESKTOP.search(ua):
        return "desktop"
    return "unknown"


def _os_name(ua: str, device: DeviceClass) -> str | None:
    if device == "unknown":
        return None
    if re.search(r"iPhone|iPad|iPod", ua):
        return "iOS"
    # Windows Phone 的兼容 UA 里带 "Android 6.0.1;":必须先判,否则系统被标成 Android
    if "Windows Phone" in ua:
        return "Windows"
    if "Android" in ua:
        return "Android"
    if "Windows" in ua:
        return "Windows"
    if "CrOS" in ua:
        return "ChromeOS"
    if "Macintosh" in ua:
        return "macOS"
    if re.search(r"X11|Linux|BSD", ua):
        return "Linux"
    return None


# 顺序敏感:Edge/Opera 的 UA 同时含 "Chrome/" 与 "Safari/",必须先于 Chrome 判断;
# Chrome 的 UA 含 "Safari/",必须先于 Safari。
# 版本号严格限 1–6 位:不限制的话,构造 60 位版本号会让解析结果超出 browser 列宽(48),
# 写入时 PostgreSQL 报 StringDataRightTruncation → 公开签到端点 500(审阅 M1)
_V = r"(\d{1,6})"
_BROWSERS: tuple[tuple[str, re.Pattern[str]], ...] = (
    # 企业微信的 UA 同时含 wxwork 与 MicroMessenger,先判
    ("WeCom", re.compile(r"wxwork/" + _V)),
    ("WeChat", re.compile(r"MicroMessenger/" + _V)),
    ("Edge", re.compile(r"Edg(?:e|A|iOS)?/" + _V)),
    ("Opera", re.compile(r"OPR/" + _V)),
    ("Firefox", re.compile(r"Firefox/" + _V)),
    ("Chrome", re.compile(r"Chrome/" + _V)),
    ("Safari", re.compile(r"Version/" + _V + r"[^ ]* (?:Mobile/\S+ )?Safari/")),
)


def _browser_name(ua: str, device: DeviceClass) -> str | None:
    if device == "unknown":
        return None
    for name, pat in _BROWSERS:
        m = pat.search(ua)
        if m:
            return f"{name} {m.group(1)}"
    return None


def parse_user_agent(raw: str | None) -> ParsedUA:
    ua = sanitize_user_agent(raw) or ""
    if not ua:
        return ParsedUA(os=None, browser=None, device="unknown")
    device = _device_class(ua)
    return ParsedUA(os=_os_name(ua, device), browser=_browser_name(ua, device), device=device)
