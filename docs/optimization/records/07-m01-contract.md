# 记录 07：M01 任务路由、能力校验与双 provider mock 契约测试

- 日期：2026-12-15
- 分支：`feature/v2.2-optimization`
- 范围：M01 收尾（不含真实厂商冒烟与按会话固定模型）

## 问题复现

完成注册表后，摘要、规划、复盘、记忆抽取仍固定调用无参 `get_llm_client()` 与 `settings.llm_model`，`AGENT_LLM_TASK_PROVIDERS` 不生效；也没有对模型能力（JSON、工具）做校验。

## 代码修改

1. `app/llm/providers.py`
   - `ProviderSpec` 增加 `context_window`、`max_concurrency`、`capabilities`（默认 stream/tools/json）；
   - `spec_for_task(task)`、`require_capability(task, capability)`：能力不满足抛 `AgentError(422, LLM_CAPABILITY_UNSUPPORTED)`，不静默替换模型。
2. `app/core/config.py` 新增 `llm_context_window`、`llm_max_concurrency`。
3. `app/llm/client.py` 新增 `get_task_client(task)`，按任务路由到对应提供方客户端。
4. `app/llm/chat_service.py`
   - `model_options(messages, task="chat")` 使用任务提供方的模型 ID 与输出上限；仅默认提供方且 `llm_provider=deepseek` 时附带 `thinking` 关闭参数，不假定其他厂商支持；
   - `ensure_model_configured()` 按当前任务提供方检查密钥。
5. 调用点切换：`summary_service`（summary）、`planning_service`（planning，并校验 json 能力、输出上限取 `min(max_tokens, spec.max_output_tokens)`）、`review_service`（review）、`memory_extraction_service`（memory_extraction）；`turn_service` 对话链路保持默认，兼容现有测试与旧配置。

## 测试

`agent/tests/test_llm_contract.py` 10 项（本地 HTTP 桩，两个 provider 配置 `qwen`/`glm`，不访问外网）：

- 流式与 usage：delta 拼接、finish_reason、usage.total_tokens、请求头密钥与 base_url 隔离；
- 工具调用：返回 `tool_calls` 与 JSON 参数；
- JSON 规划：`response_format=json_object` + 任务映射到 qwen；未映射任务走 default 且附带 deepseek 参数；glm 未声明 json 能力；
- 认证失败 401、429（含 Retry-After）、500：均只请求一次，不自动重试，错误码分别为 `LLM_AUTH_FAILED`、`LLM_RATE_LIMIT`、`LLM_UPSTREAM_ERROR`；
- 超时：`AGENT_TIMEOUT`/504；
- 取消：流中途取消后客户端仍可继续请求。

## 回归

- `ruff check app tests` 通过；`pytest -q` **105 passed / 10 skipped**（M01 新增 4 + 10 项）。
- Java、前端未改。

## 未完成（BLOCKED）

- 真实双厂商冒烟：缺第二家真实密钥与预算，未执行。
- 按会话固定模型：需要在 `conversation` 增加模型字段，属 schema 变更；分支本地固定为配置模型。
- 上游 `Retry-After` 目前保留在异常响应头中，未做自动退避重试（规范只允许无副作用阶段有限重试，当前无重试策略）。