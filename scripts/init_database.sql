-- ==============================================================================
-- C2-07 Utility Ontology Engine: Initial Database Setup Script
-- ==============================================================================
-- Run this script as PostgreSQL superuser (typically 'postgres'):
--
-- Command (PowerShell / Command Prompt):
--   psql -U postgres -h 127.0.0.1 -p 5432 -f scripts/init_database.sql
--
-- Or via pgAdmin 4 / Query Tool connected to the default 'postgres' database.
-- ==============================================================================

-- 1. Create Application Database if it does not exist
SELECT 'CREATE DATABASE utility_ontology_db'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'utility_ontology_db')\gexec

-- 2. Create Administrative Owner Role (for DDL migrations & seeding)
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'utility_admin_role') THEN
        CREATE ROLE utility_admin_role WITH LOGIN SUPERUSER PASSWORD 'admin_secret_pass';
    ELSE
        ALTER ROLE utility_admin_role WITH LOGIN SUPERUSER PASSWORD 'admin_secret_pass';
    END IF;
END
$$;

-- 3. Create Runtime Application Role (Least-privilege gateway runtime)
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'gateway_app_role') THEN
        CREATE ROLE gateway_app_role WITH LOGIN PASSWORD 'gateway_secret_pass';
    ELSE
        ALTER ROLE gateway_app_role WITH LOGIN PASSWORD 'gateway_secret_pass';
    END IF;
END
$$;

-- 4. Grant Database Ownership / All Privileges to utility_admin_role
GRANT ALL PRIVILEGES ON DATABASE utility_ontology_db TO utility_admin_role;
ALTER DATABASE utility_ontology_db OWNER TO utility_admin_role;

\echo 'Database utility_ontology_db and roles initialized successfully.'
