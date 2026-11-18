"""成员域业务逻辑:CRUD + CSV 批量导入(学号为自然键)。

并发安全:学号唯一性只靠 DB UNIQUE 约束,竞态时捕获 IntegrityError 转 409,
不做应用层锁(与 CLAUDE.md 架构决策 1 同理:数据库约束是唯一事实来源)。
"""

import csv
import io

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.member import Member
from app.schemas.member import ImportReport, MemberCreate, RowError

MAX_IMPORT_BYTES = 2 * 1024 * 1024  # 2MB
# 行数上限(L3):2MB 字节上限内实测可塞 12 万行,逐行 N+1 查重会达分钟级;
# 协会名册为百人量级,2 万行已有巨大余量,超出请分批导入
MAX_IMPORT_ROWS = 20000

# CSV 表头别名 → 字段(列序不限,未识别列忽略)
_HEADER_ALIASES = {"学号": "student_no", "姓名": "name", "班级": "class_name"}


def list_members(db: Session, page: int, size: int, q: str | None) -> tuple[list[Member], int]:
    """分页列出活跃成员;q 对学号/姓名做不区分大小写的包含匹配。"""
    stmt = select(Member).where(Member.is_active.is_(True))
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Member.student_no.ilike(like), Member.name.ilike(like)))
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    items = (
        db.execute(stmt.order_by(Member.student_no).offset((page - 1) * size).limit(size))
        .scalars()
        .all()
    )
    return list(items), total


def create_member(db: Session, data: MemberCreate) -> Member:
    student_no = data.student_no.strip()
    name = data.name.strip()
    if not student_no or not name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="学号与姓名不能为空白"
        )
    member = Member(
        student_no=student_no,
        name=name,
        class_name=(data.class_name or "").strip() or None,
    )
    db.add(member)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=f"学号已存在:{student_no}"
        ) from None
    db.refresh(member)
    return member


def soft_delete_member(db: Session, member_id: int) -> None:
    member = db.get(Member, member_id)
    if member is None or not member.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="成员不存在")
    member.is_active = False
    db.commit()


def _decode_csv(raw: bytes) -> str:
    # 中文语境常见编码:带/不带 BOM 的 UTF-8 与 GBK;都解不开则明确报 400
    for enc in ("utf-8-sig", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="无法识别的文件编码,请以 UTF-8 或 GBK 保存后重传",
    )


def import_members_csv(db: Session, raw: bytes) -> ImportReport:
    """CSV 批量导入。语义(CLAUDE.md 决策 7):
    - 表头必须含「学号」「姓名」(「班级」可选),列序不限,多余列忽略
    - 已存在学号 = 同一人:更新姓名/班级,软删的复活,计 updated(不算错误)
    - 脏行(缺学号/缺姓名/超长/文件内学号重复)跳过并记入 errors(1-based 行号)
    - 整行空白计 skipped;有效行整体一个事务提交
    """
    if len(raw) > MAX_IMPORT_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail="文件超过 2MB 上限"
        )
    text = _decode_csv(raw)
    try:
        rows = list(csv.reader(io.StringIO(text)))
    except csv.Error as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=f"CSV 解析失败:{exc}"
        ) from None
    if not rows:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="空文件")
    if len(rows) - 1 > MAX_IMPORT_ROWS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"行数超过上限({len(rows) - 1} > {MAX_IMPORT_ROWS}),请分批导入",
        )

    header = [c.strip() for c in rows[0]]
    colmap: dict[str, int] = {}
    for idx, cell in enumerate(header):
        key = _HEADER_ALIASES.get(cell)
        if key and key not in colmap:
            colmap[key] = idx
    if "student_no" not in colmap or "name" not in colmap:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="CSV 表头必须包含「学号」「姓名」两列(「班级」可选)",
        )

    def cell_of(row: list[str], key: str) -> str:
        idx = colmap.get(key)
        return row[idx].strip() if idx is not None and idx < len(row) else ""

    imported = updated = skipped = 0
    errors: list[RowError] = []
    seen_in_file: dict[str, int] = {}

    # M1 修复(Phase 2 审阅):try 必须包住整个循环而不仅是末尾 commit ——
    # 循环内 SELECT 会对之前 db.add 的行触发 autoflush;若并发事务在中途提交了
    # 同一新学号,唯一键冲突会在循环中途爆出,未捕获将成为 500。
    # 现在两个冲突点(中途 autoflush / 末尾 commit)统一翻译为 409 请重试。
    try:
        for row_no, row in enumerate(rows[1:], start=2):  # 行号 1-based,第 1 行为表头
            if not any(c.strip() for c in row):
                skipped += 1
                continue
            student_no = cell_of(row, "student_no")
            name = cell_of(row, "name")
            class_name = cell_of(row, "class_name") or None

            if not student_no:
                errors.append(RowError(row=row_no, reason="缺少学号"))
                continue
            if len(student_no) > 32:
                errors.append(RowError(row=row_no, reason="学号超长(>32 字符)"))
                continue
            if not name:
                errors.append(RowError(row=row_no, reason="缺少姓名"))
                continue
            if len(name) > 64 or (class_name and len(class_name) > 64):
                errors.append(RowError(row=row_no, reason="姓名或班级超长(>64 字符)"))
                continue
            if student_no in seen_in_file:
                errors.append(
                    RowError(
                        row=row_no,
                        reason=f"文件内学号重复(首见于第 {seen_in_file[student_no]} 行)",
                    )
                )
                continue
            seen_in_file[student_no] = row_no

            existing = db.execute(
                select(Member).where(Member.student_no == student_no)
            ).scalar_one_or_none()
            if existing is not None:
                existing.name = name
                existing.class_name = class_name
                if not existing.is_active:
                    existing.is_active = True  # 同一人回归:复活
                updated += 1
            else:
                db.add(Member(student_no=student_no, name=name, class_name=class_name))
                imported += 1

        db.commit()  # 整文件一个事务:有效行要么全部生效,要么全部回滚
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="并发写入冲突(学号唯一约束),请重试导入"
        ) from None
    return ImportReport(imported=imported, updated=updated, skipped=skipped, errors=errors)
