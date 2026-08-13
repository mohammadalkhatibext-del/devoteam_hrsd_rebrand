-- Migration: rename `intern_id` column to `agent_id` and enum values 'intern' → 'agent'
-- =============================================================================
-- Apply AFTER deploying code that uses `agent_id` / `'agent'`. Running this
-- BEFORE the code deploy will break the running application because the old
-- code still queries `intern_id` / `'intern'`. Apply order:
--   1. Stop the API.
--   2. Run this script (Database Actions → SQL as the app user).
--   3. Start the new code.
--
-- Affected:
--   custom_agents.intern_id            → custom_agents.agent_id   (PRIMARY KEY)
--   chat_history.intern_id             → chat_history.agent_id    (FK)
--   chat_history.agent_type='intern'   → agent_type='agent'       (CHECK constraint + data)
--   knowledge_base_vectors.intern_id   → knowledge_base_vectors.agent_id (FK)
--   knowledge_base_vectors.scope='intern' → scope='agent'         (CHECK constraint + data)
--   ingest_queue.intern_id             → ingest_queue.agent_id
--   ingest_queue.job_type='intern'     → job_type='agent'         (data)
--   idx_kbv_intern                     → idx_kbv_agent
--
-- This script is idempotent: re-running has no effect once applied.
-- =============================================================================

-- Helper macro pattern: wrap column renames in EXCEPTION blocks so re-runs
-- after the column is already gone (ORA-00904) become no-ops.

-- ─── 1. custom_agents: rename PK column intern_id → agent_id ─────────────────
-- The PK is implicit (no named constraint), so a column rename is sufficient.

BEGIN
    EXECUTE IMMEDIATE 'ALTER TABLE custom_agents RENAME COLUMN intern_id TO agent_id';
EXCEPTION
    WHEN OTHERS THEN
        IF SQLCODE = -904 THEN NULL;  -- column already renamed
        ELSE RAISE;
        END IF;
END;
/


-- ─── 2. chat_history: rename FK column intern_id → agent_id ──────────────────
-- The inline REFERENCES creates an auto-named FK. We rename the column; Oracle
-- updates the referencing column on the FK definition automatically.

BEGIN
    EXECUTE IMMEDIATE 'ALTER TABLE chat_history RENAME COLUMN intern_id TO agent_id';
EXCEPTION
    WHEN OTHERS THEN
        IF SQLCODE = -904 THEN NULL;  -- column already renamed
        ELSE RAISE;
        END IF;
END;
/


-- ─── 3. chat_history.agent_type: 'intern' → 'agent' ─────────────────────────
-- Order matters: the old CHECK constraint bans 'agent', so we must drop it
-- BEFORE updating rows. Then we re-add a new CHECK that allows 'agent'.

-- 3a. Drop the OLD constraint by its real name (named in earlier schema).
BEGIN
    EXECUTE IMMEDIATE 'ALTER TABLE chat_history DROP CONSTRAINT CHAT_HISTORY_AGENT_TYPE_CHK';
EXCEPTION
    WHEN OTHERS THEN
        IF SQLCODE = -2443 THEN NULL;  -- ORA-02443: constraint does not exist
        ELSE RAISE;
        END IF;
END;
/

-- 3b. Drop the NEW constraint too in case a partial earlier run added it.
BEGIN
    EXECUTE IMMEDIATE 'ALTER TABLE chat_history DROP CONSTRAINT chat_history_agent_type_ck';
EXCEPTION
    WHEN OTHERS THEN
        IF SQLCODE = -2443 THEN NULL;
        ELSE RAISE;
        END IF;
END;
/

-- 3c. Now the UPDATE is unblocked.
UPDATE chat_history SET agent_type = 'agent' WHERE agent_type = 'intern';

-- 3d. Re-add the new constraint.
ALTER TABLE chat_history
    ADD CONSTRAINT chat_history_agent_type_ck
    CHECK (agent_type IN ('general', 'rag', 'scheduler', 'agent', 'tasks'));


-- ─── 4. knowledge_base_vectors: rename intern_id → agent_id ─────────────────

BEGIN
    EXECUTE IMMEDIATE 'ALTER TABLE knowledge_base_vectors RENAME COLUMN intern_id TO agent_id';
EXCEPTION
    WHEN OTHERS THEN
        IF SQLCODE = -904 THEN NULL;  -- column already renamed
        ELSE RAISE;
        END IF;
END;
/


-- ─── 5. knowledge_base_vectors.scope: 'intern' → 'agent' ────────────────────
-- Drop the CHECK constraint FIRST so the UPDATE is not blocked.

BEGIN
    EXECUTE IMMEDIATE
        'ALTER TABLE knowledge_base_vectors DROP CONSTRAINT knowledge_base_vectors_scope_ck';
EXCEPTION
    WHEN OTHERS THEN
        IF SQLCODE = -2443 THEN NULL;  -- constraint does not exist (already migrated)
        ELSE RAISE;
        END IF;
END;
/

UPDATE knowledge_base_vectors SET scope = 'agent' WHERE scope = 'intern';

ALTER TABLE knowledge_base_vectors
    ADD CONSTRAINT knowledge_base_vectors_scope_ck
    CHECK (scope IN ('public', 'personal', 'minister', 'agent'));


-- ─── 6. ingest_queue: rename intern_id → agent_id + job_type data ───────────

ALTER TABLE ingest_queue RENAME COLUMN intern_id TO agent_id;

UPDATE ingest_queue SET job_type = 'agent' WHERE job_type = 'intern';
UPDATE ingest_queue SET scope    = 'agent' WHERE scope    = 'intern';
UPDATE ingest_queue SET db_scope = 'agent' WHERE db_scope = 'intern';


-- ─── 7. Rename index idx_kbv_intern → idx_kbv_agent ──────────────────────────

BEGIN
    EXECUTE IMMEDIATE 'ALTER INDEX idx_kbv_intern RENAME TO idx_kbv_agent';
EXCEPTION
    WHEN OTHERS THEN
        IF SQLCODE = -1418 THEN NULL;  -- index does not exist (already migrated)
        ELSE RAISE;
        END IF;
END;
/

COMMIT;
