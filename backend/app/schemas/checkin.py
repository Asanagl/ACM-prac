from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

# 签到码:8 位大写字母数字(见 session_service._CODE_ALPHABET),但手输时允许小写与首尾空白。
# 严格限定 ASCII 字母数字:
# - 拒绝 NUL:PG 拒收含 \x00 的文本参数,曾使未认证请求得到 500
# - 拒绝 'ſ' 等字符:str.upper() 会把它折叠成 'S',让"看起来不同的输入"命中同一个码
# - 拒绝换行/冒号等:这些会进入 Redis 键与日志(键注入/日志注入面)
PUBLIC_CODE_PATTERN = r"^[A-Za-z0-9]{4,16}$"
PublicCode = Annotated[str, StringConstraints(strip_whitespace=True, pattern=PUBLIC_CODE_PATTERN)]

# 学号:禁一切控制字符(含 NUL、换行、ESC),其余不限制字符集(各校学号格式不一)
StudentNo = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=32, pattern=r"^[^\x00-\x1f\x7f]+$"
    ),
]


class PublicSessionOut(BaseModel):
    """公开场次查询:只回显最小信息(防枚举,CLAUDE.md 决策 10)。"""

    title: str
    status: str


# 设备标识:客户端生成的随机 UUID(存在 localStorage)。严格 UUID 格式 + 统一小写:
# 防止 NUL / 超长 / 孤立代理字符入库,也避免同一个 UUID 因大小写不同被算成两台设备
DEVICE_ID_PATTERN = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
DeviceId = Annotated[
    str, StringConstraints(pattern=DEVICE_ID_PATTERN), AfterValidator(lambda v: v.lower())
]

GeoStatus = Literal["granted", "denied", "unavailable", "timeout", "unsupported"]

# strict:拒绝 "1.5"、true 这类会被宽松模式悄悄转换的值;allow_inf_nan=False:拒绝 NaN / Infinity
_Lat = Annotated[float, Field(strict=True, allow_inf_nan=False, ge=-90, le=90)]
_Lng = Annotated[float, Field(strict=True, allow_inf_nan=False, ge=-180, le=180)]
# 精度(米)。电脑浏览器按 Wi-Fi/IP 定位时可达数公里,上限放到 1000 公里;再大就是垃圾值
_Accuracy = Annotated[float, Field(strict=True, allow_inf_nan=False, ge=0, le=1_000_000)]


class ClientInfo(BaseModel):
    """签到页自报的客户端信息(issue #15)。全部视为不可信输入,只作线索。

    定位被拒绝/不可用/超时时仍可签到:只上报状态,不带坐标。
    """

    model_config = ConfigDict(extra="forbid")

    device_id: DeviceId
    geo_status: GeoStatus
    geo_lat: _Lat | None = None
    geo_lng: _Lng | None = None
    geo_accuracy_m: _Accuracy | None = None

    @model_validator(mode="after")
    def _coords_match_status(self) -> "ClientInfo":
        coords = (self.geo_lat, self.geo_lng, self.geo_accuracy_m)
        if self.geo_status == "granted":
            if any(c is None for c in coords):
                raise ValueError("granted 必须同时带 lat/lng/accuracy")
        elif any(c is not None for c in coords):
            raise ValueError("未授权定位时不得带坐标")
        return self


class CheckinRequest(BaseModel):
    code: PublicCode
    student_no: StudentNo
    # 缺省 = 旧客户端 / 压测脚本:签到照常,但不记录任何客户端信息(未告知就不记)
    client: ClientInfo | None = None


class CheckinResponse(BaseModel):
    status: Literal["ok", "duplicate"]
    checked_in_at: datetime
    session_title: str
