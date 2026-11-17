from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """运行配置一律来自环境变量 / backend/.env。

    密钥类(jwt_secret、admin_password)无默认值:缺失即启动失败,防止带着占位密钥上线。
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+psycopg://acm:acm_dev_only@127.0.0.1:5433/acm"
    redis_url: str = "redis://127.0.0.1:6379/0"
    jwt_secret: str
    admin_password: str
    access_token_expire_minutes: int = 720
    cors_origins: str = "http://localhost:5173"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
