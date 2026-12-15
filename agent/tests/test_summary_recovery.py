"""C04：进程中断后的摘要积压可在启动时补齐，同会话调度不重复。"""

import asyncio
from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import postgresql

from app.services import summary_service, turn_service


class _Session:
    def __init__(self) -> None:
        self.statement = None

    async def execute(self, statement):
        self.statement = statement
        return []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class _DB:
    def __init__(self) -> None:
        self.session_obj = _Session()

    def session(self):
        return self.session_obj


@pytest.mark.asyncio
async def test_pending_query_filters_active_and_count_after_boundary() -> None:
    db = _DB()

    rows = await summary_service.pending_conversations(db, limit=5)

    assert rows == []
    sql = str(db.session_obj.statement.compile(dialect=postgresql.dialect()))
    assert 'summary_through_message_no' in sql
    assert 'agent.conversation.status' in sql
    assert 'ORDER BY' in sql and 'LIMIT' in sql


@pytest.mark.asyncio
async def test_recover_schedules_all_pending(monkeypatch) -> None:
    async def pending(db, *, limit):
        return [(1, 10), (2, 20)]

    scheduled = []
    monkeypatch.setattr(summary_service, 'pending_conversations', pending)
    monkeypatch.setattr(turn_service, '_schedule_summary_for', lambda db, user_id, conversation_id, slots: scheduled.append((user_id, conversation_id)))
    monkeypatch.setattr(turn_service, 'get_settings', lambda: SimpleNamespace(agent_summary_recovery_enabled=True, agent_summary_recovery_limit=10))

    count = await turn_service.recover_summaries(None, asyncio.Semaphore(1))

    assert count == 2
    assert scheduled == [(1, 10), (2, 20)]


@pytest.mark.asyncio
async def test_recover_can_be_disabled(monkeypatch) -> None:
    async def pending(db, *, limit):
        raise AssertionError('不应扫描')

    monkeypatch.setattr(summary_service, 'pending_conversations', pending)
    monkeypatch.setattr(turn_service, 'get_settings', lambda: SimpleNamespace(agent_summary_recovery_enabled=False, agent_summary_recovery_limit=10))

    assert await turn_service.recover_summaries(None, asyncio.Semaphore(1)) == 0


@pytest.mark.asyncio
async def test_same_conversation_is_not_summarized_twice(monkeypatch) -> None:
    release = asyncio.Event()
    calls = []

    async def fake_run(db, user_id, conversation_id, slots):
        calls.append((user_id, conversation_id))
        await release.wait()

    monkeypatch.setattr(summary_service, 'run_summary_for_conversation', fake_run)
    turn_service._SUMMARY_TASKS.clear()
    turn_service._PENDING_SUMMARIES.clear()

    slots = asyncio.Semaphore(1)
    turn_service._schedule_summary_for(None, 1, 2, slots)
    await asyncio.sleep(0)
    turn_service._schedule_summary_for(None, 1, 2, slots)
    await asyncio.sleep(0)

    assert calls == [(1, 2)]
    assert (1, 2) in turn_service._PENDING_SUMMARIES

    release.set()
    await asyncio.sleep(0.05)
    # 第一次完成后按等待标记补跑一次，不会无限循环。
    assert calls == [(1, 2), (1, 2)]
    turn_service._SUMMARY_TASKS.clear()
    turn_service._PENDING_SUMMARIES.clear()