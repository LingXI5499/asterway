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
| PostgreSQL | 17，本机服务原为 Stopped | 见第 4 节 |
| Redis | 未运行 | 本轮测试不依赖 |
| Docker | CLI 29.10.1，守护进程未运行 | 无法使用 Testcontainers |

## 2. 基线测试结果

| 命令 | 结果 | 说明 |
| --- | --- | --- |
| `mvn -f backend/pom.xml -q -DskipTests package` | exit 0 | 全模块可构建 |
| `mvn -f backend/pom.xml -pl agent -am test` | 13 passed | 本轮新增；改动前仓库无 `src/test`，Java 测试数为 0 |
| `python -m ruff check app tests`（agent 目录） | All checks passed | 无历史 lint 失败 |
| `python -m pytest -q`（agent 目录） | 47 passed, 10 skipped, 24.62s | 10 项跳过为需要专用数据库/配置的用例 |
| `npm run test:agent` | 9 passed | |
| `npm run test:planning` | 18 passed | |
| `npm run test:knowledge` | 9 passed | |
| `npm run build` | exit 0 | 有单 chunk > 500 kB 警告，属既有构建提示，本轮不处理 |

## 3. Java 测试基线缺口

改动前 `backend/` 下没有任何 `src/test` 目录，`spring-boot-starter-test` 只在 `app` 模块声明且无测试。本轮为 `agent` 模块补充测试依赖和 13 项契约测试，见 `records/00-batch0.md`。

## 4. 数据库与隔离环境

- 本机 `postgresql-x64-17` 服务处于 Stopped，且当前会话无服务控制权限；改用 `pg_ctl` 成功启动实例，核对结束后已恢复为停止状态。
- 使用 `.asterway-private/local-runtime/config/application.yml` 中的 `asterway_dev` 角色连接失败（认证失败），说明配置密码与当前实例不一致；未尝试重置密码、未创建/修改任何数据库对象。
- 未建立独立测试库，真实库事务、迁移与故障注入均未执行。相关验收项按规范标为 `BLOCKED`，不以 mock 结果冒充通过。
- 未做备份恢复演练：缺少用户对真实库操作的明确授权，且没有可验证的备份文件。

## 5. 本轮未执行项

- 真实模型调用、真实厂商联调（无授权测试密钥与费用预算）。
- 压测、长时间稳定性测试（无隔离库与固定数据集）。
- 远程 CI 实际运行（仅提交工作流文件，未推送、未触发）。