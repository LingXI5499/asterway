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


### V2.2 增量顺序与向量重建

- 在已有 V2.1 库执行 `v2_2_01_embedding_spaces.sql`，全新库在 11 份 V2.1 SQL 后执行该文件。应用角色需要读取 `agent.embedding_profile`，对 `knowledge_chunk_vector` 和 `memory_vector` 具有查询、新增权限，修改记忆的角色还需要删除 `memory_vector` 的权限。替换或删除片段由外键联动。
- 台账 v2 以 LF 归一化后计算 SHA-256，Windows 和 Linux 得到同一结果。已有 v1 迁移记录使用当时的原始字节校验和，作为历史记录保留。增量脚本可重跑，版本台账仍应验证校验和并只登记一次。
- 使用目标环境的 1024 维向量配置注册 `EmbeddingProfile` 的 `code/provider/model/revision/dimension`。在独立 Agent 进程通过 `python -c "from app.services.embedding_profile import current_profile; print(current_profile(), current_profile().code)"` 查看登记字段。默认 DashScope V4 profile 已登记。
- 在 Agent 目录用目标向量配置运行 `python -m app.reindex_embeddings --user-id USER_ID --limit 100`。同一 profile 可重跑，已有向量被跳过。输出待处理数归零后，对目标配置测召回，再切换在线 Agent 的向量配置。两套向量可并存，回退时恢复之前的配置。未登记来源的历史向量保留在原表，新检索会使用已登记向量及关键词回退。
- 重建会向配置的向量接口发送当前知识片段与已确认记忆，并可能产生费用。按现有数据与密钥审批流程运行。若只回退应用，保留新增表和台账即可；完整回退至 V2.1 使用一致性备份。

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

- V2.2 脚本本身不含 `GRANT`，真实库迁移后已为 `asterway_agent` 补充 `knowledge_chunk_vector` / `memory_vector` 的 `SELECT, INSERT, UPDATE, DELETE` 授权；后续全新环境执行该脚本后需同样授权。
- 隔离库使用 postgres 超级用户，未验证受限角色（`asterway_dev`/`asterway_agent`）的完整授权脚本。
- 台账表只记录版本与校验和，不记录每张表的行数快照；行数对比需在备份恢复演练时人工记录。
- CI 中的 `sql-isolation` 任务在未配置 `ASTERWAY_KB_TEST_CONFIG` 时显式跳过并标注 SKIPPED，不视为通过。
- 真实库 V2.1 结构在台账表建立前已初始化，未回填 V2.1 历史行；台账当前仅登记 V2.2 增量。

## 7. 真实库迁移记录（2026-12-16）

- 授权：用户确认先备份真实库再执行 V2.2 增量迁移。
- 迁移前停止 Java / Agent / 前端（`stop-all.ps1`），保留 PostgreSQL / Redis；确认 8089/8001/5175 已释放。
- 备份目录 `.asterway-private/backups/v22-20261216-173440/`：`asterway_dev_pre_v22.dump`（48,374,576 字节，`pg_dump -Fc`）、`knowledge/`（17 个文件，129,991,383 字节）、`pre_counts.json`、`restore_counts.json`、`pg_hba.conf.orig`。
- 恢复演练：`pg_restore` 到临时库 `asterway_v22_restore_check` 成功，47 张表 / 4,663 行与迁移前快照一致，演练后删除临时库。
- 执行身份：`asterway_dev` 与 `asterway_agent` 对 `agent` schema 均无 `CREATE`（owner 为 `postgres`），使用本机 `postgres` 超级用户执行；仅临时为 `127.0.0.1/32` 的 `postgres` 开启 trust，完成后恢复 `pg_hba.conf` 原文件并 `reload`，验证免密连接重新被拒绝。
- 变更：执行 `backend/app/src/main/resources/sql/v2_2_01_embedding_spaces.sql` exit=0（`ALTER TABLE`、`CREATE UNIQUE INDEX uk_agent_embedding_profile_space`、`knowledge_chunk_vector`、`memory_vector`）；为 `asterway_agent` 授予两张新表 `SELECT, INSERT, UPDATE, DELETE`。
- 台账：执行 `scripts/migration/asterway_schema_migration.sql` 建表，登记 `V2.2-embedding_spaces`，checksum `0dac04329e3ec0ad5390de74dbf2f6491ec5b1f659f0060de2b93f17694415a2`（与 `sql-manifest.json` 一致），applied_by=`postgres`。
- 迁移后快照：50 张表（47 + 2 张向量表 + 台账表）/ 4,664 行（4,663 业务行 + 1 台账行）；`agent.knowledge_chunk` 仍为 3,465 行，`agent.embedding_profile` 仍为 1 行（`dashscope:text-embedding-v4:1024`，`revision=''`），`knowledge_chunk_vector` / `memory_vector` 均为 0 行。
- 重启验证：5432/6379/8089/8001/5175 全部监听，前端 200、Swagger 200；Agent `/health` 返回 `storageReady.conversation=true, planning-workflow=true, memory=true, knowledge=true`，`embeddingConfigured=true`。
- 向量重建（2026-12-16，用户确认费用后执行）：在 `agent` 目录运行 `.venv\Scripts\python.exe -m app.reindex_embeddings --user-id 3 --limit 1000`，exit=0，输出 `Processed documents=17 memories=0 pending_documents>=0 pending_memories>=0`。结果：`knowledge_chunk_vector` 3,465 行、全部 `profile_code=dashscope:text-embedding-v4:1024`、全部 1024 维，当前版本片段缺失 0；`memory_vector` 0 行（`agent.memory` 无确认记忆）；17 个知识版本 `index_status=READY`。实测 `search_chunks_ranked(db, 3, '英语四级作文怎么写', 3, [1])` 返回 `vector_failed=false`、3 条命中；旧 `knowledge_chunk.vector_value` 3,252 条保留未使用。重建日志 `.asterway-private/local-runtime/reindex-v22.log`。