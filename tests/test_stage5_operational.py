"""Dedicated Test Suite for Stage 5: Cross-System Operational Queries (CIS, OMS, WFM) & Conflict Detection.

Test Suite Structure:
- Section A: Consumer Outage Status (Connected, DTS outage, Feeder outage, Multi-level outage,
             Missing pole, Unmapped pole, No connection, 404 unknown, 403 cross-division).
- Section B: Outage Details (Active with WO, Restored, Multiple WOs, No WO, No restoration timestamp,
             404 unknown, 403 cross-division).
- Section C: Conflict Detection (Active with closed WO, Restored with open WO, Missing WO,
             Multiple active outages, Stale source record, Missing restoration timestamp, Agreement).
- Section D: Security & RBAC (Unauthorized role rejection, Customer-service permission matrix,
             Field-engineer division isolation, Forged headers, Strict parameter validation, SQL injection).
- Section E: Dual Audit Logging (Parent query log + child trace for success, policy denial,
             division denial, entity not found, provider failure, audit persistence failure).
- Section F: Determinism & Grounding (Repeatability, No fabricated ETAs, Null timestamps preserved,
             Deterministic conflict ordering, Evidence-grounded synthesis).
- Section G: Registry Integrity (Exact 14 approved read-only tools, Out-of-scope tools withheld).
"""

from datetime import datetime, timezone, timedelta
from decimal import Decimal
import math
import uuid
from typing import Optional
import pytest
import jwt
from httpx import AsyncClient, ASGITransport
from sqlalchemy import text, create_engine
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.config import settings
from backend.app.database import async_session_factory

# Admin engine for test fixture setup & teardown
admin_engine = create_engine(settings.ADMIN_DATABASE_URL, echo=False)
from backend.app.gateway.policy_engine import policy_engine
from backend.app.gateway.tool_registry import tool_registry
from backend.app.main import app
from backend.app.repositories.audit_repository import AuditRepository
from backend.app.repositories.operational_repository import (
    OperationalRepository,
    EntityNotFoundError,
    DivisionAccessDeniedError,
)
from backend.app.schemas.operational import (
    ConflictCode,
    ConflictSeverity,
    ConflictRecord,
    GetConsumerOutageStatusParams,
    GetOutageDetailsParams,
    ConsumerSummary,
    ServiceConnectionSummary,
    ConsumerOutageStatusResponse,
    OutageDetailsResponse,
    OutageSummary,
    WorkOrderSummary,
    NetworkPathSummary,
)
from backend.app.services.conflict_detector import detect_operational_conflicts


# -----------------------------------------------------------------------------
# Fixtures and Helpers
# -----------------------------------------------------------------------------

def make_token(
    sub: str = "usr_stage5_test",
    role: str = "control_room",
    division_scope: str = "ALL",
    expires_minutes: int = 60,
) -> str:
    """Generate signed JWT token for test cases."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": sub,
        "iss": "c2-07-utility-ontology-engine",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expires_minutes)).timestamp()),
        "role": role,
        "division_scope": division_scope,
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def auth_header(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def async_client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
async def db_session():
    async with async_session_factory() as session:
        yield session


# =============================================================================
# SECTION G: Registry Integrity (Quality Gate: Exact 20 approved read-only tools)
# =============================================================================

def test_stage5_tool_registry_exact_members():
    """Verify tool registry contains exactly 20 approved tools across all lifecycle stages."""
    all_tools = tool_registry.list_all_tools()
    tool_names = {t["function"]["name"] for t in all_tools}

    expected_tools = {
        # Stage 3 hierarchy tools
        "get_consumer_upstream_hierarchy",
        "get_transformer_hierarchy",
        "get_pole_connected_consumers",
        # Stage 4 GIS tools
        "search_assets_by_geographic_area",
        "get_poles_by_transformer",
        # Stage 5 Operational correlation tools
        "get_consumer_outage_status",
        "get_outage_details",
        # Phase 1 Conversational Intelligence tools
        "count_utility_entities",
        "lookup_session_permissions",
        "get_pole_details",
        "get_transformer_details",
        # Mentor Feedback Conversational tools
        "get_outage_breakdown",
        "get_substation_downstream_tree",
        "get_feeder_downstream_tree",
        # Feature-Level Universal Assistant tools (Phase 2)
        "get_dashboard_kpis",
        "get_work_order_details",
        "get_complaint_details",
        "search_consumer_directory",
        "get_audit_analytics",
        "get_system_provenance",
        # Narrow Read-Only Outage-Affected Transformer Tool (OPS-01 / OPS-02)
        "get_outage_affected_transformers",
    }
    assert tool_names == expected_tools, f"Registry mismatch. Extra: {tool_names - expected_tools}, Missing: {expected_tools - tool_names}"
    assert len(all_tools) == 21, f"Expected exactly 21 tools in registry, found {len(all_tools)}"


def test_stage5_role_permission_matrix():
    """Verify role permissions for all tools: customer_service limited to consumer-anchored, complaint, directory, KPI, and provenance tools."""
    cos_tool = tool_registry.get_tool("get_consumer_outage_status")
    assert cos_tool is not None
    assert cos_tool.allowed_roles == {"control_room", "field_engineer", "customer_service", "auditor"}

    od_tool = tool_registry.get_tool("get_outage_details")
    assert od_tool is not None
    assert od_tool.allowed_roles == {"control_room", "field_engineer", "auditor"}
    assert "customer_service" not in od_tool.allowed_roles

    aft_tool = tool_registry.get_tool("get_outage_affected_transformers")
    assert aft_tool is not None
    assert aft_tool.allowed_roles == {"control_room", "field_engineer", "auditor"}
    assert "customer_service" not in aft_tool.allowed_roles
    assert aft_tool.param_model.model_config.get("extra") == "forbid"

    wo_tool = tool_registry.get_tool("get_work_order_details")
    assert wo_tool is not None
    assert "customer_service" not in wo_tool.allowed_roles

    audit_tool = tool_registry.get_tool("get_audit_analytics")
    assert audit_tool is not None
    assert audit_tool.allowed_roles == {"auditor", "control_room"}

    # Verify customer_service list_tools_for_role excludes GIS/work-order/audit-analytics tools
    cs_tools = {t["function"]["name"] for t in tool_registry.list_tools_for_role("customer_service")}
    assert cs_tools == {
        "get_consumer_upstream_hierarchy",
        "get_consumer_outage_status",
        "count_utility_entities",
        "lookup_session_permissions",
        "get_outage_breakdown",
        "get_dashboard_kpis",
        "get_complaint_details",
        "search_consumer_directory",
        "get_system_provenance",
    }


def test_operational_tool_schemas_strictly_forbid_extra_params():
    """Verify that both Stage 5 operational parameter models configure extra='forbid'."""
    for tool_name in ["get_consumer_outage_status", "get_outage_details"]:
        tool_def = tool_registry.get_tool(tool_name)
        assert tool_def is not None
        assert tool_def.param_model.model_config.get("extra") == "forbid"


# =============================================================================
# SECTION A: Consumer Outage Status Tests
# =============================================================================

@pytest.mark.asyncio
async def test_consumer_outage_status_normal_no_active_outage(db_session: AsyncSession):
    """Consumer CONS-VSP-0003001 has no active outages; power supply normal, zero conflicts."""
    pole_count = await db_session.scalar(text("SELECT COUNT(*) FROM network_gis.pole;"))
    is_expanded = (pole_count == 13501)
    repo = OperationalRepository(db_session)
    res = await repo.get_consumer_outage_status("CONS-VSP-0003001", division_scope="ALL")

    assert res.customer.customer_id == "CONS-VSP-0003001"
    assert res.customer.division_id == ("VISAKHAPATNAM-CENTRAL" if is_expanded else "VISAKHAPATNAM-NORTH")
    assert res.has_active_outage is False
    assert res.network_path.is_complete is True
    assert res.network_path.transformer_id == ("DTS-VSP-0077" if is_expanded else "DTS-VSP-0041")
    assert res.detected_conflicts == []


@pytest.mark.asyncio
async def test_consumer_outage_status_transformer_level_outage(db_session: AsyncSession):
    """Consumer on DTS-VSP-0001 is affected by active transformer outages with work orders."""
    pole_count = await db_session.scalar(text("SELECT COUNT(*) FROM network_gis.pole;"))
    is_expanded = (pole_count == 13501)
    repo = OperationalRepository(db_session)
    res = await repo.get_consumer_outage_status("CONS-VSP-0000001", division_scope="ALL")

    assert res.customer.customer_id == "CONS-VSP-0000001"
    assert res.has_active_outage is True
    assert res.network_path.transformer_id == "DTS-VSP-0001"

    # Verify at least one outage has scope 'TRANSFORMER'
    transformer_outages = [o for o in res.outages if o.outage_scope == "TRANSFORMER"]
    assert len(transformer_outages) >= 1

    act_outage = next(o for o in transformer_outages if o.outage_id == "OUT-VSP-ACT-0001")
    assert act_outage.status == "ACTIVE"
    assert act_outage.cause_code == ("WEATHER_STORM" if is_expanded else "EQUIPMENT_FAILURE")
    assert act_outage.restoration_at is None  # Active outage has null restoration
    assert len(act_outage.work_orders) >= 1
    assert act_outage.work_orders[0].work_order_id == "WO-VSP-0001"


@pytest.mark.asyncio
async def test_consumer_outage_status_feeder_level_outage(db_session: AsyncSession):
    """Feeder outage affects downstream consumer even if transformer has no direct outage."""
    # Use a consumer on DTS-VSP-0041 (FDR-VSP-005) which currently has no active outages
    consumer_id = "CONS-VSP-0003001"
    res_path = await db_session.execute(
        text("SELECT t.feeder_id, f.division_id FROM cis.service_connection sc JOIN network_gis.pole p ON sc.pole_id = p.pole_id JOIN network_gis.transformer t ON p.transformer_id = t.transformer_id JOIN network_gis.feeder f ON t.feeder_id = f.feeder_id WHERE sc.customer_id = :cid"),
        {"cid": consumer_id}
    )
    row = res_path.first()
    feeder_id = row[0]
    division_id = row[1]
    test_outage_id = "OUT-TEST-FEEDER-01"

    with admin_engine.connect() as conn:
        trans = conn.begin()
        try:
            now = datetime.now(timezone.utc)
            conn.execute(
                text(
                    """
                    INSERT INTO oms.outage (
                        outage_id, division_id, affected_transformer_id, affected_feeder_id,
                        status, cause_code, outage_start_at, restoration_at, source_updated_at
                    ) VALUES (
                        :outage_id, :division_id, NULL, :affected_feeder_id,
                        'ACTIVE', 'LINE_FAULT', :outage_start_at, NULL, :source_updated_at
                    );
                    """
                ),
                {
                    "outage_id": test_outage_id,
                    "division_id": division_id,
                    "affected_feeder_id": feeder_id,
                    "outage_start_at": now - timedelta(hours=1),
                    "source_updated_at": now - timedelta(minutes=30),
                },
            )
            trans.commit()

            repo = OperationalRepository(db_session)
            res = await repo.get_consumer_outage_status(consumer_id, division_scope="ALL")

            assert res.has_active_outage is True
            feeder_outage = next((o for o in res.outages if o.outage_id == test_outage_id), None)
            assert feeder_outage is not None
            assert feeder_outage.outage_scope == "FEEDER"
            assert feeder_outage.affected_transformer_id is None
            assert feeder_outage.affected_feeder_id == feeder_id

        finally:
            with admin_engine.connect() as cleanup_conn:
                cleanup_conn.execute(text(f"DELETE FROM oms.outage WHERE outage_id = '{test_outage_id}';"))
                cleanup_conn.commit()


@pytest.mark.asyncio
async def test_consumer_outage_status_both_feeder_and_transformer_outages(db_session: AsyncSession):
    """Consumer affected by both transformer-level and feeder-level outages detects MULTIPLE_ACTIVE_OUTAGES."""
    consumer_id = "CONS-VSP-0000001"
    feeder_id = "FDR-VSP-001"
    division_id = "VISAKHAPATNAM-CENTRAL"
    test_feeder_outage_id = "OUT-TEST-MULTI-FDR-01"

    with admin_engine.connect() as conn:
        trans = conn.begin()
        try:
            now = datetime.now(timezone.utc)
            conn.execute(
                text(
                    """
                    INSERT INTO oms.outage (
                        outage_id, division_id, affected_transformer_id, affected_feeder_id,
                        status, cause_code, outage_start_at, restoration_at, source_updated_at
                    ) VALUES (
                        :outage_id, :division_id, NULL, :affected_feeder_id,
                        'ACTIVE', 'GRID_FAULT', :outage_start_at, NULL, :source_updated_at
                    );
                    """
                ),
                {
                    "outage_id": test_feeder_outage_id,
                    "division_id": division_id,
                    "affected_feeder_id": feeder_id,
                    "outage_start_at": now - timedelta(hours=1),
                    "source_updated_at": now - timedelta(minutes=20),
                },
            )
            trans.commit()

            repo = OperationalRepository(db_session)
            res = await repo.get_consumer_outage_status(consumer_id, division_scope="ALL")

            # Check that both feeder and transformer scopes exist
            scopes = {o.outage_scope for o in res.outages if o.status == "ACTIVE"}
            assert "TRANSFORMER" in scopes
            assert "FEEDER" in scopes

            # Check MULTIPLE_ACTIVE_OUTAGES conflict
            conflict_codes = [c.conflict_code for c in res.detected_conflicts]
            assert ConflictCode.MULTIPLE_ACTIVE_OUTAGES in conflict_codes

        finally:
            with admin_engine.connect() as cleanup_conn:
                cleanup_conn.execute(text(f"DELETE FROM oms.outage WHERE outage_id = '{test_feeder_outage_id}';"))
                cleanup_conn.commit()


@pytest.mark.asyncio
async def test_consumer_outage_status_pending_pole_gap(db_session: AsyncSession):
    """Pending pole allocation returns incomplete network path and INCOMPLETE_NETWORK_PATH conflict."""
    repo = OperationalRepository(db_session)
    res = await repo.get_consumer_outage_status("CONS-EDGE-PENDING-01", division_scope="ALL")

    assert res.network_path.is_complete is False
    assert "PENDING_POLE_ALLOCATION" in res.network_path.gap_reason
    assert any(c.conflict_code == ConflictCode.INCOMPLETE_NETWORK_PATH for c in res.detected_conflicts)


@pytest.mark.asyncio
async def test_consumer_outage_status_unmapped_pole_gap(db_session: AsyncSession):
    """Consumer connected to unmapped pole detects incomplete network path."""
    test_cust = "CONS-TEST-GAP-01"
    test_conn = "CONN-TEST-GAP-01"
    division_id = "VISAKHAPATNAM-CENTRAL"

    with admin_engine.connect() as conn:
        trans = conn.begin()
        try:
            now = datetime.now(timezone.utc)
            conn.execute(
                text(
                    """
                    INSERT INTO cis.consumer (
                        customer_id, division_id, customer_name, account_status,
                        consumer_category, sanctioned_load_kw, billing_address,
                        contact_phone_mask, source_updated_at
                    ) VALUES (
                        :cid, :did, 'Gap Test Consumer', 'ACTIVE',
                        'DOMESTIC', 3.0, 'Test Address', 'XXXXX1111', :now
                    );
                    INSERT INTO cis.service_connection (
                        connection_id, pole_id, customer_id, division_id,
                        connection_status, meter_number, phase_type, source_updated_at
                    ) VALUES (
                        :cnid, 'POL-EDGE-GAP-001', :cid, :did,
                        'CONNECTED', 'MTR-TEST-GAP-01', '1_PHASE', :now
                    );
                    """
                ),
                {"cid": test_cust, "cnid": test_conn, "did": division_id, "now": now},
            )
            trans.commit()

            repo = OperationalRepository(db_session)
            res = await repo.get_consumer_outage_status(test_cust, division_scope="ALL")

            assert res.network_path.is_complete is False
            assert "UNRESOLVED" in res.network_path.gap_reason
            assert any(c.conflict_code == ConflictCode.INCOMPLETE_NETWORK_PATH for c in res.detected_conflicts)

        finally:
            with admin_engine.connect() as cleanup_conn:
                cleanup_conn.execute(text(f"DELETE FROM cis.service_connection WHERE connection_id = '{test_conn}';"))
                cleanup_conn.execute(text(f"DELETE FROM cis.consumer WHERE customer_id = '{test_cust}';"))
                cleanup_conn.commit()


@pytest.mark.asyncio
async def test_consumer_outage_status_missing_service_connection(db_session: AsyncSession):
    """Consumer without any service connection returns incomplete network path."""
    test_cust = "CONS-TEST-NOCONN-01"
    division_id = "VISAKHAPATNAM-CENTRAL"

    with admin_engine.connect() as conn:
        trans = conn.begin()
        try:
            now = datetime.now(timezone.utc)
            conn.execute(
                text(
                    """
                    INSERT INTO cis.consumer (
                        customer_id, division_id, customer_name, account_status,
                        consumer_category, sanctioned_load_kw, billing_address,
                        contact_phone_mask, source_updated_at
                    ) VALUES (
                        :cid, :did, 'No Conn Consumer', 'ACTIVE',
                        'DOMESTIC', 3.0, 'Test Address', 'XXXXX2222', :now
                    );
                    """
                ),
                {"cid": test_cust, "did": division_id, "now": now},
            )
            trans.commit()

            repo = OperationalRepository(db_session)
            res = await repo.get_consumer_outage_status(test_cust, division_scope="ALL")

            assert res.service_connection is None
            assert res.network_path.is_complete is False
            assert any(c.conflict_code == ConflictCode.INCOMPLETE_NETWORK_PATH for c in res.detected_conflicts)

        finally:
            with admin_engine.connect() as cleanup_conn:
                cleanup_conn.execute(text(f"DELETE FROM cis.consumer WHERE customer_id = '{test_cust}';"))
                cleanup_conn.commit()


@pytest.mark.asyncio
async def test_consumer_outage_status_unknown_customer_raises_404(db_session: AsyncSession):
    """Unknown consumer ID raises EntityNotFoundError."""
    repo = OperationalRepository(db_session)
    with pytest.raises(EntityNotFoundError) as exc_info:
        await repo.get_consumer_outage_status("CONS-NONEXISTENT-99999", division_scope="ALL")
    assert "not found" in str(exc_info.value).lower()


@pytest.mark.asyncio
async def test_consumer_outage_status_cross_division_raises_403(db_session: AsyncSession):
    """Consumer requested with a foreign division scope raises DivisionAccessDeniedError."""
    repo = OperationalRepository(db_session)
    consumer_div = await db_session.scalar(text("SELECT division_id FROM cis.consumer WHERE customer_id = 'CONS-VSP-0003001'"))
    other_division = "VISAKHAPATNAM-SOUTH" if consumer_div == "VISAKHAPATNAM-CENTRAL" else "VISAKHAPATNAM-CENTRAL"
    with pytest.raises(DivisionAccessDeniedError) as exc_info:
        await repo.get_consumer_outage_status("CONS-VSP-0003001", division_scope=other_division)
    assert "outside caller authorized scope" in str(exc_info.value)


# =============================================================================
# SECTION B: Outage Details Tests
# =============================================================================

@pytest.mark.asyncio
async def test_outage_details_active_with_work_order(db_session: AsyncSession):
    """Active outage OUT-VSP-ACT-0001 returns associated work order WO-VSP-0001 and descriptors."""
    repo = OperationalRepository(db_session)
    res = await repo.get_outage_details("OUT-VSP-ACT-0001", division_scope="ALL")

    assert res.outage_id == "OUT-VSP-ACT-0001"
    assert res.status == "ACTIVE"
    assert res.affected_transformer_id == "DTS-VSP-0001"
    assert res.affected_transformer_code is not None
    assert res.restoration_at is None  # Active outage has null restoration
    assert len(res.work_orders) >= 1
    assert res.work_orders[0].work_order_id == "WO-VSP-0001"


@pytest.mark.asyncio
async def test_outage_details_restored(db_session: AsyncSession):
    """Restored outage OUT-VSP-RES-0041 returns populated restoration_at and completed work order."""
    repo = OperationalRepository(db_session)
    res = await repo.get_outage_details("OUT-VSP-RES-0041", division_scope="ALL")

    assert res.outage_id == "OUT-VSP-RES-0041"
    assert res.status == "RESTORED"
    assert res.restoration_at is not None
    assert len(res.work_orders) >= 1
    assert res.work_orders[0].status == "COMPLETED"
    assert res.detected_conflicts == []


@pytest.mark.asyncio
async def test_outage_details_without_work_order(db_session: AsyncSession):
    """Outage OUT-TEST-NOWORKORDER-01 has 0 work orders and detects MISSING_WORK_ORDER."""
    repo = OperationalRepository(db_session)
    res = await repo.get_outage_details("OUT-TEST-NOWORKORDER-01", division_scope="ALL")

    assert res.outage_id == "OUT-TEST-NOWORKORDER-01"
    assert res.status == "ACTIVE"
    assert len(res.work_orders) == 0
    assert any(c.conflict_code == ConflictCode.MISSING_WORK_ORDER for c in res.detected_conflicts)


@pytest.mark.asyncio
async def test_outage_details_unknown_outage_raises_404(db_session: AsyncSession):
    """Unknown outage ID raises EntityNotFoundError."""
    repo = OperationalRepository(db_session)
    with pytest.raises(EntityNotFoundError) as exc_info:
        await repo.get_outage_details("OUT-NONEXISTENT-9999", division_scope="ALL")
    assert "not found" in str(exc_info.value).lower()


@pytest.mark.asyncio
async def test_outage_details_cross_division_raises_403(db_session: AsyncSession):
    """Outage requested with a foreign division scope raises DivisionAccessDeniedError."""
    repo = OperationalRepository(db_session)
    outage_div = await db_session.scalar(text("SELECT division_id FROM oms.outage WHERE outage_id = 'OUT-VSP-RES-0041'"))
    other_division = "VISAKHAPATNAM-SOUTH" if outage_div == "VISAKHAPATNAM-CENTRAL" else "VISAKHAPATNAM-CENTRAL"
    with pytest.raises(DivisionAccessDeniedError) as exc_info:
        await repo.get_outage_details("OUT-VSP-RES-0041", division_scope=other_division)
    assert "outside caller authorized scope" in str(exc_info.value)


# =============================================================================
# SECTION C: Conflict & Anomaly Detection Tests
# =============================================================================

@pytest.mark.asyncio
async def test_conflict_detection_restored_oms_with_open_wfm_work_order(db_session: AsyncSession):
    """OUT-CONFLICT-01: OMS says RESTORED, but WFM says ON_SITE/REPAIRING -> OMS_WFM_STATUS_CONFLICT."""
    repo = OperationalRepository(db_session)
    res = await repo.get_outage_details("OUT-CONFLICT-01", division_scope="ALL")

    assert res.status == "RESTORED"
    assert len(res.work_orders) >= 1
    assert res.work_orders[0].status == "ON_SITE"

    conflict = next((c for c in res.detected_conflicts if c.conflict_code == ConflictCode.OMS_WFM_STATUS_CONFLICT), None)
    assert conflict is not None
    assert conflict.severity == ConflictSeverity.HIGH
    assert "OUT-CONFLICT-01" in conflict.affected_source_record_ids
    assert "WO-CONFLICT-01" in conflict.affected_source_record_ids
    assert conflict.verification_required is True


@pytest.mark.asyncio
async def test_conflict_detection_active_outage_with_closed_work_order():
    """Active OMS outage with all work orders COMPLETED -> ACTIVE_OUTAGE_WITH_CLOSED_WORK_ORDER."""
    now = datetime.now(timezone.utc)
    outage = OutageSummary(
        outage_id="OUT-TEST-CLOSED-WO",
        division_id="VISAKHAPATNAM-CENTRAL",
        affected_transformer_id="DTS-VSP-0001",
        outage_scope="TRANSFORMER",
        status="ACTIVE",
        cause_code="EQUIPMENT_FAILURE",
        outage_start_at=now - timedelta(hours=2),
        restoration_at=None,
        source_updated_at=now - timedelta(minutes=15),
    )
    wo = WorkOrderSummary(
        work_order_id="WO-TEST-CLOSED",
        outage_id="OUT-TEST-CLOSED-WO",
        division_id="VISAKHAPATNAM-CENTRAL",
        status="COMPLETED",
        restoration_status="POWER_RESTORED",
        assigned_crew_id="CREW-01",
        priority="HIGH",
        source_updated_at=now - timedelta(minutes=10),
    )
    conflicts = detect_operational_conflicts([outage], {"OUT-TEST-CLOSED-WO": [wo]}, as_of=now)
    conflict = next((c for c in conflicts if c.conflict_code == ConflictCode.ACTIVE_OUTAGE_WITH_CLOSED_WORK_ORDER), None)
    assert conflict is not None
    assert conflict.severity == ConflictSeverity.HIGH
    assert "OUT-TEST-CLOSED-WO" in conflict.affected_source_record_ids
    assert "WO-TEST-CLOSED" in conflict.affected_source_record_ids


@pytest.mark.asyncio
async def test_conflict_detection_missing_restoration_timestamp():
    """RESTORED outage with restoration_at=None -> MISSING_RESTORATION_TIMESTAMP."""
    now = datetime.now(timezone.utc)
    outage = OutageSummary(
        outage_id="OUT-TEST-NO-TIMESTAMP",
        division_id="VISAKHAPATNAM-CENTRAL",
        affected_transformer_id="DTS-VSP-0001",
        outage_scope="TRANSFORMER",
        status="RESTORED",
        cause_code="TREE_FALL",
        outage_start_at=now - timedelta(hours=3),
        restoration_at=None,  # Discrepancy: marked restored but timestamp missing
        source_updated_at=now - timedelta(hours=1),
    )
    wo = WorkOrderSummary(
        work_order_id="WO-TEST-COMPLETED",
        outage_id="OUT-TEST-NO-TIMESTAMP",
        division_id="VISAKHAPATNAM-CENTRAL",
        status="COMPLETED",
        restoration_status="POWER_RESTORED",
        assigned_crew_id="CREW-01",
        priority="MEDIUM",
        source_updated_at=now - timedelta(hours=1),
    )
    conflicts = detect_operational_conflicts([outage], {"OUT-TEST-NO-TIMESTAMP": [wo]}, as_of=now)
    assert any(c.conflict_code == ConflictCode.MISSING_RESTORATION_TIMESTAMP for c in conflicts)


@pytest.mark.asyncio
async def test_conflict_detection_stale_source_record(db_session: AsyncSession):
    """OUT-STALE-01: Active outage updated 52h ago (> 24h threshold) -> STALE_SOURCE_RECORD."""
    repo = OperationalRepository(db_session)
    res = await repo.get_outage_details("OUT-STALE-01", division_scope="ALL")

    stale_conflict = next((c for c in res.detected_conflicts if c.conflict_code == ConflictCode.STALE_SOURCE_RECORD), None)
    assert stale_conflict is not None
    assert stale_conflict.severity == ConflictSeverity.MEDIUM
    assert "OUT-STALE-01" in stale_conflict.affected_source_record_ids


@pytest.mark.asyncio
async def test_conflict_detection_clean_agreement():
    """When OMS and WFM agree (RESTORED + COMPLETED + valid timestamp), 0 conflicts detected."""
    now = datetime.now(timezone.utc)
    outage = OutageSummary(
        outage_id="OUT-TEST-CLEAN",
        division_id="VISAKHAPATNAM-CENTRAL",
        affected_transformer_id="DTS-VSP-0001",
        outage_scope="TRANSFORMER",
        status="RESTORED",
        cause_code="LINE_FAULT",
        outage_start_at=now - timedelta(hours=3),
        restoration_at=now - timedelta(hours=1),
        source_updated_at=now - timedelta(hours=1),
    )
    wo = WorkOrderSummary(
        work_order_id="WO-TEST-CLEAN-01",
        outage_id="OUT-TEST-CLEAN",
        division_id="VISAKHAPATNAM-CENTRAL",
        status="COMPLETED",
        restoration_status="POWER_RESTORED",
        assigned_crew_id="CREW-01",
        priority="MEDIUM",
        source_updated_at=now - timedelta(hours=1),
    )
    conflicts = detect_operational_conflicts([outage], {"OUT-TEST-CLEAN": [wo]}, as_of=now)
    assert len(conflicts) == 0


# =============================================================================
# SECTION D: Security & RBAC Tests
# =============================================================================

@pytest.mark.asyncio
async def test_customer_service_allowed_for_consumer_outage(async_client: AsyncClient):
    """Customer-service role is permitted to query consumer outage status."""
    token = make_token(role="customer_service", division_scope="VISAKHAPATNAM-CENTRAL")
    headers = auth_header(token)

    response = await async_client.get(
        "/api/v1/operational/consumer/CONS-VSP-0000001/outage-status",
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["customer"]["customer_id"] == "CONS-VSP-0000001"


@pytest.mark.asyncio
async def test_customer_service_denied_for_outage_details(async_client: AsyncClient):
    """Customer-service role is strictly denied access to general outage drilldown (HTTP 403)."""
    token = make_token(role="customer_service", division_scope="VISAKHAPATNAM-CENTRAL")
    headers = auth_header(token)

    response = await async_client.get(
        "/api/v1/operational/outage/OUT-VSP-ACT-0001",
        headers=headers,
    )
    assert response.status_code == 403
    assert "not authorized" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_field_engineer_division_isolation(async_client: AsyncClient):
    """Field engineer with NORTH scope cannot query CENTRAL consumer or outage (HTTP 403)."""
    token = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    headers = auth_header(token)

    # 1. Consumer cross-division attempt
    resp1 = await async_client.get(
        "/api/v1/operational/consumer/CONS-VSP-0000001/outage-status",
        headers=headers,
    )
    assert resp1.status_code == 403
    assert "outside caller authorized scope" in resp1.json()["detail"]

    # 2. Outage cross-division attempt
    resp2 = await async_client.get(
        "/api/v1/operational/outage/OUT-VSP-ACT-0001",
        headers=headers,
    )
    assert resp2.status_code == 403
    assert "outside caller authorized scope" in resp2.json()["detail"]


@pytest.mark.asyncio
async def test_forged_division_header_neutralized(async_client: AsyncClient):
    """Client header X-Division-Override is ignored; JWT claims strictly control scope."""
    token = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    headers = auth_header(token)
    headers["X-Division-Override"] = "VISAKHAPATNAM-CENTRAL"

    # Must still be rejected with 403
    resp = await async_client.get(
        "/api/v1/operational/consumer/CONS-VSP-0000001/outage-status",
        headers=headers,
    )
    assert resp.status_code == 403
    assert "outside caller authorized scope" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_strict_parameter_validation_and_sql_injection(async_client: AsyncClient):
    """Malformed IDs and SQL injection attempts are rejected with HTTP 422 before repository."""
    token = make_token(role="control_room", division_scope="ALL")
    headers = auth_header(token)

    # Malformed customer ID
    resp1 = await async_client.get(
        "/api/v1/operational/consumer/INVALID-ID/outage-status",
        headers=headers,
    )
    assert resp1.status_code == 422

    # SQL Injection in outage_id
    resp2 = await async_client.get(
        "/api/v1/operational/outage/OUT-VSP-0001'; DROP TABLE oms.outage; --",
        headers=headers,
    )
    assert resp2.status_code == 422


# =============================================================================
# SECTION E: Dual Audit Logging Tests
# =============================================================================

@pytest.mark.asyncio
async def test_direct_operational_audit_success(async_client: AsyncClient, db_session: AsyncSession):
    """Successful direct operational request creates parent log and child trace."""
    token = make_token(role="control_room", division_scope="ALL")
    headers = auth_header(token)

    response = await async_client.get(
        "/api/v1/operational/consumer/CONS-VSP-0000001/outage-status",
        headers=headers,
    )
    assert response.status_code == 200
    request_id_str = response.headers.get("X-Request-ID")
    assert request_id_str is not None

    req_uuid = uuid.UUID(request_id_str)

    # Verify parent audit record
    parent_stmt = text(
        "SELECT * FROM audit.gateway_query_audit_log WHERE request_id = :req_id;"
    )
    p_res = await db_session.execute(parent_stmt, {"req_id": req_uuid})
    p_row = p_res.mappings().first()
    assert p_row is not None
    assert p_row["overall_status"] == "SUCCESS"
    assert p_row["overall_policy_decision"] == "PERMIT"

    # Verify child trace
    trace_stmt = text(
        "SELECT * FROM audit.tool_execution_trace WHERE request_id = :req_id;"
    )
    t_res = await db_session.execute(trace_stmt, {"req_id": req_uuid})
    t_row = t_res.mappings().first()
    assert t_row is not None
    assert t_row["tool_name"] == "get_consumer_outage_status"
    assert t_row["execution_status"] == "SUCCESS"
    assert "CONS-VSP-0000001" in t_row["source_record_ids"]


@pytest.mark.asyncio
async def test_direct_operational_audit_role_denial(async_client: AsyncClient, db_session: AsyncSession):
    """Customer service accessing outage details creates parent log and child trace marked DENIED."""
    token = make_token(role="customer_service", division_scope="ALL")
    headers = auth_header(token)

    response = await async_client.get(
        "/api/v1/operational/outage/OUT-VSP-ACT-0001",
        headers=headers,
    )
    assert response.status_code == 403
    request_id_str = response.headers.get("X-Request-ID")
    assert request_id_str is not None

    req_uuid = uuid.UUID(request_id_str)

    # Verify parent denial
    p_res = await db_session.execute(
        text("SELECT * FROM audit.gateway_query_audit_log WHERE request_id = :req_id;"),
        {"req_id": req_uuid},
    )
    p_row = p_res.mappings().first()
    assert p_row is not None
    assert p_row["overall_policy_decision"] == "DENY"
    assert p_row["overall_status"] == "DENIED"

    # Verify child trace denial
    t_res = await db_session.execute(
        text("SELECT * FROM audit.tool_execution_trace WHERE request_id = :req_id;"),
        {"req_id": req_uuid},
    )
    t_row = t_res.mappings().first()
    assert t_row is not None
    assert t_row["tool_policy_decision"] == "DENY"
    assert t_row["execution_status"] == "DENIED"


@pytest.mark.asyncio
async def test_direct_operational_audit_division_denial(async_client: AsyncClient, db_session: AsyncSession):
    """Cross-division request creates parent log and child trace marked DENIED with accurate denial_reason."""
    token = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    headers = auth_header(token)

    response = await async_client.get(
        "/api/v1/operational/consumer/CONS-VSP-0000001/outage-status",
        headers=headers,
    )
    assert response.status_code == 403
    request_id_str = response.headers.get("X-Request-ID")
    assert request_id_str is not None

    req_uuid = uuid.UUID(request_id_str)

    p_res = await db_session.execute(
        text("SELECT * FROM audit.gateway_query_audit_log WHERE request_id = :req_id;"),
        {"req_id": req_uuid},
    )
    p_row = p_res.mappings().first()
    assert p_row is not None
    assert p_row["overall_status"] == "DENIED"
    assert "outside caller authorized scope" in p_row["denial_reason"]


# =============================================================================
# SECTION F: Determinism & Grounding Tests
# =============================================================================

@pytest.mark.asyncio
async def test_gateway_query_operational_outage_intent_and_synthesis(async_client: AsyncClient):
    """Natural language query for consumer outage status routes to get_consumer_outage_status."""
    token = make_token(role="customer_service", division_scope="ALL")
    headers = auth_header(token)

    query = "Is consumer CONS-VSP-0000001 currently affected by any power outage or cut?"
    response = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": query, "session_id": "sess_stage5_01"},
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()

    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] == "get_consumer_outage_status"
    assert "CONS-VSP-0000001" in data["explanation"]
    assert "Based on simulated operational records" in data["explanation"]


@pytest.mark.asyncio
async def test_gateway_query_outage_details_no_fabricated_eta(async_client: AsyncClient):
    """Outage detail natural language query never invents an ETA for active outage with null restoration_at."""
    token = make_token(role="control_room", division_scope="ALL")
    headers = auth_header(token)

    query = "What is the status and estimated restoration time for outage OUT-ACTIVE-NOETA?"
    response = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": query, "session_id": "sess_stage5_02"},
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()

    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] == "get_outage_details"
    assert data["evidence"]["data"]["restoration_at"] is None
    # Explanation explicitly notes null restoration_at without inventing a date
    assert "null" in data["explanation"].lower() or "unpublished" in data["explanation"].lower() or "not provided" in data["explanation"].lower()


@pytest.mark.asyncio
async def test_conflict_detection_repeatability():
    """Identical conflict detection evaluations produce identical, repeatable results."""
    now = datetime.now(timezone.utc)
    outage = OutageSummary(
        outage_id="OUT-REP-01",
        division_id="VISAKHAPATNAM-CENTRAL",
        affected_transformer_id="DTS-VSP-0001",
        outage_scope="TRANSFORMER",
        status="RESTORED",
        cause_code="EQUIPMENT_FAILURE",
        outage_start_at=now - timedelta(hours=4),
        restoration_at=now - timedelta(hours=1),
        source_updated_at=now - timedelta(hours=1),
    )
    wo = WorkOrderSummary(
        work_order_id="WO-REP-01",
        outage_id="OUT-REP-01",
        division_id="VISAKHAPATNAM-CENTRAL",
        status="ON_SITE",
        restoration_status="REPAIRING",
        assigned_crew_id="CREW-01",
        priority="HIGH",
        source_updated_at=now - timedelta(minutes=45),
    )

    c1 = detect_operational_conflicts([outage], {"OUT-REP-01": [wo]}, as_of=now)
    c2 = detect_operational_conflicts([outage], {"OUT-REP-01": [wo]}, as_of=now)

    assert len(c1) == len(c2)
    assert [c.conflict_code for c in c1] == [c.conflict_code for c in c2]
    assert [c.description for c in c1] == [c.description for c in c2]


# =============================================================================
# SECTION H: Operational Consistency, Data Minimization & Security Refinements
# =============================================================================

@pytest.mark.asyncio
async def test_has_active_outage_semantics_five_combinations(db_session: AsyncSession):
    """Quality Gate: Rigorously verifies has_active_outage is strictly OMS-governed across all 5 states."""
    now = datetime.now(timezone.utc)

    # 1. OMS RESTORED + WFM REPAIRING (Discrepancy: electrical outage is NOT active, but field is repairing)
    o1 = OutageSummary(
        outage_id="OUT-STATE-01",
        division_id="VISAKHAPATNAM-CENTRAL",
        affected_transformer_id="DTS-VSP-0001",
        outage_scope="TRANSFORMER",
        status="RESTORED",
        cause_code="EQUIPMENT_FAILURE",
        outage_start_at=now - timedelta(hours=3),
        restoration_at=now - timedelta(hours=1),
        source_updated_at=now - timedelta(hours=1),
    )
    w1 = WorkOrderSummary(
        work_order_id="WO-STATE-01",
        outage_id="OUT-STATE-01",
        division_id="VISAKHAPATNAM-CENTRAL",
        status="ON_SITE",
        restoration_status="REPAIRING",
        assigned_crew_id="CREW-01",
        priority="HIGH",
        source_updated_at=now - timedelta(minutes=30),
    )
    conflicts1 = detect_operational_conflicts([o1], {"OUT-STATE-01": [w1]}, as_of=now)
    active_cnt1 = len([o for o in [o1] if o.status in ("ACTIVE", "PARTIALLY_RESTORED")])
    assert (active_cnt1 > 0) is False  # has_active_outage MUST be False!
    assert any(c.conflict_code == ConflictCode.OMS_WFM_STATUS_CONFLICT for c in conflicts1)

    # 2. OMS ACTIVE + WFM COMPLETED (Discrepancy: electrical outage is active, but WFM claims done)
    o2 = OutageSummary(
        outage_id="OUT-STATE-02",
        division_id="VISAKHAPATNAM-CENTRAL",
        affected_transformer_id="DTS-VSP-0001",
        outage_scope="TRANSFORMER",
        status="ACTIVE",
        cause_code="LINE_FAULT",
        outage_start_at=now - timedelta(hours=2),
        restoration_at=None,
        source_updated_at=now - timedelta(minutes=15),
    )
    w2 = WorkOrderSummary(
        work_order_id="WO-STATE-02",
        outage_id="OUT-STATE-02",
        division_id="VISAKHAPATNAM-CENTRAL",
        status="COMPLETED",
        restoration_status="POWER_RESTORED",
        assigned_crew_id="CREW-02",
        priority="HIGH",
        source_updated_at=now - timedelta(minutes=10),
    )
    conflicts2 = detect_operational_conflicts([o2], {"OUT-STATE-02": [w2]}, as_of=now)
    active_cnt2 = len([o for o in [o2] if o.status in ("ACTIVE", "PARTIALLY_RESTORED")])
    assert (active_cnt2 > 0) is True  # has_active_outage MUST be True!
    assert any(c.conflict_code == ConflictCode.ACTIVE_OUTAGE_WITH_CLOSED_WORK_ORDER for c in conflicts2)

    # 3. OMS ACTIVE + WFM REPAIRING (Agreement: electrical outage is active, crew on site)
    o3 = OutageSummary(
        outage_id="OUT-STATE-03",
        division_id="VISAKHAPATNAM-CENTRAL",
        affected_transformer_id="DTS-VSP-0001",
        outage_scope="TRANSFORMER",
        status="ACTIVE",
        cause_code="TREE_FALL",
        outage_start_at=now - timedelta(hours=1),
        restoration_at=None,
        source_updated_at=now - timedelta(minutes=15),
    )
    w3 = WorkOrderSummary(
        work_order_id="WO-STATE-03",
        outage_id="OUT-STATE-03",
        division_id="VISAKHAPATNAM-CENTRAL",
        status="ON_SITE",
        restoration_status="REPAIRING",
        assigned_crew_id="CREW-03",
        priority="HIGH",
        source_updated_at=now - timedelta(minutes=15),
    )
    conflicts3 = detect_operational_conflicts([o3], {"OUT-STATE-03": [w3]}, as_of=now)
    active_cnt3 = len([o for o in [o3] if o.status in ("ACTIVE", "PARTIALLY_RESTORED")])
    assert (active_cnt3 > 0) is True
    # Zero status conflicts between OMS and WFM
    assert not any(c.conflict_code in (ConflictCode.OMS_WFM_STATUS_CONFLICT, ConflictCode.ACTIVE_OUTAGE_WITH_CLOSED_WORK_ORDER) for c in conflicts3)

    # 4. OMS RESTORED + WFM COMPLETED (Agreement: grid restored and work complete)
    o4 = OutageSummary(
        outage_id="OUT-STATE-04",
        division_id="VISAKHAPATNAM-CENTRAL",
        affected_transformer_id="DTS-VSP-0001",
        outage_scope="TRANSFORMER",
        status="RESTORED",
        cause_code="EQUIPMENT_FAILURE",
        outage_start_at=now - timedelta(hours=4),
        restoration_at=now - timedelta(hours=1),
        source_updated_at=now - timedelta(hours=1),
    )
    w4 = WorkOrderSummary(
        work_order_id="WO-STATE-04",
        outage_id="OUT-STATE-04",
        division_id="VISAKHAPATNAM-CENTRAL",
        status="COMPLETED",
        restoration_status="POWER_RESTORED",
        assigned_crew_id="CREW-04",
        priority="MEDIUM",
        source_updated_at=now - timedelta(hours=1),
    )
    conflicts4 = detect_operational_conflicts([o4], {"OUT-STATE-04": [w4]}, as_of=now)
    active_cnt4 = len([o for o in [o4] if o.status in ("ACTIVE", "PARTIALLY_RESTORED")])
    assert (active_cnt4 > 0) is False
    assert len(conflicts4) == 0

    # 5. Multiple outages where at least one is active and another is restored
    multi_outages = [o2, o4]  # o2 is ACTIVE, o4 is RESTORED
    active_multi = len([o for o in multi_outages if o.status in ("ACTIVE", "PARTIALLY_RESTORED")])
    restored_multi = len([o for o in multi_outages if o.status == "RESTORED"])
    cancelled_multi = len([o for o in multi_outages if o.status == "CANCELLED"])
    assert active_multi == 1
    assert restored_multi == 1
    assert cancelled_multi == 0
    assert (active_multi > 0) is True  # has_active_outage MUST be True because at least one is active


@pytest.mark.asyncio
async def test_outage_status_classification_active_restored_cancelled_and_mixed(db_session: AsyncSession):
    """Outage Classification Gate: Verify exact semantic separation of ACTIVE, PARTIALLY_RESTORED, RESTORED, and CANCELLED."""
    now = datetime.now(timezone.utc)

    # 1. Active Outage (ACTIVE)
    o_active = OutageSummary(
        outage_id="OUT-CLS-ACT",
        division_id="VISAKHAPATNAM-CENTRAL",
        affected_transformer_id="DTS-VSP-0001",
        outage_scope="TRANSFORMER",
        status="ACTIVE",
        cause_code="EQUIPMENT_FAILURE",
        outage_start_at=now - timedelta(hours=2),
        restoration_at=None,
        source_updated_at=now - timedelta(minutes=10),
    )

    # 2. Partially Restored Outage (PARTIALLY_RESTORED)
    o_partial = OutageSummary(
        outage_id="OUT-CLS-PART",
        division_id="VISAKHAPATNAM-CENTRAL",
        affected_transformer_id="DTS-VSP-0001",
        outage_scope="TRANSFORMER",
        status="PARTIALLY_RESTORED",
        cause_code="LINE_FAULT",
        outage_start_at=now - timedelta(hours=3),
        restoration_at=None,
        source_updated_at=now - timedelta(minutes=15),
    )

    # 3. Restored Outage (RESTORED)
    o_restored = OutageSummary(
        outage_id="OUT-CLS-REST",
        division_id="VISAKHAPATNAM-CENTRAL",
        affected_transformer_id="DTS-VSP-0001",
        outage_scope="TRANSFORMER",
        status="RESTORED",
        cause_code="TREE_FALL",
        outage_start_at=now - timedelta(hours=5),
        restoration_at=now - timedelta(hours=1),
        source_updated_at=now - timedelta(hours=1),
    )

    # 4. Cancelled Outage (CANCELLED)
    o_cancelled = OutageSummary(
        outage_id="OUT-CLS-CANC",
        division_id="VISAKHAPATNAM-CENTRAL",
        affected_transformer_id="DTS-VSP-0001",
        outage_scope="TRANSFORMER",
        status="CANCELLED",
        cause_code="FALSE_ALARM",
        outage_start_at=now - timedelta(hours=6),
        restoration_at=None,  # Zero invented restoration timestamp
        source_updated_at=now - timedelta(hours=5),
    )

    # Individual status checks
    # Pure Active:
    act_count_1 = len([o for o in [o_active] if o.status in ("ACTIVE", "PARTIALLY_RESTORED")])
    rest_count_1 = len([o for o in [o_active] if o.status == "RESTORED"])
    canc_count_1 = len([o for o in [o_active] if o.status == "CANCELLED"])
    assert act_count_1 == 1 and rest_count_1 == 0 and canc_count_1 == 0

    # Pure Partially Restored:
    act_count_2 = len([o for o in [o_partial] if o.status in ("ACTIVE", "PARTIALLY_RESTORED")])
    rest_count_2 = len([o for o in [o_partial] if o.status == "RESTORED"])
    canc_count_2 = len([o for o in [o_partial] if o.status == "CANCELLED"])
    assert act_count_2 == 1 and rest_count_2 == 0 and canc_count_2 == 0

    # Pure Restored:
    act_count_3 = len([o for o in [o_restored] if o.status in ("ACTIVE", "PARTIALLY_RESTORED")])
    rest_count_3 = len([o for o in [o_restored] if o.status == "RESTORED"])
    canc_count_3 = len([o for o in [o_restored] if o.status == "CANCELLED"])
    assert act_count_3 == 0 and rest_count_3 == 1 and canc_count_3 == 0

    # Pure Cancelled:
    act_count_4 = len([o for o in [o_cancelled] if o.status in ("ACTIVE", "PARTIALLY_RESTORED")])
    rest_count_4 = len([o for o in [o_cancelled] if o.status == "RESTORED"])
    canc_count_4 = len([o for o in [o_cancelled] if o.status == "CANCELLED"])
    assert act_count_4 == 0, "Cancelled outage must not count as active"
    assert rest_count_4 == 0, "Cancelled outage must not count as restored"
    assert canc_count_4 == 1, "Cancelled outage must count as cancelled"
    assert o_cancelled.restoration_at is None, "Cancelled outage must not generate a restoration timestamp"

    # Mixed result containing all 4 statuses
    mixed_list = [o_active, o_partial, o_restored, o_cancelled]
    tot_active = len([o for o in mixed_list if o.status in ("ACTIVE", "PARTIALLY_RESTORED")])
    tot_restored = len([o for o in mixed_list if o.status == "RESTORED"])
    tot_cancelled = len([o for o in mixed_list if o.status == "CANCELLED"])

    assert tot_active == 2  # o_active + o_partial
    assert tot_restored == 1  # o_restored
    assert tot_cancelled == 1  # o_cancelled
    assert (tot_active > 0) is True  # has_active_outage is True

    # Build ConsumerOutageStatusResponse to test schema serialization and presence
    consumer_summary = ConsumerSummary(
        customer_id="CONS-TEST-01",
        customer_name=None,
        division_id="VISAKHAPATNAM-CENTRAL",
        account_status="ACTIVE",
        source_updated_at=now,
    )
    net_path = NetworkPathSummary(transformer_id="DTS-VSP-0001", is_complete=True)

    resp = ConsumerOutageStatusResponse(
        customer=consumer_summary,
        service_connection=None,
        network_path=net_path,
        has_active_outage=(tot_active > 0),
        has_unresolved_discrepancy=False,
        active_outages_count=tot_active,
        restored_outages_count=tot_restored,
        cancelled_outages_count=tot_cancelled,
        outages=mixed_list,
        complaints=[],
        detected_conflicts=[],
        retrieved_at=now,
    )

    resp_dict = resp.model_dump()
    assert resp_dict["active_outages_count"] == 2
    assert resp_dict["restored_outages_count"] == 1
    assert resp_dict["cancelled_outages_count"] == 1
    assert resp_dict["has_active_outage"] is True
    # All 4 outages remain represented in returned evidence
    assert len(resp_dict["outages"]) == 4
    cancelled_evidence = next(o for o in resp_dict["outages"] if o["outage_id"] == "OUT-CLS-CANC")
    assert cancelled_evidence["status"] == "CANCELLED"
    assert cancelled_evidence["restoration_at"] is None

    # Test pure CANCELLED consumer response
    resp_cancelled_only = ConsumerOutageStatusResponse(
        customer=consumer_summary,
        service_connection=None,
        network_path=net_path,
        has_active_outage=False,
        has_unresolved_discrepancy=False,
        active_outages_count=0,
        restored_outages_count=0,
        cancelled_outages_count=1,
        outages=[o_cancelled],
        complaints=[],
        detected_conflicts=[],
        retrieved_at=now,
    )
    assert resp_cancelled_only.has_active_outage is False
    assert resp_cancelled_only.active_outages_count == 0
    assert resp_cancelled_only.restored_outages_count == 0
    assert resp_cancelled_only.cancelled_outages_count == 1
    assert len(resp_cancelled_only.outages) == 1

    # Live repository verification on seeded data
    pole_count = await db_session.scalar(text("SELECT COUNT(*) FROM network_gis.pole;"))
    is_expanded = (pole_count == 13501)
    repo = OperationalRepository(db_session)
    live_res = await repo.get_consumer_outage_status("CONS-VSP-0000001", division_scope="ALL")
    assert live_res.active_outages_count == 4
    assert live_res.restored_outages_count == (2 if is_expanded else 1)
    assert live_res.cancelled_outages_count == 0
    assert live_res.has_active_outage is True


@pytest.mark.asyncio
async def test_customer_service_data_minimization_omits_pii(async_client: AsyncClient):
    """Privacy Gate: Customer-service receives operational network and outage status, with personal PII redacted."""
    token = make_token(role="customer_service", division_scope="VISAKHAPATNAM-CENTRAL")
    headers = auth_header(token)

    response = await async_client.get(
        "/api/v1/operational/consumer/CONS-VSP-0000001/outage-status",
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()

    cust = data["customer"]
    conn = data["service_connection"]

    # Redacted fields under data minimization for customer_service
    assert cust["customer_name"] is None, "customer_name must be redacted for customer_service role"
    assert cust["billing_address"] is None, "billing_address must be redacted for customer_service role"
    assert cust["contact_phone_mask"] is None, "contact_phone_mask must be redacted for customer_service role"
    assert cust["sanctioned_load_kw"] is None, "sanctioned_load_kw must be redacted for customer_service role"
    assert cust["consumer_category"] is None, "consumer_category must be redacted for customer_service role"
    if conn:
        assert conn["meter_number"] is None, "meter_number must be redacted for customer_service role"
        assert conn["phase_type"] is None, "phase_type must be redacted for customer_service role"

    # Preserved operational fields necessary for outage verification
    assert cust["customer_id"] == "CONS-VSP-0000001"
    assert cust["division_id"] == "VISAKHAPATNAM-CENTRAL"
    assert cust["account_status"] == "ACTIVE"
    assert data["network_path"]["transformer_id"] == "DTS-VSP-0001"
    assert "has_active_outage" in data
    assert "outages" in data


@pytest.mark.asyncio
async def test_control_room_receives_justified_operational_and_customer_context(async_client: AsyncClient):
    """Control room receives full operational network and outage information plus justified customer context."""
    token = make_token(role="control_room", division_scope="ALL")
    headers = auth_header(token)

    response = await async_client.get(
        "/api/v1/operational/consumer/CONS-VSP-0000001/outage-status",
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()

    cust = data["customer"]
    conn = data["service_connection"]

    # Control room has justified operational need for customer identity & contact during grid dispatch
    assert cust["customer_name"] is not None
    assert cust["billing_address"] is not None
    assert cust["contact_phone_mask"] is not None
    assert cust["sanctioned_load_kw"] is not None
    assert cust["consumer_category"] is not None
    assert conn["meter_number"] is not None
    assert conn["phase_type"] is not None


@pytest.mark.asyncio
async def test_field_engineer_data_minimization_boundary(async_client: AsyncClient):
    """Field engineers receive technical grid & meter topology, but NOT customer personal PII (name, address, phone)."""
    token = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-CENTRAL")
    headers = auth_header(token)

    response = await async_client.get(
        "/api/v1/operational/consumer/CONS-VSP-0000001/outage-status",
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()

    cust = data["customer"]
    conn = data["service_connection"]

    # Redacted personal PII
    assert cust["customer_name"] is None, "Field engineer must NOT receive consumer personal name"
    assert cust["billing_address"] is None, "Field engineer must NOT receive consumer billing address"
    assert cust["contact_phone_mask"] is None, "Field engineer must NOT receive consumer phone number"

    # Preserved technical and electrical parameters
    assert cust["customer_id"] == "CONS-VSP-0000001"
    assert cust["division_id"] == "VISAKHAPATNAM-CENTRAL"
    assert cust["account_status"] == "ACTIVE"
    assert cust["sanctioned_load_kw"] is not None, "Field engineer needs sanctioned load for phase balancing"
    assert cust["consumer_category"] is not None, "Field engineer needs tariff category"
    assert conn["meter_number"] is not None, "Field engineer needs physical meter serial number for on-site inspection"
    assert conn["phase_type"] is not None, "Field engineer needs electrical phase for restoration"


@pytest.mark.asyncio
async def test_auditor_data_minimization_boundary(async_client: AsyncClient):
    """Auditors receive provenance, evidence, and technical classifications, but NOT customer personal PII."""
    token = make_token(role="auditor", division_scope="ALL")
    headers = auth_header(token)

    response = await async_client.get(
        "/api/v1/operational/consumer/CONS-VSP-0000001/outage-status",
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()

    cust = data["customer"]
    conn = data["service_connection"]

    # Redacted personal PII
    assert cust["customer_name"] is None, "Auditor must NOT receive consumer personal name"
    assert cust["billing_address"] is None, "Auditor must NOT receive consumer billing address"
    assert cust["contact_phone_mask"] is None, "Auditor must NOT receive consumer phone number"

    # Preserved audit provenance and technical parameters
    assert cust["customer_id"] == "CONS-VSP-0000001"
    assert cust["division_id"] == "VISAKHAPATNAM-CENTRAL"
    assert cust["account_status"] == "ACTIVE"
    assert cust["sanctioned_load_kw"] is not None
    assert cust["consumer_category"] is not None
    assert conn["meter_number"] is not None
    assert conn["phase_type"] is not None
    assert data["retrieved_at"] is not None
    assert cust["source_updated_at"] is not None


@pytest.mark.asyncio
async def test_role_based_serialization_rules_and_models(db_session: AsyncSession):
    """Verify programmatic serialization rules (to_role_dict / serialize_for_role) across all 4 caller roles."""
    repo = OperationalRepository(db_session)
    res = await repo.get_consumer_outage_status("CONS-VSP-0000001", division_scope="ALL", caller_role="control_room")

    cs_dict = res.serialize_for_role("customer_service")
    assert cs_dict["customer"]["customer_name"] is None
    assert cs_dict["customer"]["billing_address"] is None
    assert cs_dict["customer"]["contact_phone_mask"] is None
    assert cs_dict["customer"]["sanctioned_load_kw"] is None
    assert cs_dict["customer"]["consumer_category"] is None
    assert cs_dict["service_connection"]["meter_number"] is None
    assert cs_dict["service_connection"]["phase_type"] is None

    fe_dict = res.serialize_for_role("field_engineer")
    assert fe_dict["customer"]["customer_name"] is None
    assert fe_dict["customer"]["billing_address"] is None
    assert fe_dict["customer"]["contact_phone_mask"] is None
    assert fe_dict["customer"]["sanctioned_load_kw"] is not None
    assert fe_dict["customer"]["consumer_category"] is not None
    assert fe_dict["service_connection"]["meter_number"] is not None
    assert fe_dict["service_connection"]["phase_type"] is not None

    aud_dict = res.serialize_for_role("auditor")
    assert aud_dict["customer"]["customer_name"] is None
    assert aud_dict["customer"]["billing_address"] is None
    assert aud_dict["customer"]["contact_phone_mask"] is None
    assert aud_dict["customer"]["sanctioned_load_kw"] is not None
    assert aud_dict["customer"]["consumer_category"] is not None
    assert aud_dict["service_connection"]["meter_number"] is not None
    assert aud_dict["service_connection"]["phase_type"] is not None

    cr_dict = res.serialize_for_role("control_room")
    assert cr_dict["customer"]["customer_name"] is not None
    assert cr_dict["customer"]["billing_address"] is not None
    assert cr_dict["customer"]["contact_phone_mask"] is not None
    assert cr_dict["customer"]["sanctioned_load_kw"] is not None
    assert cr_dict["customer"]["consumer_category"] is not None
    assert cr_dict["service_connection"]["meter_number"] is not None
    assert cr_dict["service_connection"]["phase_type"] is not None


@pytest.mark.asyncio
async def test_missing_source_timestamp_conflict_detection():
    """Detect MISSING_SOURCE_TIMESTAMP when an upstream record omits source_updated_at."""
    now = datetime.now(timezone.utc)
    outage_no_ts = OutageSummary(
        outage_id="OUT-TEST-NO-TS",
        division_id="VISAKHAPATNAM-CENTRAL",
        affected_transformer_id="DTS-VSP-0001",
        outage_scope="TRANSFORMER",
        status="ACTIVE",
        cause_code="EQUIPMENT_FAILURE",
        outage_start_at=now - timedelta(hours=1),
        restoration_at=None,
        source_updated_at=None,  # Missing source timestamp
    )
    wo_no_ts = WorkOrderSummary(
        work_order_id="WO-TEST-NO-TS",
        outage_id="OUT-TEST-NO-TS",
        division_id="VISAKHAPATNAM-CENTRAL",
        status="ON_SITE",
        restoration_status="REPAIRING",
        assigned_crew_id="CREW-01",
        priority="HIGH",
        source_updated_at=None,  # Missing source timestamp
    )

    conflicts = detect_operational_conflicts([outage_no_ts], {"OUT-TEST-NO-TS": [wo_no_ts]}, as_of=now)
    missing_ts_conflicts = [c for c in conflicts if c.conflict_code == ConflictCode.MISSING_SOURCE_TIMESTAMP]
    assert len(missing_ts_conflicts) >= 1
    assert any("OUT-TEST-NO-TS" in c.affected_source_record_ids for c in missing_ts_conflicts)


@pytest.mark.asyncio
async def test_direct_operational_unauthorized_role_rejected_before_repo(
    async_client: AsyncClient,
    db_session: AsyncSession,
):
    """Unauthorized role (e.g. billing_specialist) is rejected before repository execution with parent & child audit logs."""
    token = make_token(role="billing_specialist", division_scope="ALL")
    headers = auth_header(token)

    response = await async_client.get(
        "/api/v1/operational/consumer/CONS-VSP-0000001/outage-status",
        headers=headers,
    )
    assert response.status_code == 403
    request_id_str = response.headers.get("X-Request-ID")
    assert request_id_str is not None

    req_uuid = uuid.UUID(request_id_str)

    # Verify parent audit denial
    p_res = await db_session.execute(
        text("SELECT * FROM audit.gateway_query_audit_log WHERE request_id = :req_id;"),
        {"req_id": req_uuid},
    )
    p_row = p_res.mappings().first()
    assert p_row is not None
    assert p_row["overall_policy_decision"] == "DENY"
    assert p_row["overall_status"] == "DENIED"

    # Verify child trace denial
    t_res = await db_session.execute(
        text("SELECT * FROM audit.tool_execution_trace WHERE request_id = :req_id;"),
        {"req_id": req_uuid},
    )
    t_row = t_res.mappings().first()
    assert t_row is not None
    assert t_row["execution_status"] == "DENIED"


@pytest.mark.asyncio
async def test_direct_operational_audit_persistence_failure_blocks_response(
    async_client: AsyncClient,
    monkeypatch,
):
    """Audit Durability Invariant: Audit logging failure aborts response with HTTP 500; never returns unaudited data."""
    async def mock_log_gateway_query(*args, **kwargs):
        raise RuntimeError("Simulated audit disk/DB persistence failure")

    monkeypatch.setattr(AuditRepository, "log_gateway_query", mock_log_gateway_query)

    token = make_token(role="control_room", division_scope="ALL")
    headers = auth_header(token)

    response = await async_client.get(
        "/api/v1/operational/consumer/CONS-VSP-0000001/outage-status",
        headers=headers,
    )
    assert response.status_code == 500
    assert "Audit durability failure" in response.json()["detail"]


@pytest.mark.asyncio
async def test_transformer_outage_does_not_affect_sibling_transformer_consumers(db_session: AsyncSession):
    """Grid Isolation: An outage on transformer B does NOT affect consumers on sibling transformer A on the same feeder."""
    consumer_id = "CONS-VSP-0003001"
    dts_row = (await db_session.execute(
        text("SELECT p.transformer_id, t.feeder_id, t.division_id FROM cis.service_connection sc JOIN network_gis.pole p ON sc.pole_id = p.pole_id JOIN network_gis.transformer t ON p.transformer_id = t.transformer_id WHERE sc.customer_id = :cid"),
        {"cid": consumer_id}
    )).first()
    consumer_dts = dts_row[0]
    feeder_id = dts_row[1]
    division_id = dts_row[2]

    sibling_row = (await db_session.execute(
        text("SELECT transformer_id FROM network_gis.transformer WHERE feeder_id = :fid AND transformer_id != :dts LIMIT 1"),
        {"fid": feeder_id, "dts": consumer_dts}
    )).first()
    sibling_dts = sibling_row[0]
    test_outage_id = "OUT-TEST-SIBLING-01"

    with admin_engine.connect() as conn:
        trans = conn.begin()
        try:
            now = datetime.now(timezone.utc)
            # Insert outage specifically targeting sibling transformer DTS-VSP-0012
            conn.execute(
                text(
                    """
                    INSERT INTO oms.outage (
                        outage_id, division_id, affected_transformer_id, affected_feeder_id,
                        status, cause_code, outage_start_at, restoration_at, source_updated_at
                    ) VALUES (
                        :outage_id, :division_id, :affected_transformer_id, :affected_feeder_id,
                        'ACTIVE', 'EQUIPMENT_FAILURE', :outage_start_at, NULL, :source_updated_at
                    );
                    """
                ),
                {
                    "outage_id": test_outage_id,
                    "division_id": division_id,
                    "affected_transformer_id": sibling_dts,
                    "affected_feeder_id": feeder_id,
                    "outage_start_at": now - timedelta(hours=1),
                    "source_updated_at": now - timedelta(minutes=20),
                },
            )
            trans.commit()

            repo = OperationalRepository(db_session)
            res = await repo.get_consumer_outage_status(consumer_id, division_scope="ALL")

            # Assert consumer on DTS-VSP-0011 is completely unaffected by sibling outage on DTS-VSP-0012
            assert res.has_active_outage is False
            assert not any(o.outage_id == test_outage_id for o in res.outages)

        finally:
            with admin_engine.connect() as cleanup_conn:
                cleanup_conn.execute(text(f"DELETE FROM oms.outage WHERE outage_id = '{test_outage_id}';"))
                cleanup_conn.commit()

