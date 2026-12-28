# QueryMate — M12 Stage 4 & Stage 5 Execution Report

> **Overall M12 Status: COMPLETED & VERIFIED**
>
> **Execution date:** `2026-12-28`
>
> **Supabase project reference:** `hywgwwsvngvppgbtzpmz` (region `ap-northeast-1`, Session Pooler `:5432`, PostgreSQL `17.12`)
>
> **Security notice:** Zero passwords, connection URIs, tokens, or `.env*` file contents are included in this report.

---

## 1. Migration Summary (Phases 4.1–4.5)

| Phase | Scope | Result | Key Evidence |
| :--- | :--- | :--- | :--- |
| **4.1** | Read-only pre-flight audit | **PASS** | Git `main` at `74f671e1e00f1d62d45f3547d99908b7da6558cf`; backup SHA-256 exact match (`2CA088296904698C8C5870BFA06734D1E0AA3E989A3057130515853BF58BCD58`, `15606` bytes, `36` TOC entries, zero `SCHEMA public` entry); target `public` schema empty (`0` relations/constraints/types/policies); `public_create=false`; `querymate_app` absent |
| **4.2** | Data API Dashboard configuration | **PASS** | User confirmed **Project Settings → Data API → Enable Data API: OFF** (disables generated REST/GraphQL endpoints only; Auth, Storage, SQL Editor, and Session Pooler unaffected) |
| **4.3** | Pre-restore default privilege lockdown (Part A) | **PASS** | Stripped `anon` and `authenticated` from `postgres` default table ACLs in `public` (`{postgres=arwdDxtm/postgres,service_role=Dxtm/postgres}`); `service_role` and `supabase_admin` defaults untouched |
| **4.4** | Atomic `pg_restore` of verified `.dump` | **PASS** | `pg_restore --schema=public --no-owner --no-privileges --single-transaction --exit-on-error --verbose` exited `0` in `19s` (credentials passed strictly via subprocess libpq env vars; no `--clean` / `--create`) |
| **4.5** | Application role, grants, RLS & `.env.supabase.app` (Part B) | **PASS** *(after 1 client-side stop)* | Initial attempt stopped client-side before sending SQL (`psycopg` `%I` placeholder parsing caused by `.replace("%%", "%")`); offline test verified raw `psycopg.Cursor.execute(sql)` (`params=None`). Retry committed atomically in one transaction: `querymate_app` created with fresh 32-byte CSPRNG password, defaults configured (no role-level `statement_timeout`), scoped revocations + `SELECT`-only grants applied, RLS enabled + 4 explicit `SELECT` policies created, `.env.supabase.app` saved exclusively (`198` bytes, gitignored via `.gitignore:3:.env.*`) |

---

## 2. Stage 5 Runtime Verification (Exclusively as `querymate_app`)

Executed strictly using `SUPABASE_APP_DATABASE_URL` from `.env.supabase.app` (`querymate_app.hywgwwsvngvppgbtzpmz` over Session Pooler `:5432`, `sslmode=require`; zero admin credentials used, zero data modified).

### 2.1 Connection, TLS & Role Verification

| Check | Result | Observed Value |
| :--- | :--- | :--- |
| `current_user` / `session_user` | **PASS** | `querymate_app` / `querymate_app` |
| `current_database()` | **PASS** | `postgres` |
| Server version | **PASS** | `PostgreSQL 17.12 on x86_64-pc-linux-gnu, compiled by gcc (GCC) 15.2.0, 64-bit` |
| TLS active (`libpq_ssl_in_use`) | **PASS** | `true` *(client ↔ Supavisor hop encrypted with `sslmode=require`)* |
| Privileged flags (`rolsuper`, `rolinherit`, `rolcreatedb`, `rolcreaterole`, `rolreplication`, `rolbypassrls`) | **PASS** | All `false` |
| `rolcanlogin` | **PASS** | `true` |
| Role memberships (`pg_auth_members`) | **PASS** | `[]` (`0` rows) |
| `rolconfig` | **PASS** | `default_transaction_read_only=on`, `lock_timeout=2s`, `idle_in_transaction_session_timeout=10s`, `search_path=public` *(no role-level `statement_timeout`)* |
| Database / `public` schema privileges | **PASS** | `CONNECT=true`, `public USAGE=true`, `public CREATE=false`, `PUBLIC CREATE=false` |
| Managed Supabase schemas (`auth`, `extensions`, `realtime`, `storage`, `vault`) | **PASS** | `USAGE=false`, `CREATE=false` on all 5 |

### 2.2 Data, Schema & Identity Parity

| Table | Rows | Columns | Identity PK (`BY DEFAULT`) | Sequence Ownership (`pg_depend.deptype='i'`) | Phase 4.4 `last_value` / `max_pk` |
| :--- | ---: | ---: | :--- | :--- | :--- |
| `customers` | `22` | `9` | `customer_id` | `customers_customer_id_seq` | `44` / `22` *(note 1)* |
| `order_items` | `72` | `6` | `order_item_id` | `order_items_order_item_id_seq` | `72` / `72` |
| `orders` | `36` | `5` | `order_id` | `orders_order_id_seq` | `36` / `36` |
| `products` | `16` | `7` | `product_id` | `products_product_id_seq` | `32` / `16` *(note 1)* |
| **Total** | **`146`** | **`27`** | `4` identity PKs | `4` owned sequences | All `last_value >= max_pk` |

*(Note 1: `customers_customer_id_seq=44` and `products_product_id_seq=32` reflect M2 running idempotent `database/init.sql` twice locally, advancing `nextval()` before `ON CONFLICT DO NOTHING` skipped duplicates; `pg_restore` preserved exact local sequence state with zero collision risk. Sequence `last_value` was verified as admin in Phase 4.4 because `querymate_app` intentionally lacks sequence `SELECT` privilege.)*

- **Analytical baseline (`SELECT` as `querymate_app`):**
  - `net_revenue_excl_cancelled`: **`16777.49`** (exact match with local baseline)
  - Order statuses: `cancelled=4`, `delivered=23`, `pending=2`, `processing=3`, `shipped=4`
  - 4-table JOIN by category: `Electronics` (`15` units, `8730.96`), `Audio` (`18`, `2874.63`), `Accessories` (`24`, `2063.45`), `Home & Office` (`13`, `1820.95`), `Fitness` (`14`, `1287.50`) — sum = `16777.49`
- **Constraints & indexes (verified via `SchemaIntrospector` + Phase 4.4 catalog audit):**
  - `4` PKs, `2` UNIQUEs (`uq_customers_email`, `uq_products_name`), `3` FKs (`fk_orders_customer`, `fk_order_items_order`, `fk_order_items_product`), `7` named CHECK constraints, `13` total indexes (`4` PK + `2` UNIQUE + `7` secondary), `6` directed relationships — exact match with local M11 baseline.

### 2.3 Privilege Matrix & RLS Verification

- **Table ACLs (`customers`, `order_items`, `orders`, `products`):**
  - `anon`, `authenticated`, `service_role` (verified in Phase 4.5 admin check): `SELECT/INSERT/UPDATE/DELETE/TRUNCATE/REFERENCES/TRIGGER` = **all `false`**
  - `querymate_app` (re-verified as `querymate_app` in Stage 5): **`SELECT=true`**, all other privileges = **`false`**
- **Sequence ACLs (all 4 sequences, `querymate_app`):** `USAGE=false`, `SELECT=false`, `UPDATE=false`.
- **RLS:** `relrowsecurity=true`, `relforcerowsecurity=false` on all 4 tables; exactly 4 `SELECT` policies (`querymate_app_select_{customers,order_items,orders,products}`) targeting `["querymate_app"]` with `qual="true"`. All 4 tables returned full row counts under RLS as the non-owner, `NOBYPASSRLS` `querymate_app` role.

### 2.4 Separated Read-Only (Layer A) vs. ACL Denial (Layer B) Tests

| Layer | Test (zero-row / rolled back) | Blocked | Exact SQLSTATE | Error Type |
| :--- | :--- | :---: | :--- | :--- |
| **Layer A** (tx read-only) | `SHOW default_transaction_read_only` | — | — | `'on'` |
| **Layer A** (tx read-only) | `SET TRANSACTION READ ONLY` + `UPDATE` (`id=-1`) | **Yes** | **`25006`** | `ReadOnlySqlTransaction` |
| **Layer A** (tx read-only) | Default implicit tx + `UPDATE` (`id=-1`) | **Yes** | **`25006`** | `ReadOnlySqlTransaction` |
| **Layer B** (ACL layer) | `SET TRANSACTION READ WRITE` + `INSERT` | **Yes** | **`42501`** | `InsufficientPrivilege` |
| **Layer B** (ACL layer) | `SET TRANSACTION READ WRITE` + `UPDATE` (`id=-1`) | **Yes** | **`42501`** | `InsufficientPrivilege` |
| **Layer B** (ACL layer) | `SET TRANSACTION READ WRITE` + `DELETE` (`id=-1`) | **Yes** | **`42501`** | `InsufficientPrivilege` |
| **Layer B** (ACL layer) | `SET TRANSACTION READ WRITE` + `TRUNCATE` | **Yes** | **`42501`** | `InsufficientPrivilege` |
| **Layer B** (ACL layer) | `SET TRANSACTION READ WRITE` + `CREATE TABLE` | **Yes** | **`42501`** | `InsufficientPrivilege` |

Both layers independently enforced: Layer A blocks mutations via read-only transaction default (`25006`), and Layer B blocks all writes/DDL via PostgreSQL ACLs (`42501`) even when the transaction read-only flag is lifted.

### 2.5 Timeout Verification

| Check | Result | Observed Value |
| :--- | :--- | :--- |
| Inherited `statement_timeout` | **PASS** | `'2min'` (no conflicting role-level override) |
| Role default `lock_timeout` | **PASS** | `'2s'` |
| Role default `idle_in_transaction_session_timeout` | **PASS** | `'10s'` |
| Role default `search_path` | **PASS** | `'public'` |
| `SET LOCAL statement_timeout = '15000ms'` | **PASS** | `'15s'` inside tx; reverts to `'2min'` after rollback |
| `SELECT pg_sleep(2)` under `SET LOCAL statement_timeout = '1000ms'` | **PASS** | Cancelled with **`57014`** (`QueryCanceled`); reverts to `'2min'` & `transaction_read_only='on'` |

### 2.6 QueryMate Stack Verification (`SchemaIntrospector`, `SQLValidator`, `QueryExecutor`)

| Check | Result | Evidence |
| :--- | :--- | :--- |
| `check_database_connection()` | **PASS** | `status="ok"`, `database="postgres"`, `user="querymate_app"` |
| `SchemaIntrospector.introspect()` | **PASS** | Discovered `4` tables (`customers`, `order_items`, `orders`, `products`), `27` columns, `4` PKs, `3` FKs, `2` UNIQUEs, `7` CHECKs, `6` relationships |
| `QueryExecutor` (`timeout_ms=5000`) | **PASS** | `succeeded`, `[["16777.49"]]`, `read_only_enforced=true`, `2059.9 ms` |
| `QueryExecutor` (`timeout_ms=15000`) | **PASS** | `succeeded`, `[["16777.49"]]`, `timeout_ms=15000`, `1975.0 ms` |
| `QueryExecutor` streaming (`order_items`, `max_rows=10`) | **PASS** | `succeeded`, `row_count=10`, `truncated=true`, `read_only_enforced=true`, `first=[1, 11, 16, 2, "65.00"]`, `last=[10, 20, 2, 2, "779.00"]`, `1393.3 ms` |
| Pool cleanup & zero `SET LOCAL` leakage | **PASS** | `Checked out connections: 0`; reused checkout reported `2min`, `2s`, `10s`, `public`, `transaction_read_only='on'` |

*(Zero application code changes were required.)*

---

## 3. Warnings, Limitations & Operational Notes

1. **TLS verification mode:** `sslmode=require` encrypts client ↔ Supavisor traffic without CA hostname validation (`sslmode=verify-full` with Supabase's root CA bundle is an optional M13 hardening step). `pg_stat_ssl.ssl=false` inside PostgreSQL is normal behind Supavisor.
2. **Supabase free-tier pause:** Free-tier projects auto-pause after ~7 days of inactivity (recoverable in dashboard).
3. **Regional latency:** Cross-region round-trips (`ap-northeast-1`) take ~1.4–2.1s per multi-statement `QueryExecutor` call; keep `DB_CONNECT_TIMEOUT=10` and `DB_POOL_SIZE=2`–`3` / `DB_MAX_OVERFLOW=2` on Render in M13.
4. **Admin credentials:** `.env.supabase` (`postgres.hywgwwsvngvppgbtzpmz`) is strictly for maintenance — never deploy it to Render or expose it to any frontend. Deploy only the `querymate_app` URI from `.env.supabase.app` into Render secrets in M13.
5. **Local DB & backup preserved:** Local PostgreSQL 17.12 (`querymate_db`), original `.env`, and verified external backup archive remain untouched as rollback assets.
6. **Public-exposure note:** Backend still lacks end-user authentication and per-IP rate limiting (tracked for M13–M16 before public launch).
7. **Full pytest integration/E2E suite:** Intentionally **not** run against Supabase (must continue running only against local `querymate_db`).

---

## 4. Rollback & Recovery Notes

- Local PostgreSQL 17.12 (`querymate_db`) and the external backup archive (`SHA-256: 2CA088296904698C8C5870BFA06734D1E0AA3E989A3057130515853BF58BCD58`) remain intact and unmodified.
- If ever needing to reset QueryMate objects on Supabase, drop only the 4 business tables explicitly (`BEGIN; DROP TABLE IF EXISTS public.order_items, public.orders, public.products, public.customers; COMMIT;`) — never run `DROP SCHEMA public CASCADE`.

---

## 5. Git Status

- **Branch:** `main` at `74f671e1e00f1d62d45f3547d99908b7da6558cf`
- **Tracked files modified:** None (`0`)
- **Staged / committed / pushed:** None
- **Untracked M12 docs:** `docs/M12_MIGRATION_DESIGN.md`, `docs/M12_SECURITY_DESIGN.md`, `docs/M12_VERIFICATION_PLAN.md`, `docs/M12_STAGE4_EXECUTION_REPORT.md`
- **Gitignored private files (never committed):** `.env`, `.env.supabase`, `.env.supabase.app`
