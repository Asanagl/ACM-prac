# 回滚

> 原则:**只动 acm-* 的东西**。任何时候都不要重启 Caddy 服务、不要动 frp / RustDesk / Hydro。
> 数据卷的实际名字是 `acm_acm-pgdata`、`acm_acm-redisdata`(compose project `acm` 前缀),
> 永不删除——要重建请先按第 5 节导出。

## 1. 后端回到上一镜像(最常见)

`deploy.sh` 每次部署都会把当时的镜像保留为 `acm-backend:prev-<时间戳>`:

```bash
docker images --format '{{.Repository}}:{{.Tag}}\t{{.CreatedAt}}' | grep '^acm-backend:' | sort -k2
docker tag acm-backend:prev-<时间戳> acm-backend:latest
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod \
  up -d --no-deps acm-backend
docker inspect --format '{{.State.Health.Status}}' acm-backend
```

**注意**:迁移只做过“加列/加表”这类向前兼容的变更,回退代码**不需要**降级 schema。
如果某次回滚确实遇到 schema 不兼容,再走第 4 节,且先导库。

## 2. 前端回到上一个版本

`deploy.sh` 替换前端时会把旧目录保留为 `/srv/acm/frontend.old-<时间戳>`:

```bash
ls -dt /srv/acm/frontend.old-*
mv /srv/acm/frontend /srv/acm/frontend.broken-$(date +%Y%m%d-%H%M%S)
mv /srv/acm/frontend.old-<时间戳> /srv/acm/frontend
```

Caddy 不需要 reload(它按请求读文件)。

## 3. 完全下线 ACM(不影响 Hydro)

```bash
mv /etc/caddy/conf.d/acm.eropchlight.top.caddy /root/acm.caddy.disabled
systemctl reload caddy                       # 只 reload,不 restart
cd <仓库> && docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod down
```

`down` 不带 `-v`,数据卷保留。删掉 `/root/acm.caddy.disabled` 之前 ACM 无法恢复访问。

## 4. 数据库降级(谨慎)

默认**不要**做。只有确认是 schema 不兼容时才考虑:

```bash
# 先导库
docker exec acm-postgres pg_dump -U acm -d acm | gzip >/var/backups/acm/before-downgrade-$(date +%Y%m%d-%H%M%S).sql.gz
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod \
  run --rm --no-deps acm-backend alembic downgrade -1
```

`downgrade` 会**丢列数据**(例如签到端信息)。确认之后再做。

## 5. 从备份恢复

备份是用 `pg_dump --clean --if-exists` 生成的普通 SQL,**恢复到非空库时会先 DROP 同名对象**,
这正是灾难恢复需要的;但也会覆盖目标库的现有数据。

```bash
# 1) 先停后端,避免恢复期间写库
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod stop acm-backend
# 2) 恢复;出错立即停止(不要带着半恢复状态继续)
gunzip -c /var/backups/acm/auto-acm-<时间戳>.sql.gz | \
  docker exec -i acm-postgres psql -v ON_ERROR_STOP=1 -U acm -d acm
# 3) 起后端并确认就绪
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod start acm-backend
curl -fsS http://127.0.0.1:8000/api/health/ready
```

恢复前建议再备份一次“当前”(哪怕是坏的)状态,便于事后取证。
`/var/backups/acm/auto-acm-*.sql.gz` 只自动保留最近 10 份;手工备份(其它文件名)不会被脚本清理。

## 6. 应急:强制所有管理员重新登录

轮换 `JWT_SECRET`(改 `deploy/.env.prod`)后 `deploy.sh --skip-frontend`。
旧 token 全部失效,不需要也不存在服务端撤销列表。
