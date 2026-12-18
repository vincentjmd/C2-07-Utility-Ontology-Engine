"""Stage 1 Database Schema, Referential Integrity & Privilege Verification Tests
Tests execute against actual PostgreSQL 16 database.
"""

import uuid
from datetime import datetime, timezone
import pytest
from sqlalchemy import text, create_engine
from sqlalchemy.exc import IntegrityError, DBAPIError
from backend.app.config import settings

# Test engines
admin_engine = create_engine(settings.ADMIN_DATABASE_URL, echo=False)
runtime_engine = create_engine(
    # Use the configured restricted runtime role, converting its async driver URL
    # to a synchronous PostgreSQL driver for this privilege-boundary test.
    settings.DATABASE_URL.replace("+asyncpg", "+psycopg2", 1),
    echo=False
)


def test_referential_integrity():
    """Verify 100% referential integrity across seeded domain records."""
    with admin_engine.connect() as conn:
        # Check all child tables have matching parent records
        # 1. Feeder -> Substation
        r = conn.execute(text("""
            SELECT f.feeder_id FROM network_gis.feeder f
            LEFT JOIN network_gis.substation s 
                ON f.substation_id = s.substation_id AND f.division_id = s.division_id
            WHERE s.substation_id IS NULL;
        """)).fetchall()
        assert len(r) == 0, f"Orphan feeders found: {r}"

        # 2. Transformer -> Feeder
        r = conn.execute(text("""
            SELECT t.transformer_id FROM network_gis.transformer t
            LEFT JOIN network_gis.feeder f 
                ON t.feeder_id = f.feeder_id AND t.division_id = f.division_id
            WHERE f.feeder_id IS NULL;
        """)).fetchall()
        assert len(r) == 0, f"Orphan transformers found: {r}"

        # 3. Transformer -> Area Boundary
        r = conn.execute(text("""
            SELECT t.transformer_id FROM network_gis.transformer t
            LEFT JOIN network_gis.area_boundary a 
                ON t.area_id = a.area_id AND t.division_id = a.division_id
            WHERE a.area_id IS NULL;
        """)).fetchall()
        assert len(r) == 0, f"Transformers with invalid area found: {r}"

        # 4. Mapped Pole -> Transformer
        r = conn.execute(text("""
            SELECT p.pole_id FROM network_gis.pole p
            LEFT JOIN network_gis.transformer t 
                ON p.transformer_id = t.transformer_id AND p.division_id = t.division_id
            WHERE p.transformer_id IS NOT NULL AND t.transformer_id IS NULL;
        """)).fetchall()
        assert len(r) == 0, f"Orphan mapped poles found: {r}"

        # 5. Connected ServiceConnection -> Pole
        r = conn.execute(text("""
            SELECT sc.connection_id FROM cis.service_connection sc
            LEFT JOIN network_gis.pole p 
                ON sc.pole_id = p.pole_id AND sc.division_id = p.division_id
            WHERE sc.pole_id IS NOT NULL AND p.pole_id IS NULL;
        """)).fetchall()
        assert len(r) == 0, f"Orphan service connections found: {r}"

        # 6. ServiceConnection -> Consumer
        r = conn.execute(text("""
            SELECT sc.connection_id FROM cis.service_connection sc
            LEFT JOIN cis.consumer c 
                ON sc.customer_id = c.customer_id AND sc.division_id = c.division_id
            WHERE c.customer_id IS NULL;
        """)).fetchall()
        assert len(r) == 0, f"Connections without valid consumer found: {r}"

        # 7. WorkOrder -> Outage
        r = conn.execute(text("""
            SELECT wo.work_order_id FROM wfm.work_order wo
            LEFT JOIN oms.outage o 
                ON wo.outage_id = o.outage_id AND wo.division_id = o.division_id
            WHERE o.outage_id IS NULL;
        """)).fetchall()
        assert len(r) == 0, f"Work orders without valid outage found: {r}"

        # 8. Complaint -> Consumer
        r = conn.execute(text("""
            SELECT cmp.complaint_id FROM cis.complaint cmp
            LEFT JOIN cis.consumer c 
                ON cmp.customer_id = c.customer_id AND cmp.division_id = c.division_id
            WHERE c.customer_id IS NULL;
        """)).fetchall()
        assert len(r) == 0, f"Complaints without valid consumer found: {r}"

        # 9. Verify record counts > 0
        tables = [
            "network_gis.area_boundary", "network_gis.substation", "network_gis.feeder",
            "network_gis.transformer", "network_gis.pole", "cis.consumer",
            "cis.service_connection", "oms.outage", "cis.complaint", "wfm.work_order"
        ]
        for t in tables:
            count = conn.execute(text(f"SELECT COUNT(*) FROM {t};")).scalar()
            assert count > 0, f"Table {t} has 0 records!"


def test_cross_division_area_boundary_rejection():
    """Attempting to insert a substation or transformer referencing an area from another division must fail."""
    with admin_engine.connect() as conn:
        trans = conn.begin()
        try:
            # Siripuram belongs to VISAKHAPATNAM-CENTRAL
            # Attempt to create a substation in VISAKHAPATNAM-NORTH referencing Siripuram
            with pytest.raises(IntegrityError) as exc_info:
                conn.execute(text("""
                    INSERT INTO network_gis.substation (
                        substation_id, division_id, substation_name, area_id,
                        status, latitude, longitude, voltage_kv, capacity_mva, source_updated_at
                    ) VALUES (
                        'SUB-MISMATCH-01', 'VISAKHAPATNAM-NORTH', 'Cross Division Substation',
                        'AREA-VSP-SIRIPURAM', 'ACTIVE', 17.72, 83.31, 33.0, 15.0, NOW()
                    );
                """))
            assert "fk_substation_area_division" in str(exc_info.value).lower() or "violates foreign key constraint" in str(exc_info.value).lower()
        finally:
            trans.rollback()


def test_case_insensitive_area_uniqueness_rejection():
    """Attempting to insert duplicate area names within the same division (varying only by case) must fail."""
    with admin_engine.connect() as conn:
        trans = conn.begin()
        try:
            # 'Siripuram' already exists in VISAKHAPATNAM-CENTRAL.
            # Attempt to insert 'siripuram' (lowercase) or 'SIRIPURAM' in the same division.
            with pytest.raises(IntegrityError) as exc_info:
                conn.execute(text("""
                    INSERT INTO network_gis.area_boundary (
                        area_id, area_name, division_id,
                        min_latitude, max_latitude, min_longitude, max_longitude,
                        center_latitude, center_longitude, source_updated_at
                    ) VALUES (
                        'AREA-DUP-01', 'siripuram', 'VISAKHAPATNAM-CENTRAL',
                        17.718, 17.728, 83.310, 83.325, 17.723, 83.318, NOW()
                    );
                """))
            assert "idx_area_division_name_unique" in str(exc_info.value).lower() or "unique constraint" in str(exc_info.value).lower()
        finally:
            trans.rollback()


def test_selective_on_delete_set_null_preservation():
    """Deleting a referenced transformer must set affected_transformer_id to NULL while strictly preserving division_id."""
    with admin_engine.connect() as conn:
        trans = conn.begin()
        try:
            # 1. Create dedicated isolated feeder, transformer, and outage
            conn.execute(text("""
                INSERT INTO network_gis.feeder (
                    feeder_id, substation_id, division_id, feeder_name,
                    status, operating_voltage_kv, max_capacity_amps, source_updated_at
                ) VALUES (
                    'FDR-TEST-DEL-01', 'SUB-VSP-001', 'VISAKHAPATNAM-CENTRAL',
                    'Test Deletion Feeder', 'ENERGIZED', 11.0, 400.0, NOW()
                );
            """))
            conn.execute(text("""
                INSERT INTO network_gis.transformer (
                    transformer_id, feeder_id, transformer_code, division_id, area_id,
                    status, capacity_kva, latitude, longitude, source_updated_at
                ) VALUES (
                    'DTS-TEST-DEL-01', 'FDR-TEST-DEL-01', 'TR-DEL-01', 'VISAKHAPATNAM-CENTRAL', 'AREA-VSP-SIRIPURAM',
                    'IN_SERVICE', 100.0, 17.72, 83.31, NOW()
                );
            """))
            conn.execute(text("""
                INSERT INTO oms.outage (
                    outage_id, division_id, affected_transformer_id, affected_feeder_id,
                    status, cause_code, outage_start_at, source_updated_at
                ) VALUES (
                    'OUT-TEST-DEL-01', 'VISAKHAPATNAM-CENTRAL', 'DTS-TEST-DEL-01', 'FDR-TEST-DEL-01',
                    'ACTIVE', 'EQUIPMENT_FAILURE', NOW(), NOW()
                );
            """))

            # 2. Delete the transformer
            conn.execute(text("DELETE FROM network_gis.transformer WHERE transformer_id = 'DTS-TEST-DEL-01';"))

            # 3. Assert outage still exists, affected_transformer_id is NULL, but division_id and affected_feeder_id are preserved
            outage = conn.execute(text("""
                SELECT outage_id, division_id, affected_transformer_id, affected_feeder_id
                FROM oms.outage WHERE outage_id = 'OUT-TEST-DEL-01';
            """)).mappings().first()

            assert outage is not None
            assert outage["affected_transformer_id"] is None
            assert outage["division_id"] == "VISAKHAPATNAM-CENTRAL"
            assert outage["affected_feeder_id"] == "FDR-TEST-DEL-01"
        finally:
            trans.rollback()


def test_outage_affected_asset_check_constraint():
    """Attempting to clear both affected asset IDs on an outage must be rejected by chk_affected_asset."""
    with admin_engine.connect() as conn:
        trans = conn.begin()
        try:
            # Create a test outage with only affected_feeder_id
            conn.execute(text("""
                INSERT INTO oms.outage (
                    outage_id, division_id, affected_transformer_id, affected_feeder_id,
                    status, cause_code, outage_start_at, source_updated_at
                ) VALUES (
                    'OUT-TEST-CHK-01', 'VISAKHAPATNAM-CENTRAL', NULL, 'FDR-VSP-001',
                    'ACTIVE', 'EQUIPMENT_FAILURE', NOW(), NOW()
                );
            """))

            # Attempt to set affected_feeder_id to NULL as well
            with pytest.raises(IntegrityError) as exc_info:
                conn.execute(text("""
                    UPDATE oms.outage 
                    SET affected_feeder_id = NULL 
                    WHERE outage_id = 'OUT-TEST-CHK-01';
                """))
            assert "chk_affected_asset" in str(exc_info.value).lower() or "check constraint" in str(exc_info.value).lower()
        finally:
            trans.rollback()


def test_complaint_outage_deletion_isolation():
    """Deleting an unassigned outage clears only complaint.related_outage_id, preserving the complaint and division."""
    with admin_engine.connect() as conn:
        trans = conn.begin()
        try:
            # We seeded OUT-TEST-NOWORKORDER-01 linked to CMP-TEST-DEL-01
            # Verify initial state
            initial_cmp = conn.execute(text("""
                SELECT complaint_id, related_outage_id, division_id, customer_id 
                FROM cis.complaint WHERE complaint_id = 'CMP-TEST-DEL-01';
            """)).mappings().first()
            assert initial_cmp is not None
            assert initial_cmp["related_outage_id"] == "OUT-TEST-NOWORKORDER-01"

            # Delete the outage (it has no linked work orders)
            conn.execute(text("DELETE FROM oms.outage WHERE outage_id = 'OUT-TEST-NOWORKORDER-01';"))

            # Verify complaint record still exists, customer and division intact, only related_outage_id became NULL
            updated_cmp = conn.execute(text("""
                SELECT complaint_id, related_outage_id, division_id, customer_id 
                FROM cis.complaint WHERE complaint_id = 'CMP-TEST-DEL-01';
            """)).mappings().first()
            assert updated_cmp is not None
            assert updated_cmp["related_outage_id"] is None
            assert updated_cmp["division_id"] == "VISAKHAPATNAM-CENTRAL"
            assert updated_cmp["customer_id"] == initial_cmp["customer_id"]
        finally:
            trans.rollback()


def test_runtime_role_privilege_boundaries():
    """Verify least privilege for gateway_app_role: read-only domain, append-only audit."""
    with runtime_engine.connect() as conn:
        # 1. SELECT on domain tables must succeed
        sub_count = conn.execute(text("SELECT COUNT(*) FROM network_gis.substation;")).scalar()
        assert sub_count > 0

        cons_count = conn.execute(text("SELECT COUNT(*) FROM cis.consumer;")).scalar()
        assert cons_count > 0

        # 2. INSERT on domain table must be strictly DENIED
        with pytest.raises(DBAPIError) as exc_info:
            conn.execute(text("""
                INSERT INTO network_gis.substation (
                    substation_id, division_id, substation_name, area_id,
                    status, latitude, longitude, voltage_kv, capacity_mva, source_updated_at
                ) VALUES (
                    'SUB-HACK-01', 'VISAKHAPATNAM-CENTRAL', 'Illegal Write Sub',
                    'AREA-VSP-SIRIPURAM', 'ACTIVE', 17.72, 83.31, 33.0, 15.0, NOW()
                );
            """))
        assert "permission denied" in str(exc_info.value).lower()
        conn.rollback()

        # 3. UPDATE on domain table must be strictly DENIED
        with pytest.raises(DBAPIError) as exc_info:
            conn.execute(text("UPDATE network_gis.substation SET status = 'OFFLINE';"))
        assert "permission denied" in str(exc_info.value).lower()
        conn.rollback()

        # 4. DELETE on domain table must be strictly DENIED
        with pytest.raises(DBAPIError) as exc_info:
            conn.execute(text("DELETE FROM cis.consumer;"))
        assert "permission denied" in str(exc_info.value).lower()
        conn.rollback()

        # 5. INSERT on audit table must SUCCEED (append-only)
        test_req_id = str(uuid.uuid4())
        conn.execute(text("""
            INSERT INTO audit.gateway_query_audit_log (
                request_id, user_id, user_role, division_scope,
                raw_user_query, overall_policy_decision, overall_status,
                total_execution_time_ms
            ) VALUES (
                :req_id, 'test_user', 'operator', 'VISAKHAPATNAM-CENTRAL',
                'Show siripuram feeders', 'ALLOWED', 'SUCCESS', 45
            );
        """), {"req_id": test_req_id})
        conn.commit()

        # Verify audit record is readable
        audit_row = conn.execute(text("""
            SELECT request_id, user_id FROM audit.gateway_query_audit_log WHERE request_id = :req_id;
        """), {"req_id": test_req_id}).mappings().first()
        assert audit_row is not None
        assert audit_row["user_id"] == "test_user"

        # 6. UPDATE on audit table must be strictly DENIED
        with pytest.raises(DBAPIError) as exc_info:
            conn.execute(text(f"""
                UPDATE audit.gateway_query_audit_log 
                SET user_role = 'admin' 
                WHERE request_id = '{test_req_id}';
            """))
        assert "permission denied" in str(exc_info.value).lower()
        conn.rollback()

        # 7. DELETE on audit table must be strictly DENIED
        with pytest.raises(DBAPIError) as exc_info:
            conn.execute(text(f"""
                DELETE FROM audit.gateway_query_audit_log 
                WHERE request_id = '{test_req_id}';
            """))
        assert "permission denied" in str(exc_info.value).lower()
        conn.rollback()
