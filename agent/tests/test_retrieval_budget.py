"""R04：片段预算不足时应继续尝试短候选或安全截断，引用必须与实际注入内容一致。"""

import pytest

from app.services import retrieval_service
from app.services.retrieval_service import RetrievalOutcome, RetrievalStatus, RetrievedChunk


def _chunk(chunk_id: int, content: str) -> RetrievedChunk:
    return RetrievedChunk(document_id=1, revision_id=1, chunk_id=chunk_id, page_number=None,
                          heading=None, title='测试文档', chunk_no=chunk_id, content=content, score=1.0,
                          knowledge_base_id=1, knowledge_base_name='默认库')


@pytest.fixture
def fake_outcome(monkeypatch):
    def install(chunks):
        async def fake_retrieve(db, user_id, query, knowledge_base_ids=None):
            return RetrievalOutcome(RetrievalStatus.HIT, tuple(chunks))

        monkeypatch.setattr(retrieval_service, 'retrieve_outcome', fake_retrieve)
    return install


@pytest.mark.asyncio
async def test_oversized_first_chunk_does_not_block_shorter_candidate(fake_outcome) -> None:
    fake_outcome([_chunk(1, 'A' * 400), _chunk(2, '短片段证据')])
    metadata: dict = {}

    outcome = await retrieval_service.context_outcome(None, 1, '问题', max_chars=220, metadata=metadata)

    assert outcome.block is not None
    assert '短片段证据' in outcome.block
    assert 'A' * 100 not in outcome.block
    assert [item['chunkId'] for item in metadata['citations']] == ['2']
    assert metadata['citations'][0]['label'] == '资料1'


@pytest.mark.asyncio
async def test_all_oversized_falls_back_to_safe_truncation(fake_outcome) -> None:
    fake_outcome([_chunk(1, 'B' * 600)])
    metadata: dict = {}

    outcome = await retrieval_service.context_outcome(None, 1, '问题', max_chars=200, metadata=metadata)

    assert outcome.detail == 'truncated'
    assert outcome.block is not None and outcome.block.endswith(retrieval_service.TRUNCATION_MARK)
    citation = metadata['citations'][0]
    assert citation['truncated'] is True
    body = outcome.block.split('\n', 1)[1]
    assert citation['excerpt'].startswith(body[:40])


@pytest.mark.asyncio
async def test_budget_too_small_reports_budget_exceeded(fake_outcome) -> None:
    fake_outcome([_chunk(1, 'C' * 600)])

    outcome = await retrieval_service.context_outcome(None, 1, '问题', max_chars=50)

    assert outcome.block is None
    assert outcome.detail == 'budget_exceeded'


@pytest.mark.asyncio
async def test_labels_stay_contiguous_after_skipping(fake_outcome) -> None:
    fake_outcome([_chunk(1, 'D' * 400), _chunk(2, '第二条'), _chunk(3, '第三条')])
    metadata: dict = {}

    outcome = await retrieval_service.context_outcome(None, 1, '问题', max_chars=260, metadata=metadata)

    assert outcome.block is not None
    assert '[资料1' in outcome.block and '[资料2' in outcome.block
    assert '[资料3' not in outcome.block
    assert [item['label'] for item in metadata['citations']] == ['资料1', '资料2']