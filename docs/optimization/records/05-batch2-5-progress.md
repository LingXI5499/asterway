# 批次 2–5 已执行项记录

## M02 查询向量复用

- 方案：`ContextVar` 保存单轮缓存，键为 `embedding_model:dimension` + 原文；`context_service` 在“记忆 + 知识”检索外开启作用域，离开即失效。
- 失败也缓存同一 `AgentError`，避免同一轮重复请求失败的向量服务；不同检索不会被彼此的降级路径阻断。
- 测试：`test_query_vector_cache.py` 3 项（同轮只调用一次、跨轮不复用、失败只调用一次）。
- 提交：`407e5fd`。
- 未做：真实向量接口的前后 API 次数与首 Token 延迟对比（避免真实计费）。

## M03 Embedding HTTP 客户端复用

- 方案：进程级 `httpx.AsyncClient`，`max_connections=8`、`keepalive=4`，超时取配置；`close_embedding_client()` 挂到 FastAPI lifespan 末尾。
- 测试：`test_embedding_client.py` 2 项（同一实例复用并关闭、请求路径使用共享客户端）。
- 实测：运行中 Agent 到 PostgreSQL 连接 2 条；未观察到连接增长。
- 提交：`2e14b98`。

## D04 连接池预算

| 项 | 实测 |
| --- | --- |
| PostgreSQL `max_connections` | 100 |
| Java JDBC 连接 | 10（Spring 默认池） |
| Agent 连接 | 2（配置池上限 5） |
| 结论 | 总量约 12–15，远低于上限；不调大池，不新增池 |

结论：保留现有预检与回收；混合压测未做，故不据此给出容量结论。

## R05 HNSW 与过滤召回

- 数据：`knowledge_chunk=3465`、`knowledge_document=17`。
- 索引：`ix_agent_chunk_vector` 为 `hnsw (vector_value vector_cosine_ops) WHERE vector_value IS NOT NULL`。
- 实际计划（`EXPLAIN ANALYZE`，只读）：Seq Scan `knowledge_chunk` + Hash Join + top-N Sort，约 597–633 ms；未使用 HNSW。
- 判断：3.4k 行规模下规划器选择精确扫描；没有 Recall 标注集，不能证明 ANN 会降低召回，故本轮不改查询/索引。10 万级数据与标注集就绪后再评估。
- 过滤条件（用户、知识库、当前 revision、模型、维度）全部保留，未削弱隔离。

## D01 / D02 / X02

- D01：真实库 `habit=1`、`execution_session=1`，无法构造 30/365/1095 天样本；无隔离库建表权限，标 `BLOCKED`。
- D02：`knowledge_document=17`，OFFSET 深分页无代表性；按“无收益不改”处理，标 `BLOCKED`。
- X02：未启用 `pg_stat_statements`，没有固定负载，标 `BLOCKED`。

## C02 记忆关键词回退

- 方案：疑问词切段 + 中文二元词；向量命中优先，无命中或降级时只回退相关内容，约束/偏好始终保留；`metadata.memoryRetrieval` 记录 `HIT/FALLBACK/NO_MATCH/DEGRADED/SKIPPED`。
- 测试：`test_memory_fallback.py` 5 项。
- 提交：`08bde2a`。

## C03 Token 预算

- 方案：新增 `token_budget.py` 保守估算（中文 1 字≈1 token，其余 3 字符≈1 token，消息 +4）；历史选择改按 token，预留输出 token；新增 `agent_context_max_tokens` 与 `agent_context_output_reserve_tokens`。
- 测试：`test_token_budget.py` 4 项（估算边界、长工具组被丢弃并提示、短组保留、超长提问报 `CONTEXT_BUDGET_EXCEEDED`）。
- 提交：`436db0f`。
- 遗留：模型窗口映射仍为单模型配置，待 M01 后按会话模型选择预算。

## R02 中文关键词检索

- 方案：`keyword_terms()` 在“什么/怎么/如何/哪些…”处切段，长段补二元词；仓库查询由逐词 AND 改为按命中数与词长加权排序，过滤条件不变。
- 测试：`test_keyword_retrieval.py` 3 项（中文切分、混合语言、SQL 评分与排序）。
- 提交：`7a15ccf`。
- 未做：与原方案的 Recall@K 对照，缺标注集。

## R04 片段预算截断

- 方案：超预算片段先跳过并继续尝试后续短候选；全部超预算时对排名最高片段安全截断并加标记；引用 excerpt 与注入正文一致，新增 `truncated` 标记。
- 测试：`test_retrieval_budget.py` 4 项。
- 提交：`30d9503`。

## 回归

- Python：`ruff` 全绿，`pytest` 91 passed / 10 skipped。
- Java：`mvn test` exit 0（13 项）。
- 前端：9 + 18 + 9 + 4 = 40 通过，`npm run build` 成功。
- 运行：四个端口就绪，Agent `storageReady` 全 true。