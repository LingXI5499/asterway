"""M01：提供方注册表与客户端隔离（不发起真实网络请求）。"""

import json
from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from app.core.errors import AgentError
from app.llm import client as llm_client
from app.llm import providers


def _settings(**overrides):
    values = {
        'llm_base_url': 'https://api.deepseek.com',
        'llm_api_key': SecretStr('default-key'),
        'llm_model': 'deepseek-flash',
        'llm_timeout_seconds': 30.0,
        'llm_max_output_tokens': 2048,
        'llm_extra_providers': '',
        'llm_task_providers': '',
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_two_providers_are_registered_and_invalid_entries_skipped(monkeypatch) -> None:
    extra = json.dumps([
        {'name': 'qwen', 'base_url': 'https://qwen.example/v1', 'api_key': 'qwen-key', 'model': 'qwen-plus', 'timeout': 20, 'max_output_tokens': 1024},
        {'name': 'default', 'base_url': 'https://evil.example', 'api_key': 'x', 'model': 'x'},
        {'name': 'broken', 'base_url': 'ftp://bad', 'api_key': 'x', 'model': 'x'},
    ])
    monkeypatch.setattr(providers, 'get_settings', lambda: _settings(llm_extra_providers=extra))

    specs = providers.load_specs()

    assert set(specs) == {'default', 'qwen'}
    assert specs['default'].model == 'deepseek-flash'
    assert specs['qwen'].base_url == 'https://qwen.example/v1'
    assert specs['qwen'].timeout == 20.0
    assert specs['qwen'].api_key.get_secret_value() == 'qwen-key'


def test_bad_json_falls_back_to_default(monkeypatch) -> None:
    monkeypatch.setattr(providers, 'get_settings', lambda: _settings(llm_extra_providers='{not-json'))

    assert list(providers.load_specs()) == ['default']


def test_task_provider_mapping_validates_name(monkeypatch) -> None:
    extra = json.dumps([{'name': 'qwen', 'base_url': 'https://qwen.example/v1', 'api_key': 'k', 'model': 'qwen-plus'}])
    mapping = json.dumps({'summary': 'qwen', 'planning': 'missing'})
    monkeypatch.setattr(providers, 'get_settings', lambda: _settings(llm_extra_providers=extra, llm_task_providers=mapping))

    assert providers.provider_for_task('summary') == 'qwen'
    assert providers.provider_for_task('planning') == 'default'


@pytest.mark.asyncio
async def test_clients_are_isolated_and_reused(monkeypatch) -> None:
    extra = json.dumps([{'name': 'qwen', 'base_url': 'https://qwen.example/v1', 'api_key': 'qwen-key', 'model': 'qwen-plus'}])
    monkeypatch.setattr(providers, 'get_settings', lambda: _settings(llm_extra_providers=extra))
    created = []

    class _FakeCompletions:
        async def create(self, **kwargs):
            return kwargs

    class _FakeAsyncOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.chat = SimpleNamespace(completions=_FakeCompletions())
            self.closed = False
            created.append(self)

        async def close(self):
            self.closed = True

    monkeypatch.setattr(llm_client, 'AsyncOpenAI', _FakeAsyncOpenAI)
    llm_client._clients.clear()

    default = llm_client.get_llm_client()
    same = llm_client.get_llm_client()
    qwen = llm_client.get_llm_client('qwen')

    assert default is same
    assert len(created) == 2
    assert created[0].kwargs['base_url'] == 'https://api.deepseek.com'
    assert created[1].kwargs['base_url'] == 'https://qwen.example/v1'
    assert qwen is not default

    with pytest.raises(AgentError) as error:
        llm_client.get_llm_client('missing')
    assert error.value.code == 'LLM_PROVIDER_UNKNOWN'

    await llm_client.close_llm_client()
    assert all(item.closed for item in created)
    assert llm_client._clients == {}