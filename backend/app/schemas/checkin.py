from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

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


class CheckinRequest(BaseModel):
    code: PublicCode
    student_no: StudentNo


class CheckinResponse(BaseModel):
    status: Literal["ok", "duplicate"]
    checked_in_at: datetime
    session_title: str
