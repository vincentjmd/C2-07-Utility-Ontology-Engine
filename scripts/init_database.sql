-- ==============================================================================
-- C2-07 Utility Ontology Engine: Initial Local Database Setup Script
-- ==============================================================================
-- Developer-supplied local passwords are required via psql variables:
--
--   psql -U postgres -h 127.0.0.1 -p 5432 \
--     -v app_pw='<LOCAL_DATABASE_PASSWORD>' \
--     -v admin_pw='<LOCAL_ADMIN_PASSWORD>' \
--     -f scripts/init_database.sql
--
-- Or run .\setup.ps1, which generates local passwords into .env automatically
-- and invokes this script with those values.
-- ==============================================================================

\set ON_ERROR_STOP on

\if :{?admin_pw}
\else
DO $$
BEGIN
    RAISE EXCEPTION 'Missing -v admin_pw=<LOCAL_ADMIN_PASSWORD>. Supply -v app_pw and -v admin_pw (or run .\setup.ps1).';
END
$$;
\endif

\if :{?app_pw}
\else
DO $$
BEGIN
    RAISE EXCEPTION 'Missing -v app_pw=<LOCAL_DATABASE_PASSWORD>. Supply -v app_pw and -v admin_pw (or run .\setup.ps1).';
END
$$;
\endif

-- Bind psql variables into session GUC settings so DO $$ blocks can read them safely
SET app.admin_pw = :'admin_pw';
SET app.app_pw = :'app_pw';

-- 1. Create Application Database if it does not exist
SELECT 'CREATE DATABASE utility_ontology_db'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'utility_ontology_db')\gexec

-- 2. Create Administrative Owner Role (for DDL migrations & seeding)
DO $$
DECLARE
    v_admin_pw TEXT := current_setting('app.admin_pw');
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'utility_admin_role') THEN
        EXECUTE format('CREATE ROLE utility_admin_role WITH LOGIN SUPERUSER PASSWORD %L', v_admin_pw);
    ELSE
        EXECUTE format('ALTER ROLE utility_admin_role WITH LOGIN SUPERUSER PASSWORD %L', v_admin_pw);
    END IF;
END
$$;

-- 3. Create Runtime Application Role (Least-privilege gateway runtime)
DO $$
DECLARE
    v_app_pw TEXT := current_setting('app.app_pw');
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'gateway_app_role') THEN
        EXECUTE format('CREATE ROLE gateway_app_role WITH LOGIN PASSWORD %L', v_app_pw);
    ELSE
        EXECUTE format('ALTER ROLE gateway_app_role WITH LOGIN PASSWORD %L', v_app_pw);
    END IF;
END
$$;

-- 4. Grant Database Ownership / All Privileges to utility_admin_role
GRANT ALL PRIVILEGES ON DATABASE utility_ontology_db TO utility_admin_role;
ALTER DATABASE utility_ontology_db OWNER TO utility_admin_role;

\echo 'Database utility_ontology_db and roles initialized successfully.'
