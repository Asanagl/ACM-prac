from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session as OrmSession

from app.core.deps import require_admin
from app.db.session import get_db, releases_db_connection
from app.schemas.dashboard import LeaderboardRow, SessionRateRow
from app.services import dashboard_service

router = APIRouter(
    prefix="/api/dashboard",
    tags=["dashboard"],
    # 路由级统一守卫:看板全部要求管理员 JWT
    dependencies=[Depends(require_admin)],
)


@router.get("/leaderboard", response_model=list[LeaderboardRow])
@releases_db_connection
def get_leaderboard(
    db: OrmSession = Depends(get_db),
    limit: int = Query(20, ge=1, le=100),
) -> list[LeaderboardRow]:
    return dashboard_service.leaderboard(db, limit)


@router.get("/sessions", response_model=list[SessionRateRow])
@releases_db_connection
def get_session_rates(
    db: OrmSession = Depends(get_db),
    limit: int = Query(20, ge=1, le=100),
) -> list[SessionRateRow]:
    return dashboard_service.session_rates(db, limit)
