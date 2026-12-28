# QueryMate — M12 Verification Plan (Stage 3)

> **Status:** Verification plan only (to be executed read-only in Stage 5 after Stage 4 migration completes). Zero SQL has been executed in Stage 3.
>
> **Companion documents:** [M12_MIGRATION_DESIGN.md](M12_MIGRATION_DESIGN.md) · [M12_SECURITY_DESIGN.md](M12_SECURITY_DESIGN.md)

---

## 1. Execution Principles

- **Zero destructive tests** on Supabase production tables.
- Permission-denial tests run strictly as **`querymate_app`** (never as `postgres`) and inside explicit transactions ending in **`ROLLBACK`** (so even an unexpected misconfiguration cannot persist data changes!).
- Do **not** run the full pytest integration or E2E suite against Supabase (`test_database_integration.py`, `test_api_integration.py`, `test_query_execution_integration.py`, and `test_e2e_http.py` target local `querymate_db`).
- Run parity checks comparing Supabase output side-by-side with the verified Stage 1 manifest (`migration_manifest_20261228.json`).

---

## 2. Schema, Data & Constraint Parity Queries (Run as `postgres` Admin, Read-Only)

Wrap in `BEGIN TRANSACTION READ ONLY; ... ROLLBACK;`:

### 2.1 Exact Table List
```sql
SELECT table_name, table_type
FROM information_schema.tables
WHERE table_schema = 'public'
ORDER BY table_name;
-- Expected: customers, order_items, orders, products (all BASE TABLE)
```

### 2.2 Column Definitions & Identity Flags
```sql
SELECT table_name, ordinal_position, column_name, data_type,
       character_maximum_length, numeric_precision, numeric_scale,
       is_nullable, column_default, is_identity, identity_generation
FROM information_schema.columns
WHERE table_schema = 'public'
ORDER BY table_name, ordinal_position;
-- Expected: customers=9, order_items=6, orders=5, products=7 (27 columns total)
```

### 2.3 Row Counts & Analytical Baseline
```sql
SELECT 'customers'   AS table_name, COUNT(*) AS row_count FROM public.customers
UNION ALL
SELECT 'products',    COUNT(*) FROM public.products
UNION ALL
SELECT 'orders',      COUNT(*) FROM public.orders
UNION ALL
SELECT 'order_items', COUNT(*) FROM public.order_items
ORDER BY table_name;
-- Expected: customers=22, order_items=72, orders=36, products=16 (total=146)

SELECT order_status, COUNT(*) AS order_count
FROM public.orders
GROUP BY order_status
ORDER BY order_status;
-- Expected: cancelled=4, delivered=23, pending=2, processing=3, shipped=4

SELECT COALESCE(SUM(total_amount), 0) AS net_revenue_excl_cancelled
FROM public.orders
WHERE order_status <> 'cancelled';
-- Expected: 16777.49
```

### 2.4 Constraints (PK, FK, UNIQUE, CHECK)
```sql
SELECT tc.table_name, tc.constraint_name, tc.constraint_type,
       pg_get_constraintdef(pc.oid) AS definition
FROM information_schema.table_constraints tc
JOIN pg_constraint pc
  ON pc.conname = tc.constraint_name
JOIN pg_namespace pn
  ON pn.oid = pc.connamespace AND pn.nspname = tc.table_schema
WHERE tc.table_schema = 'public'
  AND tc.constraint_type IN ('PRIMARY KEY', 'FOREIGN KEY', 'UNIQUE', 'CHECK')
ORDER BY tc.table_name, tc.constraint_type, tc.constraint_name;
-- Expected:
--   4 PKs: customers_pkey, order_items_pkey, orders_pkey, products_pkey
--   3 FKs: fk_orders_customer (RESTRICT), fk_order_items_order (CASCADE), fk_order_items_product (RESTRICT)
--   2 UNIQUEs: uq_customers_email, uq_products_name
--   7 CHECKs: chk_products_price_positive, chk_products_stock_nonnegative,
--             chk_orders_status_valid, chk_orders_total_nonnegative,
--             chk_order_items_quantity_positive, chk_order_items_unit_price_positive,
--             chk_order_items_subtotal_exact
```

### 2.5 Secondary Indexes
```sql
SELECT tablename, indexname, indexdef
FROM pg_indexes
WHERE schemaname = 'public'
ORDER BY tablename, indexname;
-- Expected 13 total indexes (4 PK + 2 UNIQUE + 7 secondary):
--   idx_customers_country, idx_order_items_order_id, idx_order_items_product_id,
--   idx_orders_customer_id, idx_orders_order_date, idx_orders_order_status, idx_products_category
```

### 2.6 Identity Sequence State
```sql
SELECT
    s.sequencename,
    s.data_type,
    s.last_value,
    CASE s.sequencename
        WHEN 'customers_customer_id_seq'     THEN (SELECT COALESCE(MAX(customer_id), 0) FROM public.customers)
        WHEN 'products_product_id_seq'       THEN (SELECT COALESCE(MAX(product_id), 0) FROM public.products)
        WHEN 'orders_order_id_seq'           THEN (SELECT COALESCE(MAX(order_id), 0) FROM public.orders)
        WHEN 'order_items_order_item_id_seq' THEN (SELECT COALESCE(MAX(order_item_id), 0) FROM public.order_items)
    END AS max_table_pk
FROM pg_sequences s
WHERE s.schemaname = 'public'
ORDER BY s.sequencename;
-- Expected: last_value == max_table_pk for all 4 sequences (22, 72, 36, 16)
```

### 2.7 Security State: Role Flags, RLS, Policies & API Role Grants
```sql
-- Role flags & inheritance (verify NO role memberships)
SELECT rolname, rolsuper, rolinherit, rolcreatedb, rolcreaterole, rolcanlogin,
       rolreplication, rolbypassrls, rolconfig
FROM pg_roles
WHERE rolname = 'querymate_app';
-- Expected: rolsuper=false, rolinherit=false, rolcreatedb=false, rolcreaterole=false,
--           rolcanlogin=true, rolreplication=false, rolbypassrls=false
-- Expected rolconfig: default_transaction_read_only=on, lock_timeout=2s,
--                     idle_in_transaction_session_timeout=10s, search_path=public
--                     (NO statement_timeout entry!)

SELECT m.roleid::regrole AS parent_role
FROM pg_auth_members m
JOIN pg_roles r ON r.oid = m.member
WHERE r.rolname = 'querymate_app';
-- Expected: 0 rows (no inherited roles)

-- RLS enabled on all 4 tables (relforcerowsecurity=false keeps postgres owner unblocked)
SELECT relname, relrowsecurity, relforcerowsecurity
FROM pg_class pc
JOIN pg_namespace pn ON pn.oid = pc.relnamespace
WHERE pn.nspname = 'public' AND pc.relkind = 'r'
ORDER BY relname;
-- Expected: relrowsecurity=true, relforcerowsecurity=false for customers, order_items, orders, products

-- RLS policies
SELECT tablename, policyname, roles, cmd, qual
FROM pg_policies
WHERE schemaname = 'public'
ORDER BY tablename, policyname;
-- Expected: exactly 4 SELECT policies targeting {querymate_app} with USING (true)

-- Privilege matrix across anon, authenticated, service_role, querymate_app
SELECT r.rolname, t.tbl,
       has_table_privilege(r.rolname, 'public.' || t.tbl, 'SELECT')   AS sel,
       has_table_privilege(r.rolname, 'public.' || t.tbl, 'INSERT')   AS ins,
       has_table_privilege(r.rolname, 'public.' || t.tbl, 'UPDATE')   AS upd,
       has_table_privilege(r.rolname, 'public.' || t.tbl, 'DELETE')   AS del,
       has_table_privilege(r.rolname, 'public.' || t.tbl, 'TRUNCATE') AS trunc
FROM (VALUES ('anon'), ('authenticated'), ('service_role'), ('querymate_app')) AS r(rolname)
CROSS JOIN (VALUES ('customers'), ('products'), ('orders'), ('order_items')) AS t(tbl)
ORDER BY r.rolname, t.tbl;
-- Expected:
--   anon:          all false
--   authenticated: all false
--   service_role:  all false
--   querymate_app: sel=true, ins/upd/del/trunc=false

-- Schema & ALL 4 sequence privilege checks for querymate_app (and PUBLIC check)
SELECT
    has_database_privilege('querymate_app', current_database(), 'CONNECT') AS db_connect,
    has_schema_privilege('querymate_app', 'public', 'USAGE')               AS schema_usage,
    has_schema_privilege('querymate_app', 'public', 'CREATE')              AS schema_create,
    has_schema_privilege('public', 'public', 'CREATE')                     AS public_schema_create;
-- Expected: db_connect=true, schema_usage=true, schema_create=false, public_schema_create=false

SELECT s.seq,
       has_sequence_privilege('querymate_app', 'public.' || s.seq, 'USAGE')  AS seq_usage,
       has_sequence_privilege('querymate_app', 'public.' || s.seq, 'SELECT') AS seq_select,
       has_sequence_privilege('querymate_app', 'public.' || s.seq, 'UPDATE') AS seq_update
FROM (VALUES
    ('customers_customer_id_seq'),
    ('products_product_id_seq'),
    ('orders_order_id_seq'),
    ('order_items_order_item_id_seq')
) AS s(seq)
ORDER BY s.seq;
-- Expected: seq_usage=false, seq_select=false, seq_update=false for all 4 sequences
```

---

## 3. Safe Runtime Permission & Read-Only Tests (Run as `querymate_app` via Session Pooler `:5432`)

**Keep ACL denial and read-only transaction enforcement strictly separate** — never treat SQLSTATE `25006` alone as proof that table ACLs deny writes!

1. **Authoritative ACL proof:** Section 2.7 (`has_table_privilege`, `has_sequence_privilege`, `has_schema_privilege`, `has_database_privilege`) directly inspects PostgreSQL's grant catalogs independently of `default_transaction_read_only`.
2. **Layer 3A — Role/transaction read-only rejection (`25006`):** Default session transaction (`SHOW default_transaction_read_only == 'on'`) must reject writes with SQLSTATE **`25006`** (`read_only_sql_transaction`).
3. **Layer 3B — Underlying ACL rejection beneath read-only default (`42501`):** Explicit `BEGIN READ WRITE;` lifts the transaction read-only flag for the probe only, proving PostgreSQL denies `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, and `CREATE` at the **ACL privilege layer** with SQLSTATE **`42501`** (`insufficient_privilege`). Zero-row predicates and unconditional `ROLLBACK;` guarantee zero data mutation even if misconfigured.

| Layer | Test | SQL (each in its own transaction ending in `ROLLBACK;`) | Expected SQLSTATE / Result |
| :--- | :--- | :--- | :--- |
| Baseline | `SELECT` allowed (under RLS) | `SELECT COUNT(*) FROM public.orders;` | Succeeds (`36`) |
| 3A (tx default) | Default read-only active | `SHOW default_transaction_read_only;` | `'on'` |
| 3A (tx default) | Write blocked by read-only tx | `BEGIN; UPDATE public.products SET price = 1.00 WHERE product_id = -1; ROLLBACK;` | **Denied (`25006` `read_only_sql_transaction`)** |
| 3B (ACL layer) | `INSERT` denied by ACL | `BEGIN READ WRITE; INSERT INTO public.customers (first_name, last_name, email, city, state) VALUES ('Test', 'User', 'never@invalid.local', 'X', 'Y'); ROLLBACK;` | **Denied (`42501` `insufficient_privilege`)** |
| 3B (ACL layer) | `UPDATE` denied by ACL | `BEGIN READ WRITE; UPDATE public.products SET price = 1.00 WHERE product_id = -1; ROLLBACK;` | **Denied (`42501` `insufficient_privilege`)** |
| 3B (ACL layer) | `DELETE` denied by ACL | `BEGIN READ WRITE; DELETE FROM public.order_items WHERE order_item_id = -1; ROLLBACK;` | **Denied (`42501` `insufficient_privilege`)** |
| 3B (ACL layer) | `TRUNCATE` denied by ACL | `BEGIN READ WRITE; TRUNCATE TABLE public.order_items; ROLLBACK;` | **Denied (`42501` `insufficient_privilege`)** |
| 3B (ACL layer) | `CREATE` denied by ACL | `BEGIN READ WRITE; CREATE TABLE public._qm_perm_probe (id int); ROLLBACK;` | **Denied (`42501` `insufficient_privilege`)** |
| Timeout config | Effective `statement_timeout` (no conflict) | `SHOW statement_timeout;` | `'2min'` *(NOT `'5s'` — confirms no role-level override)* |
| Timeout config | Effective `lock_timeout` | `SHOW lock_timeout;` | `'2s'` |
| Timeout config | Effective `idle_in_transaction_session_timeout` | `SHOW idle_in_transaction_session_timeout;` | `'10s'` |
| Search path | Effective `search_path` | `SHOW search_path;` | `'public'` |
| Timeout override | `SET LOCAL` override above 5s | `BEGIN; SET LOCAL statement_timeout = 15000; SHOW statement_timeout; ROLLBACK;` | `'15s'` inside tx, reverts to `'2min'` after rollback |
| Timeout enforcement | `statement_timeout` (`57014`) | `BEGIN READ ONLY; SET LOCAL statement_timeout = 1000; SELECT pg_sleep(2); ROLLBACK;` *(direct SQL check, bypasses M6 validator)* | Raises `57014` (`canceling statement due to statement timeout`); zero data touched |

*(Note: If Supabase Data API was disabled, also verify an HTTP request to `https://hywgwwsvngvppgbtzpmz.supabase.co/rest/v1/customers` without/with anon key fails — do not print any project keys.)*

---

## 4. QueryMate Stack Integration Verification (Stage 5)

Run via Python using `querymate_app.hywgwwsvngvppgbtzpmz` over Session Pooler `:5432` with `sslmode=require`:
1. `check_database_connection()` succeeds and reports `database="postgres"`, `user="querymate_app"`.
2. `SchemaIntrospector.introspect()` discovers exact 4 tables, PKs, FKs, uniques, checks, indexes, and 6 directed relationships (matching local schema!).
3. `QueryExecutor.execute()` (with a pre-validated `SQLValidationResult` for `SELECT COALESCE(SUM(total_amount), 0) AS net_revenue FROM orders WHERE order_status <> 'cancelled'`) executes with `stream_results=True`, `SET TRANSACTION READ ONLY`, and `SET LOCAL` timeouts/`search_path`, returning `("16777.49",)` with `read_only_enforced=True`.
4. `QueryExecutor.execute()` over `order_items` (`max_rows=10`) returns `10` rows with `truncated=True` (proving bounded server-side cursor streaming works on real Supabase data!).
5. Confirm `SHOW statement_timeout` returns `'2min'` (no role-level conflict), `SHOW lock_timeout` returns `'2s'`, `SHOW idle_in_transaction_session_timeout` returns `'10s'`, `SHOW search_path` returns `'public'`, and `SHOW transaction_read_only` returns `'on'` after rollback (matching `default_transaction_read_only = on`, confirming zero `SET LOCAL` leakage).
6. Confirm `QueryExecutor.execute()` accepts both `timeout_ms=5000` (`5s`) and `timeout_ms=15000` (`15s`, proving app timeouts `>5s` are not blocked by role defaults).
7. Confirm `default_transaction_read_only = on` causes no error in `SchemaIntrospector` or `QueryExecutor`.
8. Confirm `querymate_app` returns all rows (`22`, `16`, `36`, `72`) under RLS (`relrowsecurity=true`), proving the explicit `FOR SELECT TO querymate_app USING (true)` policies allow the non-owner, `NOBYPASSRLS` role as designed.
