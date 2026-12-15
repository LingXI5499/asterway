# 优化基线（批次 0）

- 记录日期：2026-12-15
- 基线提交：`7e6e16c99352aa763b2d14dc89e0b5be0dc3e486`（main，V2.1）
- 优化分支：`feature/v2.2-optimization`（从 origin/main 创建，未合并、未推送）
- 工作区：`E:\code\project\asterway`

## 1. 本机环境

| 组件 | 实际值 | 备注 |
| --- | --- | --- |
| 操作系统 | Windows（PowerShell 7.6.4） | 命令按 PowerShell 记录 |
| JDK | 17.0.21.1（Maven 使用 `D:\Develop\Java\jdk17`） | 系统默认 `java` 为 21，Maven 编译目标 17 |
| Maven | 3.9.4 | 与 README 一致 |
| Python | 3.12.0 | `agent/.venv` 已存在 |
| Node / npm | 22.23.2 / 10.9.8 | 满足 Vite 要求 |
| PostgreSQL | 17.12，端口 5432 | 服务控制无权限，改用 `pg_ctl` 启动，实例可用 |
| Redis | 6/7（`D:\Develop\Redis`） | `start-all.ps1` 启动成功，6379 可连 |
| Docker | CLI 29.10.1，守护进程未运行 | 无法使用 Testcontainers |

## 2. 最终回归结果（本轮结束）

| 命令 | 结果 | 说明 |
| --- | --- | --- |
| `mvn --no-transfer-progress -f backend/pom.xml test` | exit 0 | Java 契约测试 13 项通过 |
| `python -m ruff check app tests` | All checks passed | |
| `python -m pytest -q` | 91 passed, 10 skipped, 3.5s | 新增 A04/C02/C03/C04/M02/M03/R02/R04/X01 共 34 项 |
| `npm run test:agent / planning / knowledge / http` | 9 + 18 + 9 + 4 通过 | 共 40 项 |
| `npm run build` | exit 0 | 仅有既有 chunk 体积提示 |

## 3. Java 测试基线缺口

改动前 `backend/` 下没有任何 `src/test` 目录；本轮为 `agent` 模块补充测试依赖与 13 项 Plan Commit 契约测试，仍未覆盖真实库事务与并发，相关验收标 `BLOCKED`。

## 4. 数据库与隔离环境

- `postgresql-x64-17` 服务无法由当前会话控制；用 `pg_ctl start -D D:\Develop\postgresql17\data` 启动，`stop -m fast` 可正常停止。
- 历史“认证失败”原因已定位：YAML 中密码带引号，连接时未去除引号；去引号后 `asterway_dev` 可正常登录，`asterway_agent` 也可从其 `AGENT_DATABASE_URL` 登录。未重置任何密码。
- 只读前置检查 `scripts/migration/preflight_v2.1.sql` 已在 `asterway_dev` 实跑：业务表/Agent 表存在，`agent` 与 `public` schema 均 `can_create=f`，迁移台账 `MISSING`（未执行建表脚本）。
- 两个应用角色均无 `CREATEDB`，也无 schema 建表权限，因此无法创建隔离测试库/测试 schema；真实库写入、迁移、故障注入继续标 `BLOCKED`。
- 未做备份恢复演练：缺少可恢复备份与授权窗口。

## 5. 运行时核验（2026-12-15）

- `start-all.ps1` 启动 PostgreSQL、Redis、Java（8089）、Agent（8001）、前端（5175），四个端口均就绪。
- Java 日志：`Started AsterwayApplication in 10.19 seconds`，无 ERROR。
- Agent `/health` 返回 200，`storageReady` 四项均为 `true`（conversation / memory / knowledge / planning-workflow），`embeddingConfigured=true`。
- 前端根路径返回 200 HTML。
- 连接预算实测：PostgreSQL `max_connections=100`；Java JDBC 连接 10；Agent 连接 2（配置池上限 5）；当前总量远低于上限。
- 数据规模：`knowledge_chunk=3465`、`knowledge_document=17`、`conversation=2`、`conversation_message=30`、`habit=1`、`task=24`、`execution_session=1`。
- 向量检索执行计划：`knowledge_chunk` 已有 HNSW 索引 `ix_agent_chunk_vector`，但当前 3.4k 行规模下实际走 Seq Scan + Sort，单次约 597–633 ms；未做索引/查询改动（缺少 Recall 标注集）。

## 6. 本轮未执行项

- 真实模型调用、双厂商联调（无授权密钥与费用预算）。
- 压测、长稳、30/365/1095 天习惯数据集（无隔离库与建表权限）。
- 远程 CI 实际运行（分支未推送）。
- 大模型多 provider 网关、向量 profile 迁移、记忆冲突/引用写入幻觉控制（依赖密钥、迁移授权或产品决策）。