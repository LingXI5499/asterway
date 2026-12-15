"""C03：保守 Token 估算，供上下文预算与历史选择使用。

不依赖具体厂商 tokenizer：中文按 1 字≈1 token，其余按 3 字符≈1 token 估算，
并把 JSON 结构开销计入。宁可低估可用预算，也不因估算不足造成上下文溢出。
"""

import json
import math
import re
from typing import Any

_CJK = re.compile(r'[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]')


def estimate_tokens(text: str | None) -> int:
    if not text:
        return 0
    cjk = len(_CJK.findall(text))
    other = len(text) - cjk
    return cjk + math.ceil(other / 3) + 1


def estimate_message_tokens(message: dict[str, Any]) -> int:
    # 每条消息的 role/tool 结构固定开销按 4 token 计。
    return 4 + estimate_tokens(json.dumps(message, ensure_ascii=False))


def estimate_messages_tokens(messages: list[dict[str, Any]]) -> int:
    return sum(estimate_message_tokens(message) for message in messages)