-- Asterway 迁移台账表（人工审批后由 DBA 在目标库执行一次）。
-- 本文件不会自动执行；Java 仍保持 spring.sql.init.mode=never。
-- 目标：让每个环境可核对“执行了哪些 SQL、校验和是多少、谁执行的、如何回滚”。

CREATE TABLE IF NOT EXISTS public.asterway_schema_migration (
    id            bigserial PRIMARY KEY,
    version       text        NOT NULL UNIQUE,
    description   text        NOT NULL,
    checksum      text        NOT NULL,
    applied_at    timestamptz NOT NULL DEFAULT now(),
    applied_by    text        NOT NULL DEFAULT current_user,
    execution_ms  integer,
    rollback_note text
);

COMMENT ON TABLE public.asterway_schema_migration IS
    'Asterway 迁移版本台账；checksum 取 scripts/migration/sql-manifest.json 中的 sha256。';

-- 台账只追加不更新：重复执行同一版本由 UNIQUE(version) 阻止。
-- 如确需重新执行修复脚本，必须新增版本号（例如 V2.1.1-fix1），不要修改历史行。

-- 基线登记示例（V2.1 全量初始化完成后执行一次，按实际校验和替换占位值）：
-- INSERT INTO public.asterway_schema_migration (version, description, checksum, rollback_note)
-- VALUES ('V2.1-baseline', 'V2.1 全量初始化', '<sha256>', '恢复到初始化前备份')
-- ON CONFLICT (version) DO NOTHING;