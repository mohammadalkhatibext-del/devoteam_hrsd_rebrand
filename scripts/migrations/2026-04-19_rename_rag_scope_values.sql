-- ─────────────────────────────────────────────────────────────────────────────
-- 2026-04-19 · Rename RAG scope values to match OCI path prefixes
--
-- Aligns the vocabulary used across OCI bucket prefixes, the DB scope column,
-- and the SQL filters in rag/rag_pipeline.py on a single set of names:
--
--     OCI path               DB scope (old → new)        SQL filter (new)
--     rag/public/…           'global'     → 'public'     scope='public'
--     rag/personal/…         'user'       → 'personal'   scope='personal'
--     rag/minister/…         'restricted' → 'minister'   scope='minister'
--     agents/…              'agent'     (unchanged)    scope='agent'
--
-- Run this BEFORE (or together with) deploying rag_assistant/service.py,
-- rag_assistant/rag/rag_pipeline.py, rag_assistant/documents_router.py.
-- After the code is deployed, inserts with the old CHECK still in place
-- raise ORA-02290.
--
-- How to run in Oracle Database Actions → SQL:
--   1. Log in as HRSDAPP (the app user).
--   2. Paste this entire file into the worksheet.
--   3. Click "Run Script" (NOT "Run Statement") so each PL/SQL block runs
--      as a single unit. The green check icon next to "Run Statement" runs
--      only the current line — do NOT use that.
--   4. Open the "Script Output" tab to see DBMS_OUTPUT messages.
--
-- Safe to re-run: each block checks current state before acting.
-- ─────────────────────────────────────────────────────────────────────────────

SET SERVEROUTPUT ON;

-- ─── 0. Diagnostic: list every CHECK constraint on the table ─────────────────
-- Helps confirm which constraint is blocking inserts. Look in Script Output.

BEGIN
    DBMS_OUTPUT.PUT_LINE('--- CHECK constraints on KNOWLEDGE_BASE_VECTORS ---');
    FOR r IN (
        SELECT constraint_name, search_condition_vc
          FROM user_constraints
         WHERE table_name = 'KNOWLEDGE_BASE_VECTORS'
           AND constraint_type = 'C'
         ORDER BY constraint_name
    ) LOOP
        DBMS_OUTPUT.PUT_LINE(r.constraint_name || ' : ' || r.search_condition_vc);
    END LOOP;
END;
/

-- ─── 1. Drop the legacy scope CHECK constraint ───────────────────────────────
-- Oracle stores unquoted column names UPPER-CASE in the constraint text and
-- the string literals exactly as written in the DDL (lower-case here), so the
-- lookup uses LOWER() on both sides to be bullet-proof.

DECLARE
    v_name VARCHAR2(128);
BEGIN
    SELECT constraint_name
      INTO v_name
      FROM user_constraints
     WHERE table_name = 'KNOWLEDGE_BASE_VECTORS'
       AND constraint_type = 'C'
       AND LOWER(search_condition_vc) LIKE '%scope%'
       AND LOWER(search_condition_vc) LIKE '%global%'
       AND ROWNUM = 1;

    EXECUTE IMMEDIATE 'ALTER TABLE knowledge_base_vectors DROP CONSTRAINT ' || v_name;
    DBMS_OUTPUT.PUT_LINE('Dropped legacy scope CHECK: ' || v_name);
EXCEPTION
    WHEN NO_DATA_FOUND THEN
        DBMS_OUTPUT.PUT_LINE('No legacy scope CHECK found (already migrated).');
END;
/

-- ─── 2. Rename existing row values ────────────────────────────────────────────

UPDATE knowledge_base_vectors
   SET scope = CASE scope
                   WHEN 'global'     THEN 'public'
                   WHEN 'user'       THEN 'personal'
                   WHEN 'restricted' THEN 'minister'
                   ELSE scope
               END
 WHERE scope IN ('global', 'user', 'restricted');

COMMIT;

-- ─── 3. Re-add the CHECK with the new allowed values ─────────────────────────
-- Only added if missing; the ORA-02264 catch makes the script idempotent.

DECLARE
    v_exists NUMBER;
BEGIN
    SELECT COUNT(*) INTO v_exists
      FROM user_constraints
     WHERE table_name = 'KNOWLEDGE_BASE_VECTORS'
       AND constraint_type = 'C'
       AND LOWER(search_condition_vc) LIKE '%scope%'
       AND LOWER(search_condition_vc) LIKE '%public%'
       AND LOWER(search_condition_vc) LIKE '%personal%';

    IF v_exists = 0 THEN
        EXECUTE IMMEDIATE q'[
            ALTER TABLE knowledge_base_vectors
                ADD CONSTRAINT knowledge_base_vectors_scope_ck
                CHECK (scope IN ('public', 'personal', 'minister', 'intern'))
        ]';
        DBMS_OUTPUT.PUT_LINE('Added new scope CHECK constraint.');
    ELSE
        DBMS_OUTPUT.PUT_LINE('New scope CHECK already present — skipping.');
    END IF;
END;
/

-- ─── 4. Verify ────────────────────────────────────────────────────────────────

BEGIN
    DBMS_OUTPUT.PUT_LINE('--- Post-migration scope distribution ---');
    FOR r IN (
        SELECT scope, COUNT(*) AS n
          FROM knowledge_base_vectors
         GROUP BY scope
         ORDER BY scope
    ) LOOP
        DBMS_OUTPUT.PUT_LINE(RPAD(r.scope, 12) || ' : ' || r.n);
    END LOOP;
END;
/

-- ─── 5. (Optional) drop the dead `visibility` column ─────────────────────────
-- The ingest pipeline no longer writes this column — `scope` carries the same
-- information. The DEFAULT 'public' keeps legacy rows valid. Uncomment to drop.
--
-- ALTER TABLE knowledge_base_vectors DROP COLUMN visibility;
