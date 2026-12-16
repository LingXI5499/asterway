# 记录 09：R03 向量空间 profile 只读校验与未登记降级

- 日期：2026-12-15
- 分支：`feature/v2.2-optimization`
- 范围：R03（不涉及 schema 变更与索引重建的部分）

## 问题复现

1. `knowledge_service.search_chunks_ranked` 过滤条件硬编码 `embedding_dimension == 1024`，并用 `settings.embedding_model` 匹配向量模型；没有使用 `agent.embedding_profile` 的 provider 维度。
2. `memory_service.context_block` 的向量检索只按 `embedding_model` 过滤，**未过滤 dimension**；若同一模型名切换维度（当前配置限制为 1024），记忆检索可能混用不同维度向量。
3. 旧向量只记录 model+dimension，没有 provider 信息；如果配置换成另一家 provider 但模型名与维度相同，现有过滤条件无法识别，存在混用风险。

## 代码修改（不修改数据库结构）

1. 新增 `agent/app/services/embedding_profile.py`
   - `EmbeddingProfile(provider, model, dimension)` 与 `code = lower(provider):model:dimension`（模型名已含版本，如 `text-embedding-v4`，默认 code 为 `dashscope:text-embedding-v4:1024`，与 `agent.embedding_profile` 现有记录一致）；
   - `current_profile()` 从配置读取，新增配置 `embedding_provider`（默认 `DASHSCOPE`）；
   - `ensure_profile_registered(session, profile)`：查询 `agent.embedding_profile`，未登记或查询失败抛 `AgentError(409, EMBEDDING_PROFILE_UNREGISTERED)`，不推测旧向量身份。
2. `knowledge_service.search_chunks_ranked`：向量查询前校验 profile 已登记；过滤改为 `profile.model` / `profile.dimension`，去除硬编码 1024；未登记走关键词回退并标记 `vector_failed=True`（上层为 DEGRADED）。
3. `memory_service.context_block`：向量查询前校验 profile 已登记；增加 `MemoryEmbedding.dimension == profile.dimension` 过滤；未登记被外层捕获并降级为关键词回退（`metadata.memoryRetrieval = DEGRADED`）。
4. 隔离库实测：`SELECT 1 FROM agent.embedding_profile WHERE lower(provider)=lower('DASHSCOPE') AND model='text-embedding-v4' AND dimension=1024` 返回 1，现有默认配置可通过登记校验，不影响现网行为。

## 测试

`agent/tests/test_embedding_profile.py` 7 项：

- 默认 code 与现网登记记录一致；
- 同 model 同 dimension、不同 provider 生成不同 code；
- provider 缺失/空白默认 DASHSCOPE；
- 已登记通过；未登记与 SQL 失败均返回 `EMBEDDING_PROFILE_UNREGISTERED`；
- 记忆上下文在 profile 未登记时降级为关键词回退（相关事实保留、无关事实不注入、状态 DEGRADED）；
- 知识检索在 profile 未登记时标记向量失败并走关键词结果。

## 回归

- `ruff check app tests` 通过；`pytest -q` **112 passed / 10 skipped**（新增 7 项）。

## 未完成（BLOCKED）

- 按行持久化 profile（区分同模型名、同维度的不同 provider）需要给 `agent.knowledge_chunk` / `agent.memory_embedding` 增加 `embedding_profile` 列并回填、重建索引；属 schema 变更与数据写入，需真实库备份与审批，本轮未做。
- 没有自动重建索引与切换流程（规范要求“新索引成功前保留旧可用索引”）。
- 现有真实库向量行的身份仍只靠 model+dimension 判断；新校验只能阻止“未登记的 profile”继续检索，无法区分已登记 profile 下历史混写的数据。