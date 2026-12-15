-- V2.1 数据库前置条件与授权核验（只读，不修改任何数据）。
-- 在目标库执行：psql -v ON_ERROR_STOP=1 -f scripts/migration/preflight_v2.1.sql
-- 业务表位于 public，Agent 表位于 agent；任何一项 MISSING 都不应继续迁移。

\echo '== 1. 实例与扩展 =='
SELECT current_database() AS database,
       current_user AS login_role,
       current_setting('server_version') AS pg_version;

SELECT extname, extversion
FROM pg_extension
WHERE extname = 'vector';

\echo '== 2. schema（期望 public、agent 均 present） =='
WITH expected(schema_name) AS (VALUES ('public'), ('agent'))
SELECT e.schema_name,
       CASE WHEN n.oid IS NULL THEN 'MISSING' ELSE 'present' END AS status
FROM expected e
LEFT JOIN pg_namespace n ON n.nspname = e.schema_name
ORDER BY e.schema_name;

\echo '== 3. 关键表（期望全部 present） =='
WITH expected(table_schema, table_name) AS (
    VALUES ('public', 'identity_user'),
           ('public', 'identity_role'),
           ('public', 'goal'),
           ('public', 'stage'),
           ('public', 'task'),
           ('public', 'weekly_plan'),
           ('public', 'daily_plan'),
           ('public', 'task_assignment'),
           ('public', 'execution_session'),
           ('public', 'habit'),
           ('public', 'notification_message'),
           ('agent', 'conversation'),
           ('agent', 'knowledge_document'),
           ('agent', 'knowledge_base'),
           ('agent', 'plan_commit'),
           ('agent', 'embedding_profile')
)
SELECT e.table_schema, e.table_name,
       CASE WHEN c.oid IS NULL THEN 'MISSING' ELSE 'present' END AS status
FROM expected e
LEFT JOIN pg_namespace n ON n.nspname = e.table_schema
LEFT JOIN pg_class c ON c.relnamespace = n.oid AND c.relname = e.table_name
ORDER BY e.table_schema, e.table_name;

\echo '== 4. 当前登录角色的 schema 权限 =='
SELECT n.nspname AS schema_name,
       has_schema_privilege(current_user, n.oid, 'USAGE')  AS can_usage,
       has_schema_privilege(current_user, n.oid, 'CREATE') AS can_create
FROM pg_namespace n
WHERE n.nspname IN ('public', 'agent')
ORDER BY n.nspname;

\echo '== 5. agent schema 表级权限（按实际 Agent 角色核对） =='
SELECT table_name,
       has_table_privilege(current_user, format('agent.%I', table_name), 'SELECT') AS can_select,
       has_table_privilege(current_user, format('agent.%I', table_name), 'INSERT') AS can_insert,
       has_table_privilege(current_user, format('agent.%I', table_name), 'UPDATE') AS can_update,
       has_table_privilege(current_user, format('agent.%I', table_name), 'DELETE') AS can_delete
FROM information_schema.tables
WHERE table_schema = 'agent'
ORDER BY table_name;

\echo '== 6. 迁移台账 =='
SELECT CASE WHEN to_regclass('public.asterway_schema_migration') IS NULL
            THEN 'MISSING（首次执行需先运行 asterway_schema_migration.sql）'
            ELSE 'present' END AS migration_ledger;

-- 台账不存在时跳过明细查询，避免 ON_ERROR_STOP 中断后续核对。
SELECT to_regclass('public.asterway_schema_migration') IS NOT NULL AS has_ledger \gset
\if :has_ledger
SELECT version, checksum, applied_at, applied_by
FROM public.asterway_schema_migration
ORDER BY applied_at;
\else
\echo '（台账尚未建立，跳过版本明细）'
\endif