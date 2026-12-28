# QueryMate — M12 Database Security Design (Stage 3)

> **Status:** Design only (awaiting explicit user approval before Stage 4 execution). Zero roles, grants, revokes, RLS changes, or Data API settings have been modified in Stage 3.
>
> **Companion documents:** [M12_MIGRATION_DESIGN.md](M12_MIGRATION_DESIGN.md) · [M12_VERIFICATION_PLAN.md](M12_VERIFICATION_PLAN.md)

---

## 1. Threat Model & Role Matrix (Supabase)

Supabase creates public-facing Data API roles (`anon`, `authenticated`) and internal/admin roles (`service_role`, `postgres`) automatically. By default, **new tables created by `postgres` in `public` automatically receive broad privileges for `anon`, `authenticated`, and `service_role`**, and PostgREST exposes `public` whenever the Data API is enabled.

| Role | Purpose | Superuser / BypassRLS | Intended Access to QueryMate's 4 Tables |
| :--- | :--- | :--- | :--- |
| `postgres` | Managed Supabase admin (migration & maintenance only) | `rolsuper=false`, `rolbypassrls=true`, `rolcreaterole=true` | Owner of all 4 tables; **never** used by FastAPI runtime |
| `PUBLIC` | Implicit PostgreSQL pseudo-role granted to all roles | No / No | **NONE** on the 4 business tables or their 4 sequences. Do **not** alter `PUBLIC` privileges on schema `public` globally (`CREATE` is already denied by default in PostgreSQL 15–17; verify read-only in Stage 5 and stop if unexpectedly `true`) |
| `anon` | Public unauthenticated PostgREST Data API callers | No / No | **NONE** (all privileges revoked, excluded from future `postgres` default grants, zero RLS policies) |
| `authenticated` | Logged-in Supabase Auth JWT Data API callers | No / No | **NONE** (all privileges revoked, excluded from future `postgres` default grants, zero RLS policies) |
| `service_role` | Supabase server-side secret API key | No / **`BYPASSRLS`** | **Revoke table/sequence privileges on QueryMate's 4 business tables only** (leave `auth`, `storage`, `realtime`, `vault`, `extensions`, and `ALTER DEFAULT PRIVILEGES` for `service_role` untouched) |
| `querymate_app` | Dedicated QueryMate FastAPI read-only backend login | **`rolsuper=false`, `rolbypassrls=false`, `NOINHERIT`** | **`CONNECT` + `USAGE` on `public` + explicit `SELECT` on the 4 tables ONLY** (explicit `FOR SELECT TO querymate_app` RLS policies; zero sequence grants; zero role memberships) |

### Managed Supabase Dependency Analysis (`PUBLIC`, `anon`, `authenticated`, `service_role`)
- **Do NOT touch managed Supabase schemas:** `auth`, `storage`, `realtime`, `vault`, `extensions`, and `supabase_functions` are completely separate from QueryMate's 4 `public` tables and remain untouched.
- **Do NOT alter `PUBLIC` privileges on schema `public` globally:** PostgreSQL 15+ (including Supabase PostgreSQL 17.12) already denies `CREATE` on `public` to `PUBLIC` by default. To keep changes strictly scoped to QueryMate, do **not** run `REVOKE CREATE ON SCHEMA public FROM PUBLIC`. Run only `REVOKE CREATE ON SCHEMA public FROM querymate_app` and verify `has_schema_privilege('public', 'public', 'CREATE') = false` and `has_schema_privilege('querymate_app', 'public', 'CREATE') = false` in Stage 5 (stop and review before any global `REVOKE` if unexpectedly `true`). Keep `USAGE` on `public` intact for managed extensions.
- **Scoping `service_role` revocations safely:** Supabase Dashboard SQL Editor / Table Editor and internal backups run as `postgres` (not `service_role`), so revoking `service_role` grants specifically on `public.{customers,products,orders,order_items}` and their 4 sequences does **not** break dashboard administration, backups, Auth, or Storage. We deliberately do **not** run `ALTER DEFAULT PRIVILEGES ... REVOKE ... FROM service_role` globally so any future Supabase-managed/Edge-Function tables retain expected default behavior if ever added. Note that `service_role` retains `rolbypassrls=true` globally (never use or expose its key).
- **Table/sequence revocations on `PUBLIC`, `anon`, `authenticated`:** Safe because QueryMate uses zero PostgREST/Supabase JS client queries. `ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public` revocations target strictly `anon, authenticated`. *(Note: PostgreSQL prohibits `postgres` from altering `supabase_admin`'s default privileges; explicit per-table grants and RLS remain mandatory for every new table.)*

---

## 2. Layered Defense-in-Depth Design

### Layer 1 — Disable Supabase Data API *(RECOMMENDED)*
QueryMate connects exclusively server-side through FastAPI (`postgresql+psycopg`) and **does not use** PostgREST, GraphQL, Supabase JS client, Supabase Auth, or Supabase Storage.
- **Dashboard setting:** *Supabase Dashboard → Project Settings → Data API → **Enable Data API: OFF*** (also disable *Automatically expose new tables* if shown).
- **Impact & Reversibility:**

  | Feature | Status with Data API Disabled |
  | :--- | :--- |
  | Direct PostgreSQL / Session Pooler (`:5432`, `psycopg`) | **Unaffected** — FastAPI & `pg_restore` work normally |
  | Supabase Dashboard SQL Editor & Table Editor | **Unaffected** — connects directly via internal admin channel |
  | Auto-generated REST (`/rest/v1/*`) & GraphQL (`/graphql/v1`) | **Disabled** — eliminates public table API surface |
  | Supabase Auth & Storage services | **Services remain enabled** — disabling the Data API turns off only the generated PostgREST/GraphQL database endpoints over exposed schemas; it does not disable Auth or Storage services (both are unused by QueryMate) |
  | **Reversibility** | **100% reversible** via a single dashboard toggle (no schema or data deleted). If re-enabled later, Layers 2 & 3 still keep all 4 QueryMate tables default-deny for `anon` and `authenticated`. |

### Layer 2 — Revoke Default Public/API Grants & Lock Default Privileges
Even with Data API disabled, enforce **deny-by-default PostgreSQL grants** so accidentally re-enabling the Data API still exposes zero rows or mutations:
- Revoke all privileges on the 4 QueryMate tables and their 4 sequences from `anon`, `authenticated`, and `service_role`.
- Revoke `EXECUTE` on any `public` functions (currently `0`) from `anon` and `authenticated`.
- Alter `postgres` default privileges in `public` so **future** tables, sequences, and functions do not auto-grant to `anon` or `authenticated`.
- **Important Supabase note:** PostgreSQL forbids `postgres` from altering `supabase_admin`'s default privileges; explicit per-table RLS and grants on every new QueryMate table remain mandatory.

### Layer 3 — Enable Row Level Security (RLS) on All 4 Tables
- Enable RLS (`ENABLE ROW LEVEL SECURITY`, leaving `relforcerowsecurity = false`) on `customers`, `products`, `orders`, and `order_items`.
- **Exact RLS evaluation matrix:**
  - `postgres` (table owner): bypasses RLS normally (migration/maintenance unaffected).
  - `service_role` (`rolbypassrls = true`): bypasses RLS if ever re-granted, though table grants on these 4 tables are revoked.
  - `anon` & `authenticated` (`NOBYPASSRLS`, non-owners): **zero grants + zero RLS policies** → double default-deny even if Data API were ever re-enabled.
  - `querymate_app` (`NOBYPASSRLS`, non-owner, `NOINHERIT`): **PostgreSQL evaluates RLS on every query by `querymate_app`.** Without an explicit `FOR SELECT TO querymate_app USING (true)` policy, `querymate_app` would receive `0` rows on all 4 tables. With explicit `FOR SELECT TO querymate_app USING (true)` policies, `SELECT` returns all rows (`22`, `16`, `36`, `72`), while writes remain triple-blocked by (1) missing write grants (`42501`), (2) absence of write RLS policies (default-deny), and (3) `default_transaction_read_only = on` / `SET TRANSACTION READ ONLY` (`25006`).
- Clears Supabase Security Advisor warning `0013_rls_disabled_in_public`.

### Layer 4 — Dedicated Least-Privilege `querymate_app` Role
- Non-superuser, `NOCREATEDB`, `NOCREATEROLE`, `NOINHERIT` (`rolinherit = false`), `NOREPLICATION`, `NOBYPASSRLS` (`rolbypassrls = false`), `LOGIN`, zero role memberships (`pg_auth_members`).
- **Schema permissions:** `CONNECT` on `postgres`, `USAGE` only on `public` (`CREATE` denied).
- **Explicit per-table `SELECT` grants only** (NOT `ALTER DEFAULT PRIVILEGES ... GRANT SELECT TO querymate_app`!) — any future table added to `public` is **hidden** from QueryMate NL2SQL and execution until explicitly reviewed, granted `SELECT`, and given an explicit RLS `SELECT` policy.
- Zero `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, `REFERENCES`, `TRIGGER`, or `CREATE` permissions.
- **Zero sequence privileges** (`USAGE`, `SELECT`, `UPDATE` all denied — verified in Stage 1 that `SchemaIntrospector` and `QueryExecutor` work cleanly without sequence grants).
- **Role-level timeout alignment (no `statement_timeout` conflict):**
  - `backend/config.py` allows `QUERY_TIMEOUT_MS` from `100..30000 ms` (default `5000 ms`), `QUERY_LOCK_TIMEOUT_MS` from `100..30000 ms` (default `2000 ms`), and `QUERY_IDLE_TX_TIMEOUT_MS` from `500..60000 ms` (default `10000 ms`).
  - Do **NOT** set `ALTER ROLE querymate_app SET statement_timeout = '5s'`: `SchemaIntrospector` does not call `SET LOCAL statement_timeout`, so a `5s` role default could prematurely abort slow cross-region reflection and conceptually conflicts with the application's configurable `100ms..30000ms` range. Leave `statement_timeout` at Supabase's managed `'2min'` default so `QueryExecutor`'s `SET LOCAL statement_timeout` remains the **single source of truth** for query execution timeouts.
  - Retain `default_transaction_read_only = on`, `lock_timeout = '2s'`, `idle_in_transaction_session_timeout = '10s'`, and `search_path = public` (all match QueryMate defaults; `SET LOCAL` inside `QueryExecutor` still overrides `lock_timeout` and `idle_in_transaction_session_timeout` whenever configured higher).
- **TEMP privilege:** Keep default `PUBLIC` `TEMP` on `postgres` database so managed extensions are unaffected (`default_transaction_read_only = on` and `SET TRANSACTION READ ONLY` already block temp-table creation inside query transactions).
- **Supavisor username format at runtime (Render / local test):**
  `querymate_app.hywgwwsvngvppgbtzpmz` on `aws-1-ap-northeast-1.pooler.supabase.com:5432/postgres?sslmode=require`

---

## 3. Proposed Stage 4 SQL Script (DO NOT EXECUTE IN STAGE 3)

Run as Supabase `postgres` admin, split cleanly into **Part A (before `pg_restore`)** and **Part B (immediately after `pg_restore`)** to match the execution order in [M12_MIGRATION_DESIGN.md](M12_MIGRATION_DESIGN.md). Replace `<STRONG_RANDOM_PASSWORD>` privately in your SQL session (never commit or paste into chat).

### Part A — Pre-Restore Default Privilege Lockdown (run after disabling Data API, BEFORE `pg_restore`)

```sql
-- ============================================================================
-- QueryMate M12 Stage 4 — Part A: Pre-Restore Default Privilege Lockdown
-- Run as managed admin role (postgres) BEFORE pg_restore so restored tables
-- and sequences are never created with anon/authenticated grants.
-- Scoped strictly to anon, authenticated — service_role default privileges
-- are intentionally NOT altered globally so Supabase features stay intact;
-- querymate_app intentionally receives NO default SELECT grant so future
-- tables stay denied until explicitly reviewed, granted, and given RLS.
-- ============================================================================

ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
    REVOKE ALL ON TABLES FROM anon, authenticated;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
    REVOKE ALL ON SEQUENCES FROM anon, authenticated;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
    REVOKE EXECUTE ON FUNCTIONS FROM anon, authenticated;
```

### Part B — Post-Restore Role, Grants & RLS Setup (run immediately AFTER `pg_restore`)

```sql
-- ============================================================================
-- QueryMate M12 Stage 4 — Part B: Post-Restore Security & Read-Only Role
-- Run as managed admin role (postgres) immediately AFTER pg_restore.
-- PostgreSQL 17 does NOT support CREATE ROLE IF NOT EXISTS; the guarded DO
-- block creates querymate_app when absent OR strictly verifies its flags
-- and zero role memberships when already present (raising an exception on
-- any unexpected privilege instead of silently assuming safety).
-- Replace <STRONG_RANDOM_PASSWORD> privately before executing.
-- ============================================================================

BEGIN;

-- 1. Create or strictly verify dedicated least-privilege read-only role
--    (uses dynamic SQL EXECUTE + format(%I, %L) for PostgreSQL 17 compatibility
--    and safe literal quoting of any special characters in the password;
--    never logs, raises, or echoes v_password; does NOT alter an existing role
--    or its password)
DO $$
DECLARE
    v_role record;
    v_membership_count integer;
    v_password text := '<STRONG_RANDOM_PASSWORD>';
BEGIN
    SELECT rolname, rolsuper, rolinherit, rolcreatedb, rolcreaterole,
           rolcanlogin, rolreplication, rolbypassrls
    INTO v_role
    FROM pg_roles
    WHERE rolname = 'querymate_app';

    IF NOT FOUND THEN
        IF v_password IS NULL
           OR btrim(v_password) = ''
           OR v_password = '<STRONG_RANDOM_PASSWORD>' THEN
            RAISE EXCEPTION
                'A private password must be supplied before creating querymate_app.';
        END IF;

        EXECUTE format(
            'CREATE ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD %L',
            'querymate_app',
            v_password
        );
    ELSE
        SELECT COUNT(*) INTO v_membership_count
        FROM pg_auth_members m
        JOIN pg_roles r ON r.oid = m.member
        WHERE r.rolname = 'querymate_app';

        IF v_role.rolsuper
           OR v_role.rolinherit
           OR v_role.rolcreatedb
           OR v_role.rolcreaterole
           OR NOT v_role.rolcanlogin
           OR v_role.rolreplication
           OR v_role.rolbypassrls
           OR v_membership_count > 0 THEN
            RAISE EXCEPTION
                'Existing role querymate_app has unexpected attributes (super=%, inherit=%, createdb=%, createrole=%, login=%, repl=%, bypassrls=%, memberships=%). Aborting.',
                v_role.rolsuper, v_role.rolinherit, v_role.rolcreatedb,
                v_role.rolcreaterole, v_role.rolcanlogin, v_role.rolreplication,
                v_role.rolbypassrls, v_membership_count;
        END IF;

        RAISE NOTICE 'Existing role querymate_app verified: least-privilege flags and 0 role memberships confirmed (role and password unchanged).';
    END IF;
END;
$$;

-- Defensive role-level defaults (intentionally NO statement_timeout override:
-- QueryExecutor's SET LOCAL statement_timeout [100..30000 ms, default 5000 ms]
-- remains the single source of truth; session inherits Supabase's 2min ceiling
-- for SchemaIntrospector and non-executor sessions):
ALTER ROLE querymate_app SET default_transaction_read_only = on;
ALTER ROLE querymate_app SET lock_timeout = '2s';
ALTER ROLE querymate_app SET idle_in_transaction_session_timeout = '10s';
ALTER ROLE querymate_app SET search_path = public;

-- 2. Database and schema access scoped strictly to querymate_app
--    (does NOT issue global REVOKE CREATE ON SCHEMA public FROM PUBLIC;
--    Stage 5 verifies PUBLIC lacks CREATE on public by default in PG 17)
GRANT CONNECT ON DATABASE postgres TO querymate_app;
REVOKE CREATE ON SCHEMA public FROM querymate_app;
GRANT USAGE ON SCHEMA public TO querymate_app;

-- 3. Explicit SELECT-only grants on the four QueryMate business tables
--    (intentionally NO INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER,
--    and NO sequence grants; future tables remain denied until explicitly granted)
REVOKE ALL PRIVILEGES ON TABLE
    public.customers,
    public.products,
    public.orders,
    public.order_items
FROM PUBLIC, anon, authenticated, service_role, querymate_app;

REVOKE ALL PRIVILEGES ON SEQUENCE
    public.customers_customer_id_seq,
    public.products_product_id_seq,
    public.orders_order_id_seq,
    public.order_items_order_item_id_seq
FROM PUBLIC, anon, authenticated, service_role, querymate_app;

GRANT SELECT ON TABLE
    public.customers,
    public.products,
    public.orders,
    public.order_items
TO querymate_app;

-- 4. Enable Row Level Security (RLS) on all four tables
--    (default-deny for anon/authenticated; explicit SELECT policy for querymate_app)
ALTER TABLE public.customers   ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.products    ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.orders      ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.order_items ENABLE ROW LEVEL SECURITY;

CREATE POLICY querymate_app_select_customers
    ON public.customers FOR SELECT TO querymate_app USING (true);
CREATE POLICY querymate_app_select_products
    ON public.products FOR SELECT TO querymate_app USING (true);
CREATE POLICY querymate_app_select_orders
    ON public.orders FOR SELECT TO querymate_app USING (true);
CREATE POLICY querymate_app_select_order_items
    ON public.order_items FOR SELECT TO querymate_app USING (true);

COMMIT;
```

### Design Check on `ALTER ROLE querymate_app SET ...`
- Setting `default_transaction_read_only = on`, `lock_timeout = '2s'`, `idle_in_transaction_session_timeout = '10s'`, and `search_path = public` at the **role level** adds defense-in-depth without overriding `QueryExecutor`'s configurable `statement_timeout` (`100ms..30000ms`).
- **Stage 5 verification requirement:** Verify empirically as `querymate_app` via Session Pooler (`:5432`) that `SHOW statement_timeout` returns `'2min'` (no role override), `SHOW lock_timeout` returns `'2s'`, `SHOW idle_in_transaction_session_timeout` returns `'10s'`, `QueryExecutor` applies `SET LOCAL statement_timeout` for both `5000ms` and `15000ms` (`>5s` proof!), and `SET LOCAL` resets cleanly after rollback.
- Note on `PUBLIC` schema `CREATE`: global `REVOKE CREATE ON SCHEMA public FROM PUBLIC` is intentionally **omitted** so non-QueryMate roles are untouched. PostgreSQL 15+ (including Supabase PostgreSQL 17.12) already denies `CREATE` on `public` to `PUBLIC` by default; Stage 5 verifies `has_schema_privilege('public', 'public', 'CREATE') = false` and `has_schema_privilege('querymate_app', 'public', 'CREATE') = false` (stopping for review if unexpectedly `true`).
- Note on plaintext password handling in DDL logs: supplying `<STRONG_RANDOM_PASSWORD>` inside SQL Editor should only be done privately; to avoid plaintext passwords appearing in SQL text or DDL audit logs altogether, alternatively create `querymate_app` without `PASSWORD` (or via `psql`) and assign the password interactively via `\password querymate_app` (or a pre-computed `SCRAM-SHA-256` verifier).
- **Important note on existing-role verification:** If `querymate_app` already exists, **do not** run `ALTER ROLE querymate_app SET ...` implicitly if you want zero alteration to an existing role — note Step 1 leaves the existing role and password unchanged, and Steps 2–4 apply QueryMate-scoped defaults/grants/RLS strictly after Step 1's attribute verification passes.

---

## 4. Secret Handling Rules

- Generate a strong random password (32+ chars, URL-safe alphanumeric/hex avoids percent-encoding bugs; if special chars are used, percent-encode them in `DATABASE_URL`).
- Store the `querymate_app` runtime URL **only** in untracked private secret storage (e.g., Render Environment Variables in M13, or a separate untracked `.env.supabase.app` / local test var in Stage 5).
- **Never** use `postgres.hywgwwsvngvppgbtzpmz` in Render, Streamlit, or `.env`.
- **Never** place `DATABASE_URL`, Supabase `service_role` key, or `GOOGLE_API_KEY` in any `NEXT_PUBLIC_*` variable.
- Keep local `.env` pointing to `localhost:5432/querymate_db`.

---

## 5. Decisions Requiring Explicit User Approval Before Stage 4

1. **Data API toggle:** Confirm disabling Supabase Data API (*Enable Data API: OFF*) — recommended, zero impact on direct PostgreSQL / SQL Editor, 100% reversible.
2. **`service_role` table-level revocation:** Confirm revoking `service_role` table/sequence privileges **solely on QueryMate's 4 business tables and 4 sequences** (leaves `auth`/`storage`/`realtime`/`vault`/`extensions` and future `service_role` default privileges untouched).
3. **`TEMP` privilege:** Keep default `PUBLIC` `TEMP` on database `postgres` *(recommended to avoid interfering with managed extensions)* — `default_transaction_read_only = on` and `SET TRANSACTION READ ONLY` block temp-table creation inside query transactions.
4. **Role-level defaults (refined):** Confirm `default_transaction_read_only = on`, `lock_timeout = '2s'`, `idle_in_transaction_session_timeout = '10s'`, `search_path = public`, with **no** role-level `statement_timeout` override (so `QueryExecutor`'s `100..30000 ms` config remains authoritative).
5. **Default privileges for `querymate_app`:** Confirm **explicit per-table `SELECT` grants** + explicit RLS `SELECT` policies (default-deny for future tables — recommended) rather than auto-granting `SELECT` on all future `public` tables.
6. **Password provisioning:** Confirm setting `querymate_app`'s password privately via Supabase SQL Editor (recommended so it never enters shell history or chat).
