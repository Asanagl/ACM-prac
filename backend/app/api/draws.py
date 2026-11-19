from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session as OrmSession

from app.core.deps import PgId, require_admin
from app.db.session import get_db, releases_db_connection
from app.schemas.draw import DrawDetail, DrawOut, DrawPage, DrawRequest
from app.services import draw_service

router = APIRouter(
    prefix="/api",
    tags=["draws"],
    # 路由级统一守卫:抽签相关全部要求管理员 JWT
    dependencies=[Depends(require_admin)],
)


@router.post(
    "/sessions/{session_id}/draws", response_model=DrawOut, status_code=status.HTTP_201_CREATED
)
@releases_db_connection
def create_draw(session_id: PgId, body: DrawRequest, db: OrmSession = Depends(get_db)) -> DrawOut:
    return draw_service.create_draw(db, session_id, body.n)


@router.get("/sessions/{session_id}/draws", response_model=DrawPage)
@releases_db_connection
def list_draws(
    session_id: PgId,
    db: OrmSession = Depends(get_db),
    page: int = Query(1, ge=1, le=1_000_000),
    size: int = Query(draw_service.DEFAULT_PAGE_SIZE, ge=1, le=100),
) -> DrawPage:
    return draw_service.list_draws(db, session_id, page, size)


@router.get("/draws/{draw_id}", response_model=DrawDetail)
@releases_db_connection
def get_draw(draw_id: PgId, db: OrmSession = Depends(get_db)) -> DrawDetail:
    return draw_service.get_draw_detail(db, draw_id)
