# 校 ACM 协会训练管理系统

签到 + 抽签 + 数据看板 —— Vue3 + FastAPI + PostgreSQL + Redis 全栈 MVP,真实部署(Nginx 反代 + HTTPS)。

> 项目按阶段交付中(P0 骨架 → P8 部署与压测)。架构决策、开发约定与服务器红线见 [CLAUDE.md](./CLAUDE.md)。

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

- **这些是线索,不是证据**:设备标识清缓存即可更换,UA 与定位可被伪造;电脑浏览器多靠 Wi-Fi/IP 推算位置,
  精度常为数百米到数公里,管理端会同时显示「±N 米」
- **可疑标记**只有一条规则:同一场次内,同一设备标识为 ≥2 个不同学号签到。同 IP 只作弱提示(校园网 NAT 下很常见)
- **一键清除**:场次详情页「清除本场设备与位置信息」(二次确认),只清客户端信息,签到记录保留;审计日志只记场次 id 与条数
- **强制电脑签到**:服务端按 UA 拒绝明确识别为手机/平板的请求(403「请使用电脑签到」),不占限流额度;
  无法识别的 UA(curl、压测脚本)放行。**只能挡住正常用户的误用**:UA 可伪造,手机「请求桌面版网站」与
  iPadOS 默认发送的就是电脑 UA,无法识别。上线前需通知成员不要在微信里直接打开签到链接
- **部署前置**:IP 要可信,必须以 `--proxy-headers` 启动 uvicorn,且 nginx 用 `$remote_addr` **覆盖** `X-Forwarded-For`,
  否则会全记成 nginx 的地址或可被客户端伪造;浏览器定位需要 HTTPS

## 架构说明

(Phase 6/8 完善:请求流、数据模型、Redis 用途、部署拓扑图)

## API 文档

后端启动后访问 `http://localhost:8000/api/docs`(FastAPI 自动生成 OpenAPI)。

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

(Phase 7/8 完善:`deploy/` 产物说明、certbot 步骤、回滚步骤)

## 压测真实数据

(Phase 8 部署后填写:100 并发签到的真实成功率与 P50/P95/P99,数据来自 `backend/scripts/loadtest.py` 原始输出,不做修饰)
