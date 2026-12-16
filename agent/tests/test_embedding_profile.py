"""R03：向量空间 profile 标识、登记校验与未登记时的降级行为。"""

from types import SimpleNamespace

import pytest
from sqlalchemy.exc import OperationalError

from app.core.errors import AgentError
from app.services import embedding_profile as profile_module
from app.services import knowledge_service, memory_service
from app.services.embedding_profile import (
    EmbeddingProfile,
    current_profile,
    ensure_profile_registered,
)


class _SessionCM:
    async def __aenter__(self):
        return object()

    async def __aexit__(self, *exc):
        return False


class _Db:
    def session(self):
        return _SessionCM()


def _settings(**overrides):
    values = {
        'embedding_provider': 'DASHSCOPE',
        'embedding_model': 'text-embedding-v4',
        'embedding_dimension': 1024,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_default_profile_code_matches_registered_row(monkeypatch) -> None:
    monkeypatch.setattr(profile_module, 'get_settings', lambda: _settings())

    profile = current_profile()

    assert profile.code == 'dashscope:text-embedding-v4:1024'
    assert (profile.provider, profile.model, profile.dimension) == ('DASHSCOPE', 'text-embedding-v4', 1024)


def test_same_model_and_dimension_with_different_provider_is_a_different_profile(monkeypatch) -> None:
    monkeypatch.setattr(profile_module, 'get_settings', lambda: _settings())
    baseline = current_profile()
    monkeypatch.setattr(profile_module, 'get_settings', lambda: _settings(embedding_provider='OPENAI'))
    other = current_profile()

    assert (other.model, other.dimension) == (baseline.model, baseline.dimension)
    assert other.code != baseline.code


def test_provider_defaults_when_missing_or_blank(monkeypatch) -> None:
    monkeypatch.setattr(profile_module, 'get_settings', lambda: _settings(embedding_provider='  '))

    assert current_profile().code == 'dashscope:text-embedding-v4:1024'


class _Result:
    def __init__(self, row):
        self._row = row

    def first(self):
        return self._row


class _Session:
    def __init__(self, row=None, error=None):
        self.row = row
        self.error = error
        self.calls = []

    async def execute(self, statement, params):
        self.calls.append((str(statement), params))
        if self.error is not None:
            raise self.error
        return _Result(self.row)


@pytest.mark.asyncio
async def test_ensure_profile_registered_passes_for_registered_profile() -> None:
    session = _Session(row=(1,))
    await ensure_profile_registered(session, EmbeddingProfile('DASHSCOPE', 'text-embedding-v4', 1024))
    assert session.calls[0][1] == {'provider': 'DASHSCOPE', 'model': 'text-embedding-v4', 'dimension': 1024}


@pytest.mark.asyncio
async def test_ensure_profile_registered_rejects_unregistered_and_sql_failure() -> None:
    profile = EmbeddingProfile('OPENAI', 'text-embedding-v4', 1024)
    with pytest.raises(AgentError) as missing:
        await ensure_profile_registered(_Session(row=None), profile)
    assert (missing.value.code, missing.value.status_code) == ('EMBEDDING_PROFILE_UNREGISTERED', 409)

    error = OperationalError('SELECT 1', {}, Exception('no table'))
    with pytest.raises(AgentError) as failed:
        await ensure_profile_registered(_Session(error=error), profile)
    assert failed.value.code == 'EMBEDDING_PROFILE_UNREGISTERED'


@pytest.mark.asyncio
async def test_memory_context_degrades_to_keyword_when_profile_unregistered(monkeypatch) -> None:
    rows = [
        SimpleNamespace(id=1, kind='FACT', content='项目使用 PostgreSQL 17 作为主数据库'),
        SimpleNamespace(id=2, kind='FACT', content='用户喜欢喝美式咖啡'),
    ]

    async def confirmed_for_context(session, user_id, limit):
        return rows

    async def fake_embed(text):
        return [0.1, 0.2]

    async def unregistered(session, profile):
        raise profile_module.profile_unregistered()

    monkeypatch.setattr(memory_service.repo, 'confirmed_for_context', confirmed_for_context)
    monkeypatch.setattr('app.services.embedding_service.embed_query', fake_embed)
    monkeypatch.setattr(profile_module, 'ensure_profile_registered', unregistered)

    metadata: dict = {}
    block = await memory_service.context_block(_Db(), 1, query='项目用什么数据库', metadata=metadata)

    assert metadata['memoryRetrieval'] == 'DEGRADED'
    assert 'PostgreSQL' in (block or '')
    assert '美式咖啡' not in (block or '')


@pytest.mark.asyncio
async def test_knowledge_search_marks_vector_failure_and_uses_keyword(monkeypatch) -> None:
    chunk = SimpleNamespace(id=7, content='数据库配置说明')

    async def fake_embed(text):
        return [0.1, 0.2]

    async def unregistered(session, profile):
        raise profile_module.profile_unregistered()

    async def keyword_chunks(session, user_id, terms, limit, knowledge_base_ids):
        return [chunk]

    monkeypatch.setattr(knowledge_service, 'embed_query', fake_embed)
    monkeypatch.setattr(profile_module, 'ensure_profile_registered', unregistered)
    monkeypatch.setattr(knowledge_service.repo, 'keyword_chunks', keyword_chunks)

    rows, vector_failed = await knowledge_service.search_chunks_ranked(_Db(), 1, '数据库配置', 5, [10])

    assert vector_failed is True
    assert [(row.id, score) for row, score in rows] == [(7, 0.0)]