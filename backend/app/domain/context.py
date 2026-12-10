"""上下文自动压缩的领域核心：精确计数、触发判定、选折叠区、摘要安检。

纯逻辑 + tiktoken，不依赖 Web 框架、Agent 框架与数据库，可直接单测。
语义摘要由模型接入层生成再传进来，本层只做结构性判定与校验。
"""

from __future__ import annotations

from dataclasses import dataclass

import tiktoken

from app.domain.usage import DEFAULT_WINDOW_LIMIT

# 压缩配置：超窗口 80% 触发；尾部约 16% 原文原样保留，不折“正在讨论”的内容。
THRESHOLD_RATIO = 0.8
RETAIN_RATIO = 0.16
# 摘要卡片的包装与固定小节；摘要指令在末尾 user 消息，旧消息逐字复现 → 前缀稳定、可复用 KV cache。
SUMMARY_OPEN_TAG = "<compacted-summary>"
SUMMARY_CLOSE_TAG = "</compacted-summary>"
SUMMARY_PREAMBLE = "这是自动压缩的小抄，下面是要点"
SUMMARY_INSTRUCTION = (
    "你是压缩引擎。请把上面的对话总结成一份结构化小抄，让另一个模型能无缝接着干。"
    "保留：用户到底要什么、做过哪些决策（尤其用户拍板/改主意的）、动过哪些文件与关键路径、"
    "踩过什么坑与错误原文、精确数值、当前进度与未闭合目标、下一步做什么。"
    "精确的路径、命令、报错原文、数字、函数签名原样留着，别提“这是摘要”这件事。\n"
    "严格按下面格式输出：\n"
    f"{SUMMARY_OPEN_TAG}\n"
    "## 目标：...\n"
    "## 决策：...\n"
    "## 文件：...\n"
    "## 当前进度：...\n"
    "## 下一步：...\n"
    f"{SUMMARY_CLOSE_TAG}"
)

# 编码器进程内复用（首次 get_encoding 会加载词表，重复调用有缓存）。
_ENCODER = tiktoken.get_encoding("o200k_base")


@dataclass(frozen=True)
class FoldBudget:
    """压缩阈值与保留比例；默认值走 128K 窗口常量（shortcut: 等能报真实窗口再接）。"""

    window_tokens: int = DEFAULT_WINDOW_LIMIT
    threshold_ratio: float = THRESHOLD_RATIO
    retain_ratio: float = RETAIN_RATIO

    @property
    def threshold_tokens(self) -> int:
        return int(self.window_tokens * self.threshold_ratio)

    @property
    def retain_tokens(self) -> int:
        return int(self.window_tokens * self.retain_ratio)


@dataclass(frozen=True)
class FoldPlan:
    """一次折叠的选区结果：old 段送模型摘要，keep 段原文保留在折叠位置之后。"""

    fold_end: int  # old = messages[:fold_end]
    keep_from: int  # keep = messages[keep_from:]
    tokens_before: int  # 被折叠区原文 token 数
    tokens_keep: int  # 保留区 token 数
    tokens_total: int  # 全部消息 token 数


def count_tokens(text: str) -> int:
    """o200k_base 精确 token 数；对厂商计费分词可能有小偏差，仅作压缩开关。"""
    return len(_ENCODER.encode(text))


def message_tokens(messages: list[dict[str, str]]) -> list[int]:
    """逐条消息 token 数；按 role + content 一起算，贴近送模型的实际形态。"""
    return [count_tokens(f"{item['role']}: {item['content']}") for item in messages]


def should_compact(messages: list[dict[str, str]], budget: FoldBudget | None = None) -> bool:
    """总 token 超阈值才触发；空消息直接不压。"""
    budget = budget or FoldBudget()
    if not messages:
        return False
    return sum(message_tokens(messages)) >= budget.threshold_tokens


def plan_fold(messages: list[dict[str, str]], budget: FoldBudget | None = None) -> FoldPlan | None:
    """选折叠区：从尾部累加到 retain_tokens 定位 keep_from，再向前避让工具调用/结果对。

    返回 None 表示没有可折的旧消息（全部都在保留窗口内，或消息太少）。
    """
    budget = budget or FoldBudget()
    if not messages:
        return None
    weights = message_tokens(messages)
    total = sum(weights)

    # 从尾部往前累加，直到覆盖保留窗口；keep_from 落在“第一个纳入保留”的位置。
    keep_tokens = 0
    keep_from = len(messages)
    for index in range(len(messages) - 1, -1, -1):
        if keep_tokens >= budget.retain_tokens:
            break
        keep_tokens += weights[index]
        keep_from = index

    # 避让工具对：配对标记在 payload 里记录，这里只看 role 边界——
    # user 后紧跟 assistant 是天然的一问一答单元，不把一对从中间切开。
    while keep_from > 1 and messages[keep_from]["role"] == "assistant":
        keep_from -= 1

    if keep_from <= 0:
        return None  # 没有旧消息可折：全在保留窗口内
    fold_end = keep_from
    return FoldPlan(
        fold_end=fold_end,
        keep_from=keep_from,
        tokens_before=sum(weights[:fold_end]),
        tokens_keep=sum(weights[keep_from:]),
        tokens_total=total,
    )


def fold_card(summary: str) -> str:
    """把摘要文本包装成送模型的卡片；前缀固定，便于下游缓存命中。"""
    return f"[{SUMMARY_PREAMBLE}]\n{SUMMARY_OPEN_TAG}\n{summary.strip()}\n{SUMMARY_CLOSE_TAG}"


def validate_summary(summary: str, tokens_before: int) -> str | None:
    """三道安检：纯文本（无图片标记）、非空、摘要卡片必须严格更短；不过关返回拒绝原因。"""
    if not summary or not summary.strip():
        return "摘要为空"
    if "<image" in summary.lower() or "data:image" in summary.lower():
        return "摘要含图片标记"
    if count_tokens(fold_card(summary)) >= tokens_before:
        return "摘要未比原文更短（膨胀保护）"
    return None


def insert_fold(messages: list[dict[str, str]], plan: FoldPlan, summary: str) -> list[dict[str, str]]:
    """把折叠区替换成一张摘要卡片，保留区原样接在后面。"""
    return [
        {"role": "user", "content": fold_card(summary)},
        *messages[plan.keep_from :],
    ]


__all__ = [
    "FoldBudget",
    "FoldPlan",
    "SUMMARY_INSTRUCTION",
    "SUMMARY_OPEN_TAG",
    "count_tokens",
    "fold_card",
    "insert_fold",
    "message_tokens",
    "plan_fold",
    "should_compact",
    "validate_summary",
]
