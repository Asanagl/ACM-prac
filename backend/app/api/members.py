from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.core.deps import PgId, require_admin
from app.db.session import get_db, releases_db_connection
from app.schemas.member import ImportReport, MemberCreate, MemberOut, MemberPage
from app.services import member_service
from app.services.member_service import MAX_IMPORT_BYTES

router = APIRouter(
    prefix="/api/members",
    tags=["members"],
    # 路由级统一守卫:本前缀下所有端点都要求管理员 JWT(越权矩阵逐条验证 401)
    dependencies=[Depends(require_admin)],
)


@router.get("", response_model=MemberPage)
@releases_db_connection
def list_members(
    db: Session = Depends(get_db),
    # page 上限防巨值 OFFSET 触发 PG bigint 溢出 → 500(Phase 2 审阅 L1)
    page: int = Query(1, ge=1, le=1_000_000),
    size: int = Query(20, ge=1, le=100),
    q: str | None = Query(None, max_length=64),
) -> MemberPage:
    items, total = member_service.list_members(db, page, size, q)
    return MemberPage(items=items, total=total, page=page, size=size)  # type: ignore[arg-type]


@router.post("", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
@releases_db_connection
def create_member(body: MemberCreate, db: Session = Depends(get_db)) -> MemberOut:
    return MemberOut.model_validate(member_service.create_member(db, body))


@router.post("/import", response_model=ImportReport)
@releases_db_connection
def import_members(
    db: Session = Depends(get_db),
    file: UploadFile = File(...),
) -> ImportReport:
    # 只读上限+1 字节:既防大文件撑爆内存,又能让服务层判定 413
    raw = file.file.read(MAX_IMPORT_BYTES + 1)
    return member_service.import_members_csv(db, raw)


@router.delete("/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
@releases_db_connection
def delete_member(member_id: PgId, db: Session = Depends(get_db)) -> None:
    member_service.soft_delete_member(db, member_id)
