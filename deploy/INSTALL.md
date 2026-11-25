# 服务器初始化(只需做一次)

> 全部命令由维护者本人执行。本文件不涉及 Hydro / frp / RustDesk 的任何服务。
> 目标环境(探测于 2026-11-25):Debian 13 (trixie)、4 核、内存 3.7G、磁盘剩 47G。

## 1. 安装 Docker

前置:`python3`(`deploy/check.sh` 用它做 compose 断言,Debian 自带)。

服务器原本没有 Docker。用官方 apt 源:

```bash
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] \
https://download.docker.com/linux/debian $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
  > /etc/apt/sources.list.d/docker.list
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
docker compose version
```

若 trixie 在官方源里还没有包(`apt-get update` 报 404),退而用 Debian 自带:

```bash
apt-get install -y docker.io docker-compose-v2
```

## 2. 镜像源(国内直连 Docker Hub 会超时)

不改 daemon.json,按需「改名」即可:

```bash
docker pull docker.m.daocloud.io/library/python:3.12-slim
docker tag  docker.m.daocloud.io/library/python:3.12-slim python:3.12-slim

docker pull docker.m.daocloud.io/library/postgres:16-alpine
docker tag  docker.m.daocloud.io/library/postgres:16-alpine postgres:16-alpine

docker pull docker.m.daocloud.io/library/redis:7-alpine
docker tag  docker.m.daocloud.io/library/redis:7-alpine redis:7-alpine
```

后端镜像构建时 pip 已固定走 TUNA(见 `backend/Dockerfile`),不会直连 PyPI。

## 3. 目录

```bash
install -d -m 755 /srv/acm /srv/acm/frontend
```

仓库放在哪都行,`deploy.sh` 会自动定位仓库根目录。推荐 `/root/XCPC-prac-png`。

## 4. 环境文件

```bash
cd <仓库根>/deploy
cp .env.prod.example .env.prod
chmod 600 .env.prod
# 三个密钥各生成一次(64 位十六进制,不含 @ : / ? $ 等会破坏 URL 或触发 Compose 插值的字符)
openssl rand -hex 32
```

| 变量 | 说明 |
|---|---|
| `PG_PASSWORD` | Postgres 的 `acm` 用户密码 |
| `JWT_SECRET` | ≥16 字符;轮换它 = 应急全量登出 |
| `ADMIN_PASSWORD` | 管理员登录密码,≥8 字符 |

`deploy.sh` 会检查文件存在、权限为 600、三个值非空且**不带引号**。

> `PG_PASSWORD` 只在数据卷**首次初始化**时生效。此后直接改 `.env.prod` 里的 `PG_PASSWORD`
> 不会改数据库里的密码,迁移会连接失败。要轮换请先
> `docker exec acm-postgres psql -U acm -c "ALTER USER acm PASSWORD '...'"`,再更新 `.env.prod`。

## 4.5 安装 Docker **之前**先记录基线

安装 Docker 会改动系统(服务、iptables、网卡),需要在安装后对比,证明 Hydro/RustDesk 未受影响:

```bash
{ curl -s -o /dev/null -w 'oj %{http_code}\n' https://oj.syuctacm.cn/;
  ss -tlnp | grep -E ':(80|443|2111[5-9]) '; } | tee /root/pre-docker-baseline.txt
```

装完后再跑一次:80/443 仍由 caddy 监听、21115–21119 仍在、Hydro 状态码不变。

## 5. 验证 Docker 网络可用

```bash
docker run --rm --pull=never python:3.12-slim python -c 'print("ok")'
```

若这一步失败(镜像没有本地 tag),先完成第 2 步。

## 6. 前端构建(在本地或服务器上,均可在仓库根执行)

```bash
make frontend-install
cd frontend && pnpm build
```

`deploy.sh` 会把 `frontend/dist/` 拷到 `/srv/acm/frontend`(替换时保留旧目录,见 ROLLBACK)。
