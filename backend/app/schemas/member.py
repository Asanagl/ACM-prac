from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class MemberCreate(BaseModel):
    student_no: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=64)
    class_name: str | None = Field(default=None, max_length=64)


class MemberOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    student_no: str
    name: str
    class_name: str | None
    is_active: bool
    created_at: datetime


class MemberPage(BaseModel):
    items: list[MemberOut]
    total: int
    page: int
    size: int


class RowError(BaseModel):
    row: int  # CSV 中的 1-based 行号(含表头)
    reason: str


class ImportReport(BaseModel):
    imported: int  # 新入库
    updated: int  # 学号已存在 → 更新姓名/班级(软删的复活)
    skipped: int  # 整行空白
    errors: list[RowError]  # 脏行(缺学号/缺姓名/超长/文件内重复)
