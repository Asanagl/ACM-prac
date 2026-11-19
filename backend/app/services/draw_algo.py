"""抽签算法(纯函数,零 I/O):SHA-256 排名法 `sha256-rank-v1`。

为什么不用 random.Random(seed).sample():
    Python 文档不保证 random.sample 的具体算法跨版本稳定。"可复查"要求第三方在任意环境、
    任意语言复现结果;用 3.12 去复现 3.14 抽出的名单可能对不上,"可复查"就名存实亡。
    本算法只依赖 SHA-256,规范固定,任何语言几行代码即可复现。

算法(任何人可按此独立复核;已由 Python、bash sha256sum 与 node crypto 三种实现交叉验证一致):
    1. 池 = 抽签时刻的签到名单(pool_snapshot)。池内顺序【不影响】结果,无需先排序
    2. 对池中每个成员计算  digest = SHA-256( seed + "|" + student_no )
         - 输入是上述字符串的 UTF-8 字节;student_no 取原样,不 trim、不做 Unicode 归一化
           (NFC 的 "é" 与 NFD 的 "é" 是不同学号,得到不同摘要)
         - digest 取 64 位小写十六进制字符串(完整 256 bit,不得截断)
         - 学号里即使含 "|" 也无歧义:seed 恒为 32 位十六进制、不含 "|",
           所以第一个 "|" 之前必是 seed
    3. 按 digest 升序排序。比较的是 64 位小写十六进制字符串,等价于按摘要字节比较
         - digest 完全相同(概率 ~2^-256,实际不可能)时,按 student_no 的 Unicode 码点升序裁决;
           该规则只为让算法在数学上"全函数",不影响任何真实结果
    4. 取前 n 个,position 依次为 1..n

复现示例(bash):
    for no in $(学号列表); do
      d=$(printf '%s|%s' "$SEED" "$no" | sha256sum | cut -d' ' -f1)
      printf '%s %s\n' "$d" "$no"
    done | LC_ALL=C sort | head -n N

公平性:SHA-256 在随机预言机假设下,对不同输入的摘要相互独立且均匀,所以按摘要排序等价于
对池做一次均匀随机排列,前 n 个是均匀随机子集。seed 由服务端 CSPRNG 生成(128 bit),
在抽签完成前对任何人不可预知,调用方不能指定 —— 否则可通过枚举 seed 操纵结果。

注意:学号作为身份锚点(全局唯一,CLAUDE.md 决策 9),因此用学号而不是姓名参与哈希。
"""

import hashlib
import secrets
from typing import TypedDict

ALGORITHM = "sha256-rank-v1"


class PoolMember(TypedDict):
    student_no: str
    name: str


def new_seed() -> str:
    """128 bit 服务端随机种子(32 位十六进制)。"""
    return secrets.token_hex(16)


def rank_digest(seed: str, student_no: str) -> str:
    return hashlib.sha256(f"{seed}|{student_no}".encode()).hexdigest()


def draw(pool: list[PoolMember], n: int, seed: str) -> list[PoolMember]:
    """从 pool 中按 sha256-rank-v1 抽出 n 人,返回顺序即 position 1..n。

    pool 必须学号唯一(签到表有 UNIQUE(session_id, member_id) 保证);调用方负责 1<=n<=len(pool)。
    """
    ranked = sorted(pool, key=lambda m: (rank_digest(seed, m["student_no"]), m["student_no"]))
    return ranked[:n]
