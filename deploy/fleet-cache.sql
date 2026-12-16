-- Run once as a migration/admin role. The application never executes this DDL.
-- Before enabling FLEET_CACHE_DSN, install psycopg v3 in the app's venv.
BEGIN;
CREATE SCHEMA IF NOT EXISTS tesla_gpt_cache;
REVOKE ALL ON SCHEMA tesla_gpt_cache FROM PUBLIC;

CREATE TABLE IF NOT EXISTS tesla_gpt_cache.query_cache (
    cache_key char(64) PRIMARY KEY CHECK (cache_key ~ '^[0-9a-f]{64}$'),
    scope_hash char(64) NOT NULL CHECK (scope_hash ~ '^[0-9a-f]{64}$'),
    endpoint_id text NOT NULL CHECK (endpoint_id IN
        ('vehicle_specs', 'vehicle_options', 'vehicle_static_config', 'vehicle_firmware_record')),
    schema_version smallint NOT NULL CHECK (schema_version = 1),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object' AND octet_length(payload::text) <= 65536),
    fetched_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    CHECK (expires_at > fetched_at AND expires_at <= fetched_at + interval '1 day')
);
CREATE INDEX IF NOT EXISTS query_cache_expires_at_idx
    ON tesla_gpt_cache.query_cache (expires_at);
REVOKE ALL ON TABLE tesla_gpt_cache.query_cache FROM PUBLIC;
COMMIT;

-- Substitute the real, separately provisioned runtime role (do not use PUBLIC):
-- GRANT USAGE ON SCHEMA tesla_gpt_cache TO your_runtime_role;
-- GRANT SELECT, INSERT, UPDATE, DELETE ON tesla_gpt_cache.query_cache TO your_runtime_role;
-- Runtime does NOT need CREATE on the database/schema or ownership/superuser.
-- CONNECT to the selected database must be granted separately if not inherited.
-- No sequences or extensions are required. Passwords/tokens/DSNs do not belong here.
-- Expired rows are never served. Periodic maintenance may remove them with:
-- DELETE FROM tesla_gpt_cache.query_cache WHERE expires_at <= clock_timestamp();
