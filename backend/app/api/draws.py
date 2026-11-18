from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session as OrmSession

from app.core.deps import require_admin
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
def create_draw(session_id: int, body: DrawRequest, db: OrmSession = Depends(get_db)) -> DrawOut:
    return draw_service.create_draw(db, session_id, body.n)


@router.get("/sessions/{session_id}/draws", response_model=DrawPage)
@releases_db_connection
def list_draws(session_id: int, db: OrmSession = Depends(get_db)) -> DrawPage:
    return draw_service.list_draws(db, session_id)


@router.get("/draws/{draw_id}", response_model=DrawDetail)
@releases_db_connection
def get_draw(draw_id: int, db: OrmSession = Depends(get_db)) -> DrawDetail:
    return draw_service.get_draw_detail(db, draw_id)
