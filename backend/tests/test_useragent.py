"""UA 解析与「强制电脑签到」的设备分类(issue #15)。

UA 是客户端可随意伪造的输入,本模块只回答两个粗粒度问题:
  1. 这是电脑 / 手机 / 平板 / 无法判断?(用于拒绝手机和平板)
  2. 系统与浏览器大致是什么?(仅作展示线索)

【设计取舍】无法判断的 UA(空、curl、python-httpx、少见浏览器)一律分类为 unknown 并**放行**:
压测脚本与自动化工具不应被误伤;「强制电脑」本来就只能挡住正常用户的误用。
"""

import pytest

from app.core.useragent import MAX_UA_LEN, parse_user_agent, sanitize_user_agent

WIN_CHROME = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)
WIN_EDGE = WIN_CHROME + " Edg/130.0.2849.56"
WIN_OPERA = WIN_CHROME + " OPR/115.0.0.0"
MAC_SAFARI = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.5 Safari/605.1.15"
)
LINUX_FIREFOX = "Mozilla/5.0 (X11; Linux x86_64; rv:132.0) Gecko/20100101 Firefox/132.0"
CHROMEOS = (
    "Mozilla/5.0 (X11; CrOS x86_64 14541.0.0) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)
# 电脑版微信内置浏览器:UA 含 MicroMessenger,但系统是 Windows → 是电脑,应放行
PC_WECHAT = WIN_CHROME + " MicroMessenger/7.0.20.1781(0x6700143B) NetType/WIFI WindowsWechat"

IPHONE_SAFARI = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
)
IPHONE_WECHAT = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Mobile/15E148 MicroMessenger/8.0.50(0x18003237) NetType/WIFI"
)
ANDROID_CHROME = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Mobile Safari/537.36"
)
# Android 平板的 Chrome:UA 里没有 "Mobile",但仍是 Android → 必须当平板拦截
ANDROID_TABLET = (
    "Mozilla/5.0 (Linux; Android 13; SM-X710) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)
IPAD_OLD = (
    "Mozilla/5.0 (iPad; CPU OS 12_5 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/12.1 Mobile/15E148 Safari/604.1"
)
WINDOWS_PHONE = "Mozilla/5.0 (Windows Phone 10.0; Android 6.0.1; Microsoft; Lumia 950) Mobile"
KINDLE_SILK = (
    "Mozilla/5.0 (Linux; Android 9; KFMAWI) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Silk/130.0 like Chrome/130.0.0.0 Safari/537.36"
)
# 已知无法拦截:iPadOS 13+ 的 Safari 默认发送 Macintosh UA,与 Mac 不可区分
IPADOS_DESKTOP_MODE = MAC_SAFARI
# 已知无法拦截:手机浏览器勾选「请求桌面版网站」后发送的就是电脑 UA
ANDROID_DESKTOP_MODE = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)


@pytest.mark.parametrize(
    "ua, os_, browser",
    [
        (WIN_CHROME, "Windows", "Chrome 130"),
        (WIN_EDGE, "Windows", "Edge 130"),
        (WIN_OPERA, "Windows", "Opera 115"),
        (MAC_SAFARI, "macOS", "Safari 17"),
        (LINUX_FIREFOX, "Linux", "Firefox 132"),
        (CHROMEOS, "ChromeOS", "Chrome 130"),
        (PC_WECHAT, "Windows", "WeChat 7"),
    ],
)
def test_desktop_user_agents(ua: str, os_: str, browser: str) -> None:
    p = parse_user_agent(ua)
    assert p.device == "desktop"
    assert p.os == os_
    assert p.browser == browser


@pytest.mark.parametrize(
    "ua, device",
    [
        (IPHONE_SAFARI, "mobile"),
        (IPHONE_WECHAT, "mobile"),
        (ANDROID_CHROME, "mobile"),
        (WINDOWS_PHONE, "mobile"),
        (ANDROID_TABLET, "tablet"),
        (IPAD_OLD, "tablet"),  # 老 iPad UA 同时含 "Mobile":必须按 iPad 判平板,不是手机
        (KINDLE_SILK, "tablet"),
    ],
)
def test_mobile_and_tablet_are_not_desktop(ua: str, device: str) -> None:
    assert parse_user_agent(ua).device in ("mobile", "tablet")
    assert parse_user_agent(ua).device == device


def test_android_without_mobile_token_is_tablet_not_desktop() -> None:
    """Android 的 UA 里也有 'Linux':若先判 Linux 就会把安卓平板放行(曾是最容易写错的一条)。"""
    p = parse_user_agent(ANDROID_TABLET)
    assert p.device == "tablet"
    assert p.os == "Android"


def test_ios_os_label() -> None:
    assert parse_user_agent(IPHONE_SAFARI).os == "iOS"
    assert parse_user_agent(ANDROID_CHROME).os == "Android"


@pytest.mark.parametrize(
    "ua",
    [
        "",
        "curl/8.5.0",
        "python-httpx/0.28.1",
        "testclient",
        "Go-http-client/2.0",
        "totally-unknown-browser",
    ],
)
def test_unrecognised_user_agents_are_unknown_and_get_no_labels(ua: str) -> None:
    """无法判断 → unknown(放行),且不臆造系统/浏览器标签。"""
    p = parse_user_agent(ua)
    assert p.device == "unknown"
    assert p.os is None
    assert p.browser is None


def test_none_user_agent_does_not_crash() -> None:
    p = parse_user_agent(None)
    assert p.device == "unknown"


def test_known_limitation_desktop_mode_user_agents_pass_as_desktop() -> None:
    """【已知无法拦截,不是遗漏】手机「请求桌面版」与 iPadOS 默认 UA 就是电脑 UA。

    这条测试的作用是把局限写成可执行的文档:若有人以后"改进"检测使它拦住了这两类,
    会同时误伤真正的 Mac / Linux 用户,需要重新评估。
    """
    assert parse_user_agent(IPADOS_DESKTOP_MODE).device == "desktop"
    assert parse_user_agent(ANDROID_DESKTOP_MODE).device == "desktop"


def test_parse_is_robust_to_garbage() -> None:
    for ua in [
        "\x00" * 10,
        "(" * 5000,
        "Mozilla/5.0 (" + "A" * 100000,
        "Chrome/",
        "Edg/",
        "\ud800",
    ]:
        parse_user_agent(ua)  # 不抛异常即可


# ---------- sanitize:UA 要入库,必须去控制字符并限长 ----------


def test_sanitize_strips_control_characters_including_nul() -> None:
    assert sanitize_user_agent("Mozilla/5.0\x00 (X)\r\nInjected: 1\x1b[31m") == (
        "Mozilla/5.0 (X)Injected: 1[31m"
    )


def test_sanitize_truncates_to_max_len() -> None:
    out = sanitize_user_agent("A" * (MAX_UA_LEN + 500))
    assert out is not None
    assert len(out) == MAX_UA_LEN


def test_sanitize_empty_and_none_become_none() -> None:
    assert sanitize_user_agent(None) is None
    assert sanitize_user_agent("") is None
    assert sanitize_user_agent("  \x00\x01  ") is None


def test_sanitize_result_is_always_insertable_text() -> None:
    """含孤立代理字符也不能留着:psycopg 编码 UTF-8 会失败 → 500。"""
    out = sanitize_user_agent("abc\ud800def")
    assert out is not None
    out.encode("utf-8")  # 不抛异常


# ---------- 审阅 PR #17 补强:误拦截 / 误放行 / 误标 ----------

WINDOWS_PHONE_UA = (
    "Mozilla/5.0 (Windows Phone 10.0; Android 6.0.1; Microsoft; Lumia 950) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/52.0 Mobile Safari/537.36 Edge/15.15063"
)
# 完整 PC 上的旧 IE「Tablet PC」组件:不是平板,不能拦
WINDOWS_TABLET_PC = (
    "Mozilla/4.0 (compatible; MSIE 6.0; Windows NT 5.1; Tablet PC 2.0; .NET CLR 1.1.4322)"
)
# 关键:这个 UA 【不含 Mobile】。带 Mobile 的 Sailfish 靠 Mobi 规则就能判为手机,
# 那样删掉 Sailfish 规则的变异会存活,测试就是空转(复审指出)
SAILFISH = (
    "Mozilla/5.0 (Linux; U; Sailfish 3.4.0; rv:45.0) Gecko/45.0 Firefox/45.0 SailfishBrowser/1.0"
)
SAILFISH_WITH_MOBILE = SAILFISH.replace("Sailfish 3.4.0;", "Sailfish 3.4.0; Mobile;")
KINDLE_EREADER = (
    "Mozilla/5.0 (Linux; U; en-US) AppleWebKit/531.21.10 (KHTML, like Gecko) "
    "Version/3.0.4 Mobile/7B367 Safari/531.21.10 Kindle/3.0+"
)
WXWORK = WIN_CHROME + " wxwork/4.1.10 MicroMessenger/7.0.1"


def test_windows_phone_is_windows_not_android() -> None:
    """Windows Phone 的兼容 UA 里带 Android 串:必须先判 Windows Phone,否则系统被标成 Android。"""
    p = parse_user_agent(WINDOWS_PHONE_UA)
    assert p.device == "mobile"
    assert p.os == "Windows"


def test_windows_tablet_pc_is_a_desktop_and_is_not_blocked() -> None:
    """「Tablet PC」是 Windows PC 的旧组件名,整机是台式/笔记本,不能误拦。"""
    assert parse_user_agent(WINDOWS_TABLET_PC).device == "desktop"


def test_sailfish_phone_is_mobile() -> None:
    """Sailfish 的 UA 是 Linux 桌面形状,且【不含 Mobile】——只有 Sailfish 规则能识别。"""
    assert parse_user_agent(SAILFISH).device == "mobile"
    assert parse_user_agent(SAILFISH_WITH_MOBILE).device == "mobile"


def test_kindle_ereader_is_not_a_desktop() -> None:
    """非 Android 的 Kindle 电子书:去掉 Kindle 规则后会落到 mobile(UA 里有 Mobile),
    而期望是 tablet → 变异仍会被杀死。这条测的是「Kindle 必须优先于手机规则」。"""
    assert parse_user_agent(KINDLE_EREADER).device == "tablet"


def test_wxwork_is_labelled_wecom_not_wechat() -> None:
    """企业微信的 UA 同时含 wxwork 与 MicroMessenger,应标为 WeCom(电脑版,放行)。"""
    p = parse_user_agent(WXWORK)
    assert p.device == "desktop"
    assert p.browser is not None and p.browser.startswith("WeCom")


def test_browser_version_digits_are_limited() -> None:
    """版本号位数必须限制:否则构造 60 位版本号会撑爆 browser 列(48)→ 公开端点 500。"""
    ua = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/" + "9" * 60 + " Safari/537.36"
    )
    p = parse_user_agent(ua)
    assert p.browser is not None and len(p.browser) <= 48
