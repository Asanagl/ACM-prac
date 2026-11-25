"""应用日志不能被迁移过程悄悄禁用。

alembic/env.py 的 fileConfig 默认 disable_existing_loggers=True:只要在应用进程内跑过一次迁移
(测试会话启动时就会),所有已导入模块创建的 logger(acm.auth 的登录失败审计、acm.ratelimit 的
Redis 故障 fail-open warning 等)都会被置 disabled,之后一条日志都不输出,而且没有任何报错。
发现于 issue #15 的审计日志测试 caplog 恒为空。
"""

import logging

import pytest

APP_LOGGERS = ["acm.auth", "acm.sessions", "acm.ratelimit", "acm.audit"]


@pytest.mark.parametrize("name", APP_LOGGERS)
def test_app_loggers_are_not_disabled_after_migrations_ran(name: str, client) -> None:
    # client fixture 依赖建库 fixture,即已在本进程内跑过 alembic upgrade
    import app.api.auth  # noqa: F401
    import app.services.client_info_service  # noqa: F401
    import app.services.ratelimit  # noqa: F401
    import app.services.session_service  # noqa: F401

    assert logging.getLogger(name).disabled is False


def test_login_failure_audit_log_is_emitted(client, caplog) -> None:
    """登录失败 warning 是安全审计的一部分,必须真的输出(此前没有任何测试守着)。"""
    with caplog.at_level(logging.WARNING):
        r = client.post("/api/auth/login", json={"password": "definitely-wrong"})
    assert r.status_code == 401
    assert any("acm.auth" == rec.name for rec in caplog.records)
    text = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "definitely-wrong" not in text  # 绝不记密码
