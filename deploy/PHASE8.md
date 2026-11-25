# Phase 8 执行清单(真实部署 + 压测)

> 由维护者本人逐条执行。标 🔒 的命令会改动服务器;👀 为只读核对。
> 前提:仓库是包含本文件的版本,`deploy/.env.prod` 等由本文件第 5 步创建。
> 不要在任何步骤里修改 Hydro / frp / RustDesk 的配置;不要 `systemctl restart caddy`。

## 0. 本机:构建并打包 👀

```bash
cd <仓库根>
git checkout main && git pull --ff-only
cd frontend && pnpm install --frozen-lockfile && pnpm build && cd ..
tar --exclude=./frontend/node_modules --exclude=./backend/.venv \
    --exclude=./backend/.env --exclude=./deploy/.env.prod \
    --exclude=./.env --exclude='./.env.*' --exclude=./.claude \
    --exclude=./frontend/.env.local \
    -czf /tmp/acm-deploy.tgz .
```

包含 `.git`(`deploy.sh` 用它做镜像 tag,`check.sh` 要求是 git 仓库);不含 `node_modules` 与后端 venv。
**必须保留上面这些排除项**:`tar` 不读 `.gitignore`,少了它们会把本机的 `backend/.env`、
`deploy/.env.prod`、`.claude/` 等密钥与个人配置一起传上服务器。

## 1. 上传(只新建目录)🔒

```bash
scp /tmp/acm-deploy.tgz root@<服务器>:/root/
ssh root@<服务器> 'mkdir -p /root/XCPC-prac-png && tar --no-same-owner -xzf /root/acm-deploy.tgz -C /root/XCPC-prac-png && chown -R root:root /root/XCPC-prac-png && rm -f /root/acm-deploy.tgz && cd /root/XCPC-prac-png && git log --oneline -1'
```

## 2. 装 Docker **之前**记录基线 👀

```bash
ssh root@<服务器> '{ curl -s -o /dev/null -w "oj %{http_code}\n" https://oj.syuctacm.cn/;
  ss -tlnp | grep -E ":(80|443|2111[5-9]) "; } | tee /root/pre-docker-baseline.txt'
```

## 3. 安装 Docker(系统变更)🔒

```bash
ssh root@<服务器> '
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $(. /etc/os-release && echo $VERSION_CODENAME) stable" > /etc/apt/sources.list.d/docker.list
apt-get update && apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
docker compose version'
```

trixie 在官方源报 404 时改用 Debian 自带:`apt-get install -y docker.io docker-compose-v2`。

装完立刻对比基线 👀:80/443 仍应是 caddy,21115–21119 仍在,`oj` 状态码不变。

## 4. 拉基础镜像 🔒

```bash
ssh root@<服务器> '
docker pull docker.m.daocloud.io/library/python:3.12-slim
docker pull docker.m.daocloud.io/library/postgres:16-alpine
docker pull docker.m.daocloud.io/library/redis:7-alpine
docker tag docker.m.daocloud.io/library/python:3.12-slim python:3.12-slim
docker tag docker.m.daocloud.io/library/postgres:16-alpine postgres:16-alpine
docker tag docker.m.daocloud.io/library/redis:7-alpine redis:7-alpine'
```

## 5. 环境文件 🔒

```bash
ssh root@<服务器> 'install -d -m 755 /srv/acm
cd /root/XCPC-prac-png/deploy
cp .env.prod.example .env.prod && chmod 600 .env.prod
echo "把下面三个值分别填进 PG_PASSWORD / JWT_SECRET / ADMIN_PASSWORD(不要加引号):"
openssl rand -hex 32; openssl rand -hex 32; openssl rand -hex 32'
```

## 6. 静态检查 + 首次部署 🔒

```bash
ssh root@<服务器> 'cd /root/XCPC-prac-png && bash deploy/check.sh && bash deploy/deploy.sh'
```

预期结尾 `完成。`。脚本会:记录基线 → 启动并等待 PG/Redis → 备份数据库(首次是对刚初始化的空库做快照) →
构建镜像 → 迁移 → 启动后端并等健康 → 验证就绪与 8000 端口绑定 → 安装前端 → 比对 Hydro。
此时 Caddy 尚未接入,会提示「首次部署属预期」。

失败处理:构建、迁移、健康检查、就绪/公网验收、前端替换等失败时,脚本会**回退到上一镜像并中止**;
首次部署没有旧镜像,则停止后端并中止。唯一不回退的是「Hydro 状态码发生变化」——那必须停下来人工排查。
详细回退步骤见 `deploy/ROLLBACK.md`。

## 7. 接入 Caddy(对现有配置追加一行)🔒

```bash
ssh root@<服务器> '
install -d -m 755 /etc/caddy/conf.d
install -m 644 /root/XCPC-prac-png/deploy/caddy/acm.eropchlight.top.caddy /etc/caddy/conf.d/
cp -a /etc/caddy/Caddyfile /etc/caddy/Caddyfile.bak-$(date +%Y%m%d-%H%M%S)
printf "\n# ACM: 独立站点文件\nimport /etc/caddy/conf.d/*.caddy\n" >> /etc/caddy/Caddyfile
caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile && systemctl reload caddy'
```

`validate` 不通过就停下,用备份还原。只 reload,不 restart。

## 8. 验收 👀

```bash
ssh root@<服务器> 'curl -sS https://acm.eropchlight.top/api/health/ready; echo;
  curl -sS -o /dev/null -w "首页 %{http_code}\n" https://acm.eropchlight.top/;
  curl -sS -o /dev/null -w "oj %{http_code}\n" https://oj.syuctacm.cn/;
  docker ps --format "{{.Names}}\t{{.Ports}}"; ss -ltn | grep -E ":(8000|5433|6379) "'
```

预期:就绪 JSON 三项 ok;首页 200;oj 不变;只有 `acm-*` 三个容器;**只有 8000** 绑在 127.0.0.1。

浏览器验收(必须用**电脑**):登录 → 导入 `docs/walkthrough/members.csv` → 建场次 →
打开 `https://acm.eropchlight.top/checkin?code=<码>` → 允许定位 → 签到 →
管理端确认「系统/浏览器、IP、位置 ±精度、设备」都记录到。

## 9. 压测 🔒(先放宽限流,从本机打公网)

服务器上放宽并重部署 🔒:

```bash
ssh root@<服务器> 'cd /root/XCPC-prac-png
grep -q "^CHECKIN_RATE_LIMIT=" deploy/.env.prod && sed -i "s/^CHECKIN_RATE_LIMIT=.*/CHECKIN_RATE_LIMIT=100000/" deploy/.env.prod || echo "CHECKIN_RATE_LIMIT=100000" >> deploy/.env.prod
grep -q "^PUBLIC_IP_RATE_LIMIT=" deploy/.env.prod && sed -i "s/^PUBLIC_IP_RATE_LIMIT=.*/PUBLIC_IP_RATE_LIMIT=100000/" deploy/.env.prod || echo "PUBLIC_IP_RATE_LIMIT=100000" >> deploy/.env.prod
bash deploy/deploy.sh --skip-frontend'
```

本机执行 👀:

```bash
cd <仓库根>/backend
export ADMIN_PASSWORD='<管理员密码>'
.venv/bin/python scripts/loadtest.py prepare --base-url https://acm.eropchlight.top --members 120
# 记下输出的签到码
.venv/bin/python scripts/loadtest.py run --base-url https://acm.eropchlight.top --code <CODE> --concurrency 100 --total 3000 --members 120
```

若 429 占比 >5%,脚本会提示「无效压测、数字不得对外引用」——先确认限流确实已放宽。

## 10. 恢复限流并清理压测数据 🔒

```bash
ssh root@<服务器> 'cd /root/XCPC-prac-png
sed -i "s/^CHECKIN_RATE_LIMIT=.*/CHECKIN_RATE_LIMIT=5/" deploy/.env.prod
sed -i "s/^PUBLIC_IP_RATE_LIMIT=.*/PUBLIC_IP_RATE_LIMIT=600/" deploy/.env.prod
bash deploy/deploy.sh --skip-frontend'

cd <仓库根>/backend
.venv/bin/python scripts/loadtest.py cleanup --base-url https://acm.eropchlight.top --code <CODE>
```

清理只走应用 API(删场次 + 合成成员),不直接动生产库。

## 11. 收尾核对 👀

```bash
ssh root@<服务器> 'docker ps --format "{{.Names}}\t{{.Status}}";
  ss -ltnp | grep -E ":(8000|5433|6379|80|443|2111[5-9]) ";
  curl -s -o /dev/null -w "oj %{http_code}\n" https://oj.syuctacm.cn/'
```

把 `run` 输出的真实成功率与 P50/P95/P99 写进 README 的「压测真实数据」一节(单独的小 PR)。
