# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目目标

校 ACM 协会训练管理系统(MVP,真实生产使用,约百人规模):管理员登录 → 成员管理(CSV 批量导入)→ 按场次签到(学号 + 签到码,幂等、并发安全)→ 从已签到池随机抽签(可保存、可复现复查)→ 数据看板(签到排行、每场签到率)。

本项目同时是维护者(协会会长)的**简历项目**:每个功能必须真实可用,每个数字(压测成功率、P95 等)必须真实测得,拒绝演示空壳与过度设计。

## 技术栈(已定,不得擅自更换;有异议先与维护者讨论)

- 前端:Vue 3 + Vite + TypeScript + Tailwind CSS + Pinia + vue-router + axios + ECharts,包管理 **pnpm**
- 后端:Python(本地 3.14 venv;生产容器 python:3.12-slim)+ FastAPI + SQLAlchemy 2.x(**同步**引擎)+ psycopg 3 + Alembic + PyJWT + redis-py
- 数据:PostgreSQL 16 + Redis 7(本地开发用 `docker-compose.dev.yml`;**dev PG 映射 127.0.0.1:5433**,因 host 自有 PostgreSQL 占用 5432——那个不是本项目的,不要动)
- 部署:云服务器(IP 不入仓库,见维护者私人记录),全栈 Docker Compose(容器名 `acm-*` 前缀)+ **host Caddy 反代与自动 HTTPS** + 前端静态文件由 Caddy 托管,域名 `acm.eropchlight.top`。**变更记录(维护者 2026-11-25)**:服务器实测 80/443 已由 Caddy 占用(托管 `oj.syuctacm.cn`,Hydro 经 frp 内网隧道),且原本没有 Docker/nginx;故弃用「Nginx + certbot」,改为 Caddy 独立站点文件 + 主配置一行 `import`,Docker 由维护者自行安装

## 常用命令

```bash
make dev-up            # 起本地 PG(5433)+ Redis(6379),等待健康
make dev-down          # 停止(数据卷保留)
make backend-install   # backend/.venv 创建并安装依赖(含 dev)
make backend           # uvicorn --reload :8000(需先 dev-up)
make frontend-install  # pnpm install
make frontend          # vite dev :5173
make test              # 后端 pytest 全量(需先 dev-up)
make lint              # ruff check + eslint
make format            # ruff format + eslint --fix + prettier
make migrate           # alembic upgrade head
make revision m="说明"  # alembic 自动生成迁移
```

单个测试:`cd backend && .venv/bin/pytest tests/test_xxx.py::test_yyy -v`
压测(Phase 3 起可用):`make loadtest URL=http://localhost:8000 C=100`

## 目录结构

```
├── docker-compose.dev.yml     # 本地 PG+Redis(端口只绑 127.0.0.1)
├── Makefile                   # 一切常用命令入口
├── backend/
│   ├── app/
│   │   ├── main.py            # create_app 工厂 + /api/health
│   │   ├── core/              # config(pydantic-settings)、security(JWT)、deps
│   │   ├── db/                # engine、SessionLocal、get_db
│   │   ├── models/ schemas/   # SQLAlchemy 模型 / Pydantic 契约
│   │   ├── api/               # 路由:auth / members / sessions / checkin(public) / draws / dashboard
│   │   └── services/          # 业务逻辑:签到幂等、抽签、CSV 导入、聚合、限流
│   ├── alembic/               # 迁移(唯一改 schema 途径)
│   ├── scripts/loadtest.py    # asyncio+httpx 压测:成功率/P50/P95/P99
│   └── tests/                 # pytest(conftest 提供 TestClient;写库测试的隔离方案 Phase 2 定)
├── frontend/                  # pnpm + Vite;src/{api,router,stores,views,components}
└── deploy/                    # prod compose / Caddy 站点文件 / deploy.sh / check.sh / ROLLBACK.md(产物由维护者本人上服务器执行)
```

## 架构决策(改动任何一条需先与维护者讨论)

1. **签到并发幂等**:靠 DB 约束 `UNIQUE(session_id, member_id)` + `INSERT ... ON CONFLICT DO NOTHING`(PG 方言);服务层按 rowcount 区分首签/重复,两者都返回 200(幂等)。**不用应用层锁**,数据库约束是唯一事实来源。
2. **限流**:公开签到端点按 `IP+学号` Redis 滑动窗口(5 次/分钟),防爆刷;`POST /api/auth/login` 按 IP 走同一套限流基建(Phase 3 落地,维护者决策 2026-11-18),与已上线的登录失败 warning 审计日志互补。
3. **缓存**:签到码 → 场次信息进 Redis(TTL 60s;场次变更时主动失效)。Redis 只有这两个用途,不做过度缓存。
4. **抽签公平可复查**:`seed = secrets.token_hex(16)`,`random.Random(seed).sample(pool, n)`;pool 为该场次当前签到池(按学号排序),`pool_snapshot` + `seed` 入库 → 第三方可离线复现结果。空池 409,n<1 或 n>池 422。每场可多次抽签,同一人可被多轮抽中(MVP 语义)。
5. **鉴权**:单管理员账号;`ADMIN_PASSWORD`、`JWT_SECRET` 只走环境变量,绝不进仓库;登录用 `secrets.compare_digest` 恒时比较;PyJWT HS256,12h 过期,claims `sub/iss/aud/iat/exp` 校验时全部必需(无 exp 的永久 token 直接拒绝),iss/aud 固定用途,为后续第二种 token(如成员签到令牌)预留区分。无注册、无多角色。登录失败记 warning 日志(含来源 IP,绝不记密码)。前端 token 存 localStorage(接受 XSS 面换实现简单;**禁止 v-html/动态 script,新前端依赖需审计**);token 无服务端吊销,**轮换 JWT_SECRET = 应急全量登出**(Phase 7 写进 README/ROLLBACK)。CORS:显式来源白名单,Settings 层拒绝 `*`,不开 allow_credentials(全站无 Cookie)。`/api/docs` 与 `/api/openapi.json` 生产保持公开(维护者决策 2026-11-18:简历展示点;管理端点全部有 JWT 守卫 + 登录限流兜底)。
6. **同步 SQLAlchemy + `def` 端点**(uvicorn 线程池,生产多 worker):对本项目负载足够,避免 async ORM 会话泄漏类 bug;压测数字如实反映此选型。
7. **CSV 导入**:逐行校验(学号缺失/格式等);**已存在学号 = 同一人(学号为自然键):姓名/班级以新表为准更新,软删的复活,per-row 报告记为 `updated` 而非错误**(维护者决策 2026-11-18);脏行跳过、其余入库,返回 `{imported, updated, skipped, errors:[{row, reason}]}`;上传限 2MB。
8. **迁移**:schema 变更只走 Alembic;禁止手改任何环境的数据库。
9. **学号 = 成员全局唯一身份标识(自然键,维护者规定)**:`members.student_no` 数据库级 UNIQUE;签到、抽签、排行、CSV 导入一律以学号为身份锚点,`member.id` 仅为代理键。**成员软删**(`is_active=false`);checkins / draw_results 冗余学号+姓名快照 → 成员删除后历史与排行不丢。
10. **防枚举**:公开端点(签到码查询、签到)对无效码/无效学号返回统一 404 话术,不区分哪种无效;错误响应统一 `{"detail": "..."}`。

## 编码约定与工作流(维护者的工程底线,必须遵守)

- 后端 ruff(format + check),前端 ESLint + Prettier;提交前跑 `make lint`。
- **Git 可追溯流程(维护者规定 2026-11-18)**:所有功能增加 / bug 修复一律 **issue → 分支 → PR → 审阅批准 → 合并**:
  1. 先开 issue(做什么 / 为什么 / 验收标准),一个功能或缺陷一个 issue
  2. 从 main 切分支:`feat/<issue号>-<slug>` / `fix/<issue号>-<slug>`
  3. **Conventional commits**(feat/fix/test/chore/docs/deploy,中文描述可),提交信息引用 issue(如 `refs #12`),结尾加 `Co-Authored-By: Claude Code <noreply@anthropic.com>`
  4. 提交前逐行自查 `git diff`(最小变更原则)
  5. 提 PR(描述含 `Closes #<issue>` + 阶段报告摘要:改了什么/为什么/怎么验证/风险);**独立 agent 交叉审阅针对 PR diff 进行**(重点:越权、注入、并发重复签到、抽签公平性)
  6. **合并须经维护者批准,合并方式 `--no-ff`**(保留细粒度提交,合并节点关联 issue/PR);push 分支与创建 PR 属本流程既定动作,其余 push 仍需单独同意
  - 例外:纯文档/配置类小改(chore/docs)可直提 main;Phase 0/1 在本规则确立前直提 main,不追溯
- 每阶段 = 一个(或一组)issue + PR;每阶段结束跑全量回归 `make test`,全绿才提请合并 → 维护者确认后才进下一阶段。
- API 契约以 FastAPI 自动生成的 `/api/docs`(OpenAPI)为活文档;README 的 API 摘要与架构章节在 Phase 6/8 统一补全(避免每阶段重复打磨),阶段报告中列出新增/变更端点即可。

## 服务器红线(绝对遵守)

- 服务器上跑着学校 **Hydro OJ 转发服务与竞赛服务(RustDesk 亦在同一台),绝不允许影响**:新容器一律 `acm-` 前缀、独立 compose project;端口只绑 127.0.0.1 且部署前 `ss` 预检;Caddy 只**新增** `/etc/caddy/conf.d/` 下的独立站点文件,主配置仅追加一行 `import`;`caddy validate` 通过才 `systemctl reload caddy`(**禁止 restart**,会中断 Hydro)。
- SSH 上服务器只跑**只读**命令、**零落盘**(不留任何脚本/文件),每条命令先经维护者批准。
- 部署阶段一切文件由维护者本人上传、一切命令由维护者本人执行;仓库只交付脚本 + 文档 + 前后核对清单。
- 一切测试/压测只在本地打本地环境;部署后压测走公网 HTTPS 端点 + 专用 loadtest 场次,测完经应用 API 删除该场次数据;**禁止**对生产库直接 SQL 操作、禁止破坏性命令(rm -rf、drop 等)。

## 环境注意

- host 的 PostgreSQL(5432)与本项目无关,不要连接、不要停止它。
- **本机 Docker bridge 网络故障**(veth EOPNOTSUPP,内核 7.2 + Docker 29.9.2;`--network none/host` 正常):`docker-compose.dev.yml` 临时用 `network_mode: host` + 容器内只绑 127.0.0.1(PG 5433 / Redis 6379)。Docker 修复后可恢复 bridge+ports 写法;**Phase 7 本地验证 prod compose 时注意同样问题**(服务器上不受影响则按原方案)。
- Python 3.14 较新:若依赖缺 wheel,先与维护者讨论再回退(备选:compose 加 python:3.12 容器跑后端)。
- 本机磁盘余量约 17G:注意 Docker 镜像体积,及时清理 dangling 镜像。
