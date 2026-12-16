# 阶段验收记录（2026-12-15）

## 1. 范围

本记录覆盖本轮已完成的优化任务与本地运行核验，**不代表任务书全部条目已完成**。未完成项与阻塞原因见第 4 节，状态以 `01-task-status.md` 为准。

## 2. 自动化验收

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| Java 契约测试 | `mvn --no-transfer-progress -f backend/pom.xml test` | exit 0，13 项通过 |
| Python 规范 | `ruff check app tests` | All checks passed |
| Python 测试 | `pytest -q` | 112 passed，11 skipped；ruff 通过 |
| 前端 Agent | `npm run test:agent` | 9 passed |
| 前端规划 | `npm run test:planning` | 18 passed |
| 前端知识库 | `npm run test:knowledge` | 9 passed |
| 前端超时 | `npm run test:http` | 4 passed |
| 前端构建 | `npm run build` | exit 0 |

10 项 skipped 均为需要专用数据库/密钥的用例，未计为通过。

## 3. 运行验收

- `start-all.ps1` 启动后端口 5432 / 6379 / 8089 / 8001 / 5175 全部可连。
- Java：`Started AsterwayApplication in 10.19 seconds`，日志无 ERROR。
- Agent（已用本轮新代码重启）`GET /health` 返回 200：

```json
{"success":true,"service":"asterway-agent","status":"running",
 "storageReady":{"conversation":true,"memory":true,"knowledge":true,"planning-workflow":true},
 "embeddingConfigured":true}
```

- 前端 `GET /` 返回 200。
- 数据库只读前置检查：schema 与关键表存在，迁移台账 `MISSING`；未执行任何 DDL/DML。
- 连接预算：`max_connections=100`，Java 10 + Agent 2（上限 5）。
- 向量检索：3,465 片段，HNSW 索引存在但计划为 Seq Scan + Sort，约 597–633 ms（已记录，未改索引）。

## 4. 未完成项

| 项 | 状态 | 原因 / 下一步 |
| --- | --- | --- |
| A01 真实库事务与并发 | PASS（隔离库集成） | `b657384`：13 单测 + 4 PostgreSQL 集成测试在独立 55432 `asterway_it_a01` + 56387 Redis 上通过 |
| A02 迁移实跑与备份演练 | PASS（隔离库）/ 真实库待授权 | 修复 11 处美元引用块内注释标签问题；55432 独立集群空库初始化、台账 11 行 + 重复保护、备份恢复一致；真实库未执行任何 DDL |
| D01 / D02 / X02 | BLOCKED | 数据量过小、无 `pg_stat_statements`、无固定负载 |
| M01 多 provider | PASS（mock 契约）/ BLOCKED（真实冒烟） | 注册表、任务路由、能力校验与两家 provider mock 契约 10 项通过；真实双厂商冒烟缺密钥预算；按会话固定模型缺 schema |
| R03 向量 profile 隔离 | PASS（隔离库验证）/ 真实库待迁移 | `fcd4957`：revision + 按 profile_code 存向量的两张新表 + 重建脚本，隔离库 12 个 SQL 全成功；真实库未执行 V2.2 迁移，当前 memory/knowledge storageReady=false |
| X03 记忆冲突与来源 | TODO | 需产品确认冲突策略 |
| X04 切片与 RRF | TODO | 需标注集评估融合收益 |
| X05 引用与写入幻觉控制 | TODO | 需确认写操作确认链路 |
| X06 长稳与远程 CI | IN_PROGRESS | 3 分钟 + 30 分钟健康/端口长稳（1,253 检查 0 失败，P95 7.7ms）完成；混合业务负载长稳与远程 CI 未做 |

## 5. 结论

本轮完成了批次 0 的全部可执行项、批次 1 全部任务、批次 2 的 M02/M03/D04/R05、批次 4 的 C02/C03、批次 5 的 R02/R04，并修复了 A04 的文件一致性缺口。项目当前可在本机完整启动，核心健康检查与全部自动化测试通过。

未完成项均依赖外部条件（可写隔离库、第二家模型密钥、标注集、产品决策）或需要更长运行窗口，已在状态文档中逐项列明，未以模拟结果替代。
