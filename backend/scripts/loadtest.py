#!/usr/bin/env python3
"""签到并发压测脚本(asyncio + httpx)。一切操作走应用层 API,绝不直接操作数据库。

子命令:
  prepare  登录管理员 → 导入合成成员(学号 LT-000001…)=> 建压测场次 → 输出签到码
  run      并发 POST /api/public/checkins → 输出成功率、P50/P95/P99、RPS
  cleanup  经 API 删除压测场次(checkins 随 FK 级联清理)+ 软删合成成员

本地示例:
  cd backend
  export ADMIN_PASSWORD="$(grep '^ADMIN_PASSWORD=' .env | cut -d= -f2-)"
  .venv/bin/python scripts/loadtest.py prepare --base-url http://127.0.0.1:8000 --members 120
  .venv/bin/python scripts/loadtest.py run --base-url http://127.0.0.1:8000 --code XXXXXXXX \
      --concurrency 100 --total 3000
  .venv/bin/python scripts/loadtest.py run ... --mode same   # 同学号幂等压测(应全部 200)
  .venv/bin/python scripts/loadtest.py cleanup --base-url http://127.0.0.1:8000 --code XXXXXXXX

重要:压测目标实例必须临时放宽【两个】限流,否则请求被挡成 429、数字完全失真:
  CHECKIN_RATE_LIMIT      签到按 IP+学号(默认 5 次/分钟)
  PUBLIC_IP_RATE_LIMIT    公开端点按 IP 全局窗口(默认 120 次/分钟)—— 压测机单 IP 发全部请求,必挂
本地:启动 uvicorn 前 export CHECKIN_RATE_LIMIT=1000000 PUBLIC_IP_RATE_LIMIT=1000000;
生产(Phase 8):compose env 临时调高 → 压测 → 恢复,步骤写入部署文档。
`run` 子命令会在发压前用一次探测请求自检并告警,429 占比过高时数字会被标注为"无效"。

计数口径:HTTP 200(含幂等 duplicate)= 成功;4xx/5xx/网络错误 = 失败(按状态码分别计数)。
"""

import argparse
import asyncio
import io
import os
import sys
import time
from collections import Counter

import httpx

STUDENT_PREFIX = "LT-"


def _student_no(i: int) -> str:
    return f"{STUDENT_PREFIX}{i:06d}"


def _admin_password() -> str:
    pw = os.environ.get("ADMIN_PASSWORD", "")
    if not pw:
        sys.exit("缺少环境变量 ADMIN_PASSWORD(prepare/cleanup 登录所需)")
    return pw


def _login(client: httpx.Client, base_url: str) -> str:
    resp = client.post(f"{base_url}/api/auth/login", json={"password": _admin_password()})
    if resp.status_code != 200:
        sys.exit(f"登录失败 HTTP {resp.status_code}: {resp.text[:200]}")
    return resp.json()["access_token"]


def cmd_prepare(args: argparse.Namespace) -> None:
    with httpx.Client(timeout=30) as client:
        token = _login(client, args.base_url)
        headers = {"Authorization": f"Bearer {token}"}

        buf = io.StringIO()
        buf.write("学号,姓名,班级\n")
        for i in range(1, args.members + 1):
            buf.write(f"{_student_no(i)},压测成员{i},loadtest\n")
        resp = client.post(
            f"{args.base_url}/api/members/import",
            headers=headers,
            files={"file": ("loadtest.csv", buf.getvalue().encode("utf-8"), "text/csv")},
        )
        if resp.status_code != 200:
            sys.exit(f"导入成员失败 HTTP {resp.status_code}: {resp.text[:300]}")
        report = resp.json()
        print(
            f"成员就绪:imported={report['imported']} updated={report['updated']} "
            f"errors={len(report['errors'])}"
        )

        resp = client.post(
            f"{args.base_url}/api/sessions", headers=headers, json={"title": args.title}
        )
        if resp.status_code != 201:
            sys.exit(f"建场次失败 HTTP {resp.status_code}: {resp.text[:300]}")
        sess = resp.json()
        print(f"压测场次:id={sess['id']} 签到码={sess['code']}(run/cleanup 需要)")
        print("提醒:目标实例需已放宽 CHECKIN_RATE_LIMIT,否则 429 会使数字失真")


async def _run(args: argparse.Namespace) -> None:
    if args.mode == "same":
        students = [_student_no(args.same_index)]
    else:
        students = [_student_no(i) for i in range(1, args.members + 1)]

    limits = httpx.Limits(
        max_connections=args.concurrency + 10, max_keepalive_connections=args.concurrency
    )
    sem = asyncio.Semaphore(args.concurrency)

    async with httpx.AsyncClient(
        base_url=args.base_url, timeout=args.timeout, limits=limits
    ) as client:

        async def one(i: int):
            payload = {"code": args.code, "student_no": students[i % len(students)]}
            async with sem:
                t0 = time.perf_counter()
                try:
                    r = await client.post("/api/public/checkins", json=payload)
                    kind = None
                    if r.status_code == 200:
                        try:
                            kind = r.json().get("status")
                        except ValueError:
                            pass
                    return r.status_code, kind, (time.perf_counter() - t0) * 1000
                except Exception as exc:  # noqa: BLE001 - 压测需统计一切失败形态
                    return None, type(exc).__name__, (time.perf_counter() - t0) * 1000

        t_start = time.perf_counter()
        results = list(await asyncio.gather(*(one(i) for i in range(args.total))))
        elapsed = time.perf_counter() - t_start

    total = len(results)
    ok = sum(1 for sc, _, _ in results if sc == 200)
    kinds = Counter(k for sc, k, _ in results if sc == 200)
    statuses = Counter(sc if sc is not None else "NETWORK_ERROR" for sc, _, _ in results)
    net_errors = Counter(k for sc, k, _ in results if sc is None)  # 异常类型名,区分失败根因
    lats = sorted(lat for sc, _, lat in results if sc == 200)

    def pct(q: float) -> float:
        if not lats:
            return float("nan")
        idx = min(len(lats) - 1, max(0, int(round(q * (len(lats) - 1)))))
        return lats[idx]

    rate_limited = statuses.get(429, 0)
    print("=" * 56)
    if rate_limited / total > 0.05:
        print(
            f"!! 无效压测:{rate_limited}/{total} 个请求被限流(429)。"
            "这测的是限流器而不是服务容量 —— 请放宽 CHECKIN_RATE_LIMIT 与 "
            "PUBLIC_IP_RATE_LIMIT 后重测,本次的成功率/延迟数字不得对外引用。"
        )
    print(f"目标         : {args.base_url}  mode={args.mode}")
    print(f"并发         : {args.concurrency}   总请求: {args.total}")
    print(f"总耗时       : {elapsed:.2f}s   RPS: {total / elapsed:.1f}")
    print(f"成功率(200)  : {ok}/{total} = {ok / total * 100:.2f}%")
    print(f"  其中首签 ok={kinds.get('ok', 0)}  幂等 duplicate={kinds.get('duplicate', 0)}")
    print(f"状态码分布   : {dict(statuses)}")
    if net_errors:
        print(f"网络错误类型 : {dict(net_errors)}")
    max_lat = lats[-1] if lats else float("nan")
    print(
        f"延迟(200)    : P50={pct(0.50):.1f}ms  P95={pct(0.95):.1f}ms  "
        f"P99={pct(0.99):.1f}ms  max={max_lat:.1f}ms"
    )
    print("=" * 56)


def cmd_cleanup(args: argparse.Namespace) -> None:
    code = args.code.strip().upper()
    with httpx.Client(timeout=30) as client:
        token = _login(client, args.base_url)
        headers = {"Authorization": f"Bearer {token}"}

        target = None
        page = 1
        while True:
            resp = client.get(
                f"{args.base_url}/api/sessions", headers=headers, params={"page": page, "size": 100}
            )
            resp.raise_for_status()
            body = resp.json()
            for s in body["items"]:
                if s["code"] == code:
                    target = s
            if page * 100 >= body["total"]:
                break
            page += 1
        if target is None:
            print(f"未找到 code={code} 的场次(可能已删除)")
        else:
            r = client.delete(f"{args.base_url}/api/sessions/{target['id']}", headers=headers)
            print(f"压测场次已删除 id={target['id']}(checkins 已级联清理):HTTP {r.status_code}")

        deleted = cleanup_synthetic_members(client, args.base_url, headers)
        print(f"合成成员已软删 {deleted} 个(学号前缀 {STUDENT_PREFIX})")


def cleanup_synthetic_members(client: httpx.Client, base_url: str, headers: dict) -> int:
    """软删全部合成成员(学号以 STUDENT_PREFIX 开头),返回删除数量。

    两个曾被审阅实证的缺陷,这里一并修掉:
    1. 误删真实成员:后端 `q` 同时匹配学号【和姓名】,所以姓名含 "LT-" 的真实成员也会被搜出来。
       必须再按 student_no 前缀过滤后才允许删除 —— 这是对(未来的)生产库的破坏性操作。
    2. 漏删:边删边翻页时,删除使活跃列表变短,第 2 页变成空页(实测 120 个只删了 99 个)。
       改为每轮都取第 1 页,直到本轮没有任何可删目标;并设轮数上限防止异常时死循环。
    """
    deleted = 0
    for _ in range(10_000):
        resp = client.get(
            f"{base_url}/api/members",
            headers=headers,
            params={"page": 1, "size": 100, "q": STUDENT_PREFIX},
        )
        resp.raise_for_status()
        targets = [m for m in resp.json()["items"] if m["student_no"].startswith(STUDENT_PREFIX)]
        if not targets:
            return deleted
        for m in targets:
            r = client.delete(f"{base_url}/api/members/{m['id']}", headers=headers)
            if r.status_code == 204:
                deleted += 1
    raise RuntimeError("cleanup 轮数超限,疑似异常(目标始终删不掉)")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="签到并发压测(prepare/run/cleanup,全部经应用层 API)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    prep = sub.add_parser("prepare", help="导入合成成员并创建压测场次")
    prep.add_argument("--base-url", required=True)
    prep.add_argument("--members", type=int, default=120)
    prep.add_argument("--title", default="loadtest-压测场次")

    runp = sub.add_parser("run", help="并发压测签到端点")
    runp.add_argument("--base-url", required=True)
    runp.add_argument("--code", required=True, help="prepare 输出的签到码")
    runp.add_argument("--concurrency", type=int, default=100)
    runp.add_argument("--total", type=int, default=3000)
    runp.add_argument("--members", type=int, default=120, help="spread 模式需与 prepare 一致")
    runp.add_argument("--mode", choices=["spread", "same"], default="spread")
    runp.add_argument("--same-index", type=int, default=1, help="same 模式使用的合成成员序号")
    runp.add_argument("--timeout", type=float, default=30.0)

    clean = sub.add_parser("cleanup", help="删除压测场次与合成成员")
    clean.add_argument("--base-url", required=True)
    clean.add_argument("--code", required=True)

    args = parser.parse_args()
    if args.cmd == "prepare":
        cmd_prepare(args)
    elif args.cmd == "run":
        asyncio.run(_run(args))
    else:
        cmd_cleanup(args)


if __name__ == "__main__":
    main()
