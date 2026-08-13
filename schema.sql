-- Devoteam AI Executive Office — PostgreSQL schema v6  [LEGACY — DO NOT USE]
--
-- This file is kept for historical reference only.
-- The project was migrated to Oracle 23ai + OCI Object Storage.
-- Use schema_oracle.sql for all new environments.
--
-- Based on ai_platform_schema_v6.dbml
-- Key change from v5: custom_agents.agent_id renamed to custom_agents.intern_id
--
-- Run once to set up a fresh database:
--   psql -U postgres -d hrsd_ai -f schema.sql
--
-- Safe to re-run: all statements use IF NOT EXISTS / ON CONFLICT DO NOTHING.

-- ─── users ────────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS users (
    user_id        UUID         PRIMARY KEY,
    sso_subject_id TEXT         UNIQUE NOT NULL,
    display_name   TEXT         NOT NULL,
    email          TEXT         UNIQUE NOT NULL,
    department     TEXT,
    job_title      TEXT,
    role           TEXT         NOT NULL DEFAULT 'user'
                                CHECK (role IN ('user', 'minister', 'admin')),
    is_active      BOOLEAN      NOT NULL DEFAULT true,
    preferences    JSONB,
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    last_login_at  TIMESTAMPTZ
);

-- ─── custom_agents ────────────────────────────────────────────────────────────
-- PK is intern_id (renamed from agent_id in v5)

CREATE TABLE IF NOT EXISTS custom_agents (
    intern_id                UUID        PRIMARY KEY,
    user_id                  UUID        NOT NULL REFERENCES users(user_id),
    name                     TEXT        NOT NULL,
    description              TEXT,
    system_prompt            TEXT        NOT NULL,
    learned_behavior         TEXT,
    pending_behavior         TEXT,
    pending_behavior_chat_id UUID,
    behavior_history         JSONB       NOT NULL DEFAULT '[]'::jsonb,
    trainer_last_run_at      TIMESTAMPTZ,
    is_active                BOOLEAN     NOT NULL DEFAULT true,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ─── chat_history ─────────────────────────────────────────────────────────────
-- intern_id FK references custom_agents.intern_id

CREATE TABLE IF NOT EXISTS chat_history (
    message_id          UUID        PRIMARY KEY,
    chat_id             UUID        NOT NULL,
    user_id             UUID        NOT NULL REFERENCES users(user_id),
    agent_type          TEXT        NOT NULL
                                    CHECK (agent_type IN ('general', 'rag', 'scheduler', 'intern')),
    intern_id           UUID        REFERENCES custom_agents(intern_id),
    sequence_number     INTEGER     NOT NULL,
    role                TEXT        NOT NULL
                                    CHECK (role IN ('user', 'assistant', 'system', 'tool')),
    content             TEXT        NOT NULL,
    token_count         INTEGER,
    cited_sources       JSONB,
    tool_calls          JSONB,
    action_type         TEXT,
    exchange_item_id    TEXT,
    payload_summary     TEXT,
    confirmation_status TEXT,
    execution_status    TEXT,
    rating              TEXT        CHECK (rating IN ('positive', 'negative')),
    rating_feedback     TEXT,
    trainer_processed   BOOLEAN     NOT NULL DEFAULT false,
    chat_title          TEXT,
    is_deleted          BOOLEAN     NOT NULL DEFAULT false,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ─── knowledge_base_vectors ───────────────────────────────────────────────────
-- intern_id FK references custom_agents.intern_id

CREATE TABLE IF NOT EXISTS knowledge_base_vectors (
    chunk_id          UUID        PRIMARY KEY,
    original_filename TEXT        NOT NULL,
    storage_path      TEXT        NOT NULL,
    mime_type         TEXT        NOT NULL,
    file_size_bytes   BIGINT      NOT NULL,
    scope             TEXT        NOT NULL
                                  CHECK (scope IN ('global', 'user', 'intern', 'restricted')),
    uploaded_by       UUID        NOT NULL REFERENCES users(user_id),
    user_id           UUID        REFERENCES users(user_id),
    intern_id         UUID        REFERENCES custom_agents(intern_id),
    visibility        TEXT        NOT NULL DEFAULT 'public'
                                  CHECK (visibility IN ('public', 'restricted')),
    chunk_index       INTEGER     NOT NULL,
    page_number       INTEGER,
    content           TEXT        NOT NULL,
    token_count       INTEGER     NOT NULL,
    chroma_id         TEXT        UNIQUE NOT NULL,
    chroma_collection TEXT        NOT NULL,
    status            TEXT        NOT NULL DEFAULT 'pending'
                                  CHECK (status IN ('pending', 'processing', 'ready', 'failed')),
    error_message     TEXT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ─── indexes ──────────────────────────────────────────────────────────────────

CREATE INDEX IF NOT EXISTS idx_chat_history_chat_id
    ON chat_history(chat_id);

CREATE INDEX IF NOT EXISTS idx_chat_history_trainer
    ON chat_history(agent_type, trainer_processed, rating)
    WHERE rating IS NOT NULL
      AND trainer_processed = false
      AND agent_type = 'intern';

CREATE INDEX IF NOT EXISTS idx_custom_agents_user
    ON custom_agents(user_id, is_active);

CREATE INDEX IF NOT EXISTS idx_kbv_intern
    ON knowledge_base_vectors(intern_id, scope);

-- ─── test user seed ───────────────────────────────────────────────────────────
-- JWT token must have sub = 'test-user-001' to match this row.
-- Generate a token with:
--   venv\Scripts\python scripts\generate_token.py

INSERT INTO users (user_id, sso_subject_id, display_name, email, role, created_at)
VALUES (
    'a0000000-0000-0000-0000-000000000001',
    'test-user-001',
    'Test User',
    'test@hrsd.local',
    'admin',
    NOW()
) ON CONFLICT DO NOTHING;
