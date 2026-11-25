#!/usr/bin/env bash
# deploy.sh —— 部署 / 升级 ACM 训练管理系统(幂等、可回滚)。由维护者本人在服务器上执行。
#
# 明确不做的事:不修改 Caddy 配置、不重启 Caddy、不碰 Hydro / frp / RustDesk。
# 明确不做的事:不删除任何数据卷、不 rm -rf 任何目录(前端替换用 mv 保留旧目录)。
#
# 用法:
#   bash deploy/deploy.sh                 # 构建 + 迁移 + 更新后端 + 更新前端
#   bash deploy/deploy.sh --skip-frontend # 只更新后端(前端未重新构建时)
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$ROOT/deploy/.env.prod"
COMPOSE=(docker compose -f "$ROOT/deploy/docker-compose.prod.yml" --env-file "$ENV_FILE")
DIST="$ROOT/frontend/dist"
WEB_ROOT="/srv/acm/frontend"
LOG_DIR="/var/log/acm-deploy"
BACKUP_DIR="/var/backups/acm"
TAG="$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M%S)"
SKIP_FRONTEND=0
[ "${1:-}" = "--skip-frontend" ] && SKIP_FRONTEND=1

log()  { printf '\n==> %s\n' "$*"; }
warn() { printf '!!  %s\n' "$*" >&2; }
die()  { warn "$*"; exit 1; }

PREV_IMAGE=""
on_err() {
  local code=$?
  trap - ERR
  warn "部署失败(退出码 $code)"
  if [ -n "$PREV_IMAGE" ]; then
    warn "回退后端到上一镜像 $PREV_IMAGE"
    docker tag "$PREV_IMAGE" acm-backend:latest
    "${COMPOSE[@]}" up -d --no-deps acm-backend || warn "回退启动也失败了,请按 deploy/ROLLBACK.md 手动处理"
  else
    warn "没有可回退的镜像(首次部署),见 deploy/ROLLBACK.md"
  fi
  exit "$code"
}
trap on_err ERR

# ---------------- 预检 ----------------
log "预检"
[ "$(id -u)" -eq 0 ] || die "需要 root 执行"
command -v docker >/dev/null      || die "未安装 Docker(见 deploy/INSTALL.md)"
docker compose version >/dev/null || die "缺少 docker compose 插件"
[ -f "$ENV_FILE" ] || die "缺少 $ENV_FILE(见 deploy/INSTALL.md)"
[ "$(stat -c %a "$ENV_FILE")" = "600" ] || die "$ENV_FILE 权限必须是 600"
for k in PG_PASSWORD JWT_SECRET ADMIN_PASSWORD; do
  grep -qE "^${k}=.+" "$ENV_FILE" || die "$ENV_FILE 里 $k 未设置"
done
"${COMPOSE[@]}" config -q || die "compose 配置校验失败"

# 端口:只有被本系统的 acm-* 容器占用时才允许继续
for p in 8000 5433 6379; do
  if ss -ltn "sport = :$p" | tail -n +2 | grep -q .; then
    if ! docker ps --filter "publish=$p" --format '{{.Names}}' | grep -q '^acm-'; then
      die "端口 $p 被非 acm-* 进程占用,停止部署(用 ss -tlnp 查看)"
    fi
  fi
done

free_kb=$(df -Pk / | awk 'NR==2 {print $4}')
[ "$free_kb" -gt 2097152 ] || die "根分区可用空间不足 2G,停止部署"

# 必须的本地镜像(服务器直连 Docker Hub 会超时,见 INSTALL.md 第 2 步)
for img in python:3.12-slim postgres:16-alpine redis:7-alpine; do
  docker image inspect "$img" >/dev/null 2>&1 || die "缺少本地镜像 $img(见 INSTALL.md 第 2 步)"
done

mkdir -p "$LOG_DIR"

# ---------------- 基线(部署前后对比,证明 Hydro 未受影响) ----------------
base="$LOG_DIR/baseline-$(date +%Y%m%d-%H%M%S).txt"
{
  echo "# docker ps"
  docker ps --format '{{.Names}}\t{{.Image}}\t{{.Ports}}'
  echo "# listening"
  ss -tlnp
  echo "# hydro oj"
  curl -s -o /dev/null -w '%{http_code}\n' --max-time 10 https://oj.syuctacm.cn/ || echo "curl-failed"
} >"$base"
hydro_before=$(tail -n 1 "$base")
log "基线已写入 $base(hydro=$hydro_before)"

# ---------------- 备份数据库(容器已存在时) ----------------
if docker ps --format '{{.Names}}' | grep -qx acm-postgres; then
  mkdir -p "$BACKUP_DIR"
  dump="$BACKUP_DIR/acm-$(date +%Y%m%d-%H%M%S).sql.gz"
  log "备份数据库 → $dump"
  docker exec acm-postgres pg_dump -U acm -d acm | gzip >"$dump"
  [ -s "$dump" ] || die "数据库备份为空,停止部署"
fi

# ---------------- 记住当前镜像,构建新镜像 ----------------
if docker image inspect acm-backend:latest >/dev/null 2>&1; then
  PREV_IMAGE="acm-backend:prev-$(date +%Y%m%d-%H%M%S)"
  docker tag acm-backend:latest "$PREV_IMAGE"
  log "上一镜像保留为 $PREV_IMAGE"
fi

log "构建镜像 acm-backend:$TAG"
IMAGE_TAG="$TAG" "${COMPOSE[@]}" build acm-backend
docker tag "acm-backend:$TAG" acm-backend:latest

# ---------------- 启动数据服务 → 迁移 → 更新后端 ----------------
log "启动数据库与 Redis"
"${COMPOSE[@]}" up -d acm-postgres acm-redis

# 迁移用一次性容器跑,而不是 `compose run`:service 带 container_name 时,
# compose run 可能与会话中的现有容器撞名。一次性容器加入 compose 网络即可访问 acm-postgres。
log "执行数据库迁移(alembic upgrade head)"
pg_pw=$(grep -E '^PG_PASSWORD=' "$ENV_FILE" | head -1 | cut -d= -f2-)
[ -n "$pg_pw" ] || die "读取 PG_PASSWORD 失败"
docker run --rm --network acm_default \
  -e DATABASE_URL="postgresql+psycopg://acm:${pg_pw}@acm-postgres:5432/acm" \
  "acm-backend:$TAG" alembic upgrade head

log "更新后端容器"
"${COMPOSE[@]}" up -d --no-deps acm-backend

log "等待健康检查"
healthy=0
for _ in $(seq 1 30); do
  st=$(docker inspect --format '{{.State.Health.Status}}' acm-backend 2>/dev/null || echo starting)
  if [ "$st" = "healthy" ]; then healthy=1; break; fi
  sleep 2
done
[ "$healthy" -eq 1 ] || die "acm-backend 60 秒内未变为 healthy(看 docker logs acm-backend)"

# ---------------- 前端 ----------------
if [ "$SKIP_FRONTEND" -eq 0 ]; then
  if [ -d "$DIST" ]; then
    log "更新前端静态文件 → $WEB_ROOT"
    install -d -m 755 "$(dirname "$WEB_ROOT")"
    tmp="$WEB_ROOT.new.$$"
    install -d -m 755 "$tmp"
    cp -a "$DIST/." "$tmp/"
    if [ -d "$WEB_ROOT" ] && [ -n "$(ls -A "$WEB_ROOT")" ]; then
      mv "$WEB_ROOT" "$WEB_ROOT.old-$(date +%Y%m%d-%H%M%S)"
      log "旧前端保留在 $WEB_ROOT.old-*(确认无误后可手动删除)"
    fi
    mv "$tmp" "$WEB_ROOT"
    chmod -R a+rX "$WEB_ROOT"
  else
    warn "未找到 $DIST,跳过前端(cd frontend && pnpm build 后重跑,或只更新后端时加 --skip-frontend)"
  fi
fi

# ---------------- 验收 ----------------
log "验收"
curl -fsS --max-time 5 http://127.0.0.1:8000/api/health
echo
if curl -fsS --max-time 8 -o /dev/null https://acm.eropchlight.top/api/health; then
  log "公网 HTTPS 正常"
else
  warn "公网 HTTPS 未通过(Caddy 站点可能尚未接入,见 deploy/CADDY.md)"
fi

hydro_after=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 https://oj.syuctacm.cn/ || echo "curl-failed")
log "Hydro 状态:部署前 $hydro_before / 部署后 $hydro_after"
[ "$hydro_after" = "$hydro_before" ] || warn "Hydro 的 HTTP 状态变化了!立即检查,不要忽略"
ss -tlnp | grep -E ':(8000|5433|6379) ' || true

trap - ERR
log "完成。部署后核对清单见 deploy/README.md"
