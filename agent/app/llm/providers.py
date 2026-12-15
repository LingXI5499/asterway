"""M01：模型提供方注册表。

保持现有 `.env` 兼容：不配置额外提供方时只有 `default`，行为与旧版一致。
额外提供方通过 `AGENT_LLM_EXTRA_PROVIDERS`（JSON 数组）注册，密钥只在服务端读取。
"""

import json
import logging
from dataclasses import dataclass

from pydantic import SecretStr

from app.core.config import get_settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ProviderSpec:
    name: str
    base_url: str
    api_key: SecretStr
    model: str
    timeout: float
    max_output_tokens: int


def _positive(value, fallback: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return fallback
    return number if number > 0 else fallback


def _safe_str(value) -> str:
    return value.strip() if isinstance(value, str) else ''


def load_specs() -> dict[str, ProviderSpec]:
    """读取默认提供方与额外提供方；非法条目跳过并记录 warning，不影响启动。"""
    settings = get_settings()
    specs = {
        'default': ProviderSpec(
            name='default',
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key,
            model=settings.llm_model,
            timeout=settings.llm_timeout_seconds,
            max_output_tokens=settings.llm_max_output_tokens,
        )
    }
    raw = _safe_str(getattr(settings, 'llm_extra_providers', ''))
    if not raw:
        return specs
    try:
        items = json.loads(raw)
    except ValueError:
        logger.warning('agent_llm_extra_providers_invalid_json')
        return specs
    if not isinstance(items, list):
        logger.warning('agent_llm_extra_providers_not_list')
        return specs
    for item in items:
        if not isinstance(item, dict):
            continue
        name = _safe_str(item.get('name'))
        base_url = _safe_str(item.get('base_url'))
        model = _safe_str(item.get('model'))
        api_key = _safe_str(item.get('api_key'))
        if not name or name == 'default' or name in specs:
            continue
        if not base_url.startswith(('http://', 'https://')) or not model or not api_key:
            logger.warning('agent_llm_provider_skipped name=%s', name)
            continue
        specs[name] = ProviderSpec(
            name=name,
            base_url=base_url,
            api_key=SecretStr(api_key),
            model=model,
            timeout=_positive(item.get('timeout'), settings.llm_timeout_seconds),
            max_output_tokens=int(_positive(item.get('max_output_tokens'), settings.llm_max_output_tokens)),
        )
    return specs


def provider_for_task(task: str) -> str:
    """按任务选择提供方；未配置或名称无效时回退 default。"""
    settings = get_settings()
    raw = _safe_str(getattr(settings, 'llm_task_providers', ''))
    if not raw:
        return 'default'
    try:
        mapping = json.loads(raw)
    except ValueError:
        logger.warning('agent_llm_task_providers_invalid_json')
        return 'default'
    if not isinstance(mapping, dict):
        return 'default'
    name = mapping.get(task)
    if isinstance(name, str) and name in load_specs():
        return name
    return 'default'