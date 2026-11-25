# 校 ACM 协会训练管理系统 —— 常用命令统一入口(约定与红线见 CLAUDE.md)
# 本地开发顺序:make dev-up → make backend-install → make backend(另开终端 make frontend)

COMPOSE := docker compose -f docker-compose.dev.yml

.PHONY: dev-up dev-down backend-install backend frontend-install frontend \
        test lint format migrate revision loadtest loadtest-prepare loadtest-cleanup check-deploy

# 压测参数(可按需覆盖:make loadtest CODE=XXXX C=100 N=3000)
URL ?= http://127.0.0.1:8000
C   ?= 100
N   ?= 3000
M   ?= 120

dev-up:
	$(COMPOSE) up -d --wait

dev-down:
	$(COMPOSE) down

backend-install:
	cd backend && python3 -m venv .venv && .venv/bin/pip install --upgrade pip && .venv/bin/pip install -e ".[dev]"

backend:
	cd backend && .venv/bin/uvicorn app.main:app --reload --port 8000

frontend-install:
	cd frontend && pnpm install

frontend:
	cd frontend && pnpm dev

test:
	cd backend && .venv/bin/pytest
	cd frontend && pnpm test

lint:
	cd backend && .venv/bin/ruff check . && .venv/bin/ruff format --check .
	cd frontend && pnpm lint

format:
	cd backend && .venv/bin/ruff format . && .venv/bin/ruff check --fix .
	cd frontend && pnpm format

migrate:
	cd backend && .venv/bin/alembic upgrade head

revision:
	cd backend && .venv/bin/alembic revision --autogenerate -m "$(m)"

loadtest-prepare:
	cd backend && .venv/bin/python scripts/loadtest.py prepare --base-url $(URL) --members $(M)

loadtest:
	cd backend && .venv/bin/python scripts/loadtest.py run --base-url $(URL) --code $(CODE) --concurrency $(C) --total $(N) --members $(M)

loadtest-cleanup:
	cd backend && .venv/bin/python scripts/loadtest.py cleanup --base-url $(URL) --code $(CODE)

# 部署产物的本地静态检查(不需要服务器,不启动容器)
check-deploy:
	bash deploy/check.sh
