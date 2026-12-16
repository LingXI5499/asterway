BEGIN;
SET LOCAL lock_timeout = '5s';

ALTER TABLE agent.embedding_profile ADD COLUMN IF NOT EXISTS revision varchar(100) NOT NULL DEFAULT '';
CREATE UNIQUE INDEX IF NOT EXISTS uk_agent_embedding_profile_space
    ON agent.embedding_profile (lower(provider), model, revision, dimension);

CREATE TABLE IF NOT EXISTS agent.knowledge_chunk_vector (
    chunk_id bigint NOT NULL REFERENCES agent.knowledge_chunk(id) ON DELETE CASCADE,
    profile_code varchar(100) NOT NULL REFERENCES agent.embedding_profile(code),
    vector_value public.vector(1024) NOT NULL,
    PRIMARY KEY (chunk_id, profile_code)
);

CREATE TABLE IF NOT EXISTS agent.memory_vector (
    memory_id bigint NOT NULL REFERENCES agent.memory(id) ON DELETE CASCADE,
    profile_code varchar(100) NOT NULL REFERENCES agent.embedding_profile(code),
    vector_value public.vector(1024) NOT NULL,
    PRIMARY KEY (memory_id, profile_code)
);

COMMENT ON TABLE agent.knowledge_chunk_vector IS '可并存的知识片段向量空间；旧向量来源未核实时保留原值，以待重建';
COMMENT ON TABLE agent.memory_vector IS '可并存的记忆向量空间；归属和状态由原记忆行校验';

COMMIT;
