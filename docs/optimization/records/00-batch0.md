# 批次 0 任务记录

## A01 Java 核心业务测试

**问题证据**：基线提交下 `backend/` 无任何 `src/test` 目录，Maven 测试数为 0；计划提交、幂等、确认版本、所有权均无自动化回归保护。

**修改文件**

- `backend/agent/pom.xml`：新增 `spring-boot-starter-test`（test 作用域）。
- `backend/agent/src/test/java/com/asterway/agent/service/impl/AgentPlanCommitServiceImplTest.java`：新增 13 项测试。

**覆盖范围**

| 验收点 | 测试 |
| --- | --- |
| 快照摘要不一致 | `rejectsSnapshotWithWrongHash` |
| 跨用户幂等键 | `rejectsForeignIdempotencyRecord` |
| 版本不一致的幂等记录 | `rejectsIdempotencyRecordWithDifferentVersion` |
| 他人/不存在方案 | `rejectsMissingConfirmedPlan` |
| 确认版本已修订 | `rejectsStalePlanVersion` |
| 方案过期 | `rejectsExpiredPlan` |
| 提交内容与确认快照不一致 | `rejectsSnapshotDifferentFromConfirmed` |
| 成功幂等重放不重复写入 | `replaysSucceededCommitWithoutWriting` |
| 正在提交的并发保护 | `rejectsRunningCommit` |
| 尝试次数用尽 | `rejectsExhaustedAttempts` |
| 抢占状态失败 | `rejectsWhenMarkRunningLosesRace` |
| 业务失败回滚并记录 | `rollsBackAndRecordsFailureWhenBusinessWriteFails` |
| 正常提交只创建一次 | `commitsHabitPlanOnce` |

**命令与结果**

```powershell
mvn --no-transfer-progress -f backend/pom.xml -pl agent -am test
# Tests run: 13, Failures: 0, Errors: 0, Skipped: 0 -> BUILD SUCCESS
```

**未覆盖 / 残留风险**

- 真实 PostgreSQL 行锁、唯一约束、事务回滚未验证（无隔离库，`BLOCKED`）。
- 并发重复提交仅验证了状态机分支，未做真实并发压测。
- 目标/阶段/任务关系、计划改期、执行暂停恢复、习惯打卡的测试尚未补充，留待批次 1 与本批后续提交。

**回滚方式**：删除测试文件与 `agent/pom.xml` 中的测试依赖即可，不影响运行代码。

## A02 数据库迁移台账

**问题证据**：迁移完全依赖人工执行 SQL，缺少版本、校验和、前置条件与失败恢复记录。

**修改文件**

- `scripts/migration/sql_manifest.py`：校验和生成/校验（纯文件，不连库）。
- `scripts/migration/sql-manifest.json`：11 个 SQL 文件的 SHA-256 台账。
- `scripts/migration/asterway_schema_migration.sql`：版本台账表 DDL（未执行）。
- `scripts/migration/preflight_v2.1.sql`：只读前置检查。
- `docs/optimization/02-migration-ledger.md`：流程、前置条件、失败恢复。

**命令与结果**

```powershell
py -3.12 scripts/migration/sql_manifest.py write   # 11 个文件
py -3.12 scripts/migration/sql_manifest.py verify  # exit 0
```

**未覆盖 / 残留风险**：未在真实库执行建表与 preflight；`BLOCKED` 原因见状态表。

**回滚方式**：删除新增脚本与文档；不涉及数据库变更。

## A03 CI 流水线

**问题证据**：仓库无 `.github/workflows/`，构建与测试依赖本地手工执行。

**修改文件**：`.github/workflows/ci.yml`

**任务**：Java test + package、Python ruff + pytest、前端三组测试 + build、SQL 台账校验、隔离 SQL 检查（无密钥时显式 SKIPPED）。

**本地等价命令结果**：Java 13 tests PASS、ruff PASS、pytest 47 passed/10 skipped、前端 36 tests PASS 且构建成功。

**未覆盖 / 残留风险**：未推送、未在 GitHub 实际触发；不能声称远程 CI 已通过。

**回滚方式**：删除工作流文件。