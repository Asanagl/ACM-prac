# 部署总览

> **一切命令由维护者本人执行。** 本目录只包含脚本与文档。
> 服务器同时承载 Hydro 的 frp 转发(Caddy 反代 `oj.syuctacm.cn` → 内网隧道)与 RustDesk,
> 本系统的所有动作都被限制在 `acm-*` 前缀的容器与 `/srv/acm`、`/etc/caddy/conf.d` 之内。

## 组件与端口

| 组件 | 容器 | 端口 | 谁访问 |
|---|---|---|---|
| 后端 FastAPI | `acm-backend` | 127.0.0.1:8000 | host 上的 Caddy |
| PostgreSQL 16 | `acm-postgres` | 127.0.0.1:5433(仅调试) | 后端容器 |
| Redis 7 | `acm-redis` | 127.0.0.1:6379(仅调试) | 后端容器 |
| 前端静态文件 | —(Caddy 直接托管) | 443/80 | 公网(经 Caddy) |

Caddy 负责 TLS(自动签发与续期),因此**不需要 certbot,也不需要 nginx**。

## 首次部署顺序

1. 按 `INSTALL.md` 装 Docker、拉基础镜像、建目录、写 `deploy/.env.prod`
2. **Cloudflare**:`acm` A 记录 → 服务器 IP,代理状态选 **DNS only(灰云)**
3. 本地构建前端并连同仓库上传到服务器:
   ```bash
   cd frontend && pnpm build          # 产出 frontend/dist/
   ```
   `dist/` 被 gitignore,需要随仓库一起上传(或单独 scp)。
4. 服务器上执行:
   ```bash
   cd <仓库根> && bash deploy/deploy.sh
   ```
   它会:预检 → 记录基线 → 备份数据库 → 构建镜像 → 迁移 → 启动后端 → 等待健康 → 更新前端 → 验收。
5. 按 `CADDY.md` 接入站点并 reload Caddy(只做一次)。
6. 走一遍「部署后核对清单」。

## 日常升级

```bash
git pull                     # 服务器上的仓库副本
cd frontend && pnpm build    # 前端有变更时
cd .. && bash deploy/deploy.sh
```

只改后端时可加 `--skip-frontend`。失败会自动回退到上一镜像(见 `ROLLBACK.md`)。

## 部署前后核对清单(证明 Hydro 未受影响)

**部署前**,记录(可只读执行):

```bash
curl -s -o /dev/null -w '%{http_code}\n' https://oj.syuctacm.cn/   # 期望 200
ss -tlnp | grep -E ':80 |:443 '
docker ps --format '{{.Names}}'
```

**部署后**,再记录一次并对比:

- `oj.syuctacm.cn` 仍是同一个状态码
- 80/443 仍然只由 caddy 监听,**没有新增对外端口**
- `docker ps` 里只多了 `acm-*` 三个容器
- `ss -tlnp | grep -E ':(8000|5433|6379) '` 全部是 127.0.0.1,不是 0.0.0.0
- RustDesk 的 21115–21119 仍在监听

## 容量与 workers

连接池公式(Phase 3 本地压测实证):

```
workers × (DB_POOL_SIZE + DB_MAX_OVERFLOW) + 余量(迁移/管理 ~5) ≤ PG max_connections(=100)
```

当前 `--workers 2`、pool 5 + overflow 10 → 2×15+5 = 35,安全。
4 核最多可到 4 workers(65),但要先在 Phase 8 压测里验证单例与连接数(Phase 3 曾因
lru_cache 冷启动竞态在 40 线程下创建 40 个引擎,已修)。

## 压测前的必读

- 必须**同时**放宽 `CHECKIN_RATE_LIMIT` 与 `PUBLIC_IP_RATE_LIMIT`(改 `deploy/.env.prod` 后重跑
  `deploy.sh --skip-frontend`),否则单 IP 压测会被挡成 429(Phase 3 实测成功率仅 6%)
- 压测用专用场次,测完通过**应用 API** 删除该场次数据,**不要**直接动生产库
- `loadtest.py` 在 429 占比 >5% 时会打印「无效压测、数字不得对外引用」

## 日志

```bash
docker logs -f acm-backend
journalctl -u caddy -n 100        # Caddy(含 ACM 站点与 Hydro)
```

部署脚本的基线与备份:`/var/log/acm-deploy/`、`/var/backups/acm/`。

## 明确不要做的事

- 不要 `systemctl restart caddy`(会短暂中断 Hydro;只 `reload`)
- 不要编辑 `oj.syuctacm.cn` 的站点块
- 不要 `docker compose down -v`、不要删除 `acm-pgdata` 卷
- 不要直接连生产库改数据(迁移走 alembic,数据走应用 API)
- 不要把 `deploy/.env.prod` 提交或复制到仓库里
