from fastapi import FastAPI, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.auth import router as auth_router
from app.api.dashboard import router as dashboard_router
from app.api.draws import router as draws_router
from app.api.members import router as members_router
from app.api.public import router as public_router
from app.api.sessions import router as sessions_router
from app.core.config import get_settings
from app.core.errors import validation_error_handler
from app.core.redis import get_redis
from app.db.session import get_engine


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
        """存活探针:进程能响应即可,【不】触碰依赖(用于外层监控,避免依赖故障导致重启风暴)。"""
        return {"status": "ok"}

    @app.get("/api/health/ready", tags=["health"])
    def readiness(response: Response) -> dict[str, str]:
        """就绪探针:真的连一次数据库与 Redis。

        部署验收与容器 healthcheck 用它,这样「Redis 挂了/URL 写错」不会在部署报告里显示成功。
        不返回异常细节(避免泄漏连接串)。
        """
        result = {"status": "ok", "db": "ok", "redis": "ok"}
        try:
            with get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception:  # noqa: BLE001 —— 就绪探针要把任何故障收敛成 degraded
            result["db"] = "error"
        try:
            get_redis().ping()
        except Exception:  # noqa: BLE001
            result["redis"] = "error"
        if "error" in result.values():
            result["status"] = "degraded"
            response.status_code = 503
        return result

    app.include_router(auth_router)
    app.include_router(members_router)
    app.include_router(sessions_router)
    app.include_router(draws_router)
    app.include_router(dashboard_router)
    app.include_router(public_router)

    return app


app = create_app()
