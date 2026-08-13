-- Devoteam AI Executive Office — Oracle 23ai Schema
--
-- Replaces schema.sql (PostgreSQL v6, now legacy/reference only).
-- Run once against the HRSDAPP schema in Oracle Database Actions → SQL.
-- Safe to re-run: all CREATE statements use IF NOT EXISTS; INSERTs use MERGE.
--
-- After running this file, apply migrations in order:
--   scripts/migrations/2026-04-19_rename_rag_scope_values.sql   (upgrading old DB only)
--   scripts/migrations/2026-04-22_seed_test_users.sql
--   scripts/migrations/2026-05-03_add_ingest_queue.sql          (only on databases created before 2026-05-03 — fresh DBs get the table from this file)
--   scripts/migrations/2026-05-19_rename_intern_to_agent.sql    (only on databases created before 2026-05-19 — fresh DBs already use agent_id/'agent')
--
-- Verified against live Autonomous Database 2026-04-26.
--
-- Oracle syntax notes vs PostgreSQL:
--   UUID          → VARCHAR2(36)
--   TEXT (short)  → VARCHAR2(N)
--   TEXT (long)   → CLOB
--   JSONB         → JSON
--   BOOLEAN       → NUMBER(1,0)    — 0 = false, 1 = true
--   NOW()         → SYSTIMESTAMP
--   TIMESTAMPTZ   → TIMESTAMP WITH TIME ZONE
--   SERIAL        → NUMBER GENERATED ALWAYS AS IDENTITY
--   LIMIT N       → FETCH FIRST N ROWS ONLY
--   DEFAULT must appear before NOT NULL
-- ─────────────────────────────────────────────────────────────────────────────


-- ─── users ────────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS users (
    user_id         VARCHAR2(36)              PRIMARY KEY,
    sso_subject_id  VARCHAR2(255)             NOT NULL UNIQUE,
    display_name    VARCHAR2(255)             NOT NULL,
    email           VARCHAR2(255)             NOT NULL UNIQUE,
    department      VARCHAR2(255),
    job_title       VARCHAR2(255),
    role            VARCHAR2(20)              DEFAULT 'user' NOT NULL
                                              CHECK (role IN ('user', 'minister', 'admin')),
    is_active       NUMBER(1,0)               DEFAULT 1 NOT NULL,
    preferences     JSON,
    created_at      TIMESTAMP WITH TIME ZONE  DEFAULT SYSTIMESTAMP NOT NULL,
    last_login_at   TIMESTAMP WITH TIME ZONE
);


-- ─── custom_agents (My Agents) ────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS custom_agents (
    agent_id                VARCHAR2(36)              PRIMARY KEY,
    user_id                  VARCHAR2(36)              NOT NULL REFERENCES users(user_id),
    name                     VARCHAR2(255)             NOT NULL,
    description              CLOB,
    system_prompt            CLOB                      NOT NULL,
    learned_behavior         CLOB,
    pending_behavior         CLOB,
    pending_behavior_chat_id VARCHAR2(36),
    behavior_history         JSON,                     -- JSON array, default '[]'
    trainer_last_run_at      TIMESTAMP WITH TIME ZONE,
    is_active                NUMBER(1,0)               DEFAULT 1 NOT NULL,
    created_at               TIMESTAMP WITH TIME ZONE  DEFAULT SYSTIMESTAMP NOT NULL,
    updated_at               TIMESTAMP WITH TIME ZONE  DEFAULT SYSTIMESTAMP NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_custom_agents_user
    ON custom_agents (user_id, is_active);


-- ─── chat_history ─────────────────────────────────────────────────────────────
-- Single table for all agent types:
--   general   → AI Assistant (orchestrator)
--   rag       → Consultation Agent
--   scheduler → Calendar & Scheduling
--   agent     → My Agents

CREATE TABLE IF NOT EXISTS chat_history (
    message_id          VARCHAR2(36)              PRIMARY KEY,
    chat_id             VARCHAR2(36)              NOT NULL,
    user_id             VARCHAR2(36)              NOT NULL REFERENCES users(user_id),
    agent_type          VARCHAR2(20)              DEFAULT 'general' NOT NULL
                                                  CHECK (agent_type IN ('general', 'rag', 'scheduler', 'agent', 'tasks')),
    agent_id           VARCHAR2(36)              REFERENCES custom_agents(agent_id),
    sequence_number     NUMBER(10,0)              NOT NULL,
    role                VARCHAR2(20)              NOT NULL
                                                  CHECK (role IN ('user', 'assistant', 'system', 'tool')),
    content             CLOB                      NOT NULL,
    token_count         NUMBER(10,0),
    cited_sources       JSON,                     -- array of citation objects (RAG)
    tool_calls          JSON,                     -- array of tool call objects (scheduler)
    action_type         VARCHAR2(100),            -- intent label: scheduling / rag / general
    exchange_item_id    VARCHAR2(255),
    payload_summary     CLOB,
    confirmation_status VARCHAR2(100),
    execution_status    VARCHAR2(100),
    rating              VARCHAR2(20)              CHECK (rating IN ('positive', 'negative')),
    rating_feedback     CLOB,
    trainer_processed   NUMBER(1,0)               DEFAULT 0 NOT NULL,
    chat_title          VARCHAR2(500),
    is_deleted          NUMBER(1,0)               DEFAULT 0 NOT NULL,
    created_at          TIMESTAMP WITH TIME ZONE  DEFAULT SYSTIMESTAMP NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chat_history_chat_id
    ON chat_history (chat_id);

CREATE INDEX IF NOT EXISTS idx_chat_history_trainer
    ON chat_history (agent_type, trainer_processed, rating);


-- ─── knowledge_base_vectors ───────────────────────────────────────────────────
-- Stores both RAG (Consultation Agent) and agent knowledge base chunks.
-- The embedding column is Oracle 23ai native VECTOR with an HNSW index.
--
-- scope values (enforced by named CHECK constraint):
--   'public'   — visible to all users
--   'personal' — visible only to the uploading user
--   'minister' — visible only to JWT role='minister' users
--   'agent'    — scoped to a specific My-Agents agent's RAG pipeline

CREATE TABLE IF NOT EXISTS knowledge_base_vectors (
    chunk_id          VARCHAR2(36)              PRIMARY KEY,
    original_filename VARCHAR2(1000)            NOT NULL,
    storage_path      VARCHAR2(1000)            NOT NULL,    -- OCI object name
    mime_type         VARCHAR2(255)             NOT NULL,
    file_size_bytes   NUMBER(19,0)              NOT NULL,
    scope             VARCHAR2(20)              NOT NULL,
    uploaded_by       VARCHAR2(36)              NOT NULL REFERENCES users(user_id),
    user_id           VARCHAR2(36)              REFERENCES users(user_id),
    agent_id         VARCHAR2(36)              REFERENCES custom_agents(agent_id),
    visibility        VARCHAR2(20)              DEFAULT 'public' NOT NULL
                                                CHECK (visibility IN ('public', 'restricted')),
    chunk_index       NUMBER(10,0)              NOT NULL,
    page_number       NUMBER(10,0),
    content           CLOB                      NOT NULL,
    token_count       NUMBER(10,0)              NOT NULL,
    status            VARCHAR2(20)              DEFAULT 'pending' NOT NULL
                                                CHECK (status IN ('pending', 'processing', 'ready', 'failed')),
    error_message     CLOB,
    created_at        TIMESTAMP WITH TIME ZONE  DEFAULT SYSTIMESTAMP NOT NULL,
    embedding         VECTOR(1536, FLOAT32),    -- Cohere embed-v4.0, 1536 dims
    CONSTRAINT knowledge_base_vectors_scope_ck
        CHECK (scope IN ('public', 'personal', 'minister', 'agent'))
);

-- HNSW vector index — used automatically by VECTOR_DISTANCE(..., COSINE) queries.
CREATE VECTOR INDEX IF NOT EXISTS idx_kbv_embedding
    ON knowledge_base_vectors (embedding)
    ORGANIZATION INMEMORY NEIGHBOR GRAPH
    DISTANCE COSINE
    WITH TARGET ACCURACY 95;

CREATE INDEX IF NOT EXISTS idx_kbv_agent
    ON knowledge_base_vectors (agent_id, scope);


-- ─── ingest_queue ─────────────────────────────────────────────────────────────
-- Async ingest queue used when ASYNC_INGEST=true.  The upload endpoint pushes
-- the file to OCI Object Storage and inserts a 'pending' job row here; the
-- separate chunker worker container (Dockerfile.chunker) picks the row up,
-- extracts/chunks/embeds the document, then writes chunks into
-- knowledge_base_vectors and marks the job 'done'.
--
-- Decoupling the API request from the slow chunk/embed/insert step keeps
-- the upload endpoint snappy under load.  When ASYNC_INGEST is unset (the
-- default in dev) the API processes inline and never touches this table.

CREATE TABLE IF NOT EXISTS ingest_queue (
    job_id       VARCHAR2(36)             DEFAULT SYS_GUID() PRIMARY KEY,
    job_type     VARCHAR2(20)             NOT NULL,    -- 'rag' or 'agent'
    oci_path     VARCHAR2(1000)           NOT NULL,    -- OCI object key (not full URL)
    filename     VARCHAR2(500)            NOT NULL,
    mime_type    VARCHAR2(200)            NOT NULL,
    scope        VARCHAR2(20),                          -- UI scope: public/private/minister/agent
    db_scope     VARCHAR2(20),                          -- DB scope: public/personal/minister/agent
    agent_id    VARCHAR2(36),                          -- populated for job_type='agent'
    uploaded_by  VARCHAR2(200)            NOT NULL,
    file_size    NUMBER,
    status       VARCHAR2(20)             DEFAULT 'pending'  -- pending | processing | done | failed
                                                              CHECK (status IN ('pending', 'processing', 'done', 'failed')),
    error_msg    CLOB,
    created_at   TIMESTAMP                DEFAULT SYSTIMESTAMP,
    processed_at TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_ingest_queue_status
    ON ingest_queue (status, created_at);


-- ─── tasks ───────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS tasks (
    task_id         VARCHAR2(36)              DEFAULT SYS_GUID() PRIMARY KEY,
    user_id         VARCHAR2(36)              NOT NULL REFERENCES users(user_id),
    title           VARCHAR2(1000)            NOT NULL,
    description     CLOB,
    task_date       VARCHAR2(10)              NOT NULL,
    start_time      VARCHAR2(10),
    end_time        VARCHAR2(10),
    location        VARCHAR2(500),
    priority        VARCHAR2(10)  DEFAULT 'medium' NOT NULL CHECK (priority IN ('high','medium','low')),
    status          VARCHAR2(20)  DEFAULT 'todo' NOT NULL CHECK (status IN ('todo','inprogress','done')),
    is_deleted      NUMBER(1,0)   DEFAULT 0 NOT NULL,
    created_at      TIMESTAMP WITH TIME ZONE DEFAULT SYSTIMESTAMP NOT NULL,
    updated_at      TIMESTAMP WITH TIME ZONE DEFAULT SYSTIMESTAMP NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tasks_user_date   ON tasks (user_id, task_date, is_deleted);
CREATE INDEX IF NOT EXISTS idx_tasks_user_status ON tasks (user_id, status, is_deleted);

-- ─── Initial test user ────────────────────────────────────────────────────────
-- Allows generate_token.py to work immediately on a fresh DB.
-- Run scripts/migrations/2026-04-22_seed_test_users.sql to add user1..user10.

MERGE INTO users u
USING (
    SELECT
        'a0000000-0000-0000-0000-000000000001' AS user_id,
        'test-user-001'                        AS sso_subject_id,
        'Test User'                            AS display_name,
        'test@hrsd.local'                      AS email,
        'admin'                                AS role
    FROM dual
) src
ON (u.sso_subject_id = src.sso_subject_id)
WHEN NOT MATCHED THEN
    INSERT (user_id, sso_subject_id, display_name, email, role, is_active, created_at)
    VALUES (src.user_id, src.sso_subject_id, src.display_name, src.email, src.role, 1, SYSTIMESTAMP);

COMMIT;
