# 优化任务状态

- 分支：`feature/v2.2-optimization`
- 基线提交：`7e6e16c`（main，V2.1）
- 最后更新：2026-12-15
- 状态含义：`TODO` / `IN_PROGRESS` / `PASS` / `FAIL` / `BLOCKED` / `NOT_NEEDED`

## 批次 0：工程基线与安全保障

| ID | 任务 | 状态 | 提交 | 说明 |
| --- | --- | --- | --- | --- |
| A01 | Java 核心业务测试 | PASS（隔离库集成） | `b657384` | 13 项单测 + 4 项 PostgreSQL 集成测试全部通过（并发确认只落一份业务数据并幂等、阶段写入失败回滚且保留 FAILED、过期/变更确认 409、跨用户 404）；在独立 55432 `asterway_it_a01` 库与 56387 Redis 上实跑 |
| A02 | 迁移台账与校验 | PASS（隔离库实跑） | `42df1e4`、`fcd4957` | 修复 11 处 `$tag$` 注释；新增 V2.2 增量 `v2_2_01_embedding_spaces.sql` 并纳入 manifest（12 文件 verify 通过）；隔离库 V2.1 全部 11 个 SQL + V2.2 增量全部成功；台账 11 行 + UNIQUE 保护、备份恢复一致；真实库未执行任何 DDL |
| A03 | CI 流水线 | PASS | `31e2150` | 5 个 job；本地等价命令全绿；分支未推送，远程未触发 |

## 批次 1：正确性、容错与一致性

| ID | 任务 | 状态 | 提交 | 说明 |
| --- | --- | --- | --- | --- |
| R01 | 检索状态区分 | PASS | `4e91b51` | 5 种状态 + 轮次元数据 + 提示语，8 项测试 |
| C01 | 超长首轮摘要边界 | PASS | `e2080f2` | 有界压缩 + 4 项测试 |
| A04 | 文档替换文件/DB 一致性 | PASS | `aefdc5f`、`a7ab3e4` | 临时文件 + `os.replace` + 提交失败补偿；文件落盘移入线程；4 项测试 |
| D03 | 前端请求超时 | PASS | `a11affe` | 读写/上传分预算，写超时标记结果未知；4 项测试 |
| C04 | 摘要调度重启恢复 | PASS | `3f98b1b` | 启动时有界扫描补调度 + 同会话去重；4 项测试；边界并发由 `expected_version + boundary` 守卫 |
| X01 | 故障矩阵测试 | PASS | 本轮 | 已覆盖：数据库中断时健康检查不误报、摘要恢复扫描失败降级、Plan Commit 客户端超时幂等（A01）；未覆盖：真实 Redis 中断、SSE 断流（需前端/网关联调） |

## 批次 2：SQL 与系统性能

| ID | 任务 | 状态 | 提交 | 说明 |
| --- | --- | --- | --- | --- |
| M02 | 查询向量复用 | PASS | `407e5fd` | 请求级缓存（同文本+同 profile），失败也缓存；3 项测试；真实“2→1”调用计数未做（避免真实计费） |
| M03 | Embedding 客户端复用 | PASS | `2e14b98` | 进程级 `AsyncClient` + 连接池上限 + 关闭钩子；2 项测试；实测 Agent 连接 2 条 |
| D01 | 习惯统计执行计划 | BLOCKED | - | 真实库仅 1 个习惯、1 条执行记录，无隔离库建数据集，不能得出结论 |
| D02 | 深分页与 COUNT | BLOCKED | - | 知识文档仅 17 篇，OFFSET 无代表性；按规范“无收益不改” |
| D04 | 连接池总预算 | PASS | 本轮 | 实测 `max_connections=100`，Java 10 + Agent 池上限 5（实际 2）；未盲目调大 |
| R05 | HNSW 与过滤召回 | PASS | 本轮 | 已留存真实执行计划：3,465 片段走 Seq Scan + Sort，约 597–633 ms；HNSW 索引存在但未被选用；无 Recall 标注集，未改索引/查询 |
| X02 | 高耗 SQL 扩展分析 | BLOCKED | - | 未启用 `pg_stat_statements`，且无隔离库与固定负载 |

## 批次 3：多厂商模型接入

| ID | 任务 | 状态 | 提交 | 说明 |
| --- | --- | --- | --- | --- |
| M01 | 多 provider 抽象 | PASS（mock 契约） | 本轮 | 注册表 + 任务路由（摘要/规划/复盘/记忆抽取）+ 能力校验 + 两家 provider mock 契约 10 项（流式/工具/JSON/认证/429/5xx/超时/取消）；真实双厂商冒烟与按会话固定模型（需 `conversation.model` 字段）单列 BLOCKED |
| R03 | 向量空间 profile 隔离 | PASS（隔离库验证） | `fcd4957` | 新增 `revision` 列、`knowledge_chunk_vector` / `memory_vector` 按 profile_code 存向量、`reindex_embeddings.py` 按用户重建、health 检查新表；隔离库 12 个 SQL 全成功；真实库尚未执行 V2.2 迁移，当前 `/health` 的 memory/knowledge 为 false，需备份+授权后迁移并重建 |

## 批次 4：会话、上下文与长期记忆

| ID | 任务 | 状态 | 提交 | 说明 |
| --- | --- | --- | --- | --- |
| C02 | 记忆关键词回退 | PASS | `08bde2a` | 无向量命中/服务失败时按中文二元词回退，仅保留相关事实 + 约束偏好；5 项测试 |
| C03 | Token 预算 | PASS | `436db0f` | 保守估算（中文 1 字≈1 token，其余 3 字符≈1 token）+ 输出预留；历史按 token 选组；4 项测试 |
| X03 | 记忆冲突与来源 | TODO | - | 需要记忆来源/冲突策略与数据模型决策 |

## 批次 5：RAG 与幻觉控制

| ID | 任务 | 状态 | 提交 | 说明 |
| --- | --- | --- | --- | --- |
| R02 | 中文关键词检索 | PASS | `7a15ccf` | 疑问词切段 + 二元词 + 命中数与权重排序，替换逐词 AND；3 项测试；Recall@K 对照缺标注集 |
| R04 | 片段预算截断 | PASS | `30d9503` | 超预算片段跳过并继续尝试短候选；全超预算时安全截断；引用与注入一致；4 项测试 |
| X04 | 切片与 RRF 融合 | TODO | - | 需先有标注集评估融合收益 |
| X05 | 引用与写入幻觉控制 | TODO | - | 需产品确认写操作确认链路 |

## 批次 6：最终回归与交付

| ID | 任务 | 状态 | 提交 | 说明 |
| --- | --- | --- | --- | --- |
| X06 | 观测与全量回归 | IN_PROGRESS | 本轮 | Python 112 passed/11 skipped，ruff 通过；Java 13 单测 + 4 PostgreSQL 集成测试通过；前端 4 组测试 + build 通过；30 分钟健康长稳 1,253 次 0 失败 P95 7.7ms；混合业务负载长稳与远程 CI 未做 |

## 下一步（续接指引）

1. **M01 剩余**：真实双厂商冒烟（需第二家密钥与预算）；按会话固定模型需 `conversation.model` 字段（schema 变更，待授权与隔离库）。
2. **R03**：等可写测试库后，为 `embedding_profile` 回填 provider/model/revision/dimension，重建索引并双写切换；禁止在真实库直接改。
3. **X03**：先确认记忆冲突策略（新覆盖旧/并列保留/来源标注），再改 `memory_service` 与上下文提示。
4. **X04/X05**：先建 50–100 条中文问答标注集，比较向量、关键词、RRF 的 Recall@K；引用校验只允许来自本轮 `citations`。
5. **X06**：补一次 30 分钟长稳（重复对话、检索、摘要）与远程 CI 运行；真实库迁移仍需备份与书面授权。

## 当前工作区状态

- 分支 `feature/v2.2-optimization`，未推送、未合并 main。
- 未跟踪：`Asterway_V2_系统优化执行规范.md`、`agent/agent.log`、`agent/agent.err`、两份本地分析文档（均不提交）。
- PostgreSQL、Redis、Java(8089)、Agent(8001)、前端(5175) 当前已启动并通过健康检查；可用 `stop-all.ps1` 停止。

## 阻塞清单

| 项 | 原因 | 解锁条件 |
| --- | --- | --- |
| A01 | Java 核心业务测试 | PASS（隔离库集成） | `b657384` | 13 项单测 + 4 项 PostgreSQL 集成测试全部通过（并发确认只落一份业务数据并幂等、阶段写入失败回滚且保留 FAILED、过期/变更确认 409、跨用户 404）；在独立 55432 `asterway_it_a01` 库与 56387 Redis 上实跑 |
| A02 | 迁移台账与校验 | PASS（隔离库实跑） | `42df1e4`、`fcd4957` | 修复 11 处 `$tag$` 注释；新增 V2.2 增量 `v2_2_01_embedding_spaces.sql` 并纳入 manifest（12 文件 verify 通过）；隔离库 V2.1 全部 11 个 SQL + V2.2 增量全部成功；台账 11 行 + UNIQUE 保护、备份恢复一致；真实库未执行任何 DDL |
| D01/D02/X02 | 数据量过小、无 `pg_stat_statements`、无隔离数据集 | 提供隔离库与可生成数据集的权限 |
| R03 | 向量空间 profile 隔离 | PASS（隔离库验证） | `fcd4957` | 新增 `revision` 列、`knowledge_chunk_vector` / `memory_vector` 按 profile_code 存向量、`reindex_embeddings.py` 按用户重建、health 检查新表；隔离库 12 个 SQL 全成功；真实库尚未执行 V2.2 迁移，当前 `/health` 的 memory/knowledge 为 false，需备份+授权后迁移并重建 |
| M01 双厂商 | 缺第二家真实密钥与费用预算 | 提供密钥与冒烟预算 |
| A03 远程 CI | 分支未推送 | 授权推送并观察一次运行 |
