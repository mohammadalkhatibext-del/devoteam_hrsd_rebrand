-- ─────────────────────────────────────────────────────────────────────────────
-- 2026-04-22 · Seed 10 test users for per-user data isolation testing
--
-- Inserts user1..user10 with deterministic UUIDs so they're stable across
-- environments. No password column is added — credentials live in
-- backend/auth/test_users.py and will be deleted once SSO replaces them.
--
-- The original test user (test-user-001) is kept; this migration only adds.
--
-- How to run in Oracle Database Actions → SQL:
--   1. Log in as HRSDAPP.
--   2. Paste this entire file into the worksheet.
--   3. Click "Run Script".
--
-- Safe to re-run.
-- ─────────────────────────────────────────────────────────────────────────────

SET SERVEROUTPUT ON;

MERGE INTO users u
USING (
    SELECT 'a0000000-0000-0000-0000-000000000010' AS user_id, 'user1'  AS sso_subject_id, 'User One'    AS display_name, 'user1@hrsd.local'  AS email, 'user' AS role FROM dual UNION ALL
    SELECT 'a0000000-0000-0000-0000-000000000011',           'user2',                    'User Two',                   'user2@hrsd.local',                   'user'                  FROM dual UNION ALL
    SELECT 'a0000000-0000-0000-0000-000000000012',           'user3',                    'User Three',                 'user3@hrsd.local',                   'user'                  FROM dual UNION ALL
    SELECT 'a0000000-0000-0000-0000-000000000013',           'user4',                    'User Four',                  'user4@hrsd.local',                   'user'                  FROM dual UNION ALL
    SELECT 'a0000000-0000-0000-0000-000000000014',           'user5',                    'User Five',                  'user5@hrsd.local',                   'user'                  FROM dual UNION ALL
    SELECT 'a0000000-0000-0000-0000-000000000015',           'user6',                    'User Six',                   'user6@hrsd.local',                   'user'                  FROM dual UNION ALL
    SELECT 'a0000000-0000-0000-0000-000000000016',           'user7',                    'User Seven',                 'user7@hrsd.local',                   'user'                  FROM dual UNION ALL
    SELECT 'a0000000-0000-0000-0000-000000000017',           'user8',                    'User Eight',                 'user8@hrsd.local',                   'user'                  FROM dual UNION ALL
    SELECT 'a0000000-0000-0000-0000-000000000018',           'user9',                    'User Nine',                  'user9@hrsd.local',                   'minister'              FROM dual UNION ALL
    SELECT 'a0000000-0000-0000-0000-000000000019',           'user10',                   'User Ten',                   'user10@hrsd.local',                  'minister'              FROM dual
) src
ON (u.sso_subject_id = src.sso_subject_id)
WHEN NOT MATCHED THEN
    INSERT (user_id, sso_subject_id, display_name, email, role, is_active, created_at)
    VALUES (src.user_id, src.sso_subject_id, src.display_name, src.email, src.role, 1, SYSTIMESTAMP);

COMMIT;

BEGIN
    DBMS_OUTPUT.PUT_LINE('--- Seeded test users ---');
    FOR r IN (
        SELECT sso_subject_id, display_name, role
          FROM users
         WHERE sso_subject_id LIKE 'user%'
         ORDER BY sso_subject_id
    ) LOOP
        DBMS_OUTPUT.PUT_LINE(RPAD(r.sso_subject_id, 8) || ' | ' || RPAD(r.display_name, 12) || ' | ' || r.role);
    END LOOP;
END;
/
