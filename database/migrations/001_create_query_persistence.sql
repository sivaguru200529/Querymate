-- ============================================================================
-- QueryMate M14 Stage 3.5.1 — Migration 001: Query Persistence Foundation
-- Compatible with PostgreSQL 17 (local querymate_db and Supabase PostgreSQL).
--
-- MUST BE EXECUTED BY AN ADMINISTRATIVE / MIGRATION ROLE (NOT querymate_app
-- and NOT querymate_meta_app). Runs atomically inside a single transaction.
--
-- Security guarantees:
--   * Places metadata tables in isolated schema querymate_meta (never public).
--   * Never alters existing public business tables or querymate_app grants.
--   * Creates or strictly verifies non-superuser, non-owner runtime role
--     querymate_meta_app with zero DDL privileges and zero business-table access.
--   * Optionally reads transaction-local password via set_config(
--     'querymate.meta_app_password', ..., true) — never hardcodes or logs secrets.
--   * Records migration version 001 ONLY at the end of the transaction so a
--     failed migration is never marked applied.
-- ============================================================================

BEGIN;

-- 1. Create isolated metadata schema (owned by migration/admin role).
CREATE SCHEMA IF NOT EXISTS querymate_meta;

-- 2. Minimal migration-version tracking table (no Alembic).
CREATE TABLE IF NOT EXISTS querymate_meta.schema_migrations (
    version     VARCHAR(64) PRIMARY KEY,
    description VARCHAR(256) NOT NULL,
    applied_at  TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_schema_migrations_version_nonempty
        CHECK (char_length(btrim(version)) > 0),
    CONSTRAINT chk_schema_migrations_desc_nonempty
        CHECK (char_length(btrim(description)) > 0)
);

-- Fail loudly if migration 001 is already recorded (prevents accidental replay).
DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM querymate_meta.schema_migrations
        WHERE version = '001'
    ) THEN
        RAISE EXCEPTION 'Migration 001 is already applied in querymate_meta.schema_migrations.';
    END IF;
END;
$$;

-- 3. Create query_history table (metadata & display-only SQL; NEVER result rows).
CREATE TABLE IF NOT EXISTS querymate_meta.query_history (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id                VARCHAR(128) NOT NULL,
    request_id              VARCHAR(128) NOT NULL,
    question                TEXT NOT NULL,
    business_context        TEXT,
    schema_name             VARCHAR(128),
    query_settings          JSONB NOT NULL DEFAULT '{}'::jsonb,
    database_name           VARCHAR(256),
    generated_sql           TEXT,
    status                  VARCHAR(32) NOT NULL,
    error_code              VARCHAR(64),
    row_count               INTEGER,
    truncated               BOOLEAN,
    execution_duration_ms   INTEGER,
    referenced_tables       JSONB NOT NULL DEFAULT '[]'::jsonb,
    masked_columns          JSONB NOT NULL DEFAULT '[]'::jsonb,
    warnings                JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT chk_query_history_owner_nonempty
        CHECK (char_length(btrim(owner_id)) BETWEEN 1 AND 128),
    CONSTRAINT chk_query_history_request_id_nonempty
        CHECK (char_length(btrim(request_id)) BETWEEN 1 AND 128),
    CONSTRAINT chk_query_history_question_bounds
        CHECK (char_length(btrim(question)) BETWEEN 3 AND 2000),
    CONSTRAINT chk_query_history_business_context_len
        CHECK (business_context IS NULL OR char_length(business_context) <= 2000),
    CONSTRAINT chk_query_history_status_valid
        CHECK (status IN (
            'succeeded',
            'empty',
            'ambiguous',
            'unsupported',
            'insufficient_schema',
            'validation_failed',
            'failed',
            'timed_out'
        )),
    CONSTRAINT chk_query_history_row_count_nonneg
        CHECK (row_count IS NULL OR row_count >= 0),
    CONSTRAINT chk_query_history_duration_nonneg
        CHECK (execution_duration_ms IS NULL OR execution_duration_ms >= 0),
    CONSTRAINT chk_query_history_settings_object
        CHECK (jsonb_typeof(query_settings) = 'object'),
    CONSTRAINT chk_query_history_tables_array
        CHECK (jsonb_typeof(referenced_tables) = 'array'),
    CONSTRAINT chk_query_history_masked_array
        CHECK (jsonb_typeof(masked_columns) = 'array'),
    CONSTRAINT chk_query_history_warnings_array
        CHECK (jsonb_typeof(warnings) = 'array'),
    CONSTRAINT uq_query_history_owner_request_id
        UNIQUE (owner_id, request_id)
);

-- Cursor pagination: newest-first per workspace (created_at DESC, id DESC).
CREATE INDEX IF NOT EXISTS idx_query_history_owner_created_id
    ON querymate_meta.query_history (owner_id, created_at DESC, id DESC);

-- Status filtering + cursor pagination per workspace.
CREATE INDEX IF NOT EXISTS idx_query_history_owner_status_created_id
    ON querymate_meta.query_history (owner_id, status, created_at DESC, id DESC);

-- 4. Create saved_queries table (request recreation metadata + optimistic concurrency).
CREATE TABLE IF NOT EXISTS querymate_meta.saved_queries (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id          VARCHAR(128) NOT NULL,
    name              VARCHAR(120) NOT NULL,
    description       TEXT,
    question          TEXT NOT NULL,
    business_context  TEXT,
    schema_name       VARCHAR(128),
    query_settings    JSONB NOT NULL DEFAULT '{}'::jsonb,
    version           INTEGER NOT NULL DEFAULT 1,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT chk_saved_queries_owner_nonempty
        CHECK (char_length(btrim(owner_id)) BETWEEN 1 AND 128),
    CONSTRAINT chk_saved_queries_name_bounds
        CHECK (char_length(btrim(name)) BETWEEN 1 AND 120),
    CONSTRAINT chk_saved_queries_description_len
        CHECK (description IS NULL OR char_length(description) <= 1000),
    CONSTRAINT chk_saved_queries_question_bounds
        CHECK (char_length(btrim(question)) BETWEEN 3 AND 2000),
    CONSTRAINT chk_saved_queries_business_context_len
        CHECK (business_context IS NULL OR char_length(business_context) <= 2000),
    CONSTRAINT chk_saved_queries_settings_object
        CHECK (jsonb_typeof(query_settings) = 'object'),
    CONSTRAINT chk_saved_queries_version_positive
        CHECK (version >= 1)
);

-- Case-insensitive unique saved-query name per workspace (maps to HTTP 409).
CREATE UNIQUE INDEX IF NOT EXISTS uq_saved_queries_owner_lower_name
    ON querymate_meta.saved_queries (owner_id, lower(name));

-- Listing saved queries newest-updated first per workspace.
CREATE INDEX IF NOT EXISTS idx_saved_queries_owner_updated_id
    ON querymate_meta.saved_queries (owner_id, updated_at DESC, id DESC);

-- 5. Create or strictly verify dedicated runtime role querymate_meta_app.
--    Never alters an existing role's attributes or password.
DO $$
DECLARE
    v_role record;
    v_membership_count integer;
    v_password text := current_setting('querymate.meta_app_password', true);
BEGIN
    SELECT rolname, rolsuper, rolinherit, rolcreatedb, rolcreaterole,
           rolcanlogin, rolreplication, rolbypassrls
    INTO v_role
    FROM pg_roles
    WHERE rolname = 'querymate_meta_app';

    IF NOT FOUND THEN
        IF v_password IS NULL OR btrim(v_password) = '' THEN
            RAISE EXCEPTION
                'querymate_meta_app does not exist and querymate.meta_app_password was not supplied.';
        END IF;

        EXECUTE format(
            'CREATE ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD %L',
            'querymate_meta_app',
            v_password
        );
        -- Safe session defaults applied ONLY on initial creation (never alters existing role).
        EXECUTE format('ALTER ROLE %I SET lock_timeout = %L', 'querymate_meta_app', '2s');
        EXECUTE format('ALTER ROLE %I SET idle_in_transaction_session_timeout = %L', 'querymate_meta_app', '10s');
        EXECUTE format('ALTER ROLE %I SET search_path = %I', 'querymate_meta_app', 'querymate_meta');
    ELSE
        SELECT COUNT(*) INTO v_membership_count
        FROM pg_auth_members m
        JOIN pg_roles r ON r.oid = m.member
        WHERE r.rolname = 'querymate_meta_app';

        IF v_role.rolsuper
           OR v_role.rolinherit
           OR v_role.rolcreatedb
           OR v_role.rolcreaterole
           OR NOT v_role.rolcanlogin
           OR v_role.rolreplication
           OR v_role.rolbypassrls
           OR v_membership_count > 0 THEN
            RAISE EXCEPTION
                'Existing role querymate_meta_app has unexpected attributes (super=%, inherit=%, createdb=%, createrole=%, login=%, repl=%, bypassrls=%, memberships=%). Aborting.',
                v_role.rolsuper, v_role.rolinherit, v_role.rolcreatedb,
                v_role.rolcreaterole, v_role.rolcanlogin, v_role.rolreplication,
                v_role.rolbypassrls, v_membership_count;
        END IF;
    END IF;
END;
$$;

-- 6. Strict least-privilege ACLs (zero DDL for runtime; zero access for querymate_app).
DO $$
DECLARE
    v_role_name text;
BEGIN
    -- Revoke public/managed API roles only where present (portable local PG17 & Supabase).
    REVOKE ALL ON SCHEMA querymate_meta FROM PUBLIC;
    REVOKE ALL ON ALL TABLES IN SCHEMA querymate_meta FROM PUBLIC;

    FOREACH v_role_name IN ARRAY ARRAY['anon', 'authenticated', 'service_role', 'querymate_app']
    LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = v_role_name) THEN
            EXECUTE format('REVOKE ALL ON SCHEMA querymate_meta FROM %I', v_role_name);
            EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA querymate_meta FROM %I', v_role_name);
        END IF;
    END LOOP;

    -- Explicitly deny querymate_meta_app any privilege on public business tables.
    EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA public FROM %I', 'querymate_meta_app');
    EXECUTE format('REVOKE CREATE ON SCHEMA public FROM %I', 'querymate_meta_app');
    EXECUTE format('REVOKE USAGE ON SCHEMA public FROM %I', 'querymate_meta_app');
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO %I', current_database(), 'querymate_meta_app');
END;
$$;

REVOKE CREATE ON SCHEMA querymate_meta FROM querymate_meta_app;
GRANT USAGE ON SCHEMA querymate_meta TO querymate_meta_app;

REVOKE ALL ON TABLE querymate_meta.schema_migrations FROM querymate_meta_app;
GRANT SELECT ON TABLE querymate_meta.schema_migrations TO querymate_meta_app;

REVOKE ALL ON TABLE querymate_meta.query_history FROM querymate_meta_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE querymate_meta.query_history TO querymate_meta_app;

REVOKE ALL ON TABLE querymate_meta.saved_queries FROM querymate_meta_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE querymate_meta.saved_queries TO querymate_meta_app;

-- 7. Defense-in-depth Row Level Security (default-deny for all other non-owner roles).
ALTER TABLE querymate_meta.schema_migrations ENABLE ROW LEVEL SECURITY;
ALTER TABLE querymate_meta.query_history     ENABLE ROW LEVEL SECURITY;
ALTER TABLE querymate_meta.saved_queries     ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS querymate_meta_app_select_migrations ON querymate_meta.schema_migrations;
CREATE POLICY querymate_meta_app_select_migrations
    ON querymate_meta.schema_migrations
    FOR SELECT TO querymate_meta_app USING (true);

DROP POLICY IF EXISTS querymate_meta_app_all_query_history ON querymate_meta.query_history;
CREATE POLICY querymate_meta_app_all_query_history
    ON querymate_meta.query_history
    FOR ALL TO querymate_meta_app USING (true) WITH CHECK (true);

DROP POLICY IF EXISTS querymate_meta_app_all_saved_queries ON querymate_meta.saved_queries;
CREATE POLICY querymate_meta_app_all_saved_queries
    ON querymate_meta.saved_queries
    FOR ALL TO querymate_meta_app USING (true) WITH CHECK (true);

-- 8. Record migration version 001 strictly after all DDL/ACL/RLS steps succeed.
INSERT INTO querymate_meta.schema_migrations (version, description)
VALUES ('001', 'Create querymate_meta schema, query_history, saved_queries, and querymate_meta_app grants');

COMMIT;
