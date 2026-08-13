-- Fixup for 2026-05-19_rename_intern_to_agent.sql
-- =============================================================================
-- The original migration tried to UPDATE rows to 'agent' BEFORE dropping the
-- old CHECK constraint that disallowed 'agent'. The UPDATE rolled back, and
-- the subsequent ADD CONSTRAINT step then failed because the 'intern' rows
-- were still present.
--
-- This fixup script:
--   1. Drops the OLD check constraints (by their actual Oracle names, which
--      the dynamic lookup in the original script missed).
--   2. Drops the NEW constraints if they partially exist (defensive).
--   3. Runs the UPDATE statements now that no CHECK blocks them.
--   4. Re-adds the new constraints with the agent enum value.
--
-- Idempotent — safe to re-run.
-- =============================================================================

-- ─── chat_history.agent_type ─────────────────────────────────────────────────
-- Drop OLD constraint (the one that fired ORA-02290).
BEGIN
    EXECUTE IMMEDIATE 'ALTER TABLE chat_history DROP CONSTRAINT CHAT_HISTORY_AGENT_TYPE_CHK';
EXCEPTION
    WHEN OTHERS THEN
        IF SQLCODE = -2443 THEN NULL;  -- ORA-02443: constraint does not exist
        ELSE RAISE;
        END IF;
END;
/

-- Drop NEW constraint if a previous run partially applied it.
BEGIN
    EXECUTE IMMEDIATE 'ALTER TABLE chat_history DROP CONSTRAINT chat_history_agent_type_ck';
EXCEPTION
    WHEN OTHERS THEN
        IF SQLCODE = -2443 THEN NULL;
        ELSE RAISE;
        END IF;
END;
/

-- Now the UPDATE can land — no CHECK blocks it.
UPDATE chat_history SET agent_type = 'agent' WHERE agent_type = 'intern';

-- Re-add the new constraint.
ALTER TABLE chat_history
    ADD CONSTRAINT chat_history_agent_type_ck
    CHECK (agent_type IN ('general', 'rag', 'scheduler', 'agent', 'tasks'));


-- ─── knowledge_base_vectors.scope ────────────────────────────────────────────
-- Drop OLD/NEW scope constraint — both go by the same name in schema_oracle.sql.
BEGIN
    EXECUTE IMMEDIATE 'ALTER TABLE knowledge_base_vectors DROP CONSTRAINT knowledge_base_vectors_scope_ck';
EXCEPTION
    WHEN OTHERS THEN
        IF SQLCODE = -2443 THEN NULL;
        ELSE RAISE;
        END IF;
END;
/

UPDATE knowledge_base_vectors SET scope = 'agent' WHERE scope = 'intern';

ALTER TABLE knowledge_base_vectors
    ADD CONSTRAINT knowledge_base_vectors_scope_ck
    CHECK (scope IN ('public', 'personal', 'minister', 'agent'));


COMMIT;



