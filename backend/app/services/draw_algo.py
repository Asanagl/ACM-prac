"""抽签算法(纯函数,零 I/O):SHA-256 排名法 `sha256-rank-v1`。

为什么不用 random.Random(seed).sample():
    Python 文档不保证 random.sample 的具体算法跨版本稳定。"可复查"要求第三方在任意环境、
    任意语言复现结果;用 3.12 去复现 3.14 抽出的名单可能对不上,"可复查"就名存实亡。
    本算法只依赖 SHA-256,规范固定,任何语言几行代码即可复现。

算法(任何人可按此独立复核):
    1. 池 = 抽签时刻的签到名单,按学号升序
    2. 对池中每个成员计算  digest = SHA-256( f"{seed}|{student_no}" ),UTF-8 编码,十六进制小写
    3. 按 digest 升序排序(digest 相同则按学号升序,极端情况下的确定性裁决)
    4. 取前 n 个,position 依次为 1..n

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
