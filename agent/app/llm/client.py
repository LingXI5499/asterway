# 创建和复用模型客户端连接，不把真实密钥写进源文件。

# 从 types 引入 可以按属性名读取的简单对象（SimpleNamespace）。
from types import SimpleNamespace

# 从 openai 引入 兼容模型接口的异步客户端（AsyncOpenAI）。
from openai import AsyncOpenAI

# 从 app.core.errors 引入 带状态码和可读提示的 Agent 异常（AgentError）。
from app.core.errors import AgentError

# 从 app.llm.providers 引入 读取提供方注册表（load_specs）、按任务路由（provider_for_task）。
from app.llm.providers import load_specs, provider_for_task

# 从 app.services.observation_service 引入 ObservedCompletions。
from app.services.observation_service import ObservedCompletions

# 按提供方缓存客户端：不同 base_url/密钥互不混用。
_clients: dict[str, tuple[AsyncOpenAI, SimpleNamespace]] = {}


# 函数 get_llm_client：按提供方返回复用的模型客户端，默认保持旧行为。
def get_llm_client(provider: str = 'default'):
    spec = load_specs().get(provider)
    if spec is None:
        raise AgentError(422, 'LLM_PROVIDER_UNKNOWN', '模型提供方未配置')
    cached = _clients.get(provider)
    if cached is None:
        client = AsyncOpenAI(
            api_key=spec.api_key.get_secret_value(),
            base_url=spec.base_url,
            timeout=spec.timeout,
            max_retries=0,
        )
        cached = (client, SimpleNamespace(chat=SimpleNamespace(completions=ObservedCompletions(client.chat.completions))))
        _clients[provider] = cached
    return cached[1]


# 函数 get_task_client：按任务路由到对应提供方客户端；未配置映射时与默认一致。
def get_task_client(task: str):
    return get_llm_client(provider_for_task(task))


# 异步函数 close_llm_client：调用 close_llm_client 完成关闭所有模型客户端。
async def close_llm_client() -> None:
    for client, _ in list(_clients.values()):
        await client.close()
    _clients.clear()