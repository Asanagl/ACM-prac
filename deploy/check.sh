#!/usr/bin/env bash
# 本地静态检查部署产物,不需要服务器、不会启动任何容器。用法:bash deploy/check.sh
# 把几条红线变成可执行的检查:只绑 127.0.0.1、容器名 acm-*、X-Forwarded-For 覆盖、脚本语法。
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="$ROOT/deploy/docker-compose.prod.yml"
CADDY_FILE="$ROOT/deploy/caddy/acm.eropchlight.top.caddy"
fails=0
ok()   { printf '  ok   %s\n' "$*"; }
bad()  { printf '  FAIL %s\n' "$*"; fails=$((fails + 1)); }

tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
cat >"$tmp" <<'ENV'
PG_PASSWORD=dummy-pg
JWT_SECRET=dummy-secret-16chars
ADMIN_PASSWORD=dummy-admin-pass
ENV

echo "== compose 配置"
if config="$(docker compose -f "$COMPOSE_FILE" --env-file "$tmp" config 2>/dev/null)"; then
  ok "compose config 可解析"
else
  bad "compose config 解析失败"
  config=""
fi

if [ -n "$config" ]; then
  # 每一条 published 都必须配 host_ip: 127.0.0.1(Docker 不允许 0.0.0.0 暴露)
  pub=$(printf '%s\n' "$config" | grep -c 'published:' || true)
  host=$(printf '%s\n' "$config" | grep -c 'host_ip: 127.0.0.1' || true)
  if [ "$pub" -gt 0 ] && [ "$pub" -eq "$host" ]; then
    ok "全部 $pub 个发布端口只绑 127.0.0.1"
  else
    bad "发布端口 $pub 个,但只有 $host 个绑了 127.0.0.1"
  fi

  names=$(printf '%s\n' "$config" | awk '/container_name:/ {print $2}')
  if [ -n "$names" ] && ! printf '%s\n' "$names" | grep -qv '^acm-'; then
    ok "容器名全部为 acm-*:$(printf '%s ' $names)"
  else
    bad "存在非 acm-* 的容器名:$(printf '%s ' $names)"
  fi

  if printf '%s\n' "$config" | grep -q 'name: acm'; then
    ok "独立 compose project(name: acm)"
  else
    bad "缺少独立 compose project 名"
  fi

fi

# 启动参数在 Dockerfile 的 CMD 里(compose 未覆盖 command 时)
if grep -q -- '--proxy-headers' "$ROOT/backend/Dockerfile"; then
  ok "uvicorn 以 --proxy-headers 启动(Dockerfile CMD)"
else
  bad "后端启动参数缺少 --proxy-headers"
fi
if grep -q -- '--forwarded-allow-ips' "$ROOT/backend/Dockerfile"; then
  ok "显式限定信任的反代地址"
else
  bad "缺少 --forwarded-allow-ips"
fi

echo "== Caddy 站点文件"
if grep -q 'header_up X-Forwarded-For {remote_host}' "$CADDY_FILE"; then
  ok "覆盖客户端自带的 X-Forwarded-For"
else
  bad "Caddy 没有覆盖 X-Forwarded-For(来源 IP 可被伪造)"
fi
if grep -q 'reverse_proxy 127.0.0.1:8000' "$CADDY_FILE"; then
  ok "/api 反代到 127.0.0.1:8000"
else
  bad "Caddy 未反代到回环地址"
fi
if grep -q 'root \* /srv/acm/frontend' "$CADDY_FILE"; then
  ok "前端根目录 /srv/acm/frontend"
else
  bad "Caddy 未指向前端目录"
fi

echo "== 脚本与仓库卫生"
bash -n "$ROOT/deploy/deploy.sh" && ok "deploy.sh 语法正确" || bad "deploy.sh 语法错误"
if command -v shellcheck >/dev/null; then
  shellcheck -S warning "$ROOT/deploy/deploy.sh" && ok "shellcheck 通过" || bad "shellcheck 报告问题"
else
  echo "  skip shellcheck 未安装(建议:apt install shellcheck)"
fi
[ -f "$ROOT/backend/Dockerfile" ] && ok "backend/Dockerfile 存在" || bad "缺少 backend/Dockerfile"
if git -C "$ROOT" check-ignore -q deploy/.env.prod.example; then
  bad "deploy/.env.prod.example 被 gitignore(示例文件应入库)"
else
  ok ".env.prod.example 未被忽略"
fi
if git -C "$ROOT" ls-files --error-unmatch deploy/.env.prod >/dev/null 2>&1; then
  bad "deploy/.env.prod 被提交进了仓库!"
else
  ok "deploy/.env.prod 未入库"
fi

echo
if [ "$fails" -eq 0 ]; then echo "全部通过"; else echo "$fails 项失败"; exit 1; fi
