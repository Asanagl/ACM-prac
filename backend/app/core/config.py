from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.singleton import singleton


class Settings(BaseSettings):
    """运行配置一律来自环境变量 / backend/.env。

    database_url 与密钥类(jwt_secret、admin_password)一律无默认值,且密钥拒绝空串:
    缺失或空占位(.env 里 `JWT_SECRET=`)都启动失败,防止静默回退 dev 库或带空密钥上线。
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str
    redis_url: str = "redis://127.0.0.1:6379/0"
    jwt_secret: str = Field(min_length=16)
    admin_password: str = Field(min_length=8)
    access_token_expire_minutes: int = 720
    cors_origins: str = "http://localhost:5173"
    # 限流(登录限流 = Phase 1 审阅决策;签到限流 = CLAUDE.md 决策 2)
    checkin_rate_limit: int = 5  # 每 IP+学号 每窗口
    login_rate_limit: int = 5  # 每 IP 每窗口
    # 公开端点(签到/查场次)按 IP 的全局窗口:兜住『轮换学号』绕过 IP+学号 键、以及
    # GET /public/sessions/{code} 无限试码。同一出口 IP(校园 NAT)下所有人共用该额度。
    # 每次扫码签到约 2 个公开请求(预填查场次 + 提交签到),故按「现场人数 ×2」再留余量;
    # 默认 600/分钟 ≈ 同时满足 300 人。8 位随机码下这个额度对枚举仍无实际意义。
    public_ip_rate_limit: int = 600
    rate_limit_window_seconds: int = 60
    # DB 连接池(每 worker 进程各自持有)。容量公式(本地压测实证,4 workers × 30 > 100 会打爆
    # PG 默认 max_connections=100 报 "too many clients"):
    #   workers × (db_pool_size + db_max_overflow) + 余量(admin/迁移 ~5) ≤ PG max_connections
    # 默认 5+10:4 workers → 60,安全;若 Phase 8 生产需要更多 workers,先调 PG max_connections。
    db_pool_size: int = 5
    db_max_overflow: int = 10

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @model_validator(mode="after")
    def _reject_wildcard_cors(self) -> "Settings":
        # 通配来源在带凭据模式下会被 Starlette 回显任意 Origin;配置层直接拒绝,
        # 防止部署时图省事写 CORS_ORIGINS=* 静默打开跨域读
        if "*" in self.cors_origin_list:
            raise ValueError("CORS_ORIGINS 不允许包含 *(必须显式来源白名单)")
        return self


@singleton
def get_settings() -> Settings:
    return Settings()
