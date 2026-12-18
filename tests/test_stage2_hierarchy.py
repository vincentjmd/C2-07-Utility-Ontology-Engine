"""Stage 2 Automated Test Suite: Deterministic Hierarchy Repositories & Retrieval APIs.

Comprehensive verification:
1. Strict JWT Bearer authentication enforcement (rejection of unauthenticated, invalid, or forged requests).
2. Proof that client-controlled headers (e.g. X-Division-Scope) cannot elevate privileges over verified JWT claims.
3. Validate hierarchy paths against known seeded records (upstream & downstream).
4. Response validation tests covering every supported canonical topology status:
   - CONNECTED
   - GAP_NO_SERVICE_CONNECTION
   - GAP_PENDING_POLE
   - GAP_UNRESOLVED_POLE
   - GAP_MISSING_PARENT (identifying missing 'feeder' or 'substation')
5. Test invalid IDs (HTTP 404 Not Found).
6. Test cross-division access restrictions (HTTP 403 Forbidden).
7. Verify query determinism and parameterized SQL safety (SQL injection resilience).
8. Fixture-agnostic verification supporting both 'test' (3,474 rows) and 'demo' (27,216 rows) scales.
"""

from datetime import datetime, timezone, timedelta
from decimal import Decimal
import jwt
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy import text

from backend.app.config import settings
from backend.app.database import async_session_factory, sync_admin_engine
from backend.app.main import app
from backend.app.repositories.network_repository import (
    NetworkRepository,
    EntityNotFoundError,
    DivisionAccessDeniedError,
)
from backend.app.schemas.hierarchy import (
    TopologyStatus,
    ConsumerUpstreamHierarchyResponse,
    FeederDownstreamTreeResponse,
    SubstationDownstreamTreeResponse,
    TransformerHierarchyResponse,
    PoleConnectedConsumersResponse,
)


@pytest_asyncio.fixture
async def async_session():
    """Yields an async database session bound to gateway_app_role."""
    async with async_session_factory() as session:
        yield session


@pytest_asyncio.fixture
async def dataset_profile(async_session):
    """Detect whether connected to legacy staging (2,401 poles) or expanded (13,501 poles)."""
    pole_count = await async_session.scalar(text("SELECT count(*) FROM network_gis.pole;"))
    if pole_count == 13501:
        return "expanded"
    elif pole_count == 2401:
        return "staging"
    return "unit"


@pytest_asyncio.fixture
async def async_client():
    """Yields an HTTP client connected to the FastAPI app."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


def create_test_token(division_scope: str = "ALL", role: str = "DISPATCHER") -> str:
    """Helper to create cryptographically signed JWT tokens with dynamic iat/exp."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": "test_operator_01",
        "iss": "utility_ontology_gateway",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=1)).timestamp()),
        "role": role,
        "division_scope": division_scope,
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def auth_header(division_scope: str = "ALL") -> dict:
    """Generate Authorization header dictionary with valid signed Bearer token."""
    return {"Authorization": f"Bearer {create_test_token(division_scope=division_scope)}"}


# =============================================================================
# 1. Authentication & Security Boundaries (Verified JWT vs Client Headers)
# =============================================================================

@pytest.mark.asyncio
async def test_unauthenticated_request_rejected(async_client):
    """Requests lacking Authorization Bearer token must be rejected with HTTP 401."""
    response = await async_client.get("/api/v1/network/consumer/CONS-VSP-0000001/hierarchy")
    assert response.status_code == 401
    assert "authentication required" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_invalid_token_rejected(async_client):
    """Requests with malformed or fake JWT tokens must be rejected with HTTP 401."""
    headers = {"Authorization": "Bearer invalid.signature.token"}
    response = await async_client.get("/api/v1/network/consumer/CONS-VSP-0000001/hierarchy", headers=headers)
    assert response.status_code == 401
    assert "invalid or expired" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_token_missing_division_scope_rejected(async_client):
    """Tokens signed with secret but lacking 'division_scope' claim are rejected with HTTP 403."""
    now = datetime.now(timezone.utc)
    payload_no_scope = {
        "sub": "user_without_scope",
        "iss": "utility_ontology_gateway",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=1)).timestamp()),
        "role": "DISPATCHER",
    }
    raw_token = jwt.encode(payload_no_scope, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    headers = {"Authorization": f"Bearer {raw_token}"}

    response = await async_client.get("/api/v1/network/consumer/CONS-VSP-0000001/hierarchy", headers=headers)
    assert response.status_code == 403
    assert "division_scope" in response.json()["detail"]


@pytest.mark.asyncio
async def test_forged_x_division_scope_header_neutralized(async_client):
    """A North-scoped signed JWT cannot obtain Central or ALL access via forged X-Division-Scope header.

    Security test proving that verified JWT claims are the sole source of division scope.
    """
    # Token is strictly scoped to VISAKHAPATNAM-NORTH
    north_token = create_test_token(division_scope="VISAKHAPATNAM-NORTH")

    # Attacker attempts to forge X-Division-Scope to ALL to access Central consumer CONS-VSP-0000001
    headers_all_forge = {
        "Authorization": f"Bearer {north_token}",
        "X-Division-Scope": "ALL",
    }
    resp1 = await async_client.get("/api/v1/network/consumer/CONS-VSP-0000001/hierarchy", headers=headers_all_forge)
    assert resp1.status_code == 403
    assert "Access denied" in resp1.json()["detail"]

    # Attacker attempts to forge X-Division-Scope to VISAKHAPATNAM-CENTRAL
    headers_central_forge = {
        "Authorization": f"Bearer {north_token}",
        "X-Division-Scope": "VISAKHAPATNAM-CENTRAL",
    }
    resp2 = await async_client.get("/api/v1/network/consumer/CONS-VSP-0000001/hierarchy", headers=headers_central_forge)
    assert resp2.status_code == 403
    assert "Access denied" in resp2.json()["detail"]


@pytest.mark.asyncio
async def test_query_param_masquerade_prevention(async_client):
    """Query parameter division_id cannot bypass caller's verified JWT scope."""
    north_token = create_test_token(division_scope="VISAKHAPATNAM-NORTH")
    headers = {"Authorization": f"Bearer {north_token}"}

    # Pass query parameter attempting to masquerade as Central
    response = await async_client.get(
        "/api/v1/network/consumer/CONS-VSP-0000001/hierarchy?division_id=VISAKHAPATNAM-CENTRAL",
        headers=headers,
    )
    assert response.status_code == 403
    assert "Access denied" in response.json()["detail"]


# =============================================================================
# 2. Known Labelled Hierarchy Traversal (Upstream & Downstream)
# =============================================================================

@pytest.mark.asyncio
async def test_consumer_upstream_traversal_success(async_session, async_client, dataset_profile):
    """Verify full 6-tier upstream electrical traversal for known consumer CONS-VSP-0000001."""
    # Direct repository check
    repo = NetworkRepository(async_session)
    res = await repo.get_consumer_upstream_hierarchy("CONS-VSP-0000001", division_scope="ALL")

    assert isinstance(res, ConsumerUpstreamHierarchyResponse)
    assert res.customer_id == "CONS-VSP-0000001"
    assert res.division_id == "VISAKHAPATNAM-CENTRAL"
    assert res.topology_status == TopologyStatus.CONNECTED
    assert res.missing_parent_entity is None
    assert res.gap_reason is None

    # Verify all tiers populated in order
    assert res.consumer.customer_name == "Consumer 1"
    assert res.service_connection.connection_id == "CONN-VSP-0000001"
    assert res.pole.mapping_status == "MAPPED"
    assert res.transformer.transformer_id == "DTS-VSP-0001"
    assert res.feeder.feeder_id == "FDR-VSP-001"
    assert res.substation.substation_id == "SUB-VSP-001"
    assert res.substation.substation_name == "Siripuram 33/11kV Substation"

    if dataset_profile == "expanded":
        assert res.pole.pole_id == "POL-VSP-000036"
        assert res.path_summary == [
            "CONS-VSP-0000001",
            "CONN-VSP-0000001",
            "POL-VSP-000036",
            "DTS-VSP-0001",
            "FDR-VSP-001",
            "SUB-VSP-001",
        ]
    else:
        assert res.pole.pole_id == "POL-VSP-000001"
        assert res.path_summary == [
            "CONS-VSP-0000001",
            "CONN-VSP-0000001",
            "POL-VSP-000001",
            "DTS-VSP-0001",
            "FDR-VSP-001",
            "SUB-VSP-001",
        ]

    # HTTP API check with valid Bearer token
    api_resp = await async_client.get(
        "/api/v1/network/consumer/CONS-VSP-0000001/hierarchy",
        headers=auth_header("ALL"),
    )
    assert api_resp.status_code == 200
    data = api_resp.json()
    assert data["topology_status"] == "CONNECTED"
    assert data["missing_parent_entity"] is None
    assert data["feeder"]["feeder_id"] == "FDR-VSP-001"


@pytest.mark.asyncio
async def test_feeder_downstream_tree_success(async_session, async_client, dataset_profile):
    """Verify downstream traversal tree for 11kV feeder FDR-VSP-001."""
    repo = NetworkRepository(async_session)
    res = await repo.get_feeder_downstream_tree("FDR-VSP-001", division_scope="ALL", include_consumers=True)

    assert isinstance(res, FeederDownstreamTreeResponse)
    assert res.feeder.feeder_id == "FDR-VSP-001"
    assert res.upstream_substation.substation_id == "SUB-VSP-001"

    # Profile-exact assertions
    assert res.total_transformers == len(res.transformers)
    first_t = res.transformers[0]
    assert first_t.transformer.transformer_id == "DTS-VSP-0001"
    assert first_t.total_pole_count == len(first_t.poles)
    first_p = first_t.poles[0]
    assert first_p.pole.pole_id == "POL-VSP-000001"

    if dataset_profile == "expanded":
        assert res.total_transformers == 15
        assert len(first_t.poles) == 44
        assert first_t.total_consumer_count == 36
        assert first_p.connected_consumer_count == 0  # In-line routing pole has 0 service drops
        assert len(first_p.consumers) == 0
    else:
        assert res.total_transformers == 10
        assert len(first_t.poles) == 15
        assert first_t.total_consumer_count == 75
        assert first_p.connected_consumer_count == 5
        assert len(first_p.consumers) == 5

    assert res.total_poles == sum(t.total_pole_count for t in res.transformers)
    assert res.total_consumers == sum(t.total_consumer_count for t in res.transformers)

    # HTTP API check
    api_resp = await async_client.get(
        "/api/v1/network/feeder/FDR-VSP-001/tree",
        headers=auth_header("ALL"),
    )
    assert api_resp.status_code == 200


@pytest.mark.asyncio
async def test_substation_downstream_tree_success(async_session, async_client, dataset_profile):
    """Verify downstream traversal tree starting at 33/11kV Substation SUB-VSP-001."""
    repo = NetworkRepository(async_session)
    res = await repo.get_substation_downstream_tree("SUB-VSP-001", division_scope="ALL")

    assert isinstance(res, SubstationDownstreamTreeResponse)
    assert res.substation.substation_id == "SUB-VSP-001"
    assert res.total_feeders == len(res.feeders)

    if dataset_profile == "expanded":
        assert res.total_feeders == 6  # Exact 6/6/4/4 allocation in expanded schema
        expected_alloc = {"SUB-VSP-001": 6, "SUB-VSP-002": 6, "SUB-VSP-003": 4, "SUB-VSP-004": 4}
    else:
        assert res.total_feeders == 4  # Exact 4/4/4/4 allocation in baseline schema
        expected_alloc = {"SUB-VSP-001": 4, "SUB-VSP-002": 4, "SUB-VSP-003": 4, "SUB-VSP-004": 4}

    for sub_id, exp_feeders in expected_alloc.items():
        sub_tree = await repo.get_substation_downstream_tree(sub_id, division_scope="ALL")
        assert sub_tree.total_feeders == exp_feeders
        assert len(sub_tree.feeders) == exp_feeders

    assert res.total_transformers == sum(f.total_transformer_count for f in res.feeders)
    assert res.total_poles == sum(f.total_pole_count for f in res.feeders)
    assert res.total_consumers == sum(f.total_consumer_count for f in res.feeders)

    api_resp = await async_client.get(
        "/api/v1/network/substation/SUB-VSP-001/tree",
        headers=auth_header("ALL"),
    )
    assert api_resp.status_code == 200


@pytest.mark.asyncio
async def test_transformer_hierarchy_traversal(async_session, async_client, dataset_profile):
    """Verify transformer upstream and downstream traversal for DTS-VSP-0001."""
    repo = NetworkRepository(async_session)
    res = await repo.get_transformer_hierarchy("DTS-VSP-0001", division_scope="ALL")

    assert isinstance(res, TransformerHierarchyResponse)
    assert res.transformer.transformer_id == "DTS-VSP-0001"
    assert res.upstream_feeder.feeder_id == "FDR-VSP-001"
    assert res.upstream_substation.substation_id == "SUB-VSP-001"
    assert res.total_poles == len(res.poles)

    if dataset_profile == "expanded":
        assert res.total_poles == 44
        assert res.total_consumers == 36
    else:
        assert res.total_poles == 15
        assert res.total_consumers == 75

    api_resp = await async_client.get(
        "/api/v1/network/transformer/DTS-VSP-0001/hierarchy",
        headers=auth_header("ALL"),
    )
    assert api_resp.status_code == 200


@pytest.mark.asyncio
async def test_pole_connected_consumers(async_session, async_client, dataset_profile):
    """Verify pole downstream connected consumers lookup for POL-VSP-000001."""
    repo = NetworkRepository(async_session)
    res = await repo.get_pole_connected_consumers("POL-VSP-000001", division_scope="ALL")

    assert isinstance(res, PoleConnectedConsumersResponse)
    assert res.pole.pole_id == "POL-VSP-000001"
    assert res.upstream_transformer.transformer_id == "DTS-VSP-0001"
    assert res.upstream_feeder.feeder_id == "FDR-VSP-001"
    assert res.upstream_substation.substation_id == "SUB-VSP-001"

    if dataset_profile == "expanded":
        # POL-VSP-000001 is an in-line routing pole with 0 service drops
        assert res.total_consumers == 0
        assert len(res.consumers) == 0

        # Dedicated test on service tap-off pole POL-VSP-000036 (exact 4 consumers)
        res_tap = await repo.get_pole_connected_consumers("POL-VSP-000036", division_scope="ALL")
        assert res_tap.total_consumers == 4
        assert len(res_tap.consumers) == 4
    else:
        # In legacy staging, POL-VSP-000001 has exactly 5 consumers
        assert res.total_consumers == 5
        assert len(res.consumers) == 5

    api_resp = await async_client.get(
        "/api/v1/network/pole/POL-VSP-000001/consumers",
        headers=auth_header("ALL"),
    )
    assert api_resp.status_code == 200


# =============================================================================
# 3. Canonical Topology Status Validation (All Supported Enum Values)
# =============================================================================

@pytest.mark.asyncio
async def test_topology_status_connected(async_session):
    """Status 1: CONNECTED when all 6 tiers are present and linked."""
    repo = NetworkRepository(async_session)
    res = await repo.get_consumer_upstream_hierarchy("CONS-VSP-0000001", division_scope="ALL")
    assert res.topology_status == TopologyStatus.CONNECTED
    assert res.missing_parent_entity is None
    assert res.gap_reason is None


@pytest.mark.asyncio
async def test_topology_status_gap_pending_pole(async_session, async_client):
    """Status 2: GAP_PENDING_POLE when service connection has NULL pole_id."""
    repo = NetworkRepository(async_session)
    res = await repo.get_consumer_upstream_hierarchy("CONS-EDGE-PENDING-01", division_scope="ALL")

    assert res.topology_status == TopologyStatus.GAP_PENDING_POLE
    assert res.missing_parent_entity is None
    assert "PENDING_POLE_ALLOCATION" in res.gap_reason
    assert res.service_connection is not None
    assert res.service_connection.pole_id is None
    assert res.pole is None

    # Verify through API
    api_resp = await async_client.get(
        "/api/v1/network/consumer/CONS-EDGE-PENDING-01/hierarchy",
        headers=auth_header("ALL"),
    )
    assert api_resp.status_code == 200
    assert api_resp.json()["topology_status"] == "GAP_PENDING_POLE"
    assert api_resp.json()["missing_parent_entity"] is None


@pytest.mark.asyncio
async def test_topology_status_gap_unresolved_pole(async_session):
    """Status 3: GAP_UNRESOLVED_POLE when pole has NULL transformer_id."""
    repo = NetworkRepository(async_session)
    now = datetime.now(timezone.utc)

    # Temporary fixture: Consumer linked to POL-EDGE-GAP-001 (which has NULL transformer_id)
    with sync_admin_engine.connect() as conn:
        conn.execute(
            text(
                """
                INSERT INTO cis.consumer (
                    customer_id, division_id, customer_name, account_status,
                    consumer_category, sanctioned_load_kw, billing_address,
                    contact_phone_mask, source_updated_at
                ) VALUES (
                    'CONS-TEST-UNRESOLVED-01', 'VISAKHAPATNAM-CENTRAL', 'Test Unmapped Consumer',
                    'ACTIVE', 'DOMESTIC', 2.00, 'Test Road',
                    '+91-98480-11111', :now
                );
                INSERT INTO cis.service_connection (
                    connection_id, customer_id, pole_id, division_id,
                    connection_status, meter_number, phase_type, source_updated_at
                ) VALUES (
                    'CONN-TEST-UNRESOLVED-01', 'CONS-TEST-UNRESOLVED-01', 'POL-EDGE-GAP-001',
                    'VISAKHAPATNAM-CENTRAL', 'CONNECTED', 'MTR-TEST-UNRES', '1_PHASE', :now
                );
                """
            ),
            {"now": now},
        )
        conn.commit()

    try:
        res = await repo.get_consumer_upstream_hierarchy("CONS-TEST-UNRESOLVED-01", division_scope="ALL")
        assert res.topology_status == TopologyStatus.GAP_UNRESOLVED_POLE
        assert res.missing_parent_entity is None
        assert "UNRESOLVED_SURVEY" in res.gap_reason
        assert res.pole.pole_id == "POL-EDGE-GAP-001"
        assert res.transformer is None
    finally:
        with sync_admin_engine.connect() as conn:
            conn.execute(text("DELETE FROM cis.service_connection WHERE connection_id = 'CONN-TEST-UNRESOLVED-01';"))
            conn.execute(text("DELETE FROM cis.consumer WHERE customer_id = 'CONS-TEST-UNRESOLVED-01';"))
            conn.commit()


@pytest.mark.asyncio
async def test_topology_status_gap_no_service_connection(async_session):
    """Status 4: GAP_NO_SERVICE_CONNECTION when consumer has no service_connection record."""
    repo = NetworkRepository(async_session)
    now = datetime.now(timezone.utc)

    with sync_admin_engine.connect() as conn:
        conn.execute(
            text(
                """
                INSERT INTO cis.consumer (
                    customer_id, division_id, customer_name, account_status,
                    consumer_category, sanctioned_load_kw, billing_address,
                    contact_phone_mask, source_updated_at
                ) VALUES (
                    'CONS-TEST-NOSVC-01', 'VISAKHAPATNAM-CENTRAL', 'No Connection Consumer',
                    'ACTIVE', 'DOMESTIC', 1.00, 'Test Location',
                    '+91-98480-22222', :now
                );
                """
            ),
            {"now": now},
        )
        conn.commit()

    try:
        res = await repo.get_consumer_upstream_hierarchy("CONS-TEST-NOSVC-01", division_scope="ALL")
        assert res.topology_status == TopologyStatus.GAP_NO_SERVICE_CONNECTION
        assert res.missing_parent_entity is None
        assert "no active service connection" in res.gap_reason.lower()
        assert res.service_connection is None
    finally:
        with sync_admin_engine.connect() as conn:
            conn.execute(text("DELETE FROM cis.consumer WHERE customer_id = 'CONS-TEST-NOSVC-01';"))
            conn.commit()


@pytest.mark.asyncio
async def test_topology_status_gap_missing_parent_feeder(async_session):
    """Status 5: GAP_MISSING_PARENT with missing_parent_entity='feeder' when transformer's feeder is missing."""
    repo = NetworkRepository(async_session)
    now = datetime.now(timezone.utc)

    with sync_admin_engine.connect() as conn:
        conn.execute(text("ALTER TABLE network_gis.transformer DISABLE TRIGGER ALL;"))
        conn.execute(
            text(
                """
                INSERT INTO network_gis.transformer (
                    transformer_id, feeder_id, transformer_code, division_id, area_id,
                    status, capacity_kva, latitude, longitude, source_updated_at
                ) VALUES (
                    'DTS-TEMP-GAP-01', 'FDR-NONEXISTENT-99', 'TR-TEMP-01', 'VISAKHAPATNAM-CENTRAL',
                    'AREA-VSP-SIRIPURAM', 'IN_SERVICE', 100.00, 17.720000, 83.310000, :now
                );
                INSERT INTO network_gis.pole (
                    pole_id, transformer_id, division_id, pole_code, pole_type,
                    status, mapping_status, latitude, longitude, source_updated_at
                ) VALUES (
                    'POL-TEMP-GAP-01', 'DTS-TEMP-GAP-01', 'VISAKHAPATNAM-CENTRAL', 'P-TEMP-01',
                    'CONCRETE_PSCC', 'ACTIVE', 'MAPPED', 17.720100, 83.310100, :now
                );
                INSERT INTO cis.consumer (
                    customer_id, division_id, customer_name, account_status,
                    consumer_category, sanctioned_load_kw, billing_address,
                    contact_phone_mask, source_updated_at
                ) VALUES (
                    'CONS-TEMP-GAP-01', 'VISAKHAPATNAM-CENTRAL', 'Temp Consumer',
                    'ACTIVE', 'DOMESTIC', 3.00, 'Test Addr',
                    '+91-98480-33333', :now
                );
                INSERT INTO cis.service_connection (
                    connection_id, customer_id, pole_id, division_id,
                    connection_status, meter_number, phase_type, source_updated_at
                ) VALUES (
                    'CONN-TEMP-GAP-01', 'CONS-TEMP-GAP-01', 'POL-TEMP-GAP-01',
                    'VISAKHAPATNAM-CENTRAL', 'CONNECTED', 'MTR-TEMP-01', '1_PHASE', :now
                );
                """
            ),
            {"now": now},
        )
        conn.execute(text("ALTER TABLE network_gis.transformer ENABLE TRIGGER ALL;"))
        conn.commit()

    try:
        res = await repo.get_consumer_upstream_hierarchy("CONS-TEMP-GAP-01", division_scope="ALL")
        assert res.topology_status == TopologyStatus.GAP_MISSING_PARENT
        assert res.missing_parent_entity == "feeder"
        assert "Feeder" in res.gap_reason
        assert res.feeder is None
    finally:
        with sync_admin_engine.connect() as conn:
            conn.execute(text("ALTER TABLE network_gis.transformer DISABLE TRIGGER ALL;"))
            conn.execute(text("DELETE FROM cis.service_connection WHERE connection_id = 'CONN-TEMP-GAP-01';"))
            conn.execute(text("DELETE FROM cis.consumer WHERE customer_id = 'CONS-TEMP-GAP-01';"))
            conn.execute(text("DELETE FROM network_gis.pole WHERE pole_id = 'POL-TEMP-GAP-01';"))
            conn.execute(text("DELETE FROM network_gis.transformer WHERE transformer_id = 'DTS-TEMP-GAP-01';"))
            conn.execute(text("ALTER TABLE network_gis.transformer ENABLE TRIGGER ALL;"))
            conn.commit()


@pytest.mark.asyncio
async def test_topology_status_gap_missing_parent_substation(async_session):
    """Status 6: GAP_MISSING_PARENT with missing_parent_entity='substation' when feeder's substation is missing."""
    repo = NetworkRepository(async_session)
    now = datetime.now(timezone.utc)

    with sync_admin_engine.connect() as conn:
        conn.execute(text("ALTER TABLE network_gis.feeder DISABLE TRIGGER ALL;"))
        conn.execute(
            text(
                """
                INSERT INTO network_gis.feeder (
                    feeder_id, substation_id, division_id, feeder_name, status,
                    operating_voltage_kv, max_capacity_amps, source_updated_at
                ) VALUES (
                    'FDR-TEMP-GAP-SUB-01', 'SUB-NONEXISTENT-99', 'VISAKHAPATNAM-CENTRAL', 'Temp Feeder Sub',
                    'ENERGIZED', 11.00, 400.00, :now
                );
                INSERT INTO network_gis.transformer (
                    transformer_id, feeder_id, transformer_code, division_id, area_id,
                    status, capacity_kva, latitude, longitude, source_updated_at
                ) VALUES (
                    'DTS-TEMP-GAP-SUB-01', 'FDR-TEMP-GAP-SUB-01', 'TR-TEMP-SUB-01', 'VISAKHAPATNAM-CENTRAL',
                    'AREA-VSP-SIRIPURAM', 'IN_SERVICE', 100.00, 17.720000, 83.310000, :now
                );
                INSERT INTO network_gis.pole (
                    pole_id, transformer_id, division_id, pole_code, pole_type,
                    status, mapping_status, latitude, longitude, source_updated_at
                ) VALUES (
                    'POL-TEMP-GAP-SUB-01', 'DTS-TEMP-GAP-SUB-01', 'VISAKHAPATNAM-CENTRAL', 'P-TEMP-SUB-01',
                    'CONCRETE_PSCC', 'ACTIVE', 'MAPPED', 17.720100, 83.310100, :now
                );
                INSERT INTO cis.consumer (
                    customer_id, division_id, customer_name, account_status,
                    consumer_category, sanctioned_load_kw, billing_address,
                    contact_phone_mask, source_updated_at
                ) VALUES (
                    'CONS-TEMP-GAP-SUB-01', 'VISAKHAPATNAM-CENTRAL', 'Temp Consumer Sub',
                    'ACTIVE', 'DOMESTIC', 3.00, 'Test Addr',
                    '+91-98480-44444', :now
                );
                INSERT INTO cis.service_connection (
                    connection_id, customer_id, pole_id, division_id,
                    connection_status, meter_number, phase_type, source_updated_at
                ) VALUES (
                    'CONN-TEMP-GAP-SUB-01', 'CONS-TEMP-GAP-SUB-01', 'POL-TEMP-GAP-SUB-01',
                    'VISAKHAPATNAM-CENTRAL', 'CONNECTED', 'MTR-TEMP-SUB-01', '1_PHASE', :now
                );
                """
            ),
            {"now": now},
        )
        conn.execute(text("ALTER TABLE network_gis.feeder ENABLE TRIGGER ALL;"))
        conn.commit()

    try:
        res = await repo.get_consumer_upstream_hierarchy("CONS-TEMP-GAP-SUB-01", division_scope="ALL")
        assert res.topology_status == TopologyStatus.GAP_MISSING_PARENT
        assert res.missing_parent_entity == "substation"
        assert "Substation" in res.gap_reason
        assert res.substation is None
    finally:
        with sync_admin_engine.connect() as conn:
            conn.execute(text("ALTER TABLE network_gis.feeder DISABLE TRIGGER ALL;"))
            conn.execute(text("DELETE FROM cis.service_connection WHERE connection_id = 'CONN-TEMP-GAP-SUB-01';"))
            conn.execute(text("DELETE FROM cis.consumer WHERE customer_id = 'CONS-TEMP-GAP-SUB-01';"))
            conn.execute(text("DELETE FROM network_gis.pole WHERE pole_id = 'POL-TEMP-GAP-SUB-01';"))
            conn.execute(text("DELETE FROM network_gis.transformer WHERE transformer_id = 'DTS-TEMP-GAP-SUB-01';"))
            conn.execute(text("DELETE FROM network_gis.feeder WHERE feeder_id = 'FDR-TEMP-GAP-SUB-01';"))
            conn.execute(text("ALTER TABLE network_gis.feeder ENABLE TRIGGER ALL;"))
            conn.commit()


# =============================================================================
# 4. Invalid Entity IDs (HTTP 404 Not Found)
# =============================================================================

@pytest.mark.asyncio
async def test_invalid_consumer_id_not_found(async_client):
    """Non-existent consumer ID must return HTTP 404 with explicit message."""
    response = await async_client.get(
        "/api/v1/network/consumer/CONS-INVALID-999999/hierarchy",
        headers=auth_header("ALL"),
    )
    assert response.status_code == 404
    data = response.json()
    assert "not found" in data["detail"].lower()


@pytest.mark.asyncio
async def test_invalid_feeder_id_not_found(async_client):
    """Non-existent feeder ID must return HTTP 404 with explicit message."""
    response = await async_client.get(
        "/api/v1/network/feeder/FDR-INVALID-999999/tree",
        headers=auth_header("ALL"),
    )
    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_invalid_substation_id_not_found(async_client):
    """Non-existent substation ID must return HTTP 404 with explicit message."""
    response = await async_client.get(
        "/api/v1/network/substation/SUB-INVALID-999999/tree",
        headers=auth_header("ALL"),
    )
    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_invalid_pole_id_not_found(async_client):
    """Non-existent pole ID must return HTTP 404 with explicit message."""
    response = await async_client.get(
        "/api/v1/network/pole/POL-INVALID-999999/consumers",
        headers=auth_header("ALL"),
    )
    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


# =============================================================================
# 5. Cross-Division Access Restrictions (HTTP 403 Forbidden)
# =============================================================================

@pytest.mark.asyncio
async def test_cross_division_consumer_denial(async_client):
    """Caller with VISAKHAPATNAM-NORTH scope attempting to access Central consumer is denied."""
    # CONS-VSP-0000001 is in VISAKHAPATNAM-CENTRAL
    headers = auth_header(division_scope="VISAKHAPATNAM-NORTH")
    response = await async_client.get("/api/v1/network/consumer/CONS-VSP-0000001/hierarchy", headers=headers)
    assert response.status_code == 403
    assert "Access denied" in response.json()["detail"]
    assert "VISAKHAPATNAM-CENTRAL" in response.json()["detail"]


@pytest.mark.asyncio
async def test_cross_division_feeder_denial(async_client):
    """Caller with VISAKHAPATNAM-SOUTH scope attempting to access Central feeder is denied."""
    headers = auth_header(division_scope="VISAKHAPATNAM-SOUTH")
    response = await async_client.get("/api/v1/network/feeder/FDR-VSP-001/tree", headers=headers)
    assert response.status_code == 403
    assert "Access denied" in response.json()["detail"]


@pytest.mark.asyncio
async def test_all_division_scope_allows_cross_division_read(async_client, async_session):
    """Circle-wide operator with division_scope='ALL' can read records across all divisions."""
    headers = auth_header(division_scope="ALL")

    # Read Central consumer
    res_central = await async_client.get("/api/v1/network/consumer/CONS-VSP-0000001/hierarchy", headers=headers)
    assert res_central.status_code == 200
    assert res_central.json()["division_id"] == "VISAKHAPATNAM-CENTRAL"

    # Query first North consumer from DB dynamically (holds for both test and demo scales)
    north_cust_res = await async_session.execute(
        text("SELECT customer_id FROM cis.consumer WHERE division_id = 'VISAKHAPATNAM-NORTH' ORDER BY customer_id LIMIT 1;")
    )
    north_cust_id = north_cust_res.scalar()
    assert north_cust_id is not None

    res_north = await async_client.get(f"/api/v1/network/consumer/{north_cust_id}/hierarchy", headers=headers)
    assert res_north.status_code == 200
    assert res_north.json()["division_id"] == "VISAKHAPATNAM-NORTH"


# =============================================================================
# 6. Determinism & Parameterized SQL Resilience
# =============================================================================

@pytest.mark.asyncio
async def test_query_determinism(async_client):
    """Repeated queries over unchanged data return byte-for-byte identical data models."""
    results = []
    headers = auth_header("ALL")
    for _ in range(5):
        resp = await async_client.get("/api/v1/network/consumer/CONS-VSP-0000001/hierarchy", headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        data.pop("retrieved_at", None)
        results.append(data)

    for i in range(1, 5):
        assert results[i] == results[0], f"Query run {i} differed from run 0!"


@pytest.mark.asyncio
async def test_sql_injection_resilience(async_client):
    """Malicious SQL injection payloads in entity IDs are safely handled as 404 without SQL error."""
    injection_payloads = [
        "CONS-VSP-0000001' OR '1'='1",
        "'; DROP TABLE network_gis.substation; --",
        "UNION ALL SELECT * FROM audit.gateway_query_audit_log",
        "' OR 1=1 --",
    ]
    headers = auth_header("ALL")

    for payload in injection_payloads:
        resp = await async_client.get(f"/api/v1/network/consumer/{payload}/hierarchy", headers=headers)
        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"].lower()
