# 数据库迁移台账（A02）

本方案保留人工审批执行，不引入 Flyway，不改变 `spring.sql.init.mode=never`。目标是让“执行了哪些 SQL、是否被改动、失败如何恢复”可核对。

## 1. 组成

| 文件 | 作用 | 是否写入数据库 |
| --- | --- | --- |
| `scripts/migration/sql_manifest.py` | 计算并校验 SQL 校验和 | 否（只读文件） |
| `scripts/migration/sql-manifest.json` | 版本化校验和台账，随代码提交 | 否 |
| `scripts/migration/asterway_schema_migration.sql` | 迁移版本表 DDL | 是，需审批后执行一次 |
| `scripts/migration/preflight_v2.1.sql` | 前置条件、schema、授权只读核对 | 否 |

## 2. 执行流程

1. `python scripts/migration/sql_manifest.py verify` 确认待执行 SQL 与台账一致。
2. 在目标库运行 `preflight_v2.1.sql`，确认 schema、关键表、`vector` 扩展和角色授权全部 `present`。
3. 首次使用时由 DBA 执行 `asterway_schema_migration.sql` 建台账表（仅建表，不改业务数据）。
4. 按 README 顺序执行增量 SQL（`identity → goal → stage → task → planning → execution → habit → notification → dashboard → statistics → agent`）。
5. 每个版本执行后向台账追加一行，`checksum` 取 `sql-manifest.json` 中对应文件的 `sha256`：

```sql
INSERT INTO public.asterway_schema_migration (version, description, checksum, rollback_note)
VALUES ('V2.1', 'V2.1 计划与多知识库改版', '<sha256>', '从迁移前备份恢复')
ON CONFLICT (version) DO NOTHING;
```

6. 版本号只追加：修复用 `V2.1.1-fix1` 这类新版本，禁止修改历史行。

## 3. 前置条件

- PostgreSQL 17，数据库编码 UTF-8。
- 已安装 `vector` 扩展，且 `vector` 版本满足 `agent.sql` 中 HNSW 索引要求。
- `public` 与 `agent` schema 存在；Agent 使用受限角色，不使用超级用户。
- 迁移前必须完成数据库与知识文件一致性备份，并完成一次恢复演练。
- Java 服务停止或只读，避免迁移期间写入。

## 4. 失败恢复

| 场景 | 处理 |
| --- | --- |
| 单个 SQL 事务内失败 | 该文件使用 `BEGIN/COMMIT`，失败即回滚；修正后重跑同一版本 |
| 已提交但台账未登记 | 先核对表结构是否已存在，再补登记；不重复执行建表语句 |
| 重复执行 | `CREATE TABLE` 无 `IF NOT EXISTS`，会直接报错，属预期保护；不要改成静默跳过 |
| 需要回退 | 停止服务 → 从迁移前备份恢复 → 校验关键表行数与校验和 → 重新登记台账 |

## 5. 隔离环境实跑记录（2026-12-15）

- 使用本机 `initdb` 新建独立集群（`.asterway-private/pgtest/data`，端口 55432，trust，`shared_preload_libraries=pg_stat_statements`），未连接或修改真实库。
- 修复了 11 处 SQL 注释：`DO $tag$ ... $tag$` 块内注释包含结束标签，导致 `psql` 提前结束美元引用并报 `syntax error at or near "。"`；仅改注释文本，manifest 已用 `sql_manifest.py write` 更新并通过 `verify`。
- 空库 `asterway_isolated` 按顺序执行 11 个 SQL 全部 exit=0；`preflight_v2.1.sql` 显示 `vector 0.8.0`、`public`/`agent` 与 16 张关键表全部 present。
- 台账表建表成功，写入 11 行 `V2.1-<name>`（sha256 来自 manifest）；重复插入被 `UNIQUE(version)` 拒绝；重复执行建库 SQL 在首个 `CREATE TABLE` 报 `already exists`（预期保护）。
- 备份恢复：`pg_dump -Fc` 353 KB，`pg_restore` 到 `asterway_restored` 成功；两侧 tables=48、ledger=11、embedding_profile=1、knowledge_chunk=0 完全一致。

## 6. 已知限制

- 真实库 `asterway_dev` 只读 preflight：`agent` / `public` schema 均 `can_create=f`，迁移台账仍为 `MISSING`；真实迁移未执行，需备份与书面授权。
- 隔离库使用 postgres 超级用户，未验证受限角色（`asterway_dev`/`asterway_agent`）的授权脚本。
- 台账表只记录版本与校验和，不记录每张表的行数快照；行数对比需在备份恢复演练时人工记录。
- CI 中的 `sql-isolation` 任务在未配置 `ASTERWAY_KB_TEST_CONFIG` 时显式跳过并标注 SKIPPED，不视为通过。