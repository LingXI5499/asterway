"""M02：同一请求内记忆与知识检索共享查询向量，只调用一次向量接口。"""

import pytest

from app.core.errors import AgentError
from app.services import embedding_service


@pytest.mark.asyncio
async def test_embed_query_cached_within_request_scope(monkeypatch) -> None:
    calls = {'count': 0}

    async def fake_embed_texts(texts):
        calls['count'] += 1
        return [[0.1, 0.2] for _ in texts]

    monkeypatch.setattr(embedding_service, 'embed_texts', fake_embed_texts)

    with embedding_service.embedding_request_scope():
        first = await embedding_service.embed_query('同一句查询')
        second = await embedding_service.embed_query('同一句查询')

    assert first is second
    assert calls['count'] == 1


@pytest.mark.asyncio
async def test_cache_is_not_shared_across_requests(monkeypatch) -> None:
    calls = {'count': 0}

    async def fake_embed_texts(texts):
        calls['count'] += 1
        return [[0.1, 0.2] for _ in texts]

    monkeypatch.setattr(embedding_service, 'embed_texts', fake_embed_texts)

    with embedding_service.embedding_request_scope():
        await embedding_service.embed_query('同一句查询')
    with embedding_service.embedding_request_scope():
        await embedding_service.embed_query('同一句查询')

    assert calls['count'] == 2


@pytest.mark.asyncio
async def test_failed_embedding_is_cached_within_request(monkeypatch) -> None:
    calls = {'count': 0}

    async def fake_embed_texts(texts):
        calls['count'] += 1
        raise AgentError(503, 'EMBEDDING_NOT_CONFIGURED', '向量服务尚未配置')

    monkeypatch.setattr(embedding_service, 'embed_texts', fake_embed_texts)

    with embedding_service.embedding_request_scope():
        for _ in range(2):
            with pytest.raises(AgentError):
                await embedding_service.embed_query('同一句查询')

    assert calls['count'] == 1