-- ==============================================================================
-- C2-07 Utility Ontology Engine — Cloud SQL PostgreSQL 16 Role & Privilege Setup
-- ==============================================================================
-- Compatible with managed Cloud SQL (does NOT request SUPERUSER).
-- Run as Cloud SQL 'postgres' (cloudsqlsuperuser) against database
-- 'utility_ontology_expanded' AFTER pg_restore / SQL import:
--
--   psql "host=127.0.0.1 port=5432 dbname=utility_ontology_expanded user=postgres" \
--     -v app_pw='REPLACE_WITH_SECRET_MANAGER_APP_PASSWORD' \
--     -v admin_pw='REPLACE_WITH_SECRET_MANAGER_ADMIN_PASSWORD' \
--     -f scripts/cloud_sql/init_cloudsql_roles.sql
-- ==============================================================================

\set ON_ERROR_STOP on

SET app.admin_pw = :'admin_pw';
SET app.app_pw = :'app_pw';

DO $$
DECLARE
    v_admin_pw TEXT := current_setting('app.admin_pw');
    v_app_pw TEXT := current_setting('app.app_pw');
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'utility_admin_role') THEN
        EXECUTE format('CREATE ROLE utility_admin_role WITH LOGIN PASSWORD %L', v_admin_pw);
    ELSE
        EXECUTE format('ALTER ROLE utility_admin_role WITH LOGIN PASSWORD %L', v_admin_pw);
    END IF;

    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'gateway_app_role') THEN
        EXECUTE format('CREATE ROLE gateway_app_role WITH LOGIN PASSWORD %L', v_app_pw);
    ELSE
        EXECUTE format('ALTER ROLE gateway_app_role WITH LOGIN PASSWORD %L', v_app_pw);
    END IF;
END
$$;

-- Transfer schema/database ownership carefully without SUPERUSER
GRANT ALL PRIVILEGES ON DATABASE utility_ontology_expanded TO utility_admin_role;
GRANT ALL ON SCHEMA network_gis, cis, oms, wfm, audit TO utility_admin_role;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA network_gis, cis, oms, wfm, audit TO utility_admin_role;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA network_gis, cis, oms, wfm, audit TO utility_admin_role;

-- Least-privilege runtime gateway_app_role:
-- 1) Read-only domain schemas (network_gis, cis, oms, wfm)
GRANT USAGE ON SCHEMA network_gis, cis, oms, wfm, audit TO gateway_app_role;
GRANT SELECT ON ALL TABLES IN SCHEMA network_gis, cis, oms, wfm TO gateway_app_role;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA network_gis, cis, oms, wfm FROM gateway_app_role;

-- 2) Application-level append-only audit log access
GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA audit TO gateway_app_role;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA audit TO gateway_app_role;
REVOKE UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA audit FROM gateway_app_role;

-- 3) Default privileges for future migrations executed by utility_admin_role or postgres
ALTER DEFAULT PRIVILEGES IN SCHEMA network_gis GRANT SELECT ON TABLES TO gateway_app_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA cis GRANT SELECT ON TABLES TO gateway_app_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA oms GRANT SELECT ON TABLES TO gateway_app_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA wfm GRANT SELECT ON TABLES TO gateway_app_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA audit GRANT SELECT, INSERT ON TABLES TO gateway_app_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA audit GRANT USAGE, SELECT ON SEQUENCES TO gateway_app_role;
