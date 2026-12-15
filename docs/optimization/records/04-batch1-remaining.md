# 批次 1 剩余项记录（A04 / C04 / X01）

日期：2026-12-15　分支：`feature/v2.2-optimization`

## A04 文档替换的文件与数据库一致性

- 问题复现：`replace()` 在数据库事务内直接 `target.write_bytes(data)`；若提交失败或进程中断，正式路径会留下无版本引用的文件，旧逻辑也没有失败补偿。
- 修改：
  - 新增 `_stage_bytes` / `_activate_file` / `_discard_file`：同目录临时文件 + `flush` + `fsync` + `os.replace` 原子生效。
  - `upload()` 与 `replace()` 在异常时删除临时文件；`replace()` 在已替换后提交失败时删除新文件，保留旧版本与旧文件。
  - 文件落盘通过 `asyncio.to_thread` 执行，避免阻塞事件循环。
- 测试：`agent/tests/test_file_staging.py` 4 项（暂存不暴露正式文件、原子替换、空值与缺失文件安全删除、`replace` 不再直接写正式文件）。
- 提交：`aefdc5f`、`a7ab3e4`。
- 遗留：历史版本的旧文件仍保留（用于溯源），没有周期性孤儿扫描；如需清理，必须先按 `knowledge_revision.storage_key` 做全量引用核对。

## C04 摘要调度重启恢复

- 问题复现：摘要调度只存在于 `asyncio` 任务字典与 pending 集合；进程中断后积压不会自动补齐。
- 修改：
  - `summary_service.pending_conversations()` 用一条聚合查询找出 `ACTIVE` 且边界后消息数超过触发阈值的会话。
  - `turn_service` 抽出 `_schedule_summary_for()`，正常轮次与启动恢复共用；同会话运行中只登记 pending，不重复启动。
  - `main.lifespan` 在数据库就绪后调用 `recover_summaries()`，扫描失败只记录 warning，不阻塞启动；可用 `agent_summary_recovery_enabled/limit` 控制。
  - 并发覆盖保护沿用既有 `expected_version + expected_boundary` 条件更新。
- 测试：`agent/tests/test_summary_recovery.py` 4 项（积压筛选 SQL、恢复调度、开关关闭、同会话去重与补跑一次）。
- 提交：`3f98b1b`。
- 遗留：恢复只在启动时扫描一次；运行中仍依赖轮次触发。长稳场景可考虑定时扫描，但需先测收益。

## X01 故障矩阵（离线部分）

| 场景 | 结果 | 证据 |
| --- | --- | --- |
| PostgreSQL 中断 | 健康检查返回四项 false，不抛异常 | `test_fault_matrix.py` |
| 摘要恢复扫描失败 | 返回 0，启动不被阻塞 | `test_fault_matrix.py` |
| 计划提交成功但客户端超时 | 幂等重放不重复写入 | `A01` 的 `AgentPlanCommitServiceImplTest` |
| 后台摘要重启 | 启动补调度、同会话不重复 | `C04` 测试 |
| AI 服务不可用 | 由既有轮次失败路径处理，本轮未新增真实联调 | 留在 X06 |
| Redis 中断 / SSE 断流 | 未覆盖，需要运行中的前后端联调与网络注入 | 留在 X06 |

结论：可离线验证的降级路径已固化；真实网络与中间件故障注入仍属长稳阶段，不冒充通过。