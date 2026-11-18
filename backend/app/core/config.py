from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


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


@lru_cache
def get_settings() -> Settings:
    return Settings()
