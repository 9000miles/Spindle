"""思考档位探测：问模型本人支持哪几档，探测结果缓存起来。

不写死档位清单——同一个厂商的不同模型差异很大（`glm-5.3-flash` 只认
low/high/max，`glm-4.6` 四档全认），写死等于换模型就要改配置。这里按
provider/model 探测一次，结果存库；换模型自动重新探测，不需要任何人插手。

探测走 openai SDK 而不是裸 httpx：SDK 的异常类型能干净地区分「这个档位不支持」
和「这次请求本身没跑成」，且与真实调用同一套客户端，不会因为环境里的
NO_PROXY 写法被卡住。
"""

from __future__ import annotations

from pathlib import Path

import openai

from app.core.clock import now_iso
from app.core.db import init_db
from app.domain.chat import EFFORT_LEVELS
from app.models.config import ResolvedModel

# 探测要逐个试档位，太短的超时会把慢模型误判成「不支持」
PROBE_TIMEOUT = 60.0


class EffortProbeFailed(RuntimeError):
    """探测本身没跑成（网络/限流/鉴权），不是「模型不支持档位」；不写缓存。"""


def _client(model: ResolvedModel) -> openai.OpenAI:
    return openai.OpenAI(
        api_key=model.api_key, base_url=model.base_url, timeout=PROBE_TIMEOUT, max_retries=0
    )


def _attempt(client: openai.OpenAI, model: ResolvedModel, effort: str | None) -> bool:
    """试一个档位：通得过算支持；厂商明确拒绝算不支持；其余错误一律当探测失败。

    厂商拒绝不支持的档位时回 400 并点名档位，这算确定结论；503 限流、超时、401
    这类跟档位无关，不能拿来下结论，否则会把档位表清空成「什么都不支持」。
    """
    kwargs: dict[str, object] = {
        "model": model.model,
        "messages": [{"role": "user", "content": "hi"}],
        "max_tokens": 1,
    }
    if effort:
        kwargs["reasoning_effort"] = effort
    try:
        client.chat.completions.create(**kwargs)  # type: ignore[arg-type]
    except openai.BadRequestError:
        return False
    except openai.APIError as exc:
        raise EffortProbeFailed(f"探测 {model.model} 失败：{exc}") from exc
    return True


def probe(model: ResolvedModel) -> list[str]:
    """现场探测一个模型支持哪些档位；全都不支持时返回空列表。"""
    client = _client(model)
    # 先试不带档位，确认模型本身可用；连这个都失败就没必要往下试
    if not _attempt(client, model, None):
        raise EffortProbeFailed(f"{model.model} 不接受最小请求，无法探测思考档位")
    return [effort for effort in EFFORT_LEVELS if _attempt(client, model, effort)]


def _read_cache(db_path: Path, provider: str, name: str) -> list[str] | None:
    conn = init_db(db_path)
    try:
        row = conn.execute(
            "SELECT efforts FROM effort_probes WHERE provider = ? AND model = ?",
            (provider, name),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    return [item for item in row["efforts"].split(",") if item]


def _write_cache(db_path: Path, provider: str, name: str, efforts: list[str]) -> None:
    conn = init_db(db_path)
    try:
        conn.execute(
            """INSERT OR REPLACE INTO effort_probes (provider, model, efforts, probed_at)
               VALUES (?, ?, ?, ?)""",
            (provider, name, ",".join(efforts), now_iso()),
        )
        conn.commit()
    finally:
        conn.close()


def efforts_for(
    db_path: Path, model: ResolvedModel, *, refresh: bool = False
) -> tuple[list[str], bool]:
    """取某模型支持的档位；命中缓存直接返回，否则现场探测并落库。

    返回 (档位清单, 是否来自缓存)。探测失败直接抛 EffortProbeFailed，由接口转成
    可读错误——不静默回退成「全支持」，那会让人以为选了个不存在的档位。
    """
    if not refresh:
        cached = _read_cache(db_path, model.provider, model.model)
        if cached is not None:
            return cached, True
    found = probe(model)
    _write_cache(db_path, model.provider, model.model, found)
    return found, False


def forget(db_path: Path, provider: str, name: str) -> None:
    """清掉一个模型的探测结果；换密钥或厂商改口径时用。"""
    conn = init_db(db_path)
    try:
        conn.execute(
            "DELETE FROM effort_probes WHERE provider = ? AND model = ?", (provider, name)
        )
        conn.commit()
    finally:
        conn.close()


__all__ = ["EffortProbeFailed", "efforts_for", "forget", "probe"]
