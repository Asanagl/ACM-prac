#!/usr/bin/env bash
# deploy.sh —— 部署 / 升级 ACM 训练管理系统(幂等、可回滚)。由维护者本人在服务器上执行。
#
# 不做的事:不修改 Caddy 配置、不重启 Caddy、不碰 Hydro / frp / RustDesk。
# 不做的事:不删除数据卷、不对系统做 prune、不 rm -rf 任何目录。
# 会删除的只有:本脚本用 mktemp 创建的临时文件,以及超过 10 份的【自动备份】(auto-acm-*.sql.gz)。
#
# 用法:
#   bash deploy/deploy.sh                 # 构建 + 迁移 + 更新后端 + 更新前端
#   bash deploy/deploy.sh --skip-frontend # 只更新后端
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$ROOT/deploy/.env.prod"
COMPOSE=(docker compose -f "$ROOT/deploy/docker-compose.prod.yml" --env-file "$ENV_FILE")
DIST="$ROOT/frontend/dist"
WEB_ROOT="/srv/acm/frontend"
CADDY_SITE="/etc/caddy/conf.d/acm.eropchlight.top.caddy"
SITE_URL="https://acm.eropchlight.top"
LOG_DIR="/var/log/acm-deploy"
BACKUP_DIR="/var/backups/acm"
TAG="$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M%S)"
SKIP_FRONTEND=0
[ "${1:-}" = "--skip-frontend" ] && SKIP_FRONTEND=1

log()  { printf '\n==> %s\n' "$*"; }
warn() { printf '!!  %s\n' "$*" >&2; }
die()  { warn "$*"; exit 1; }

# 已经改动过线上(构建/迁移/启动)之后的失败:回退后端再退出
rollback_backend() {
  if [ "$BACKEND_TOUCHED" -eq 0 ]; then
    warn "失败发生在改动后端之前,现有后端保持运行(不回退、不停止)"
    return 0
  fi
  if [ -n "$PREV_IMAGE" ]; then
    warn "回退后端到 $PREV_IMAGE"
    docker tag "$PREV_IMAGE" acm-backend:latest
    if "${COMPOSE[@]}" up -d --no-deps acm-backend && wait_healthy acm-backend 60; then
      warn "已回退,后端健康"
    else
      warn "回退后后端仍不健康!按 deploy/ROLLBACK.md 手动处理"
    fi
  else
    warn "首次部署且没有旧镜像:停止不健康的后端"
    "${COMPOSE[@]}" stop acm-backend >/dev/null 2>&1 || true
  fi
}
die_rb() { warn "$*"; rollback_backend; exit 1; }

PREV_IMAGE=""
# 只有真正动过运行中的后端(up -d)之后才允许回退/停止;
# 升级早期(基线、启动数据服务、备份)失败时 PREV_IMAGE 仍为空,不能因此停掉正在服务的老后端
BACKEND_TOUCHED=0
health_of() {
  docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$1" 2>/dev/null || echo missing
}
wait_healthy() { # $1=容器 $2=超时秒数
  local c=$1 deadline=$(( SECONDS + $2 ))
  while [ $SECONDS -lt $deadline ]; do
    [ "$(health_of "$c")" = "healthy" ] && return 0
    sleep 2
  done
  warn "$c 在 $2 秒内未变为 healthy(当前:$(health_of "$c"))"
  return 1
}

on_err() {
  local code=$?
  trap - ERR
  warn "部署失败(退出码 $code)"
  rollback_backend
  exit "$code"
}
trap on_err ERR

# ---------------- 预检 ----------------
log "预检"
[ "$(id -u)" -eq 0 ] || die "需要 root 执行"
command -v docker >/dev/null      || die "未安装 Docker(见 deploy/INSTALL.md)"
docker compose version >/dev/null || die "缺少 docker compose 插件"
git -C "$ROOT" rev-parse --is-inside-work-tree >/dev/null 2>&1 || die "不在 git 仓库中(版本标签会退化)"
[ -f "$ENV_FILE" ] || die "缺少 $ENV_FILE(见 deploy/INSTALL.md)"
[ "$(stat -c %a "$ENV_FILE")" = "600" ] || die "$ENV_FILE 权限必须是 600"
for k in PG_PASSWORD JWT_SECRET ADMIN_PASSWORD; do
  grep -qE "^${k}=.+" "$ENV_FILE" || die "$ENV_FILE 里 $k 未设置"
  # 行首带引号会和 Compose 的解析不一致;hex 生成的值不会有这些字符
  grep -qE "^${k}=[\"']" "$ENV_FILE" && die "$ENV_FILE 里 $k 不要加引号"
done
# PG_PASSWORD 会拼进 DATABASE_URL 与迁移用的 env 文件:限制字符集,避免 @ : / $ 破坏连接串
pg_val=$(grep -E '^PG_PASSWORD=' "$ENV_FILE" | head -1 | cut -d= -f2-)
case "$pg_val" in
  *[!A-Za-z0-9._-]*) die "PG_PASSWORD 只能包含字母数字和 . _ -(请用 openssl rand -hex 32 生成)" ;;
esac
# 三个值都会经过 Compose 插值:含 $ 会被改写
for k in PG_PASSWORD JWT_SECRET ADMIN_PASSWORD; do
  v=$(grep -E "^${k}=" "$ENV_FILE" | head -1 | cut -d= -f2-)
  case "$v" in *'$'*) die "$k 含有 \$,会被 Compose 插值改写(请用 openssl rand -hex 32)" ;; esac
done
"${COMPOSE[@]}" config -q || die "compose 配置校验失败"

log "部署产物静态检查(deploy/check.sh)"
bash "$ROOT/deploy/check.sh" >/dev/null || die "deploy/check.sh 未通过,不要部署"

# 端口:只有本系统的 acm-* 容器占用时才允许继续(目前只有后端发布 8000)
p=8000
if ss -ltn "sport = :$p" | tail -n +2 | grep -q .; then
  docker ps --filter "publish=$p" --format '{{.Names}}' | grep -q '^acm-' \
    || die "端口 $p 被非 acm-* 进程占用(用 ss -tlnp 查看)"
fi

free_kb=$(df -Pk / | awk 'NR==2 {print $4}')
[ "$free_kb" -gt 2097152 ] || die "根分区可用空间不足 2G"

for img in python:3.12-slim postgres:16-alpine redis:7-alpine; do
  docker image inspect "$img" >/dev/null 2>&1 || die "缺少本地镜像 $img(见 INSTALL.md 第 2 步)"
done

# 前端产物在【改动线上之前】校验,避免"新后端 + 旧/不完整前端"
if [ "$SKIP_FRONTEND" -eq 0 ]; then
  [ -f "$DIST/index.html" ] || die "缺少 $DIST/index.html —— 先 cd frontend && pnpm build(或加 --skip-frontend)"
  [ -d "$DIST/assets" ]     || die "缺少 $DIST/assets —— 构建产物不完整"
fi

mkdir -p "$LOG_DIR"

# ---------------- 基线(Hydro 受影响就中止) ----------------
base="$LOG_DIR/baseline-$(date +%Y%m%d-%H%M%S).txt"
{
  echo "# docker ps";  docker ps --format '{{.Names}}\t{{.Image}}\t{{.Ports}}'
  echo "# listening";  ss -tlnp
} >"$base"
hydro_before=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 https://oj.syuctacm.cn/ || echo "curl-failed")
echo "# hydro oj: $hydro_before" >>"$base"
log "基线已写入 $base(hydro=$hydro_before)"

# ---------------- 启动数据服务并等待就绪 ----------------
log "启动数据库与 Redis"
"${COMPOSE[@]}" up -d acm-postgres acm-redis
wait_healthy acm-postgres 90 || die "acm-postgres 未就绪,停止部署"
wait_healthy acm-redis 30   || die "acm-redis 未就绪,停止部署"

# ---------------- 备份数据库 ----------------
if docker inspect --type container acm-postgres >/dev/null 2>&1; then
  [ -d "$BACKUP_DIR" ] || install -d -m 700 "$BACKUP_DIR"
  dump="$BACKUP_DIR/auto-acm-$(date +%Y%m%d-%H%M%S).sql.gz"
  tmp_sql="$BACKUP_DIR/.dump-$$.sql"
  log "备份数据库 → $dump"
  # umask 077:dump 含学号/姓名/IP,不能让本机其它用户读到
  if ! (umask 077; docker exec acm-postgres pg_dump -U acm -d acm --clean --if-exists >"$tmp_sql"); then
    die "pg_dump 失败,停止部署"
  fi
  [ -s "$tmp_sql" ] || die "数据库备份为空,停止部署"
  gzip -f "$tmp_sql"
  mv "$tmp_sql.gz" "$dump"
  # 只保留最近 10 份(仅限本脚本创建的 acm-*.sql.gz)
  # 只清理本脚本生成的 auto-acm-*.sql.gz,不碰维护者手工备份
  ls -1t "$BACKUP_DIR"/auto-acm-*.sql.gz 2>/dev/null | tail -n +11 | xargs -r rm -f --
fi

# ---------------- 构建 ----------------
if docker image inspect acm-backend:latest >/dev/null 2>&1; then
  PREV_IMAGE="acm-backend:prev-$(date +%Y%m%d-%H%M%S)"
  docker tag acm-backend:latest "$PREV_IMAGE"
  log "上一镜像保留为 $PREV_IMAGE"
fi
log "构建镜像 acm-backend:$TAG"
IMAGE_TAG="$TAG" "${COMPOSE[@]}" build acm-backend
docker tag "acm-backend:$TAG" acm-backend:latest

# ---------------- 迁移(密码放临时 env 文件,不进 argv) ----------------
log "执行数据库迁移(alembic upgrade head)"
pg_pw=$(grep -E '^PG_PASSWORD=' "$ENV_FILE" | head -1 | cut -d= -f2-)
[ -n "$pg_pw" ] || die "读取 PG_PASSWORD 失败"
tmp_env="$(mktemp)"; chmod 600 "$tmp_env"
printf 'DATABASE_URL=postgresql+psycopg://acm:%s@acm-postgres:5432/acm\n' "$pg_pw" >"$tmp_env"
if ! docker run --rm --network acm_default --env-file "$tmp_env" "acm-backend:$TAG" alembic upgrade head; then
  rm -f "$tmp_env"; die_rb "迁移失败"
fi
rm -f "$tmp_env"

# ---------------- 后端 ----------------
log "更新后端容器"
BACKEND_TOUCHED=1
"${COMPOSE[@]}" up -d --no-deps acm-backend
wait_healthy acm-backend 90 || die_rb "acm-backend 未就绪(看 docker logs acm-backend)"

# ---------------- 前端 ----------------
if [ "$SKIP_FRONTEND" -eq 0 ]; then
  log "更新前端静态文件 → $WEB_ROOT"
  [ -d /srv/acm ] || install -d -m 755 /srv/acm   # 已存在时不改权限(install -d 会 chmod)
  tmp="$WEB_ROOT.new-$(date +%Y%m%d-%H%M%S)"
  install -d -m 755 "$tmp"
  cp -a "$DIST/." "$tmp/"
  [ -f "$tmp/index.html" ] || die_rb "暂存目录缺少 index.html"
  old=""
  if [ -d "$WEB_ROOT" ]; then
    old="$WEB_ROOT.old-$(date +%Y%m%d-%H%M%S)"
    mv "$WEB_ROOT" "$old"
  fi
  # 准原子:旧目录先移开、再移入新目录;第二步失败则恢复旧目录(中间有毫秒级空窗)
  if ! mv "$tmp" "$WEB_ROOT"; then
    [ -n "$old" ] && mv "$old" "$WEB_ROOT"
    die_rb "前端替换失败,已恢复旧版本"
  fi
  chmod -R a+rX "$WEB_ROOT"
  [ -n "$old" ] && log "旧前端保留在 $old(确认无误后可手动删除)"
fi

# ---------------- 验收 ----------------
log "验收"
ready_code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8000/api/health/ready || echo 000)
ready_body=$(curl -s --max-time 5 http://127.0.0.1:8000/api/health/ready || true)
[ "$ready_code" = "200" ] || die_rb "就绪探针未通过(HTTP $ready_code):$ready_body"

# 8000 必须只绑 127.0.0.1
port_lines=$(ss -ltn "sport = :8000" | tail -n +2)
[ -n "$port_lines" ] || die "8000 端口没有在监听"
if printf '%s\n' "$port_lines" | awk '{print $4}' | grep -qv '^127\.0\.0\.1:8000$'; then
  # 红线违规:先停止后端,避免把对外暴露的端口留在运行中;此场景不做镜像回退(回退同样会暴露)
  if "${COMPOSE[@]}" stop acm-backend >/dev/null 2>&1; then
    die "8000 端口绑定不止 127.0.0.1,已停止后端:$port_lines"
  else
    die "8000 端口绑定不止 127.0.0.1,且【停止后端失败】,后端仍可能对外暴露:$port_lines"
  fi
fi

if [ -f "$CADDY_SITE" ]; then
  curl -fsS --max-time 8 -o /dev/null "$SITE_URL/api/health/ready" \
    || die_rb "Caddy 已接入但公网就绪检查失败(看 journalctl -u caddy)"
  curl -fsS --max-time 8 -o /dev/null "$SITE_URL/" || die_rb "公网首页不可用"
  log "公网 HTTPS 正常"
else
  warn "Caddy 尚未接入(首次部署属预期,见 deploy/CADDY.md);公网检查跳过"
fi

hydro_after=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 https://oj.syuctacm.cn/ || echo "curl-failed")
[ "$hydro_after" = "$hydro_before" ] \
  || die "Hydro 的 HTTP 状态从 $hydro_before 变为 $hydro_after —— 立即排查,不要继续"
log "Hydro 状态未变($hydro_after)"

trap - ERR
log "完成。部署后核对清单见 deploy/README.md"
