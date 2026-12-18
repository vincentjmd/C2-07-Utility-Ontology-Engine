"""Initial domain and audit schemas with composite division integrity

Revision ID: 001_initial_domain_and_audit_schemas
Revises: 
Create Date: 2026-11-07 22:15:00.000000

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "001_initial_schemas"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Create schemas
    for schema in ["network_gis", "cis", "oms", "wfm", "audit"]:
        op.execute(f"CREATE SCHEMA IF NOT EXISTS {schema};")

    # -------------------------------------------------------------
    # Schema: network_gis
    # -------------------------------------------------------------
    # Table 1: area_boundary
    op.create_table(
        "area_boundary",
        sa.Column("area_id", sa.String(length=32), nullable=False),
        sa.Column("area_name", sa.String(length=64), nullable=False),
        sa.Column("division_id", sa.String(length=32), nullable=False),
        sa.Column("min_latitude", sa.Numeric(precision=9, scale=6), nullable=False),
        sa.Column("max_latitude", sa.Numeric(precision=9, scale=6), nullable=False),
        sa.Column("min_longitude", sa.Numeric(precision=9, scale=6), nullable=False),
        sa.Column("max_longitude", sa.Numeric(precision=9, scale=6), nullable=False),
        sa.Column("center_latitude", sa.Numeric(precision=9, scale=6), nullable=False),
        sa.Column("center_longitude", sa.Numeric(precision=9, scale=6), nullable=False),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("area_id"),
        sa.UniqueConstraint("area_id", "division_id", name="uk_area_boundary_division"),
        schema="network_gis",
    )
    op.create_index(
        "idx_area_division",
        "area_boundary",
        ["division_id"],
        schema="network_gis",
    )
    # Unique expression index on (division_id, LOWER(area_name))
    op.execute(
        """
        CREATE UNIQUE INDEX idx_area_division_name_unique 
        ON network_gis.area_boundary (division_id, LOWER(area_name));
        """
    )

    # Table 2: substation
    op.create_table(
        "substation",
        sa.Column("substation_id", sa.String(length=32), nullable=False),
        sa.Column("division_id", sa.String(length=32), nullable=False),
        sa.Column("substation_name", sa.String(length=128), nullable=False),
        sa.Column("area_id", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("latitude", sa.Numeric(precision=9, scale=6), nullable=False),
        sa.Column("longitude", sa.Numeric(precision=9, scale=6), nullable=False),
        sa.Column("voltage_kv", sa.Numeric(precision=5, scale=2), server_default="33.00", nullable=False),
        sa.Column("capacity_mva", sa.Numeric(precision=6, scale=2), server_default="15.00", nullable=False),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("substation_id"),
        sa.UniqueConstraint("substation_id", "division_id", name="uk_substation_division"),
        sa.ForeignKeyConstraint(
            ["area_id", "division_id"],
            ["network_gis.area_boundary.area_id", "network_gis.area_boundary.division_id"],
            name="fk_substation_area_division",
            ondelete="RESTRICT",
        ),
        schema="network_gis",
    )
    op.create_index("idx_substation_division", "substation", ["division_id"], schema="network_gis")
    op.create_index("idx_substation_area", "substation", ["area_id"], schema="network_gis")

    # Table 3: feeder
    op.create_table(
        "feeder",
        sa.Column("feeder_id", sa.String(length=32), nullable=False),
        sa.Column("substation_id", sa.String(length=32), nullable=False),
        sa.Column("division_id", sa.String(length=32), nullable=False),
        sa.Column("feeder_name", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("operating_voltage_kv", sa.Numeric(precision=5, scale=2), server_default="11.00", nullable=False),
        sa.Column("max_capacity_amps", sa.Numeric(precision=6, scale=2), server_default="400.00", nullable=False),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("feeder_id"),
        sa.UniqueConstraint("feeder_id", "division_id", name="uk_feeder_division"),
        sa.ForeignKeyConstraint(
            ["substation_id", "division_id"],
            ["network_gis.substation.substation_id", "network_gis.substation.division_id"],
            name="fk_feeder_substation_division",
            ondelete="RESTRICT",
        ),
        schema="network_gis",
    )
    op.create_index("idx_feeder_substation", "feeder", ["substation_id"], schema="network_gis")
    op.create_index("idx_feeder_division", "feeder", ["division_id"], schema="network_gis")

    # Table 4: transformer
    op.create_table(
        "transformer",
        sa.Column("transformer_id", sa.String(length=32), nullable=False),
        sa.Column("feeder_id", sa.String(length=32), nullable=False),
        sa.Column("transformer_code", sa.String(length=64), nullable=False),
        sa.Column("division_id", sa.String(length=32), nullable=False),
        sa.Column("area_id", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("capacity_kva", sa.Numeric(precision=6, scale=2), server_default="100.00", nullable=False),
        sa.Column("latitude", sa.Numeric(precision=9, scale=6), nullable=False),
        sa.Column("longitude", sa.Numeric(precision=9, scale=6), nullable=False),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("transformer_id"),
        sa.UniqueConstraint("transformer_code"),
        sa.UniqueConstraint("transformer_id", "division_id", name="uk_transformer_division"),
        sa.ForeignKeyConstraint(
            ["feeder_id", "division_id"],
            ["network_gis.feeder.feeder_id", "network_gis.feeder.division_id"],
            name="fk_transformer_feeder_division",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["area_id", "division_id"],
            ["network_gis.area_boundary.area_id", "network_gis.area_boundary.division_id"],
            name="fk_transformer_area_division",
            ondelete="RESTRICT",
        ),
        schema="network_gis",
    )
    op.create_index("idx_dts_feeder", "transformer", ["feeder_id"], schema="network_gis")
    op.create_index("idx_dts_coords", "transformer", ["latitude", "longitude"], schema="network_gis")
    op.create_index("idx_dts_division", "transformer", ["division_id"], schema="network_gis")

    # Table 5: pole
    op.create_table(
        "pole",
        sa.Column("pole_id", sa.String(length=32), nullable=False),
        sa.Column("transformer_id", sa.String(length=32), nullable=True),
        sa.Column("division_id", sa.String(length=32), nullable=False),
        sa.Column("pole_code", sa.String(length=64), nullable=False),
        sa.Column("pole_type", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("mapping_status", sa.String(length=24), server_default="MAPPED", nullable=False),
        sa.Column("latitude", sa.Numeric(precision=9, scale=6), nullable=False),
        sa.Column("longitude", sa.Numeric(precision=9, scale=6), nullable=False),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("pole_id"),
        sa.UniqueConstraint("pole_id", "division_id", name="uk_pole_division"),
        sa.ForeignKeyConstraint(
            ["transformer_id", "division_id"],
            ["network_gis.transformer.transformer_id", "network_gis.transformer.division_id"],
            name="fk_pole_transformer_division",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "(transformer_id IS NOT NULL AND mapping_status = 'MAPPED') OR "
            "(transformer_id IS NULL AND mapping_status != 'MAPPED')",
            name="chk_pole_mapping",
        ),
        schema="network_gis",
    )
    op.create_index("idx_pole_transformer", "pole", ["transformer_id"], schema="network_gis")
    op.create_index("idx_pole_coords", "pole", ["latitude", "longitude"], schema="network_gis")
    op.create_index("idx_pole_division", "pole", ["division_id"], schema="network_gis")
    op.create_index("idx_pole_mapping_status", "pole", ["mapping_status"], schema="network_gis")

    # -------------------------------------------------------------
    # Schema: cis
    # -------------------------------------------------------------
    # Table 6: consumer
    op.create_table(
        "consumer",
        sa.Column("customer_id", sa.String(length=32), nullable=False),
        sa.Column("division_id", sa.String(length=32), nullable=False),
        sa.Column("customer_name", sa.String(length=128), nullable=False),
        sa.Column("account_status", sa.String(length=20), nullable=False),
        sa.Column("consumer_category", sa.String(length=32), nullable=False),
        sa.Column("sanctioned_load_kw", sa.Numeric(precision=6, scale=2), server_default="3.00", nullable=False),
        sa.Column("billing_address", sa.Text(), nullable=False),
        sa.Column("contact_phone_mask", sa.String(length=20), nullable=False),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("customer_id"),
        sa.UniqueConstraint("customer_id", "division_id", name="uk_consumer_division"),
        schema="cis",
    )
    op.create_index("idx_consumer_division", "consumer", ["division_id"], schema="cis")
    op.create_index("idx_consumer_status", "consumer", ["account_status"], schema="cis")

    # Table 7: service_connection
    op.create_table(
        "service_connection",
        sa.Column("connection_id", sa.String(length=32), nullable=False),
        sa.Column("pole_id", sa.String(length=32), nullable=True),
        sa.Column("customer_id", sa.String(length=32), nullable=False),
        sa.Column("division_id", sa.String(length=32), nullable=False),
        sa.Column("connection_status", sa.String(length=32), server_default="CONNECTED", nullable=False),
        sa.Column("meter_number", sa.String(length=64), nullable=False),
        sa.Column("phase_type", sa.String(length=16), nullable=False),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("connection_id"),
        sa.UniqueConstraint("meter_number"),
        sa.ForeignKeyConstraint(
            ["pole_id", "division_id"],
            ["network_gis.pole.pole_id", "network_gis.pole.division_id"],
            name="fk_conn_pole_division",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["customer_id", "division_id"],
            ["cis.consumer.customer_id", "cis.consumer.division_id"],
            name="fk_conn_customer_division",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "((pole_id IS NOT NULL AND connection_status != 'PENDING_POLE_ALLOCATION') OR "
            "(pole_id IS NULL AND connection_status = 'PENDING_POLE_ALLOCATION'))",
            name="chk_conn_pole",
        ),
        schema="cis",
    )
    op.create_index("idx_conn_pole", "service_connection", ["pole_id"], schema="cis")
    op.create_index("idx_conn_customer", "service_connection", ["customer_id"], schema="cis")
    op.create_index("idx_conn_division", "service_connection", ["division_id"], schema="cis")

    # -------------------------------------------------------------
    # Schema: oms
    # -------------------------------------------------------------
    # Table 8: outage
    op.create_table(
        "outage",
        sa.Column("outage_id", sa.String(length=32), nullable=False),
        sa.Column("division_id", sa.String(length=32), nullable=False),
        sa.Column("affected_transformer_id", sa.String(length=32), nullable=True),
        sa.Column("affected_feeder_id", sa.String(length=32), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("cause_code", sa.String(length=64), nullable=False),
        sa.Column("outage_start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("restoration_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("outage_id"),
        sa.UniqueConstraint("outage_id", "division_id", name="uk_outage_division"),
        sa.CheckConstraint(
            "affected_transformer_id IS NOT NULL OR affected_feeder_id IS NOT NULL",
            name="chk_affected_asset",
        ),
        schema="oms",
    )
    op.create_index("idx_outage_transformer", "outage", ["affected_transformer_id"], schema="oms")
    op.create_index("idx_outage_feeder", "outage", ["affected_feeder_id"], schema="oms")
    op.create_index("idx_outage_division", "outage", ["division_id"], schema="oms")
    op.create_index("idx_outage_status", "outage", ["status"], schema="oms")

    # Selective ON DELETE SET NULL for outage -> transformer and outage -> feeder
    # (PostgreSQL 16 syntax: ON DELETE SET NULL (column_name))
    op.execute(
        """
        ALTER TABLE oms.outage
        ADD CONSTRAINT fk_outage_transformer_division
        FOREIGN KEY (affected_transformer_id, division_id)
        REFERENCES network_gis.transformer (transformer_id, division_id)
        ON DELETE SET NULL (affected_transformer_id);
        """
    )
    op.execute(
        """
        ALTER TABLE oms.outage
        ADD CONSTRAINT fk_outage_feeder_division
        FOREIGN KEY (affected_feeder_id, division_id)
        REFERENCES network_gis.feeder (feeder_id, division_id)
        ON DELETE SET NULL (affected_feeder_id);
        """
    )

    # -------------------------------------------------------------
    # Schema: cis (Table 9: complaint)
    # -------------------------------------------------------------
    op.create_table(
        "complaint",
        sa.Column("complaint_id", sa.String(length=32), nullable=False),
        sa.Column("customer_id", sa.String(length=32), nullable=False),
        sa.Column("division_id", sa.String(length=32), nullable=False),
        sa.Column("related_outage_id", sa.String(length=32), nullable=True),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("complaint_text", sa.Text(), nullable=False),
        sa.Column("complaint_created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("complaint_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("complaint_id"),
        sa.ForeignKeyConstraint(
            ["customer_id", "division_id"],
            ["cis.consumer.customer_id", "cis.consumer.division_id"],
            name="fk_complaint_customer_division",
            ondelete="RESTRICT",
        ),
        schema="cis",
    )
    op.create_index("idx_complaint_customer", "complaint", ["customer_id"], schema="cis")
    op.create_index("idx_complaint_outage", "complaint", ["related_outage_id"], schema="cis")
    op.create_index("idx_complaint_division", "complaint", ["division_id"], schema="cis")
    op.create_index("idx_complaint_status", "complaint", ["status"], schema="cis")

    # Selective ON DELETE SET NULL for complaint -> outage
    op.execute(
        """
        ALTER TABLE cis.complaint
        ADD CONSTRAINT fk_complaint_outage_division
        FOREIGN KEY (related_outage_id, division_id)
        REFERENCES oms.outage (outage_id, division_id)
        ON DELETE SET NULL (related_outage_id);
        """
    )

    # -------------------------------------------------------------
    # Schema: wfm
    # -------------------------------------------------------------
    # Table 10: work_order
    op.create_table(
        "work_order",
        sa.Column("work_order_id", sa.String(length=32), nullable=False),
        sa.Column("outage_id", sa.String(length=32), nullable=False),
        sa.Column("division_id", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("restoration_status", sa.String(length=32), nullable=False),
        sa.Column("assigned_crew_id", sa.String(length=32), nullable=False),
        sa.Column("priority", sa.String(length=16), nullable=False),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("work_order_id"),
        sa.ForeignKeyConstraint(
            ["outage_id", "division_id"],
            ["oms.outage.outage_id", "oms.outage.division_id"],
            name="fk_work_order_outage_division",
            ondelete="RESTRICT",
        ),
        schema="wfm",
    )
    op.create_index("idx_wo_outage", "work_order", ["outage_id"], schema="wfm")
    op.create_index("idx_wo_division", "work_order", ["division_id"], schema="wfm")
    op.create_index("idx_wo_status", "work_order", ["status"], schema="wfm")

    # -------------------------------------------------------------
    # Schema: audit
    # -------------------------------------------------------------
    # Table 11: gateway_query_audit_log
    op.create_table(
        "gateway_query_audit_log",
        sa.Column("request_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("session_id", sa.String(length=64), nullable=True),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("user_role", sa.String(length=32), nullable=False),
        sa.Column("division_scope", sa.String(length=32), nullable=False),
        sa.Column("raw_user_query", sa.Text(), nullable=False),
        sa.Column("resolved_intent", sa.String(length=64), nullable=True),
        sa.Column("overall_policy_decision", sa.String(length=16), nullable=False),
        sa.Column("denial_reason", sa.Text(), nullable=True),
        sa.Column("overall_status", sa.String(length=16), nullable=False),
        sa.Column("total_execution_time_ms", sa.Integer(), nullable=False),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), server_default=sa.func.clock_timestamp(), nullable=False),
        schema="audit",
    )
    op.create_index("idx_audit_user", "gateway_query_audit_log", ["user_id"], schema="audit")
    op.create_index("idx_audit_decision", "gateway_query_audit_log", ["overall_policy_decision"], schema="audit")
    op.create_index("idx_audit_retrieved_at", "gateway_query_audit_log", ["retrieved_at"], schema="audit")

    # Table 12: tool_execution_trace
    op.create_table(
        "tool_execution_trace",
        sa.Column("trace_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("step_index", sa.Integer(), nullable=False),
        sa.Column("tool_name", sa.String(length=64), nullable=False),
        sa.Column("tool_parameters", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("tool_policy_decision", sa.String(length=16), nullable=False),
        sa.Column("denial_reason", sa.Text(), nullable=True),
        sa.Column("execution_status", sa.String(length=16), nullable=False),
        sa.Column("records_returned_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("source_record_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("execution_time_ms", sa.Integer(), nullable=False),
        sa.Column("error_details", sa.Text(), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), server_default=sa.func.clock_timestamp(), nullable=False),
        sa.ForeignKeyConstraint(
            ["request_id"],
            ["audit.gateway_query_audit_log.request_id"],
            name="fk_trace_audit_request",
            ondelete="RESTRICT",
        ),
        schema="audit",
    )
    op.create_index("idx_trace_request", "tool_execution_trace", ["request_id"], schema="audit")
    op.create_index("idx_trace_tool", "tool_execution_trace", ["tool_name"], schema="audit")
    op.create_index("idx_trace_status", "tool_execution_trace", ["execution_status"], schema="audit")


def downgrade() -> None:
    op.drop_table("tool_execution_trace", schema="audit")
    op.drop_table("gateway_query_audit_log", schema="audit")
    op.drop_table("work_order", schema="wfm")
    op.drop_table("complaint", schema="cis")
    op.drop_table("outage", schema="oms")
    op.drop_table("service_connection", schema="cis")
    op.drop_table("consumer", schema="cis")
    op.drop_table("pole", schema="network_gis")
    op.drop_table("transformer", schema="network_gis")
    op.drop_table("feeder", schema="network_gis")
    op.drop_table("substation", schema="network_gis")
    op.drop_table("area_boundary", schema="network_gis")
