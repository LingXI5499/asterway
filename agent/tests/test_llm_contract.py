"""M01：两家 provider 配置的 mock 契约测试（本地 HTTP 桩，不访问外网）。"""

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from openai import AuthenticationError, InternalServerError, RateLimitError
from pydantic import SecretStr

from app.llm import client as llm_client
from app.llm import providers
from app.llm.chat_service import model_options
from app.llm.errors import classify_model_error

PROVIDERS = ('qwen', 'glm')
REQUESTS = []
REQUESTS_LOCK = threading.Lock()


class _Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.0'

    def log_message(self, fmt, *args):  # 安静：测试不打印访问日志
        return

    def _send_json(self, status, payload, headers=None):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            return

    def do_POST(self):
        length = int(self.headers.get('Content-Length', '0'))
        body = json.loads(self.rfile.read(length) or b'{}')
        provider = self.path.strip('/').split('/')[0]
        with REQUESTS_LOCK:
            REQUESTS.append({
                'provider': provider,
                'path': self.path,
                'authorization': self.headers.get('Authorization'),
                'body': body,
            })
        content = ''
        for message in body.get('messages', []):
            if message.get('role') == 'user':
                content = str(message.get('content', ''))
        model = body.get('model', '')

        if 'AUTH_FAIL' in content:
            return self._send_json(401, {'error': {'message': 'bad key', 'type': 'invalid_request_error'}})
        if 'RATE_LIMIT' in content:
            return self._send_json(429, {'error': {'message': 'slow down', 'type': 'rate_limit'}}, {'Retry-After': '3'})
        if 'SERVER_500' in content:
            return self._send_json(500, {'error': {'message': 'boom', 'type': 'server_error'}})
        if 'SLOW' in content:
            time.sleep(1.2)
            return self._send_json(500, {'error': {'message': 'late'}})

        if body.get('stream'):
            return self._stream(content, model)

        if body.get('tools') and 'USE_TOOL' in content:
            return self._send_json(200, {
                'id': 'cmpl-tool', 'object': 'chat.completion', 'created': 1, 'model': model,
                'choices': [{
                    'index': 0, 'finish_reason': 'tool_calls',
                    'message': {
                        'role': 'assistant', 'content': None,
                        'tool_calls': [{
                            'id': 'call_1', 'type': 'function',
                            'function': {'name': 'create_goal', 'arguments': '{"title":"运行测试"}'},
                        }],
                    },
                }],
                'usage': {'prompt_tokens': 11, 'completion_tokens': 7, 'total_tokens': 18},
            })

        reply = '{"intent":"create_goal","confidence":0.9}' if body.get('response_format') else 'pong'
        return self._send_json(200, {
            'id': 'cmpl-1', 'object': 'chat.completion', 'created': 1, 'model': model,
            'choices': [{'index': 0, 'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': reply}}],
            'usage': {'prompt_tokens': 5, 'completion_tokens': 3, 'total_tokens': 8},
        })

    def _stream(self, content, model):
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Cache-Control', 'no-cache')
        self.end_headers()

        def emit(payload):
            try:
                self.wfile.write(f'data: {json.dumps(payload)}\n\n'.encode())
                self.wfile.flush()
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                return False
            return True

        def chunk(delta, finish=None):
            return {
                'id': 'cmpl-stream', 'object': 'chat.completion.chunk', 'created': 1, 'model': model,
                'choices': [{'index': 0, 'delta': delta, 'finish_reason': finish}],
            }

        if not emit(chunk({'role': 'assistant', 'content': '你'})):
            return
        if 'CANCEL' in content:
            time.sleep(1.0)
            emit(chunk({'content': '后'}))
            return
        if not emit(chunk({'content': '好'})):
            return
        emit(chunk({}, 'stop'))
        emit({'id': 'cmpl-stream', 'object': 'chat.completion.chunk', 'created': 1, 'model': model,
              'choices': [], 'usage': {'prompt_tokens': 5, 'completion_tokens': 2, 'total_tokens': 7}})
        try:
            self.wfile.write(b'data: [DONE]\n\n')
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            return


@pytest.fixture(scope='module')
def stub_server():
    server = ThreadingHTTPServer(('127.0.0.1', 0), _Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()


@pytest.fixture
def configured(monkeypatch, stub_server):
    REQUESTS.clear()
    monkeypatch.setenv('NO_PROXY', '127.0.0.1,localhost')
    monkeypatch.setenv('no_proxy', '127.0.0.1,localhost')
    port = stub_server.server_address[1]
    extra = json.dumps([
        {'name': 'qwen', 'base_url': f'http://127.0.0.1:{port}/qwen/v1', 'api_key': 'qwen-secret', 'model': 'qwen-plus', 'timeout': 0.3, 'max_output_tokens': 1024},
        {'name': 'glm', 'base_url': f'http://127.0.0.1:{port}/glm/v1', 'api_key': 'glm-secret', 'model': 'glm-4-air', 'timeout': 0.3, 'capabilities': ['stream', 'tools']},
    ])
    monkeypatch.setattr(providers, 'get_settings', lambda: type('S', (), {
        'llm_base_url': 'https://api.deepseek.com', 'llm_api_key': SecretStr('default-secret'),
        'llm_model': 'deepseek-chat', 'llm_timeout_seconds': 30.0, 'llm_max_output_tokens': 2048,
        'llm_extra_providers': extra, 'llm_task_providers': json.dumps({'planning': 'qwen'}),
        'llm_provider': 'deepseek', 'llm_context_window': 64000, 'llm_max_concurrency': 4,
    })())
    llm_client._clients.clear()
    yield {'qwen': 'qwen-plus', 'glm': 'glm-4-air'}
    asyncio.run(llm_client.close_llm_client())


@pytest.mark.asyncio
@pytest.mark.parametrize('provider', PROVIDERS)
async def test_streaming_and_usage_contract(configured, provider):
    client = llm_client.get_llm_client(provider)
    upstream = await client.chat.completions.create(
        model=configured[provider],
        messages=[{'role': 'user', 'content': 'hello'}],
        stream=True,
        stream_options={'include_usage': True},
    )
    text, usage, finish = '', None, None
    async for chunk in upstream:
        if chunk.usage is not None:
            usage = chunk.usage
        if chunk.choices:
            finish = chunk.choices[0].finish_reason or finish
            text += chunk.choices[0].delta.content or ''
    await upstream.close()

    assert text == '你好'
    assert finish == 'stop'
    assert usage is not None and usage.total_tokens == 7
    request = next(item for item in REQUESTS if item['provider'] == provider)
    assert request['authorization'] == f'Bearer {provider}-secret'
    assert request['body']['model'] == configured[provider]


@pytest.mark.asyncio
@pytest.mark.parametrize('provider', PROVIDERS)
async def test_tool_call_contract(configured, provider):
    client = llm_client.get_llm_client(provider)
    completion = await client.chat.completions.create(
        model=configured[provider],
        messages=[{'role': 'user', 'content': 'USE_TOOL 创建目标'}],
        tools=[{'type': 'function', 'function': {'name': 'create_goal', 'parameters': {'type': 'object'}}}],
        tool_choice='auto',
    )
    call = completion.choices[0].message.tool_calls[0]
    assert completion.choices[0].finish_reason == 'tool_calls'
    assert call.function.name == 'create_goal'
    assert json.loads(call.function.arguments) == {'title': '运行测试'}
    assert completion.usage.total_tokens == 18


@pytest.mark.asyncio
async def test_json_planning_contract_and_task_routing(configured):
    options = model_options([{'role': 'user', 'content': '规划'}], task='planning')
    assert options['model'] == 'qwen-plus'  # 任务映射命中 qwen
    client = llm_client.get_task_client('planning')
    completion = await client.chat.completions.create(**options, response_format={'type': 'json_object'})
    assert json.loads(completion.choices[0].message.content) == {'intent': 'create_goal', 'confidence': 0.9}
    request = REQUESTS[-1]
    assert request['provider'] == 'qwen'
    assert request['body']['response_format'] == {'type': 'json_object'}
    # 未映射的任务仍走 default；default 是 deepseek 时才附带 thinking 关闭参数
    chat_options = model_options([{'role': 'user', 'content': 'hi'}])
    assert chat_options['model'] == 'deepseek-chat'
    assert chat_options['extra_body'] == {'thinking': {'type': 'disabled'}}


def test_planning_capability_rejected_when_provider_lacks_json(configured):
    from app.llm.providers import require_capability

    assert require_capability('planning', 'json').name == 'qwen'
    # glm 未声明 json 能力：假设任务映射到 glm 时必须明确拒绝
    specs = providers.load_specs()
    assert not specs['glm'].supports('json')
    assert specs['qwen'].supports('json') and specs['qwen'].supports('tools')


@pytest.mark.asyncio
@pytest.mark.parametrize('provider', PROVIDERS)
async def test_auth_429_5xx_are_classified_without_retry(configured, provider):
    client = llm_client.get_llm_client(provider)
    cases = [
        ('AUTH_FAIL', AuthenticationError, 'LLM_AUTH_FAILED', 502),
        ('RATE_LIMIT', RateLimitError, 'LLM_RATE_LIMIT', 429),
        ('SERVER_500', InternalServerError, 'LLM_UPSTREAM_ERROR', 502),
    ]
    for marker, error_type, code, status in cases:
        before = len([item for item in REQUESTS if item['provider'] == provider])
        with pytest.raises(error_type) as caught:
            await client.chat.completions.create(model=configured[provider], messages=[{'role': 'user', 'content': marker}])
        failure = classify_model_error(caught.value)
        assert (failure.code, failure.status_code) == (code, status)
        after = len([item for item in REQUESTS if item['provider'] == provider])
        assert after - before == 1  # 不自动重试
        if marker == 'RATE_LIMIT':
            assert caught.value.response.headers.get('retry-after') == '3'


@pytest.mark.asyncio
async def test_timeout_maps_to_agent_timeout(configured):
    client = llm_client.get_llm_client('qwen')
    with pytest.raises(Exception) as caught:
        await client.chat.completions.create(model='qwen-plus', messages=[{'role': 'user', 'content': 'SLOW'}])
    failure = classify_model_error(caught.value)
    assert (failure.code, failure.status_code) == ('AGENT_TIMEOUT', 504)


@pytest.mark.asyncio
async def test_cancel_mid_stream_leaves_client_usable(configured):
    client = llm_client.get_llm_client('glm')
    loop = asyncio.get_running_loop()
    first_chunk: asyncio.Future[str] = loop.create_future()

    async def consume():
        upstream = await client.chat.completions.create(
            model='glm-4-air', messages=[{'role': 'user', 'content': 'CANCEL'}], stream=True,
        )
        async for chunk in upstream:
            if chunk.choices and chunk.choices[0].delta.content and not first_chunk.done():
                first_chunk.set_result(chunk.choices[0].delta.content)
                await asyncio.sleep(30)  # 模拟消费者挂起，等待外部取消

    task = asyncio.create_task(consume())
    first = await asyncio.wait_for(first_chunk, 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert first == '你'

    follow_up = await client.chat.completions.create(
        model='glm-4-air', messages=[{'role': 'user', 'content': 'hello'}],
    )
    assert follow_up.choices[0].message.content == 'pong'