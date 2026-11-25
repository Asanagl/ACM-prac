#!/usr/bin/env bash
# 本地静态检查部署产物,不需要服务器、不启动任何容器。用法:bash deploy/check.sh
# 检查的是「红线」而不是「文件存在」:用 compose 的 JSON 输出做精确断言,
# 并扫描脚本里有没有破坏性/越界命令。
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="$ROOT/deploy/docker-compose.prod.yml"
CADDY_FILE="$ROOT/deploy/caddy/acm.eropchlight.top.caddy"
DEPLOY_SH="$ROOT/deploy/deploy.sh"
DOCKERFILE="$ROOT/backend/Dockerfile"
fails=0
skips=0
ok()   { printf '  ok    %s\n' "$*"; }
bad()  { printf '  FAIL  %s\n' "$*"; fails=$((fails + 1)); }
skip() { printf '  skip  %s\n' "$*"; skips=$((skips + 1)); }

echo "== 仓库状态"
if git -C "$ROOT" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  ok "在 git 仓库中"
else
  bad "不在 git 仓库中(.env 入库检查会失效)"
fi

echo "== compose 配置"
if ! command -v python3 >/dev/null 2>&1; then
  bad "缺少 python3,无法做 compose 断言(装 python3 后重跑)"
fi
tmp_env="$(mktemp)"; cfg="$(mktemp)"; problems="$(mktemp)"; stripped="$(mktemp)"
trap 'rm -f "$tmp_env" "$cfg" "$problems" "$stripped"' EXIT
cat >"$tmp_env" <<'ENV'
PG_PASSWORD=dummy-pg
JWT_SECRET=dummy-secret-16chars
ADMIN_PASSWORD=dummy-admin-pass
ENV
if docker compose -f "$COMPOSE_FILE" --env-file "$tmp_env" config --format json >"$cfg" 2>/dev/null; then
  ok "compose config 可解析"
  if python3 - "$cfg" >"$problems" <<'PY'
import json, sys
cfg = json.load(open(sys.argv[1]))
p = []
if cfg.get("name") != "acm":
    p.append(f"顶层 name 必须是 acm,实际 {cfg.get('name')!r}(网络/卷名都会跟着变)")
services = cfg.get("services") or {}
if set(services) != {"acm-postgres", "acm-redis", "acm-backend"}:
    p.append(f"服务集合不符: {sorted(services)}")
for name, s in services.items():
    cn = s.get("container_name") or ""
    if not cn.startswith("acm-"):
        p.append(f"{name}: container_name 必须是 acm-*,实际 {cn!r}")
    if s.get("network_mode"):
        p.append(f"{name}: 不允许 network_mode（会脱离 compose 网络）")
    if s.get("privileged") or s.get("pid") == "host" or s.get("ipc") == "host":
        p.append(f"{name}: 不允许 privileged / pid:host / ipc:host")
    if s.get("user"):
        p.append(f"{name}: 不允许覆盖 user(镜像本身已是非 root)")
    if s.get("cap_add"):
        p.append(f"{name}: 不允许 cap_add(容器逃逸面)")
    if s.get("devices"):
        p.append(f"{name}: 不允许挂载宿主设备")
    if s.get("security_opt"):
        p.append(f"{name}: 不允许 security_opt")
    nets = s.get("networks") or {}
    if set(nets) != {"default"}:
        p.append(f"{name}: 必须只加入 default 网络,实际 {sorted(nets)}")
    for vol in s.get("volumes") or []:
        if isinstance(vol, dict):
            src = str(vol.get("source", ""))
            if vol.get("type") != "volume" or "docker.sock" in src:
                p.append(f"{name}: 只允许命名卷,禁止 {vol.get('type')} {src}")
    ports = s.get("ports") or []
    if name != "acm-backend" and ports:
        p.append(f"{name}: 不应发布端口（运维用 docker exec）")
    for port in ports:
        if port.get("host_ip") != "127.0.0.1":
            p.append(f"{name}: 端口 {port.get('published')} 必须绑 127.0.0.1,实际 {port.get('host_ip')!r}")
vols = cfg.get("volumes") or {}
if set(vols) != {"acm-pgdata", "acm-redisdata"}:
    p.append(f"顶层卷必须是 acm-pgdata/acm-redisdata,实际 {sorted(vols)}")
for vname, vdef in vols.items():
    vdef = vdef or {}
    extra = set(vdef) - {"name"}
    if extra:
        p.append(f"卷 {vname} 不允许额外配置 {sorted(extra)}(防止 driver_opts bind 宿主目录)")
    if vdef.get("name") != f"acm_{vname}":
        p.append(f"卷 {vname} 的最终名应为 acm_{vname},实际 {vdef.get('name')!r}")
net = (cfg.get("networks") or {}).get("default") or {}
if net.get("name") != "acm_default":
    p.append(f"默认网络名必须是 acm_default,实际 {net.get('name')!r}")
print("\n".join(p))
print("CHECKED")  # sentinel:check.sh 用它确认断言真的执行过(防止代码被换成 pass 仍显示通过)
sys.exit(1 if p else 0)
PY
  then
    if grep -qx CHECKED "$problems"; then
      ok "compose 断言通过(name=acm、容器名 acm-*、仅后端发布且绑 127.0.0.1、网络 acm_default)"
    else
      bad "compose 断言脚本未真正执行(缺少 CHECKED)"
    fi
  elif grep -vx CHECKED "$problems" | grep -q .; then
    while IFS= read -r line; do [ -n "$line" ] && [ "$line" != CHECKED ] && bad "$line"; done <"$problems"
  else
    bad "compose 断言脚本执行失败(无输出)"
  fi
else
  bad "compose config 解析失败"
fi

echo "== Caddy 站点文件(去掉注释后检查)"
caddy="$(sed -e 's/[[:space:]]#.*$//' -e '/^[[:space:]]*#/d' "$CADDY_FILE")"
check_caddy() { if printf '%s\n' "$caddy" | grep -qE "$1"; then ok "$2"; else bad "$2"; fi; }
check_caddy 'handle[[:space:]]+/api/\*' "/api 路径有独立 handle"
check_caddy 'reverse_proxy[[:space:]]+127\.0\.0\.1:8000' "/api 反代到 127.0.0.1:8000"
check_caddy 'header_up[[:space:]]+X-Forwarded-For[[:space:]]+\{remote_host\}' "覆盖 X-Forwarded-For"
check_caddy 'root[[:space:]]+\*[[:space:]]+/srv/acm/frontend' "静态根目录 /srv/acm/frontend"
check_caddy 'try_files[[:space:]]+\{path\}[[:space:]]+/index\.html' "SPA 回退 index.html"
check_caddy 'file_server' "静态文件服务(file_server)"
check_caddy '^[[:space:]]*handle[[:space:]]*\{' "SPA 兜底 handle 未限定路径"

# 反代必须唯一且位于 /api 的 handle 内;file_server 必须位于兜底 handle 内
api_block=$(awk '/^[[:space:]]*handle[[:space:]]+\/api\/\*/ {f=1} f {print} f && /^[[:space:]]*\}[[:space:]]*$/ {exit}' "$CADDY_FILE")
spa_block=$(awk '/^[[:space:]]*handle[[:space:]]*\{[[:space:]]*$/ {f=1} f {print} f && /^[[:space:]]*\}[[:space:]]*$/ {exit}' "$CADDY_FILE")
if [ "$(printf '%s\n' "$caddy" | grep -c 'reverse_proxy')" -eq 1 ] \
   && printf '%s\n' "$api_block" | grep -q 'reverse_proxy[[:space:]]\+127\.0\.0\.1:8000'; then
  ok "唯一反向代理,且位于 /api 块内"
else
  bad "反向代理必须唯一且位于 /api 块内"
fi
if printf '%s\n' "$api_block" | grep -q '0\.0\.0\.0'; then
  bad "/api 块内出现 0.0.0.0"
fi
if printf '%s\n' "$spa_block" | grep -q 'file_server' \
   && printf '%s\n' "$spa_block" | grep -q 'root[[:space:]]\+\*[[:space:]]\+/srv/acm/frontend'; then
  ok "静态服务与根目录都在兜底 handle 内"
else
  bad "file_server / root 不在兜底 handle 内"
fi

echo "== Dockerfile(剥离注释后检查)"
docker_code="$(sed -e 's/[[:space:]]#.*$//' -e '/^[[:space:]]*#/d' "$DOCKERFILE")"
# 值必须与 --forwarded-allow-ips 出现在【同一行】:防止"注释里写了正确值、CMD 实际是别的"
if printf '%s\n' "$docker_code" | grep -qE -- '--forwarded-allow-ips",?[[:space:]]*"127\.0\.0\.1,172\.16\.0\.0/12"'; then
  ok "forwarded-allow-ips 精确为 127.0.0.1,172.16.0.0/12"
else
  bad "forwarded-allow-ips 不是预期的精确值(或与值不在同一行)"
fi
printf '%s\n' "$docker_code" | grep -q -- '0\.0\.0\.0/0' && bad "forwarded-allow-ips 不得包含 0.0.0.0/0" || ok "未信任任意来源"
printf '%s\n' "$docker_code" | grep -q -- '--proxy-headers' && ok "启用 --proxy-headers" || bad "缺少 --proxy-headers"
if printf '%s\n' "$docker_code" | grep -qE '^ENTRYPOINT'; then
  bad "不允许 ENTRYPOINT(会绕过 CMD 的启动参数检查)"
else
  ok "未使用 ENTRYPOINT(启动参数只在 CMD 中)"
fi
last_user=$(printf '%s\n' "$docker_code" | awk '/^USER[[:space:]]/ {print $2}' | tail -1)
if [ "$last_user" = "acm" ]; then
  ok "非 root 运行(最后一个 USER 为 acm)"
else
  bad "最后一个 USER 不是 acm(实际 ${last_user:-未设置})"
fi

echo "== 部署脚本安全扫描(剥离注释后)"
sed -e 's/[[:space:]]#.*$//' -e '/^[[:space:]]*#/d' "$DEPLOY_SH" >"$stripped"
DANGER='rm[[:space:]]+-r|down[[:space:]]+-v|volume[[:space:]]+rm|system[[:space:]]+prune|pkill|killall|systemctl|--privileged|--pid[= ]host|--network[= ]host|find[^;|]*-delete|shred|dd[[:space:]]+if=|--volume|--user[= ]|docker[[:space:]]+run[^|]*[[:space:]]-v[[:space:]]'
if grep -nE "$DANGER" "$stripped" >/dev/null; then
  bad "deploy.sh 出现破坏性/越界命令:"
  grep -nE "$DANGER" "$stripped" | sed 's/^/        /'
else
  ok "无 rm -r / down -v / volume rm / prune / kill / systemctl / privileged / host 网络 / find -delete / -v / --user"
fi
grep -q 'deploy/check.sh' "$DEPLOY_SH" && ok "deploy.sh 自己会调用 check.sh" || bad "deploy.sh 未接入 check.sh"
bash -n "$DEPLOY_SH" && ok "deploy.sh 语法正确" || bad "deploy.sh 语法错误"

if command -v shellcheck >/dev/null; then
  shellcheck -S warning "$DEPLOY_SH" && ok "shellcheck 通过" || bad "shellcheck 报告问题"
else
  skip "shellcheck 未安装(未检查)"
fi

echo "== 仓库卫生"
[ -f "$DOCKERFILE" ] && ok "backend/Dockerfile 存在" || bad "缺少 backend/Dockerfile"
if git -C "$ROOT" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  git -C "$ROOT" ls-files --error-unmatch deploy/.env.prod.example >/dev/null 2>&1 \
    && ok "deploy/.env.prod.example 已入库" || bad "deploy/.env.prod.example 未入库"
  git -C "$ROOT" check-ignore -q deploy/.env.prod && ok "deploy/.env.prod 被忽略" || bad "deploy/.env.prod 未被忽略"
  git -C "$ROOT" ls-files --error-unmatch deploy/.env.prod >/dev/null 2>&1 \
    && bad "deploy/.env.prod 被提交进了仓库!" || ok "deploy/.env.prod 未入库"
fi

echo "== 删除操作审计"
rm_code="$(sed -e 's/[[:space:]]#.*$//' -e '/^[[:space:]]*#/d' "$DEPLOY_SH")"
rm_lines="$(printf '%s\n' "$rm_code" | grep -nE '(^|[^[:alnum:]_])rm[[:space:]]' || true)"
if [ -z "$rm_lines" ]; then
  ok "脚本不含 rm"
else
  bad_rm="$(printf '%s\n' "$rm_lines" | grep -vE '\$tmp|auto-acm-' || true)"
  if [ -n "$bad_rm" ]; then
    bad "存在白名单之外的 rm(只允许脚本自己的 temp 与 auto-acm- 备份):"
    printf '%s\n' "$bad_rm" | sed 's/^/        /'
  else
    ok "rm 只作用于脚本自己的临时文件与自动备份"
  fi
fi

echo
if [ "$fails" -eq 0 ]; then
  echo "全部通过${skips:+, 另有 $skips 项未检查}"
else
  echo "$fails 项失败${skips:+, 另有 $skips 项未检查}"; exit 1
fi
