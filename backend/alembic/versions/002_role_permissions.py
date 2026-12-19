"""Database role separation and default privileges

Revision ID: 002_role_permissions
Revises: 001_initial_domain_and_audit_schemas
Create Date: 2026-11-07 22:20:00.000000

"""
from alembic import op

revision = "002_role_permissions"
down_revision = "001_initial_schemas"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Require pre-provisioned runtime role (never create roles with hardcoded passwords)
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'gateway_app_role') THEN
                RAISE EXCEPTION
                    'Required PostgreSQL runtime role "gateway_app_role" does not exist. '
                    'Provision roles beforehand via parameterized SQL initialization '
                    '(scripts/init_database.sql for local setup or scripts/cloud_sql/init_cloudsql_roles.sql for Cloud SQL) '
                    'before running Alembic migrations.';
            END IF;
        END
        $$;
        """
    )

    # 2. Schema USAGE
    op.execute("GRANT USAGE ON SCHEMA network_gis, cis, oms, wfm, audit TO gateway_app_role;")

    # 3. Read-only domain access
    op.execute("GRANT SELECT ON ALL TABLES IN SCHEMA network_gis, cis, oms, wfm TO gateway_app_role;")
    op.execute("REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA network_gis, cis, oms, wfm FROM gateway_app_role;")

    # 4. Append-only audit access
    op.execute("GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA audit TO gateway_app_role;")
    op.execute("REVOKE UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA audit FROM gateway_app_role;")

    # 5. Default privileges for future tables created by the migration/owner role
    for schema in ["network_gis", "cis", "oms", "wfm"]:
        op.execute(
            f"""
            ALTER DEFAULT PRIVILEGES IN SCHEMA {schema}
            GRANT SELECT ON TABLES TO gateway_app_role;
            """
        )

    op.execute(
        """
        ALTER DEFAULT PRIVILEGES IN SCHEMA audit
        GRANT SELECT, INSERT ON TABLES TO gateway_app_role;
        """
    )


def downgrade() -> None:
    # Revoke default privileges
    for schema in ["network_gis", "cis", "oms", "wfm"]:
        op.execute(
            f"""
            ALTER DEFAULT PRIVILEGES IN SCHEMA {schema}
            REVOKE SELECT ON TABLES FROM gateway_app_role;
            """
        )

    op.execute(
        """
        ALTER DEFAULT PRIVILEGES IN SCHEMA audit
        REVOKE SELECT, INSERT ON TABLES FROM gateway_app_role;
        """
    )

    # Revoke table and schema privileges
    op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA network_gis, cis, oms, wfm, audit FROM gateway_app_role;")
    op.execute("REVOKE USAGE ON SCHEMA network_gis, cis, oms, wfm, audit FROM gateway_app_role;")
