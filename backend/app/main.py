from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router
from app.api.dashboard import router as dashboard_router
from app.api.draws import router as draws_router
from app.api.members import router as members_router
from app.api.public import router as public_router
from app.api.sessions import router as sessions_router
from app.core.config import get_settings
from app.core.errors import validation_error_handler


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="ACM 训练管理系统",
        description="校 ACM 协会训练管理:签到 + 抽签 + 看板",
        version="0.1.0",
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        # 全站无 Cookie(凭据只走 Authorization 头),不开 allow_credentials:
        # 避免"通配来源 + 凭据"组合回显任意 Origin(Settings 层已另行拒绝 *)
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(auth_router)
    app.include_router(members_router)
    app.include_router(sessions_router)
    app.include_router(draws_router)
    app.include_router(dashboard_router)
    app.include_router(public_router)

    return app


app = create_app()
