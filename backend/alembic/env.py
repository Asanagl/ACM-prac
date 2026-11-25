import os
import sys
from logging.config import fileConfig

from alembic import context
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import engine_from_config, pool

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 注册全部模型(autogenerate 依赖此导入;新增模型必须进 app/models/__init__.py)
from app import models  # noqa: E402,F401
from app.db.base import Base  # noqa: E402


class _MigrationSettings(BaseSettings):
    """迁移只需要 DATABASE_URL;与应用 Settings 解耦,避免跑迁移时被迫提供 JWT 密钥。

    database_url 无默认值:env/CWD 配错时立即报错,而不是静默回退 dev 库把迁移打错库。
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str


config = context.config

if config.config_file_name is not None:
    # 默认 disable_existing_loggers=True 会把应用已创建的 logger 全部静默禁用
    # (见 tests/test_logging.py)
    fileConfig(config.config_file_name, disable_existing_loggers=False)

config.set_main_option("sqlalchemy.url", _MigrationSettings().database_url)

target_metadata = Base.metadata

# 守卫:metadata 为空通常意味着模型导入被破坏,此时 autogenerate 会产出空迁移
# 甚至 drop 全表的迁移 —— 直接拒绝运行(Phase 0 审阅挂账项)
if not target_metadata.tables:
    raise RuntimeError(
        "Base.metadata 为空:app.models 可能未被正确导入,拒绝继续(防空/drop 全表迁移)"
    )


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
