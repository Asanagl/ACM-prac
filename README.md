# 校 ACM 协会训练管理系统

签到 + 抽签 + 数据看板 —— Vue3 + FastAPI + PostgreSQL + Redis 全栈 MVP,真实部署(Docker Compose + Caddy 自动 HTTPS)。

> 项目定位、技术构成与已知限制见 [docs/PROJECT-BRIEF.md](./docs/PROJECT-BRIEF.md)。
>
> 项目按阶段交付:P0 骨架 → P8 真实部署已完成;生产环境的压测未留存可复核的输出,因此**不发布压测数字**(见「压测真实数据」)。架构决策、开发约定与服务器红线见 [CLAUDE.md](./CLAUDE.md)。

## 本地一键启动

前置:Docker(PG+Redis 用)、Python 3.12+、Node 20+、pnpm。

```bash
cp .env.example backend/.env    # 填入 JWT_SECRET(openssl rand -hex 32)与 ADMIN_PASSWORD
make dev-up                     # PostgreSQL → 127.0.0.1:5433,Redis → 127.0.0.1:6379
make backend-install && make backend     # 后端 :8000,OpenAPI 文档 /api/docs
make frontend-install && make frontend   # 前端 :5173(开发代理 /api → :8000)
```

注意:本机若已有 PostgreSQL 占用 5432,本项目 dev PG 固定映射 **5433**,互不干扰。

## 成员 CSV 导入格式

表头必须含「学号」「姓名」(「班级」可选;列序不限,未识别列忽略);编码支持 UTF-8(带/不带 BOM)与 GBK(**BOM+GBK 组合不支持**,存 GBK 时请勿带 BOM);文件 ≤ 2MB 且 ≤ 20000 行(超出请分批导入)。

```csv
学号,姓名,班级
2023010101,张三,计科2301
2023010102,李四,计科2302
```

语义(学号 = 成员唯一身份标识):已存在学号视为同一人 → 更新姓名/班级(软删的自动复活),计入 `updated`;脏行(缺学号/缺姓名/超长/文件内学号重复)跳过并返回逐行错误报告(`errors.row` 为 CSV **逻辑行号**——引号字段内嵌换行时与编辑器物理行号可能错位);整行空白计入 `skipped`。

**注意:CSV 导入只会新增 / 更新 / 复活成员,从不停用名单之外的人。** 毕业或退出的成员需要在「成员」页手动删除(软删);
否则他们仍算「活跃成员」,新建场次时默认的应到人数会长期偏大,签到率随之偏低。

## 场次的「应到人数」与签到率

看板的签到率 = 签到人数 ÷ 场次的**应到人数**。应到人数是**管理员可修正的声明值**:

- 默认取**场次创建那一刻的活跃成员数**,创建后固定。不用「今天的活跃成员数」做实时分母,是因为软删已签到成员后历史场次的签到率会超过 100%(实测 5/2 = 250%),事后新增成员又会稀释历史场次
- **这个默认值在真实流程里常常不对**:签到要求学号是活跃成员,所以任何签到都发生在名册导入**之后**。「先建场次、再导入新生名册」时,创建那一刻名册是空的或偏小的 —— 应到人数为 0 时签到率显示「—」,签到人数超过应到人数时显示超过 100%(不会被截断成 100%)
- 遇到这两种情况,到**场次详情页**的「应到人数」卡片修正即可;看板表格里对应的行也会出现「修正」入口。有抽签记录的场次不能删除重建,这个出口是唯一的补救办法

## 签到端信息与「强制电脑签到」

签到时会记录:系统/浏览器(服务端解析 UA)、来源 IP、浏览器里的随机设备标识(`device_id`,存 localStorage)、
以及成员**授权后**的浏览器定位(坐标四舍五入到 4 位小数,约 11 米,同时记录精度)。签到页常驻隐私说明;
**不授权定位也能签到**(只记录状态)。只有管理员接口返回这些字段,公开接口不回显。

- **这些是线索,不是证据**:设备标识清缓存即可更换;UA 与定位可被伪造;定位坐标保留 4 位小数(约 11 米)。
  电脑浏览器多靠 Wi-Fi/IP 推算位置,精度常为数百米到数公里,管理端会同时显示「±N 米」
- **设备标识可以被人伪造**:知道别人标识的人可以冒用、或故意给多个学号用同一个标识来伪造「共用设备」;
  服务端不做绑定或签名。因此它只能当线索,不能当证据——界面文案也按此写
- **可疑标记**只有一条规则:同一场次内,同一设备标识为 ≥2 个不同学号签到。同 IP 只作弱提示(校园网 NAT 下很常见)
- **一键清除**:场次详情页「清除本场设备与位置信息」(二次确认),只清**本系统数据库中的**客户端信息,
  签到记录保留;审计日志(默认 WARNING 级别,保证真的输出)只记场次 id 与条数
- **强制电脑签到**:服务端按 UA 拒绝明确识别为手机/平板的请求(403「请使用电脑签到」);
  不占「IP+学号」的签到额度,但**计入按 IP 的全局窗口**(否则合法请求可绕过这条限流)。
  无法识别的 UA(curl、压测脚本)放行。取舍:同 NAT 下的手机误操作会占用少量共享额度。
  额度默认 600 次/分钟:每次**扫码签到约 2 个请求**(预填自动查场次 + 提交),校园 NAT 下所有人共用,
  按「现场人数 ×2」留余量;仍远小于枚举 8 位随机码所需。
  注意:请求体的 schema 校验发生在端点函数之前,**非法 body 不消耗应用层额度**——这一层需要网关或
  ASGI 中间件兜底,当前未做(部署在 Caddy 之后,可在外层加限流)。**只能挡住正常用户的误用**:UA 可伪造,手机「请求桌面版网站」与
  iPadOS 默认发送的就是电脑 UA,无法识别。上线前需通知成员不要在微信里直接打开签到链接
- **部署前置**:IP 要可信,必须以 `--proxy-headers` 启动 uvicorn,且 Caddy 用 `{remote_host}` **覆盖** `X-Forwarded-For`,
  否则会全记成反代的地址或可被客户端伪造;浏览器定位需要 HTTPS

## 架构说明

### 请求流

```
浏览器 ──HTTPS──▶ Caddy(host,80/443,自动签发证书)
                    ├─ /api/* ──▶ 127.0.0.1:8000  acm-backend(uvicorn ×2,--proxy-headers)
                    └─ 其它   ──▶ /srv/acm/frontend  前端构建产物(SPA 回退 index.html)

acm-backend ──▶ acm-postgres(compose 内部网络 :5432)
acm-backend ──▶ acm-redis   (compose 内部网络 :6379)
```

- 只有后端发布到 `127.0.0.1:8000`;PG/Redis 的端口只为运维调试发布到本机,不对外
- 来源 IP 由 Caddy 用 `{remote_host}` **覆盖** `X-Forwarded-For`,后端 `--proxy-headers`
  只信任 `127.0.0.1` 与 docker 网段——这是「签到端 IP 记录」和「按 IP 限流」可信的前提
- 容器一律 `acm-*`、独立 compose project,与服务器上的 Hydro / RustDesk 无交集

### 数据模型

| 表 | 关键约束 | 说明 |
|---|---|---|
| `members` | `student_no` UNIQUE | 学号 = 全局唯一身份(自然键);删除是软删 `is_active=false` |
| `sessions` | `code` UNIQUE | 签到码;`roster_size` 创建时固化(可修正),作为签到率分母 |
| `checkins` | UNIQUE(`session_id`,`member_id`) | 幂等的根基;冗余学号/姓名快照;签到端信息(IP/UA/设备标识/定位)全部可空 |
| `draws` | `session_id` ON DELETE RESTRICT | 有抽签记录的场次不能删;`seed` + `pool_snapshot` 可离线复现 |
| `draw_results` | UNIQUE(`draw_id`,`position`) | 结果与快照 |

### 并发与连接

- 签到写入是 `INSERT … ON CONFLICT DO NOTHING RETURNING`:冲突时返回 duplicate,两种情况都是 200
- 端点是同步 `def`,跑在 uvicorn 线程池;返回前用 `@releases_db_connection` 提前归还连接,
  避免「序列化阶段再申请线程池令牌」造成的死锁(Phase 3 实测发现并修复)
- 连接池容量公式:`workers × (DB_POOL_SIZE + DB_MAX_OVERFLOW) + 余量 ≤ PG max_connections`
- 单例配置/引擎/Redis 客户端用双重检查锁,避免冷启动并发创建多份(Phase 3 实测 40 线程 40 个引擎)

### Redis 的两种用途(不做其它缓存)

1. 限流滑动窗口:签到按 `IP+学号`,登录按 IP,公开端点另有按 IP 的全局窗口
2. 签到码 → 场次信息缓存(TTL 60s,场次变更时主动失效)

### 鉴权

单管理员、密码走环境变量;JWT HS256,12h,claims 全部必需;token 存 localStorage,
401 统一清理并跳登录(公开页豁免)。`/api/docs` 生产保持公开(展示用),管理端点全部有守卫。

## API 摘要

完整契约见运行时 OpenAPI:后端启动后访问 `http://localhost:8000/api/docs`。

**公开(无鉴权)**

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康检查 |
| GET | `/api/public/sessions/{code}` | 码 → 场次标题与状态;格式非法 422;**格式合法但不存在统一 404**(防枚举) |
| POST | `/api/public/checkins` | `{code, student_no, client?}`;幂等 200;手机/平板 403;格式/字段非法 422;无效 404;已关闭 409;限流 429 |
| POST | `/api/auth/login` | `{password}` → JWT;**无需鉴权**(登录本身);错误密码 401,按 IP 限流 429 |

**管理员(Bearer JWT)**

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/auth/me` | 当前身份 |
| GET/POST | `/api/members` · POST `/api/members/import` · DELETE `/api/members/{id}` | 成员与 CSV 导入(逐行报告)/ 软删 |
| GET/POST | `/api/sessions` · GET/PATCH/DELETE `/api/sessions/{id}` | 场次;列表支持 `status=open|closed` |
| POST | `/api/sessions/{id}/code:regenerate` | 换码(缓存立即失效) |
| GET | `/api/sessions/{id}/checkins` | 签到名单(含客户端信息与共用标记) |
| POST | `/api/sessions/{id}/client-info:clear` | 清除本场设备/IP/位置信息,返回 `{cleared}` |
| POST/GET | `/api/sessions/{id}/draws` · GET `/api/draws/{id}` | 抽签 / 复查(seed + 快照) |
| GET | `/api/dashboard/leaderboard?limit=` · `/api/dashboard/sessions` | 排行 / 每场签到率 |

## 测试

```bash
make test                                  # 后端 pytest + 前端 vitest 全量(后端需先 make dev-up)
cd backend && .venv/bin/pytest tests/test_dashboard.py -v   # 单个后端测试文件
cd frontend && pnpm test                   # 仅前端(vitest + jsdom + @vue/test-utils)

# 并行跑多个会话时用不同的测试库与 Redis db,避免互相清空数据
ACM_TEST_DB=acm_test_x ACM_TEST_REDIS_DB=12 .venv/bin/pytest
```

## 压测

压测脚本只经应用层 API 操作,绝不直接动数据库。三步:

```bash
export ADMIN_PASSWORD=...                  # 管理员密码
make loadtest-prepare URL=http://127.0.0.1:8000 M=150    # 导入合成成员 + 建压测场次,输出签到码
make loadtest URL=http://127.0.0.1:8000 CODE=<签到码> C=100 N=2000 M=150
make loadtest-cleanup URL=http://127.0.0.1:8000 CODE=<签到码>   # 删压测场次 + 软删合成成员
```

**压测前必须同时放宽两个限流**,否则请求被挡成 429、数字完全失真(脚本在 429 占比 > 5% 时会显式标注「无效压测」):

```bash
CHECKIN_RATE_LIMIT=1000000 PUBLIC_IP_RATE_LIMIT=1000000 uvicorn app.main:app --workers 4
```

连接池容量须满足 `workers × (DB_POOL_SIZE + DB_MAX_OVERFLOW) + 余量 ≤ PG max_connections`(默认 5+10,4 workers = 60)。

## 部署

全栈 Docker Compose(`acm-postgres` / `acm-redis` / `acm-backend`,只绑 127.0.0.1)+ 服务器上已有的
**Caddy** 反代并自动签发 HTTPS(前端静态文件也由 Caddy 托管)。不需要 nginx,也不需要 certbot。

| 文档 | 内容 |
|---|---|
| [`deploy/README.md`](deploy/README.md) | 总览、首次部署顺序、**部署前后 Hydro 核对清单**、容量公式、压测前必读 |
| [`deploy/INSTALL.md`](deploy/INSTALL.md) | 安装 Docker、镜像源、目录、`.env.prod` |
| [`deploy/CADDY.md`](deploy/CADDY.md) | 接入 `acm.eropchlight.top`(独立站点文件 + 一行 `import`)、来源 IP 验证 |
| [`deploy/deploy.sh`](deploy/deploy.sh) | 幂等部署脚本(预检 → 基线 → 备份 → 构建 → 迁移 → 健康检查 → 失败回退) |
| [`deploy/ROLLBACK.md`](deploy/ROLLBACK.md) | 回退镜像/前端/数据库与应急登出 |

所有命令由维护者本人在服务器上执行。真实部署已于 2026-11-25 完成(见「压测真实数据」一节关于压测的说明)。

## 压测真实数据

**本节不含生产环境数字。** 2026-11-25 完成真实部署后,系统处于生产状态,维护者决定不再在生产环境补跑压测;
此前维护者报告跑过一次 100 并发压测,但输出未留存,因此**不引用无法复核的数字**。

可复核的只有**本地**基线(Phase 3,同一台 14 核开发机、4 workers、C=100 × 2000 请求):
首签场景约 100% 成功、约 166 RPS、P95 约 1.8 s。**这是本机数字,不代表生产环境**,不能当作上线指标。

要得到生产数字,选维护窗口按「压测」一节执行:测前同时放宽 `CHECKIN_RATE_LIMIT` 与
`PUBLIC_IP_RATE_LIMIT`、测后用 API 清理专用场次,并把 `loadtest.py` 的原始输出留存后再写入本节。
