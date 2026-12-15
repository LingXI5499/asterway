"""X01 故障矩阵（可离线部分）：数据库中断时健康检查不误报，摘要恢复扫描失败可降级。"""

from types import SimpleNamespace

import pytest
from sqlalchemy.exc import OperationalError

from app.main import storage_readiness
from app.services import summary_service, turn_service


class _BrokenSession:
    async def __aenter__(self):
        raise OperationalError('SELECT 1', {}, Exception('db down'))

    async def __aexit__(self, *args):
        return False


class _BrokenDB:
    def session(self):
        return _BrokenSession()


@pytest.mark.asyncio
async def test_storage_readiness_reports_false_when_database_is_down() -> None:
    ready = await storage_readiness(_BrokenDB())

    assert ready == {'conversation': False, 'memory': False, 'knowledge': False, 'planning-workflow': False}


@pytest.mark.asyncio
async def test_storage_readiness_without_database_is_not_an_error() -> None:
    ready = await storage_readiness(None)

    assert set(ready.values()) == {False}


@pytest.mark.asyncio
async def test_summary_recovery_scan_failure_does_not_block_startup(monkeypatch) -> None:
    async def broken_scan(db, *, limit):
        raise OperationalError('SELECT', {}, Exception('db down'))

    monkeypatch.setattr(summary_service, 'pending_conversations', broken_scan)
    monkeypatch.setattr(turn_service, 'get_settings', lambda: SimpleNamespace(
        agent_summary_recovery_enabled=True, agent_summary_recovery_limit=10))

    assert await turn_service.recover_summaries(None, None) == 0