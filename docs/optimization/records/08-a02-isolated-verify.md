# 记录 08：A02 隔离库迁移实跑与备份恢复演练

- 日期：2026-12-15
- 分支：`feature/v2.2-optimization`
- 范围：A02（空库初始化、重复执行保护、台账、备份恢复）

## 问题复现

1. 用本机 `initdb` 新建独立测试集群（`.asterway-private/pgtest/data`，端口 55432，trust 认证，开启 `pg_stat_statements` 预加载，**不连接、不修改真实 `asterway_dev`**）。
2. 新建空库 `asterway_isolated`，按 README 顺序执行 11 个 SQL 文件，前 6 个中 5 个在 `psql` 下失败：
   `psql:.../goal.sql:259: ERROR: syntax error at or near "。"`。
3. 根因：`DO $goal_history_bootstrap$ ... $goal_history_bootstrap$` 美元引用块内部的 `--` 注释里出现了完整结束标签（`-- ...：$goal_history_bootstrap$;。`）。美元引用内容里的 `--` 不是注释，`psql` 在注释处提前结束字符串，剩余 `。` 被当成独立语句。
4. 全仓库共 11 处（`agent.sql` 4、`goal.sql` 2、`identity.sql` 2、`notification/stage/task` 各 1），意味着仓库 SQL 在空库上无法通过 `psql` 初始化，与台账记录的“V2.1 可执行”不一致。

## 代码修改

1. 将上述 11 行注释替换为不含 `$tag$` 的 `-- 数据库程序块结束。`，不改任何可执行 SQL。
2. 执行 `python scripts/migration/sql_manifest.py write` 更新 `scripts/migration/sql-manifest.json`，`verify` 通过（11 个文件一致）。

## 隔离库验证结果

| 验证项 | 结果 |
| --- | --- |
| 空库按序执行 11 个 SQL | 全部 exit=0（每个 97–630 ms） |
| 前置检查 `preflight_v2.1.sql` | `vector 0.8.0`；`public`/`agent` 均 present；16 张关键表全部 present |
| 台账表 `asterway_schema_migration` | DDL exit=0；按清单写入 11 行 `V2.1-<name>`（sha256 来自 manifest） |
| 重复登记保护 | 再次插入 `V2.1-identity` 被 `UNIQUE(version)` 拒绝（exit=1） |
| 重复执行建库 SQL | 在首个 `CREATE TABLE` 报 `already exists`（预期保护）；表数量保持 47，未产生半成品 |
| 备份恢复 | `pg_dump -Fc` 353 KB → 恢复到 `asterway_restored` exit=0；两侧一致：tables=48、ledger=11、embedding_profile=1、knowledge_chunk=0 |

## 仍未做

- 真实库 `asterway_dev` 未执行任何 DDL/DML；台账表仍为 `MISSING`，真实迁移仍需备份与书面审批。
- 隔离库使用 postgres 超级用户，未验证 `asterway_dev`/`asterway_agent` 受限角色在真实库上的授权脚本。
- 隔离集群目录在 `.asterway-private/pgtest`（不提交），可随时 `pg_ctl stop` 或删除重建。