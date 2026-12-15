"""C03：上下文预算按保守 Token 估算分配，长工具结果与超长提问不会造成可避免的溢出。"""

from types import SimpleNamespace

import pytest

from app.core.errors import AgentError
from app.services import context_service
from app.services.token_budget import estimate_message_tokens, estimate_tokens


class _Session:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class _DB:
    def session(self):
        return _Session()


def _settings(**overrides):
    values = {
        'agent_context_recent_messages': 20,
        'agent_context_max_chars': 24000,
        'agent_memory_context_max_chars': 2000,
        'agent_memory_context_limit': 40,
        'agent_retrieval_max_chars': 6000,
        'agent_context_max_tokens': 20000,
        'agent_context_output_reserve_tokens': 200,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_estimator_counts_chinese_and_ascii_conservatively() -> None:
    assert 280 <= estimate_tokens('中' * 300) <= 320
    assert 90 <= estimate_tokens('a' * 300) <= 120
    assert estimate_tokens('') == 0
    payload = {'role': 'tool', 'content': '{"items": [' + ','.join(['1'] * 1000) + ']}'}
    assert estimate_message_tokens(payload) < 2000


@pytest.mark.asyncio
async def test_long_groups_are_dropped_with_notice(monkeypatch) -> None:
    monkeypatch.setattr(context_service, 'get_settings', lambda: _settings(agent_context_max_tokens=5000, agent_context_output_reserve_tokens=500))

    async def history(*args, **kwargs):
        return [object() for _ in range(5)]

    async def no_memory(*args, **kwargs):
        return None

    monkeypatch.setattr(context_service.message_repository, 'history_turns', history)
    monkeypatch.setattr(context_service.memory_service, 'context_block', no_memory)
    monkeypatch.setattr(context_service, 'messages_for_turn', lambda turn: [{'role': 'user', 'content': '历' * 3000}])

    messages = await context_service.build_model_messages(
        _DB(), user_id=1, conversation_id=2, summary_through_message_no=0,
        context_summary='', before_message_no=10, question='继续',
    )

    assert not any(item['content'] == '历' * 3000 for item in messages)
    assert any('部分较早轮次因预算未加载' in item['content'] for item in messages)
    assert messages[-1]['content'] == '继续'


@pytest.mark.asyncio
async def test_small_groups_still_fit(monkeypatch) -> None:
    monkeypatch.setattr(context_service, 'get_settings', lambda: _settings())

    async def history(*args, **kwargs):
        return [object() for _ in range(3)]

    async def no_memory(*args, **kwargs):
        return None

    monkeypatch.setattr(context_service.message_repository, 'history_turns', history)
    monkeypatch.setattr(context_service.memory_service, 'context_block', no_memory)
    monkeypatch.setattr(context_service, 'messages_for_turn', lambda turn: [{'role': 'user', 'content': '短消息'}])

    messages = await context_service.build_model_messages(
        _DB(), user_id=1, conversation_id=2, summary_through_message_no=0,
        context_summary='', before_message_no=10, question='继续',
    )

    assert sum(1 for item in messages if item['content'] == '短消息') == 3
    assert not any('部分较早轮次因预算未加载' in item['content'] for item in messages)


@pytest.mark.asyncio
async def test_oversized_question_raises_budget_error(monkeypatch) -> None:
    monkeypatch.setattr(context_service, 'get_settings', lambda: _settings(agent_context_max_tokens=500, agent_context_output_reserve_tokens=200))

    async def history(*args, **kwargs):
        return []

    async def no_memory(*args, **kwargs):
        return None

    monkeypatch.setattr(context_service.message_repository, 'history_turns', history)
    monkeypatch.setattr(context_service.memory_service, 'context_block', no_memory)

    with pytest.raises(AgentError) as error:
        await context_service.build_model_messages(
            _DB(), user_id=1, conversation_id=2, summary_through_message_no=0,
            context_summary='', before_message_no=10, question='问' * 2000,
        )

    assert error.value.code == 'CONTEXT_BUDGET_EXCEEDED'