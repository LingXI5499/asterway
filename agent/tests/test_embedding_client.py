"""M03：向量请求复用进程级 HTTP 客户端，并在关闭时释放连接池。"""

from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from app.services import embedding_service


@pytest.mark.asyncio
async def test_shared_client_is_reused_and_closed() -> None:
    await embedding_service.close_embedding_client()

    first = await embedding_service._shared_http_client()
    second = await embedding_service._shared_http_client()
    assert first is second

    await embedding_service.close_embedding_client()
    assert first.is_closed

    third = await embedding_service._shared_http_client()
    assert third is not first
    await embedding_service.close_embedding_client()


@pytest.mark.asyncio
async def test_embedding_call_uses_shared_client(monkeypatch) -> None:
    settings = SimpleNamespace(
        embedding_api_key=SecretStr('test-key'),
        embedding_base_url='http://embedding.local/v1',
        embedding_model='test-model',
        embedding_dimension=2,
        embedding_timeout_seconds=3,
    )
    monkeypatch.setattr(embedding_service, 'get_settings', lambda: settings)

    calls = {'post': 0}

    class _Response:
        status_code = 200

        @staticmethod
        def json():
            return {'data': [{'index': 0, 'embedding': [0.5, 0.5]}]}

    class _Client:
        async def post(self, url, headers=None, json=None):
            calls['post'] += 1
            assert url.endswith('/embeddings')
            assert headers['Authorization'] == 'Bearer test-key'
            return _Response()

    async def _fake_shared():
        return _Client()

    monkeypatch.setattr(embedding_service, '_shared_http_client', _fake_shared)

    vectors = await embedding_service._embed_texts(['你好'])

    assert calls['post'] == 1
    assert vectors == [[0.5, 0.5]]