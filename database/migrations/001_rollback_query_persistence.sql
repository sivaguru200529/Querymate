-- ============================================================================
-- QueryMate M14 Stage 3.5.1 — Rollback 001: Query Persistence Foundation
-- Compatible with PostgreSQL 17.
--
-- WARNING: DROPS querymate_meta.saved_queries and querymate_meta.query_history.
-- NEVER execute against a database containing user data without explicit
-- authorization and a verified backup.
--
-- Intentionally does NOT use DROP SCHEMA ... CASCADE, does NOT alter public
-- business tables or querymate_app, and preserves querymate_meta schema,
-- schema_migrations history table, and querymate_meta_app role so operators
-- can inspect/drop them explicitly if desired.
-- ============================================================================

BEGIN;

DROP POLICY IF EXISTS querymate_meta_app_all_saved_queries ON querymate_meta.saved_queries;
DROP POLICY IF EXISTS querymate_meta_app_all_query_history ON querymate_meta.query_history;
DROP POLICY IF EXISTS querymate_meta_app_select_migrations ON querymate_meta.schema_migrations;

DROP TABLE IF EXISTS querymate_meta.saved_queries;
DROP TABLE IF EXISTS querymate_meta.query_history;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM information_schema.tables
        WHERE table_schema = 'querymate_meta'
          AND table_name = 'schema_migrations'
    ) THEN
        DELETE FROM querymate_meta.schema_migrations WHERE version = '001';
    END IF;
END;
$$;

COMMIT;
