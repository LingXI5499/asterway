"""R01：检索状态必须区分未选库、命中、无匹配、降级与故障。"""

from types import SimpleNamespace

import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.services import context_service, knowledge_service
from app.services import retrieval_service as retrieval


class FakeSession:
    def __init__(self, rows=(), error=None):
        self._rows = rows
        self._error = error

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False

    async def execute(self, statement):
        if self._error is not None:
            raise self._error
        return self._rows


class FakeDB:
    def __init__(self, session):
        self._session = session

    def session(self):
        return self._session


def chunk(document_id=1, chunk_id=11, content='语法说明'):
    return SimpleNamespace(
        document_id=document_id,
        revision_id=2,
        id=chunk_id,
        page_number=1,
        heading='第一章',
        chunk_no=0,
        content=content,
    )


def document_rows(document_id=1):
    return [(SimpleNamespace(id=document_id, title='语法文档', knowledge_base_id=9), '英语库')]


@pytest.mark.asyncio
async def test_not_selected_when_no_knowledge_base():
    outcome = await retrieval.retrieve_outcome(FakeDB(FakeSession()), 1, '语法', None)
    assert outcome.status is retrieval.RetrievalStatus.NOT_SELECTED
    assert outcome.has_evidence is False


@pytest.mark.asyncio
async def test_no_match_when_search_returns_empty(monkeypatch):
    async def empty_search(*args, **kwargs):
        return [], False

    monkeypatch.setattr(knowledge_service, 'search_chunks_ranked', empty_search)
    outcome = await retrieval.retrieve_outcome(FakeDB(FakeSession()), 1, '语法', [9])
    assert outcome.status is retrieval.RetrievalStatus.NO_MATCH
    assert outcome.has_evidence is False


@pytest.mark.asyncio
async def test_degraded_when_vector_fails_but_keyword_hits(monkeypatch):
    async def degraded_search(*args, **kwargs):
        return [(chunk(), 0.0)], True

    monkeypatch.setattr(knowledge_service, 'search_chunks_ranked', degraded_search)
    outcome = await retrieval.retrieve_outcome(FakeDB(FakeSession(document_rows())), 1, '语法', [9])
    assert outcome.status is retrieval.RetrievalStatus.DEGRADED
    assert outcome.detail == 'vector_failed_keyword_hit'
    assert outcome.has_evidence is True


@pytest.mark.asyncio
async def test_error_when_search_raises(monkeypatch):
    async def broken_search(*args, **kwargs):
        raise SQLAlchemyError('database down')

    monkeypatch.setattr(knowledge_service, 'search_chunks_ranked', broken_search)
    outcome = await retrieval.retrieve_outcome(FakeDB(FakeSession()), 1, '语法', [9])
    assert outcome.status is retrieval.RetrievalStatus.ERROR
    assert outcome.detail == 'search_failed'
    assert outcome.has_evidence is False


@pytest.mark.asyncio
async def test_error_when_document_lookup_raises(monkeypatch):
    async def ok_search(*args, **kwargs):
        return [(chunk(), 0.9)], False

    monkeypatch.setattr(knowledge_service, 'search_chunks_ranked', ok_search)
    db = FakeDB(FakeSession(error=SQLAlchemyError('lookup failed')))
    outcome = await retrieval.retrieve_outcome(db, 1, '语法', [9])
    assert outcome.status is retrieval.RetrievalStatus.ERROR
    assert outcome.detail == 'document_lookup_failed'


@pytest.mark.asyncio
async def test_hit_builds_block_and_records_metadata(monkeypatch):
    async def ok_search(*args, **kwargs):
        return [(chunk(), 0.9)], False

    monkeypatch.setattr(knowledge_service, 'search_chunks_ranked', ok_search)
    metadata: dict = {}
    outcome = await retrieval.context_outcome(
        FakeDB(FakeSession(document_rows())), 1, '语法', metadata=metadata, knowledge_base_ids=[9]
    )
    assert outcome.status is retrieval.RetrievalStatus.HIT
    assert outcome.block is not None and '语法说明' in outcome.block
    assert metadata['citations'][0]['documentId'] == '1'


@pytest.mark.asyncio
async def test_budget_exceeded_is_reported_not_silent(monkeypatch):
    async def ok_search(*args, **kwargs):
        return [(chunk(content='很长的内容' * 50), 0.9)], False

    monkeypatch.setattr(knowledge_service, 'search_chunks_ranked', ok_search)
    outcome = await retrieval.context_outcome(
        FakeDB(FakeSession(document_rows())), 1, '语法', max_chars=10, knowledge_base_ids=[9]
    )
    assert outcome.block is None
    assert outcome.detail == 'budget_exceeded'
    assert outcome.has_evidence is True


@pytest.mark.asyncio
async def test_context_service_keeps_conversation_with_retrieval_error(monkeypatch):
    async def no_history(*args, **kwargs):
        return []

    async def no_memory(*args, **kwargs):
        return None

    async def failed_retrieval(*args, **kwargs):
        return retrieval.RetrievalOutcome(retrieval.RetrievalStatus.ERROR, detail='search_failed')

    monkeypatch.setattr(context_service.message_repository, 'history_turns', no_history)
    monkeypatch.setattr(context_service.memory_service, 'context_block', no_memory)
    monkeypatch.setattr(context_service.retrieval_service, 'context_outcome', failed_retrieval)

    metadata: dict = {}
    messages = await context_service.build_model_messages(
        FakeDB(FakeSession()),
        user_id=1,
        conversation_id=2,
        summary_through_message_no=0,
        context_summary='',
        before_message_no=10,
        question='我的语法笔记里有什么？',
        metadata=metadata,
        knowledge_base_ids=[9],
    )
    assert messages[-1]['content'] == '我的语法笔记里有什么？'
    assert metadata['retrieval'] == {
        'status': 'ERROR',
        'detail': 'search_failed',
        'chunks': 0,
        'cited': False,
    }
    assert any('知识库检索暂时不可用' in item['content'] for item in messages)
    assert not any(item['content'].startswith('【知识库检索资料') for item in messages)