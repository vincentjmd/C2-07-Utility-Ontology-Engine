"""Dedicated Test Suite for Stage 4: GIS Spatial Filtering & Map Integration.

Covers:
1. Area resolution: exact locality, case-insensitive, circle-wide, unknown area, cross-division area.
2. Spatial retrieval: substations, transformers in bbox, pole drilldown, coordinate validation, limits.
3. Security & authorization: cross-division denial, post-resolution circle boundary scoping, forged headers, RBAC least-privilege, extra parameters forbidden.
4. Gateway & dual parent/child audit: permitted GIS query audit, denied GIS query audit, SQL injection resilience.
5. GeoJSON compliance: valid FeatureCollection, [lon, lat] ordering, Polygon closed linear rings, zero consumer PII.
6. Labelled coordinate search test with exact asset counts in Visakhapatnam.
"""

from datetime import datetime, timezone, timedelta
import math
import uuid
import pytest
import jwt
from httpx import AsyncClient, ASGITransport
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.config import settings
from backend.app.database import async_session_factory
from backend.app.gateway.policy_engine import policy_engine
from backend.app.gateway.tool_registry import tool_registry
from backend.app.main import app
from backend.app.repositories.audit_repository import AuditRepository
from backend.app.repositories.gis_repository import (
    GisRepository,
    AreaNotFoundError,
    DivisionAccessDeniedError,
    InvalidCoordinateBoundsError,
)
from backend.app.schemas.gis import (
    SearchAssetsByGeographicAreaParams,
    GetPolesByTransformerParams,
    BoundingBoxSearchParams,
    validate_bounding_box,
    GeoJSONFeatureCollection,
)


# -----------------------------------------------------------------------------
# Fixtures and Helpers
# -----------------------------------------------------------------------------

def make_token(
    sub: str = "usr_cr_01",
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
# 1. Tool Registry Verification (Stage 4 Scope: Exactly 5 Tools)
# =============================================================================

def test_stage4_tool_registry_members():
    """Verify Stage 4 tool registry contains Stage 3 and Stage 4 approved tools."""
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
    }
    assert expected_tools.issubset(tool_names), f"Registry missing Stage 4 tools: {expected_tools - tool_names}"


def test_out_of_scope_tools_strictly_withheld():
    """Verify out-of-scope operational switching, dispatch, and automated write tools are strictly NOT present."""
    withheld_tools = [
        "execute_grid_switching_plan",
        "dispatch_crew_work_order",
        "modify_consumer_billing",
        "update_work_order_status",
    ]
    for name in withheld_tools:
        assert not tool_registry.is_tool_allowed(name), f"Out-of-scope tool '{name}' exposed prematurely!"
        assert tool_registry.get_tool(name) is None


def test_gis_tool_schemas_strictly_forbid_extra_params():
    """Verify that both Stage 4 GIS parameter models configure extra='forbid'."""
    for tool_name in ["search_assets_by_geographic_area", "get_poles_by_transformer"]:
        tool_def = tool_registry.get_tool(tool_name)
        assert tool_def is not None, f"Tool '{tool_name}' not registered"
        assert tool_def.param_model.model_config.get("extra") == "forbid"


# =============================================================================
# 2. Area Resolution Tests
# =============================================================================

@pytest.mark.asyncio
async def test_area_resolution_exact_locality(db_session: AsyncSession):
    """Exact match on registered locality resolves correct bounding box and division."""
    repo = GisRepository(db_session)
    boundaries = await repo.resolve_area_boundaries(area_name="Siripuram", division_scope="ALL")
    assert len(boundaries) == 1
    b = boundaries[0]
    assert b["area_name"] == "Siripuram"
    assert b["division_id"] == "VISAKHAPATNAM-CENTRAL"
    assert float(b["min_latitude"]) == pytest.approx(17.718000, abs=1e-5)
    assert float(b["max_latitude"]) == pytest.approx(17.728000, abs=1e-5)
    assert float(b["min_longitude"]) == pytest.approx(83.310000, abs=1e-5)
    assert float(b["max_longitude"]) == pytest.approx(83.325000, abs=1e-5)


@pytest.mark.asyncio
async def test_area_resolution_case_insensitive(db_session: AsyncSession):
    """Case-insensitive matching works consistently with database lower index."""
    repo = GisRepository(db_session)
    for variant in ["siripuram", "SIRIPURAM", "SiRiPuRaM", "  Siripuram  "]:
        boundaries = await repo.resolve_area_boundaries(area_name=variant, division_scope="ALL")
        assert len(boundaries) == 1
        assert boundaries[0]["area_id"] == "AREA-VSP-SIRIPURAM"


@pytest.mark.asyncio
async def test_area_resolution_city_wide_visakhapatnam_circle(db_session: AsyncSession):
    """Circle-wide boundary 'Visakhapatnam' (division_id='ALL') is resolvable by any division."""
    repo = GisRepository(db_session)
    # Scoped user (North) can resolve circle boundary
    north_boundaries = await repo.resolve_area_boundaries(area_name="Visakhapatnam", division_scope="VISAKHAPATNAM-NORTH")
    assert len(north_boundaries) == 1
    assert north_boundaries[0]["area_id"] == "AREA-VSP-CIRCLE"
    assert north_boundaries[0]["division_id"] == "ALL"

    # Scoped user (Central) can resolve circle boundary
    central_boundaries = await repo.resolve_area_boundaries(area_name="Visakhapatnam", division_scope="VISAKHAPATNAM-CENTRAL")
    assert len(central_boundaries) == 1
    assert central_boundaries[0]["area_id"] == "AREA-VSP-CIRCLE"


@pytest.mark.asyncio
async def test_area_resolution_unknown_area_raises_404(db_session: AsyncSession):
    """Unregistered area boundary name raises AreaNotFoundError."""
    repo = GisRepository(db_session)
    with pytest.raises(AreaNotFoundError) as exc_info:
        await repo.resolve_area_boundaries(area_name="NonExistentLocality", division_scope="ALL")
    assert "was not found" in str(exc_info.value)


@pytest.mark.asyncio
async def test_area_resolution_cross_division_isolation(db_session: AsyncSession):
    """Field engineer in North cannot resolve an area strictly belonging to Central division."""
    repo = GisRepository(db_session)
    # Siripuram belongs strictly to VISAKHAPATNAM-CENTRAL
    with pytest.raises(DivisionAccessDeniedError) as exc_info:
        await repo.resolve_area_boundaries(area_name="Siripuram", division_scope="VISAKHAPATNAM-NORTH")
    assert "outside your authorized division scope" in str(exc_info.value)


# =============================================================================
# 3. Spatial Retrieval and Tiered Asset Scope Tests
# =============================================================================

@pytest.mark.asyncio
async def test_search_assets_by_geographic_area_substations_and_transformers(db_session: AsyncSession):
    """Area search in Siripuram returns substations, transformers, and area polygon."""
    repo = GisRepository(db_session)
    result = await repo.search_assets_by_geographic_area(
        area_name="Siripuram",
        division_scope="VISAKHAPATNAM-CENTRAL",
        asset_type="all",
    )
    assert isinstance(result, GeoJSONFeatureCollection)
    assert len(result.features) > 0

    feature_types = {f.properties.get("asset_type") for f in result.features}
    assert "area_boundary" in feature_types
    assert "substation" in feature_types
    assert "transformer" in feature_types
    # Crucial: Poles are NEVER included in tier 1/2 area search
    assert "pole" not in feature_types


@pytest.mark.asyncio
async def test_search_assets_by_area_transformers_only(db_session: AsyncSession):
    """Filter asset_type='transformer' returns only transformers and area polygon."""
    repo = GisRepository(db_session)
    result = await repo.search_assets_by_geographic_area(
        area_name="Madhurawada",
        division_scope="VISAKHAPATNAM-NORTH",
        asset_type="transformer",
    )
    for f in result.features:
        assert f.properties.get("asset_type") in ("transformer", "area_boundary")
        if f.properties.get("asset_type") == "transformer":
            assert f.properties["division_id"] == "VISAKHAPATNAM-NORTH"


@pytest.mark.asyncio
async def test_search_assets_by_area_substations_only(db_session: AsyncSession):
    """Filter asset_type='substation' returns only substations and area polygon."""
    repo = GisRepository(db_session)
    result = await repo.search_assets_by_geographic_area(
        area_name="Siripuram",
        division_scope="VISAKHAPATNAM-CENTRAL",
        asset_type="substation",
    )
    substations = [f for f in result.features if f.properties.get("asset_type") == "substation"]
    assert len(substations) == 1
    assert substations[0].id == "SUB-VSP-001"
    assert substations[0].properties["substation_name"] == "Siripuram 33/11kV Substation"


@pytest.mark.asyncio
async def test_get_poles_by_transformer_drilldown(db_session: AsyncSession):
    """Tier 3 on-demand drilldown returns physical poles for a specific DTS."""
    repo = GisRepository(db_session)
    result = await repo.get_poles_by_transformer(
        transformer_id="DTS-VSP-0001",
        division_scope="ALL",
    )
    assert isinstance(result, GeoJSONFeatureCollection)
    assert len(result.features) > 0

    for f in result.features:
        assert f.geometry.type == "Point"
        assert f.properties.get("asset_type") == "pole"
        assert f.properties["transformer_id"] == "DTS-VSP-0001"
        assert "pole_code" in f.properties
        assert "mapping_status" in f.properties
        # Ensure strictly zero consumer PII
        for forbidden in ["customer_name", "phone_number", "consumer", "account", "address"]:
            assert forbidden not in f.properties


@pytest.mark.asyncio
async def test_get_poles_by_transformer_invalid_id_raises_404(db_session: AsyncSession):
    """Non-existent transformer ID raises AreaNotFoundError."""
    repo = GisRepository(db_session)
    with pytest.raises(AreaNotFoundError):
        await repo.get_poles_by_transformer(
            transformer_id="DTS-NON-EXISTENT",
            division_scope="ALL",
        )


# =============================================================================
# 4. Coordinate and Bounding Box Validation Tests
# =============================================================================

def test_bounding_box_validation_valid():
    """Valid coordinate bounds pass validation."""
    validate_bounding_box(17.65, 17.85, 83.18, 83.38)


def test_bounding_box_validation_latitude_out_of_range():
    """Latitude outside [-90, 90] is rejected."""
    with pytest.raises(ValueError, match="min_latitude"):
        validate_bounding_box(-95.0, 17.85, 83.18, 83.38)
    with pytest.raises(ValueError, match="max_latitude"):
        validate_bounding_box(17.65, 95.0, 83.18, 83.38)


def test_bounding_box_validation_longitude_out_of_range():
    """Longitude outside [-180, 180] is rejected."""
    with pytest.raises(ValueError, match="min_longitude"):
        validate_bounding_box(17.65, 17.85, -185.0, 83.38)
    with pytest.raises(ValueError, match="max_longitude"):
        validate_bounding_box(17.65, 17.85, 83.18, 185.0)


def test_bounding_box_validation_reversed_bounds():
    """Reversed bounds (min > max) are strictly rejected."""
    with pytest.raises(ValueError, match="min_latitude .* cannot exceed max_latitude"):
        validate_bounding_box(18.0, 17.0, 83.18, 83.38)
    with pytest.raises(ValueError, match="min_longitude .* cannot exceed max_longitude"):
        validate_bounding_box(17.65, 17.85, 84.0, 83.0)


def test_bounding_box_validation_non_finite_values():
    """NaN and Infinite values are rejected."""
    with pytest.raises(ValueError, match="finite numeric"):
        validate_bounding_box(float("nan"), 17.85, 83.18, 83.38)
    with pytest.raises(ValueError, match="finite numeric"):
        validate_bounding_box(17.65, float("inf"), 83.18, 83.38)


# =============================================================================
# 5. Security & Post-Resolution Division Filtering Tests
# =============================================================================

@pytest.mark.asyncio
async def test_city_wide_boundary_post_resolution_division_scoping(db_session: AsyncSession):
    """Circle-wide boundary ('Visakhapatnam' / division_id='ALL') does NOT leak cross-division assets.
    
    CRITICAL INVARIANT:
    When a field engineer from VISAKHAPATNAM-NORTH searches 'Visakhapatnam':
    1. The circle boundary is resolved (covers whole city).
    2. Returned assets MUST be strictly filtered post-resolution to North division only.
    3. Zero Central or South division assets are returned.
    """
    repo = GisRepository(db_session)
    north_result = await repo.search_assets_by_geographic_area(
        area_name="Visakhapatnam",
        division_scope="VISAKHAPATNAM-NORTH",
        asset_type="all",
    )

    # Inspect all asset features (excluding the area boundary polygon which is circle-wide)
    asset_features = [f for f in north_result.features if f.properties.get("asset_type") != "area_boundary"]
    assert len(asset_features) > 0

    for f in asset_features:
        assert f.properties["division_id"] == "VISAKHAPATNAM-NORTH", (
            f"Cross-division leakage detected! Asset {f.id} belongs to division "
            f"'{f.properties['division_id']}', expected 'VISAKHAPATNAM-NORTH'."
        )

    # Now verify Central user sees only Central assets
    central_result = await repo.search_assets_by_geographic_area(
        area_name="Visakhapatnam",
        division_scope="VISAKHAPATNAM-CENTRAL",
        asset_type="all",
    )
    central_assets = [f for f in central_result.features if f.properties.get("asset_type") != "area_boundary"]
    assert len(central_assets) > 0

    for f in central_assets:
        assert f.properties["division_id"] == "VISAKHAPATNAM-CENTRAL", (
            f"Cross-division leakage detected! Asset {f.id} belongs to division "
            f"'{f.properties['division_id']}', expected 'VISAKHAPATNAM-CENTRAL'."
        )

    # Verify sets of asset IDs are completely disjoint
    north_ids = {f.id for f in asset_features}
    central_ids = {f.id for f in central_assets}
    assert north_ids.isdisjoint(central_ids), "North and Central asset sets must be completely disjoint!"


@pytest.mark.asyncio
async def test_pole_drilldown_cross_division_denied(db_session: AsyncSession):
    """Field engineer in North division cannot query poles for a Central transformer."""
    repo = GisRepository(db_session)
    # DTS-VSP-0001 is in VISAKHAPATNAM-CENTRAL
    with pytest.raises(DivisionAccessDeniedError) as exc_info:
        await repo.get_poles_by_transformer(
            transformer_id="DTS-VSP-0001",
            division_scope="VISAKHAPATNAM-NORTH",
        )
    assert "outside your authorized division scope" in str(exc_info.value)


@pytest.mark.asyncio
async def test_api_forged_x_division_scope_header_neutralized(async_client: AsyncClient):
    """A user cannot bypass division scoping by passing a forged X-Division-Scope header."""
    token = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    headers = auth_header(token)
    headers["X-Division-Scope"] = "ALL"  # Forged header attempt

    # Attempt to query Siripuram (Central division)
    response = await async_client.get(
        "/api/v1/gis/area/Siripuram/assets",
        headers=headers,
    )
    # Must be 403 Forbidden because verified JWT is North
    assert response.status_code == 403
    assert "outside your authorized division scope" in response.json()["detail"]


@pytest.mark.asyncio
async def test_api_unauthorized_customer_service_blocked_by_rbac(async_client: AsyncClient):
    """Customer service agents are blocked by policy from accessing spatial GIS asset tools."""
    token = make_token(role="customer_service", division_scope="ALL")
    headers = auth_header(token)

    # 1. Gateway query attempting GIS area search
    gw_response = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show all transformers in Siripuram"},
        headers=headers,
    )
    assert gw_response.status_code == 200
    gw_data = gw_response.json()
    assert gw_data["policy_decision"] == "DENY"
    assert any(term in gw_data["explanation"] for term in ["not authorized to execute tool", "restricted for customer_service", "blocked by Gateway Policy"])


# =============================================================================
# 6. Deterministic Policy Engine RBAC Matrix for Stage 4 Tools
# =============================================================================

@pytest.mark.parametrize(
    "role,tool_name,expected_allowed",
    [
        # search_assets_by_geographic_area
        ("control_room", "search_assets_by_geographic_area", True),
        ("field_engineer", "search_assets_by_geographic_area", True),
        ("customer_service", "search_assets_by_geographic_area", False),
        ("auditor", "search_assets_by_geographic_area", True),
        # get_poles_by_transformer
        ("control_room", "get_poles_by_transformer", True),
        ("field_engineer", "get_poles_by_transformer", True),
        ("customer_service", "get_poles_by_transformer", False),
        ("auditor", "get_poles_by_transformer", True),
    ],
)
def test_full_role_to_tool_permission_matrix_stage4(role: str, tool_name: str, expected_allowed: bool):
    """Verify deterministic policy engine enforcement across complete role-tool matrix for Stage 4."""
    args_map = {
        "search_assets_by_geographic_area": {"area_name": "Siripuram", "asset_type": "all"},
        "get_poles_by_transformer": {"transformer_id": "DTS-VSP-0001"},
    }
    decision = policy_engine.evaluate_tool_call(
        tool_name=tool_name,
        tool_arguments=args_map[tool_name],
        user_role=role,
        user_division_scope="ALL",
    )
    assert decision.allowed == expected_allowed
    if expected_allowed:
        assert decision.decision == "PERMITTED"
    else:
        assert decision.decision == "DENIED"
        assert "not authorized" in decision.denial_reason


def test_extra_parameters_rejected_for_gis_tools():
    """Policy engine strictly rejects any extra parameters with extra='forbid'."""
    decision = policy_engine.evaluate_tool_call(
        tool_name="search_assets_by_geographic_area",
        tool_arguments={"area_name": "Siripuram", "injected_param": "malicious"},
        user_role="control_room",
        user_division_scope="ALL",
    )
    assert not decision.allowed
    assert "Parameter schema validation failed" in decision.denial_reason


# =============================================================================
# 7. Gateway & Dual Parent/Child Audit Logging Tests
# =============================================================================

@pytest.mark.asyncio
async def test_gateway_gis_query_creates_parent_and_child_audit_logs(
    async_client: AsyncClient,
    db_session: AsyncSession,
):
    """Gateway query for GIS assets creates both parent gateway_query_audit_log and child tool_execution_trace_log."""
    token = make_token(role="control_room", division_scope="ALL")
    headers = auth_header(token)

    response = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Find transformers in Siripuram"},
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["policy_decision"] == "PERMIT"
    assert data["resolved_intent"] == "search_assets_by_geographic_area"
    request_id = uuid.UUID(data["request_id"])

    # Verify parent audit record
    parent_stmt = text("""
        SELECT request_id, user_role, resolved_intent, overall_policy_decision, overall_status
        FROM audit.gateway_query_audit_log
        WHERE request_id = :req_id;
    """)
    parent_res = await db_session.execute(parent_stmt, {"req_id": request_id})
    parent_row = parent_res.mappings().first()
    assert parent_row is not None
    assert parent_row["resolved_intent"] == "search_assets_by_geographic_area"
    assert parent_row["overall_policy_decision"] == "PERMIT"
    assert parent_row["overall_status"] == "SUCCESS"

    # Verify child trace record
    trace_stmt = text("""
        SELECT trace_id, request_id, tool_name, tool_policy_decision, execution_status, records_returned_count
        FROM audit.tool_execution_trace
        WHERE request_id = :req_id;
    """)
    trace_res = await db_session.execute(trace_stmt, {"req_id": request_id})
    trace_row = trace_res.mappings().first()
    assert trace_row is not None
    assert trace_row["tool_name"] == "search_assets_by_geographic_area"
    assert trace_row["tool_policy_decision"] == "PERMIT"
    assert trace_row["execution_status"] == "SUCCESS"
    assert trace_row["records_returned_count"] > 0


@pytest.mark.asyncio
async def test_gateway_denied_gis_query_audited(
    async_client: AsyncClient,
    db_session: AsyncSession,
):
    """Policy-denied GIS call (e.g. customer service attempting GIS area search) creates DENY audit records."""
    token = make_token(role="customer_service", division_scope="ALL")
    headers = auth_header(token)

    response = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Find transformers in Siripuram"},
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["policy_decision"] == "DENY"
    request_id = uuid.UUID(data["request_id"])

    # Verify parent audit record has overall_policy_decision = 'DENY'
    parent_stmt = text("""
        SELECT request_id, user_role, overall_policy_decision, overall_status, denial_reason
        FROM audit.gateway_query_audit_log
        WHERE request_id = :req_id;
    """)
    parent_res = await db_session.execute(parent_stmt, {"req_id": request_id})
    parent_row = parent_res.mappings().first()
    assert parent_row is not None
    assert parent_row["overall_policy_decision"] == "DENY"
    assert "not authorized" in parent_row["denial_reason"]

    # Verify child trace record exists with DENIED status
    trace_stmt = text("""
        SELECT trace_id, tool_name, tool_policy_decision, execution_status, denial_reason
        FROM audit.tool_execution_trace
        WHERE request_id = :req_id;
    """)
    trace_res = await db_session.execute(trace_stmt, {"req_id": request_id})
    trace_row = trace_res.mappings().first()
    assert trace_row is not None
    assert trace_row["tool_policy_decision"] == "DENY"
    assert trace_row["execution_status"] == "DENIED"


@pytest.mark.asyncio
async def test_gateway_cross_division_gis_query_audit_correlation(
    async_client: AsyncClient,
    db_session: AsyncSession,
):
    """Execution-time cross-division GIS access denial creates correlated DENY/DENIED parent and child audit logs."""
    token = make_token(sub="usr_fe_north_audit", role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    headers = auth_header(token)

    # Gajuwaka is located in VISAKHAPATNAM-SOUTH; caller is VISAKHAPATNAM-NORTH
    response = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "List transformers in Gajuwaka"},
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["policy_decision"] == "DENY"
    assert "Cross-division access violation" in data["explanation"]
    assert "VISAKHAPATNAM-SOUTH" in data["explanation"]
    assert data["evidence"] is None
    request_id = uuid.UUID(data["request_id"])

    # 1. Verify parent audit record has overall_policy_decision = 'DENY' and overall_status = 'DENIED'
    parent_stmt = text("""
        SELECT request_id, user_role, division_scope, overall_policy_decision, overall_status, denial_reason, error_summary
        FROM audit.gateway_query_audit_log
        WHERE request_id = :req_id;
    """)
    parent_res = await db_session.execute(parent_stmt, {"req_id": request_id})
    parent_row = parent_res.mappings().first()
    assert parent_row is not None
    assert parent_row["overall_policy_decision"] == "DENY"
    assert parent_row["overall_status"] == "DENIED"
    assert "VISAKHAPATNAM-SOUTH" in parent_row["denial_reason"]
    assert parent_row["error_summary"] is None

    # 2. Verify child trace record exists with tool_policy_decision = 'DENY' and execution_status = 'DENIED'
    trace_stmt = text("""
        SELECT trace_id, tool_name, tool_policy_decision, execution_status, denial_reason, records_returned_count, error_details
        FROM audit.tool_execution_trace
        WHERE request_id = :req_id;
    """)
    trace_res = await db_session.execute(trace_stmt, {"req_id": request_id})
    trace_row = trace_res.mappings().first()
    assert trace_row is not None
    assert trace_row["tool_name"] == "search_assets_by_geographic_area"
    assert trace_row["tool_policy_decision"] == "DENY"
    assert trace_row["execution_status"] == "DENIED"
    assert "VISAKHAPATNAM-SOUTH" in trace_row["denial_reason"]
    assert trace_row["records_returned_count"] == 0
    assert trace_row["error_details"] is None


@pytest.mark.asyncio
async def test_gis_sql_injection_resilience(async_client: AsyncClient):
    """Malicious SQL injection payloads in area_name or transformer_id are safely handled."""
    token = make_token(role="control_room", division_scope="ALL")
    headers = auth_header(token)

    malicious_payloads = [
        "Siripuram' OR '1'='1",
        "'; DROP TABLE network_gis.substation; --",
        "UNION ALL SELECT * FROM audit.gateway_query_audit_log",
        "' OR 1=1 --",
    ]

    for payload in malicious_payloads:
        res = await async_client.get(
            f"/api/v1/gis/area/{payload}/assets",
            headers=headers,
        )
        # Safely rejected as 404 (AreaNotFoundError), never 500 (SQL error)
        assert res.status_code == 404
        assert "was not found" in res.json()["detail"]


# =============================================================================
# 8. GeoJSON Specification Compliance Tests (RFC 7946)
# =============================================================================

@pytest.mark.asyncio
async def test_geojson_compliance_asset_and_boundary_features(async_client: AsyncClient):
    """Responses adhere strictly to RFC 7946 GeoJSON format with [longitude, latitude] coordinates."""
    token = make_token(role="control_room", division_scope="ALL")
    headers = auth_header(token)

    response = await async_client.get(
        "/api/v1/gis/area/Siripuram/assets",
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json()

    assert data["type"] == "FeatureCollection"
    assert isinstance(data["features"], list)
    assert len(data["features"]) > 0

    has_polygon = False
    has_point = False

    for feature in data["features"]:
        assert feature["type"] == "Feature"
        assert "id" in feature
        assert "geometry" in feature
        assert "properties" in feature

        geom = feature["geometry"]
        if geom["type"] == "Polygon":
            has_polygon = True
            coordinates = geom["coordinates"]
            assert len(coordinates) >= 1
            ring = coordinates[0]
            # Linear ring must be closed (first and last coordinate identical)
            assert ring[0] == ring[-1], "Polygon linear ring must be closed"
            for pt in ring:
                lon, lat = pt[0], pt[1]
                # Visakhapatnam region check: Lon ~83, Lat ~17
                assert 80.0 <= lon <= 90.0, f"Longitude coordinate out of range: {lon}"
                assert 10.0 <= lat <= 25.0, f"Latitude coordinate out of range: {lat}"

        elif geom["type"] == "Point":
            has_point = True
            coordinates = geom["coordinates"]
            assert len(coordinates) == 2
            lon, lat = coordinates[0], coordinates[1]
            # Ensure RFC 7946 order: [longitude, latitude]
            assert 80.0 <= lon <= 90.0, f"Expected longitude in position 0, got: {lon}"
            assert 10.0 <= lat <= 25.0, f"Expected latitude in position 1, got: {lat}"

        # Zero consumer PII verification across properties
        props = feature["properties"]
        for forbidden in ["name", "customer_name", "phone", "phone_number", "address", "account_id"]:
            if feature["properties"].get("asset_type") == "substation" and forbidden == "name":
                continue  # 'substation_name' or 'name' for substation is allowed
            if feature["properties"].get("asset_type") == "area_boundary" and forbidden == "name":
                continue  # 'area_name' is allowed
            assert forbidden not in props, f"Forbidden PII property '{forbidden}' found in feature {feature['id']}"

    assert has_polygon, "GeoJSON must include area boundary Polygon"
    assert has_point, "GeoJSON must include asset Points"


# =============================================================================
# 9. Labelled Coordinate Search Test with Exact Asset Counts
# =============================================================================

@pytest.mark.asyncio
async def test_labelled_coordinate_search_exact_asset_counts(db_session: AsyncSession):
    """Verify exact GIS discovery counts for both supported synthetic dataset scales."""
    repo = GisRepository(db_session)

    # Identify the loaded fixture profile from persisted base-asset counts.
    substation_count = await db_session.scalar(
        text("SELECT COUNT(*) FROM network_gis.substation;")
    )
    transformer_count = await db_session.scalar(
        text("SELECT COUNT(*) FROM network_gis.transformer;")
    )
    pole_count = await db_session.scalar(
        text("SELECT COUNT(*) FROM network_gis.pole;")
    )
    fixture_profile = (substation_count, transformer_count, pole_count)
    expected_profiles = {
        (2, 30, 301): {
            "VISAKHAPATNAM-CENTRAL": (1, 15),
            "VISAKHAPATNAM-NORTH": (1, 15),
            "VISAKHAPATNAM-SOUTH": (0, 0),
        },
        (4, 160, 2401): {
            "VISAKHAPATNAM-CENTRAL": (1, 40),
            "VISAKHAPATNAM-NORTH": (1, 40),
            "VISAKHAPATNAM-SOUTH": (2, 80),
        },
        (4, 300, 13501): {
            "VISAKHAPATNAM-CENTRAL": (1, 90),
            "VISAKHAPATNAM-NORTH": (1, 90),
            "VISAKHAPATNAM-SOUTH": (2, 120),
        },
    }
    assert fixture_profile in expected_profiles, (
        f"Unsupported GIS fixture profile: {fixture_profile}"
    )
    expected_by_division = expected_profiles[fixture_profile]

    # 1. Circle-wide discovery must include every generated locality and asset.
    all_circle_result = await repo.search_assets_by_geographic_area(
        area_name="Visakhapatnam",
        division_scope="ALL",
        asset_type="all",
    )
    all_substations = [
        f for f in all_circle_result.features
        if f.properties.get("asset_type") == "substation"
    ]
    all_transformers = [
        f for f in all_circle_result.features
        if f.properties.get("asset_type") == "transformer"
    ]
    assert len(all_substations) == substation_count
    assert len(all_transformers) == transformer_count

    # 2. Division-scoped discovery must match the exact fixture profile.
    division_summaries = {}
    for division_id, (expected_substations, expected_transformers) in expected_by_division.items():
        result = await repo.search_assets_by_geographic_area(
            area_name="Visakhapatnam",
            division_scope=division_id,
            asset_type="all",
        )
        substations = [
            f for f in result.features
            if f.properties.get("asset_type") == "substation"
        ]
        transformers = [
            f for f in result.features
            if f.properties.get("asset_type") == "transformer"
        ]
        assert len(substations) == expected_substations, (
            f"{division_id}: expected {expected_substations} substations, found {len(substations)}"
        )
        assert len(transformers) == expected_transformers, (
            f"{division_id}: expected {expected_transformers} transformers, found {len(transformers)}"
        )
        division_summaries[division_id] = (len(substations), len(transformers))

    assert pole_count == fixture_profile[2]

    print(
        f"\n[LABELLED ASSET DISCOVERY AUDIT] Visakhapatnam Circle Bounds:\n"
        f"  Total Substations: {len(all_substations)}\n"
        f"  Total Transformers: {len(all_transformers)}\n"
        f"  Total Poles: {pole_count}\n"
        f"  Division Breakdown: {division_summaries}\n"
        f"  Division Scoping Integrity: Verified (0 cross-division leakage)"
    )


# =============================================================================
# 10. Targeted Corrections Verification Tests
# =============================================================================

@pytest.mark.asyncio
async def test_canonical_transformer_id_validation_seeded_and_hierarchical(db_session: AsyncSession):
    """Verify transformer ID validation accepts seeded IDs and canonical hierarchical format while rejecting malformed inputs."""
    repo = GisRepository(db_session)

    # 1. Valid Seeded Transformer ID (DTS-VSP-0001) retrieves actual poles
    seeded_result = await repo.get_poles_by_transformer("DTS-VSP-0001", division_scope="ALL")
    assert isinstance(seeded_result, GeoJSONFeatureCollection)
    assert len(seeded_result.features) > 0
    assert all(f.properties["transformer_id"] == "DTS-VSP-0001" for f in seeded_result.features)

    # 2. Canonical Hierarchical Format (DTS-VSP-001-01-010 from project specification) passes schema validation
    hierarchical_params = GetPolesByTransformerParams(transformer_id="DTS-VSP-001-01-010")
    assert hierarchical_params.transformer_id == "DTS-VSP-001-01-010"

    # Lowercase variant is normalized to uppercase
    lower_params = GetPolesByTransformerParams(transformer_id="dts-vsp-0001")
    assert lower_params.transformer_id == "DTS-VSP-0001"

    # 3. Malformed Transformer Identifiers are strictly rejected
    malformed_ids = [
        "",                           # Empty string
        "   ",                        # Whitespace
        "TR-0001",                    # Missing DTS prefix
        "12345",                      # Numeric only
        "DTS_VSP_0001",               # Underscore instead of hyphen
        "DTS VSP 0001",               # Spaces
        "POL-VSP-000001",             # Pole prefix instead of DTS
        "DTS-VSP-0001; DROP TABLE",   # SQL injection attempt
    ]
    for bad_id in malformed_ids:
        with pytest.raises(Exception):
            GetPolesByTransformerParams(transformer_id=bad_id)


@pytest.mark.asyncio
async def test_area_resolution_three_state_demonstration(async_client: AsyncClient):
    """Demonstrate the three area resolution states via HTTP API:
    1. Authorized area within user's division returns HTTP 200.
    2. Area existing strictly outside user's division returns HTTP 403.
    3. Area that does not exist anywhere returns HTTP 404.
    """
    token_north = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    headers_north = auth_header(token_north)

    # State 1: Authorized locality in user's division (Madhurawada -> VISAKHAPATNAM-NORTH) -> HTTP 200
    res_authorized = await async_client.get(
        "/api/v1/gis/area/Madhurawada/assets",
        headers=headers_north,
    )
    assert res_authorized.status_code == 200
    data_auth = res_authorized.json()
    assert data_auth["type"] == "FeatureCollection"
    assert len(data_auth["features"]) > 0
    # Confirm every asset returned is strictly North division
    for f in data_auth["features"]:
        if f["properties"].get("asset_type") != "area_boundary":
            assert f["properties"]["division_id"] == "VISAKHAPATNAM-NORTH"

    # State 2: Locality exists in DB but outside caller's division (Siripuram -> VISAKHAPATNAM-CENTRAL) -> HTTP 403
    res_cross_div = await async_client.get(
        "/api/v1/gis/area/Siripuram/assets",
        headers=headers_north,
    )
    assert res_cross_div.status_code == 403
    err_cross = res_cross_div.json()
    assert "outside your authorized division scope" in err_cross["detail"]
    assert "VISAKHAPATNAM-CENTRAL" in err_cross["detail"]

    # State 3: Locality does not exist in any division -> HTTP 404
    res_non_existent = await async_client.get(
        "/api/v1/gis/area/NonExistentLocality123/assets",
        headers=headers_north,
    )
    assert res_non_existent.status_code == 404
    err_not_found = res_non_existent.json()
    assert "was not found in registered network boundaries" in err_not_found["detail"]


# =============================================================================
# 12. Direct GIS REST Endpoints RBAC & Authorization Verification
# =============================================================================

@pytest.mark.asyncio
async def test_direct_gis_api_control_room_access_both_routes(async_client: AsyncClient):
    """Confirm control_room role has full authorized access to both direct GIS endpoints."""
    token = make_token(role="control_room", division_scope="ALL")
    headers = auth_header(token)

    # 1. Direct GET /area/{area_name}/assets
    res_area = await async_client.get("/api/v1/gis/area/Siripuram/assets", headers=headers)
    assert res_area.status_code == 200
    data_area = res_area.json()
    assert data_area["type"] == "FeatureCollection"
    assert len(data_area["features"]) > 0

    # 2. Direct GET /transformer/{transformer_id}/poles
    res_poles = await async_client.get("/api/v1/gis/transformer/DTS-VSP-0001/poles", headers=headers)
    assert res_poles.status_code == 200
    data_poles = res_poles.json()
    assert data_poles["type"] == "FeatureCollection"
    assert len(data_poles["features"]) > 0


@pytest.mark.asyncio
async def test_direct_gis_api_field_engineer_within_scope_both_routes(async_client: AsyncClient):
    """Confirm field_engineer has authorized access to in-scope assets on both direct GIS endpoints."""
    # Central Field Engineer
    token_central = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-CENTRAL")
    headers_central = auth_header(token_central)

    res_area_central = await async_client.get("/api/v1/gis/area/Siripuram/assets", headers=headers_central)
    assert res_area_central.status_code == 200
    data_area_central = res_area_central.json()
    assert data_area_central["type"] == "FeatureCollection"
    for f in data_area_central["features"]:
        if f["properties"].get("asset_type") != "area_boundary":
            assert f["properties"]["division_id"] == "VISAKHAPATNAM-CENTRAL"

    res_poles_central = await async_client.get("/api/v1/gis/transformer/DTS-VSP-0001/poles", headers=headers_central)
    assert res_poles_central.status_code == 200
    data_poles_central = res_poles_central.json()
    assert data_poles_central["type"] == "FeatureCollection"
    for f in data_poles_central["features"]:
        assert f["properties"]["division_id"] == "VISAKHAPATNAM-CENTRAL"

    # North Field Engineer
    token_north = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    headers_north = auth_header(token_north)

    res_area_north = await async_client.get("/api/v1/gis/area/Madhurawada/assets", headers=headers_north)
    assert res_area_north.status_code == 200
    data_area_north = res_area_north.json()
    assert data_area_north["type"] == "FeatureCollection"
    for f in data_area_north["features"]:
        if f["properties"].get("asset_type") != "area_boundary":
            assert f["properties"]["division_id"] == "VISAKHAPATNAM-NORTH"

    is_expanded = "expanded" in settings.DATABASE_URL
    north_tx = "DTS-VSP-0091" if is_expanded else "DTS-VSP-0041"
    expected_north_poles = 44 if is_expanded else 15
    res_poles_north = await async_client.get(f"/api/v1/gis/transformer/{north_tx}/poles", headers=headers_north)
    assert res_poles_north.status_code == 200
    data_poles_north = res_poles_north.json()
    assert data_poles_north["type"] == "FeatureCollection"
    assert len(data_poles_north["features"]) == expected_north_poles
    for f in data_poles_north["features"]:
        assert f["properties"]["division_id"] == "VISAKHAPATNAM-NORTH"


@pytest.mark.asyncio
async def test_direct_gis_api_customer_service_denied_both_routes(async_client: AsyncClient):
    """Confirm customer_service receives HTTP 403 Forbidden on both direct GIS endpoints
    even with a valid signed JWT and valid division scope (ALL and specific division).
    """
    for div_scope in ["ALL", "VISAKHAPATNAM-CENTRAL"]:
        token_cs = make_token(role="customer_service", division_scope=div_scope)
        headers_cs = auth_header(token_cs)

        # 1. Direct GET /area/{area_name}/assets
        res_area = await async_client.get("/api/v1/gis/area/Siripuram/assets", headers=headers_cs)
        assert res_area.status_code == 403, f"Expected 403 for CS on area endpoint with scope {div_scope}"
        err_area = res_area.json()
        assert "is not authorized to access GIS endpoints" in err_area["detail"]
        assert "customer_service" in err_area["detail"]

        # 2. Direct GET /transformer/{transformer_id}/poles
        res_poles = await async_client.get("/api/v1/gis/transformer/DTS-VSP-0001/poles", headers=headers_cs)
        assert res_poles.status_code == 403, f"Expected 403 for CS on pole endpoint with scope {div_scope}"
        err_poles = res_poles.json()
        assert "is not authorized to access GIS endpoints" in err_poles["detail"]
        assert "customer_service" in err_poles["detail"]


@pytest.mark.asyncio
async def test_direct_gis_api_unauthorized_rejected_before_repository_execution(
    async_client: AsyncClient, monkeypatch
):
    """Confirm unauthorized requests are rejected by FastAPI dependency injection
    before GIS repository methods are ever invoked (0 repository queries executed).
    """
    search_called = False
    poles_called = False

    async def fake_search(*args, **kwargs):
        nonlocal search_called
        search_called = True
        raise RuntimeError("GisRepository.search_assets_by_geographic_area must NOT be invoked for unauthorized caller!")

    async def fake_poles(*args, **kwargs):
        nonlocal poles_called
        poles_called = True
        raise RuntimeError("GisRepository.get_poles_by_transformer must NOT be invoked for unauthorized caller!")

    monkeypatch.setattr(GisRepository, "search_assets_by_geographic_area", fake_search)
    monkeypatch.setattr(GisRepository, "get_poles_by_transformer", fake_poles)

    token = make_token(role="customer_service", division_scope="ALL")
    headers = auth_header(token)

    # 1. Area endpoint
    res_area = await async_client.get("/api/v1/gis/area/Siripuram/assets", headers=headers)
    assert res_area.status_code == 403
    assert not search_called, "GisRepository was invoked despite customer_service role!"

    # 2. Pole endpoint
    res_poles = await async_client.get("/api/v1/gis/transformer/DTS-VSP-0001/poles", headers=headers)
    assert res_poles.status_code == 403
    assert not poles_called, "GisRepository was invoked despite customer_service role!"


@pytest.mark.asyncio
async def test_direct_gis_api_forged_division_header_neutralized_both_routes(async_client: AsyncClient):
    """Confirm client-controlled X-Division-Scope headers are strictly ignored and neutralized
    on both direct GIS endpoints, preserving verified JWT claims.
    """
    # North field engineer attempting privilege escalation via header to Central or ALL
    token_north = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    headers_forged = auth_header(token_north)
    headers_forged["X-Division-Scope"] = "ALL"

    # 1. Area endpoint: Siripuram is in Central -> must be rejected as 403 despite header claiming ALL
    res_area = await async_client.get("/api/v1/gis/area/Siripuram/assets", headers=headers_forged)
    assert res_area.status_code == 403
    assert "outside your authorized division scope" in res_area.json()["detail"]
    assert "VISAKHAPATNAM-NORTH" in res_area.json()["detail"]

    # 2. Transformer poles endpoint: DTS-VSP-0001 is in Central -> must be rejected as 403 despite header claiming ALL
    res_poles = await async_client.get("/api/v1/gis/transformer/DTS-VSP-0001/poles", headers=headers_forged)
    assert res_poles.status_code == 403
    assert "outside your authorized division scope" in res_poles.json()["detail"]
    assert "VISAKHAPATNAM-NORTH" in res_poles.json()["detail"]


@pytest.mark.asyncio
async def test_direct_gis_api_cross_division_asset_denial_both_routes(async_client: AsyncClient):
    """Confirm cross-division asset requests on both direct GIS endpoints return HTTP 403 Forbidden."""
    token_north = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    headers_north = auth_header(token_north)

    # 1. Area endpoint: Siripuram (Central) queried by North FE -> 403 Forbidden
    res_area = await async_client.get("/api/v1/gis/area/Siripuram/assets", headers=headers_north)
    assert res_area.status_code == 403
    err_area = res_area.json()
    assert "outside your authorized division scope" in err_area["detail"]
    assert "VISAKHAPATNAM-CENTRAL" in err_area["detail"]

    # 2. Transformer poles endpoint: DTS-VSP-0001 (Central) queried by North FE -> 403 Forbidden
    res_poles = await async_client.get("/api/v1/gis/transformer/DTS-VSP-0001/poles", headers=headers_north)
    assert res_poles.status_code == 403
    err_poles = res_poles.json()
    assert "outside your authorized division scope" in err_poles["detail"]
    assert "VISAKHAPATNAM-CENTRAL" in err_poles["detail"]


@pytest.mark.asyncio
async def test_direct_gis_api_auditor_access_both_routes(async_client: AsyncClient):
    """Confirm auditor role has authorized inspection access to both direct GIS endpoints."""
    token = make_token(role="auditor", division_scope="ALL")
    headers = auth_header(token)

    # 1. Area endpoint
    res_area = await async_client.get("/api/v1/gis/area/Siripuram/assets", headers=headers)
    assert res_area.status_code == 200
    assert res_area.json()["type"] == "FeatureCollection"

    # 2. Transformer poles endpoint
    res_poles = await async_client.get("/api/v1/gis/transformer/DTS-VSP-0001/poles", headers=headers)
    assert res_poles.status_code == 200
    assert res_poles.json()["type"] == "FeatureCollection"


# =============================================================================
# 13. Direct GIS REST Requests Dual Audit Trail Verification
# =============================================================================

@pytest.mark.asyncio
async def test_direct_gis_audit_successful_area_search(
    async_client: AsyncClient,
    db_session: AsyncSession,
):
    """Verify successful direct area search writes parent audit record and child trace record."""
    token = make_token(sub="usr_cr_audit_area", role="control_room", division_scope="ALL")
    headers = auth_header(token)

    response = await async_client.get(
        "/api/v1/gis/area/Siripuram/assets?asset_type=all&limit=500",
        headers=headers,
    )
    assert response.status_code == 200
    assert "X-Request-ID" in response.headers
    request_id = uuid.UUID(response.headers["X-Request-ID"])

    # 1. Verify parent audit record in audit.gateway_query_audit_log
    parent_stmt = text("""
        SELECT request_id, user_id, user_role, division_scope, raw_user_query,
               resolved_intent, overall_policy_decision, overall_status, total_execution_time_ms
        FROM audit.gateway_query_audit_log
        WHERE request_id = :req_id;
    """)
    parent_res = await db_session.execute(parent_stmt, {"req_id": request_id})
    parent_row = parent_res.mappings().first()
    assert parent_row is not None, f"Parent audit record missing for request_id {request_id}"
    assert parent_row["user_id"] == "usr_cr_audit_area"
    assert parent_row["user_role"] == "control_room"
    assert parent_row["division_scope"] == "ALL"
    assert "Siripuram" in parent_row["raw_user_query"]
    assert parent_row["resolved_intent"] == "search_assets_by_geographic_area"
    assert parent_row["overall_policy_decision"] == "PERMIT"
    assert parent_row["overall_status"] == "SUCCESS"
    assert parent_row["total_execution_time_ms"] >= 0

    # 2. Verify child trace record in audit.tool_execution_trace
    trace_stmt = text("""
        SELECT trace_id, request_id, step_index, tool_name, tool_parameters,
               tool_policy_decision, execution_status, records_returned_count, source_record_ids
        FROM audit.tool_execution_trace
        WHERE request_id = :req_id;
    """)
    trace_res = await db_session.execute(trace_stmt, {"req_id": request_id})
    trace_row = trace_res.mappings().first()
    assert trace_row is not None, f"Child trace record missing for request_id {request_id}"
    assert trace_row["step_index"] == 1
    assert trace_row["tool_name"] == "search_assets_by_geographic_area"
    assert trace_row["tool_parameters"]["area_name"] == "Siripuram"
    assert trace_row["tool_policy_decision"] == "PERMIT"
    assert trace_row["execution_status"] == "SUCCESS"
    assert trace_row["records_returned_count"] > 0
    assert len(trace_row["source_record_ids"]) > 0


@pytest.mark.asyncio
async def test_direct_gis_audit_successful_transformer_pole_drilldown(
    async_client: AsyncClient,
    db_session: AsyncSession,
):
    """Verify successful direct transformer pole drilldown writes parent audit record and child trace record."""
    token = make_token(sub="usr_cr_audit_poles", role="control_room", division_scope="ALL")
    headers = auth_header(token)

    response = await async_client.get(
        "/api/v1/gis/transformer/DTS-VSP-0001/poles?limit=500",
        headers=headers,
    )
    assert response.status_code == 200
    assert "X-Request-ID" in response.headers
    request_id = uuid.UUID(response.headers["X-Request-ID"])

    # 1. Verify parent audit record
    parent_stmt = text("""
        SELECT request_id, user_id, user_role, resolved_intent, overall_policy_decision, overall_status
        FROM audit.gateway_query_audit_log
        WHERE request_id = :req_id;
    """)
    parent_res = await db_session.execute(parent_stmt, {"req_id": request_id})
    parent_row = parent_res.mappings().first()
    assert parent_row is not None
    assert parent_row["user_id"] == "usr_cr_audit_poles"
    assert parent_row["resolved_intent"] == "get_poles_by_transformer"
    assert parent_row["overall_policy_decision"] == "PERMIT"
    assert parent_row["overall_status"] == "SUCCESS"

    # 2. Verify child trace record
    trace_stmt = text("""
        SELECT trace_id, request_id, tool_name, tool_parameters, tool_policy_decision,
               execution_status, records_returned_count, source_record_ids
        FROM audit.tool_execution_trace
        WHERE request_id = :req_id;
    """)
    trace_res = await db_session.execute(trace_stmt, {"req_id": request_id})
    trace_row = trace_res.mappings().first()
    assert trace_row is not None
    assert trace_row["tool_name"] == "get_poles_by_transformer"
    assert trace_row["tool_parameters"]["transformer_id"] == "DTS-VSP-0001"
    assert trace_row["tool_policy_decision"] == "PERMIT"
    assert trace_row["execution_status"] == "SUCCESS"
    assert trace_row["records_returned_count"] > 0
    assert len(trace_row["source_record_ids"]) > 0


@pytest.mark.asyncio
async def test_direct_gis_audit_customer_service_authorization_denial(
    async_client: AsyncClient,
    db_session: AsyncSession,
):
    """Verify unauthorized customer_service role direct requests create DENY audit records."""
    token = make_token(sub="usr_cs_audit_denial", role="customer_service", division_scope="ALL")
    headers = auth_header(token)

    # 1. Test area search denial audit
    res_area = await async_client.get("/api/v1/gis/area/Siripuram/assets", headers=headers)
    assert res_area.status_code == 403
    assert "X-Request-ID" in res_area.headers
    req_id_area = uuid.UUID(res_area.headers["X-Request-ID"])

    parent_area_res = await db_session.execute(
        text("SELECT overall_policy_decision, overall_status, denial_reason FROM audit.gateway_query_audit_log WHERE request_id = :id;"),
        {"id": req_id_area},
    )
    parent_area = parent_area_res.mappings().first()
    assert parent_area is not None
    assert parent_area["overall_policy_decision"] == "DENY"
    assert parent_area["overall_status"] == "DENIED"
    assert "customer_service" in parent_area["denial_reason"]

    trace_area_res = await db_session.execute(
        text("SELECT tool_name, tool_policy_decision, execution_status, denial_reason, records_returned_count FROM audit.tool_execution_trace WHERE request_id = :id;"),
        {"id": req_id_area},
    )
    trace_area = trace_area_res.mappings().first()
    assert trace_area is not None
    assert trace_area["tool_name"] == "search_assets_by_geographic_area"
    assert trace_area["tool_policy_decision"] == "DENY"
    assert trace_area["execution_status"] == "DENIED"
    assert "customer_service" in trace_area["denial_reason"]
    assert trace_area["records_returned_count"] == 0

    # 2. Test pole drilldown denial audit
    res_poles = await async_client.get("/api/v1/gis/transformer/DTS-VSP-0001/poles", headers=headers)
    assert res_poles.status_code == 403
    assert "X-Request-ID" in res_poles.headers
    req_id_poles = uuid.UUID(res_poles.headers["X-Request-ID"])

    parent_poles_res = await db_session.execute(
        text("SELECT overall_policy_decision, overall_status, denial_reason FROM audit.gateway_query_audit_log WHERE request_id = :id;"),
        {"id": req_id_poles},
    )
    parent_poles = parent_poles_res.mappings().first()
    assert parent_poles is not None
    assert parent_poles["overall_policy_decision"] == "DENY"
    assert parent_poles["overall_status"] == "DENIED"
    assert "customer_service" in parent_poles["denial_reason"]

    trace_poles_res = await db_session.execute(
        text("SELECT tool_name, tool_policy_decision, execution_status, denial_reason, records_returned_count FROM audit.tool_execution_trace WHERE request_id = :id;"),
        {"id": req_id_poles},
    )
    trace_poles = trace_poles_res.mappings().first()
    assert trace_poles is not None
    assert trace_poles["tool_name"] == "get_poles_by_transformer"
    assert trace_poles["tool_policy_decision"] == "DENY"
    assert trace_poles["execution_status"] == "DENIED"
    assert "customer_service" in trace_poles["denial_reason"]
    assert trace_poles["records_returned_count"] == 0


@pytest.mark.asyncio
async def test_direct_gis_audit_cross_division_authorization_denial(
    async_client: AsyncClient,
    db_session: AsyncSession,
):
    """Verify cross-division asset requests create DENY audit records with division details."""
    token = make_token(sub="usr_fe_north_audit", role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    headers = auth_header(token)

    # 1. Area search cross-division (Siripuram is in Central)
    res_area = await async_client.get("/api/v1/gis/area/Siripuram/assets", headers=headers)
    assert res_area.status_code == 403
    assert "X-Request-ID" in res_area.headers
    req_id_area = uuid.UUID(res_area.headers["X-Request-ID"])

    parent_area_res = await db_session.execute(
        text("SELECT user_id, division_scope, overall_policy_decision, overall_status, denial_reason FROM audit.gateway_query_audit_log WHERE request_id = :id;"),
        {"id": req_id_area},
    )
    parent_area = parent_area_res.mappings().first()
    assert parent_area is not None
    assert parent_area["user_id"] == "usr_fe_north_audit"
    assert parent_area["division_scope"] == "VISAKHAPATNAM-NORTH"
    assert parent_area["overall_policy_decision"] == "DENY"
    assert parent_area["overall_status"] == "DENIED"
    assert "outside your authorized division scope" in parent_area["denial_reason"]
    assert "VISAKHAPATNAM-CENTRAL" in parent_area["denial_reason"]

    trace_area_res = await db_session.execute(
        text("SELECT tool_name, tool_policy_decision, execution_status, denial_reason FROM audit.tool_execution_trace WHERE request_id = :id;"),
        {"id": req_id_area},
    )
    trace_area = trace_area_res.mappings().first()
    assert trace_area is not None
    assert trace_area["tool_policy_decision"] == "DENY"
    assert trace_area["execution_status"] == "DENIED"
    assert "outside your authorized division scope" in trace_area["denial_reason"]

    # 2. Pole drilldown cross-division (DTS-VSP-0001 is in Central)
    res_poles = await async_client.get("/api/v1/gis/transformer/DTS-VSP-0001/poles", headers=headers)
    assert res_poles.status_code == 403
    assert "X-Request-ID" in res_poles.headers
    req_id_poles = uuid.UUID(res_poles.headers["X-Request-ID"])

    parent_poles_res = await db_session.execute(
        text("SELECT user_id, division_scope, overall_policy_decision, overall_status, denial_reason FROM audit.gateway_query_audit_log WHERE request_id = :id;"),
        {"id": req_id_poles},
    )
    parent_poles = parent_poles_res.mappings().first()
    assert parent_poles is not None
    assert parent_poles["overall_policy_decision"] == "DENY"
    assert parent_poles["overall_status"] == "DENIED"
    assert "outside your authorized division scope" in parent_poles["denial_reason"]


@pytest.mark.asyncio
async def test_direct_gis_audit_repository_execution_failure(
    async_client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch,
):
    """Verify repository execution failure logs parent audit record (FAILED) and child trace (ERROR)."""
    async def fail_repo(*args, **kwargs):
        raise RuntimeError("Simulated database timeout in GIS repository query")

    monkeypatch.setattr(GisRepository, "search_assets_by_geographic_area", fail_repo)

    token = make_token(sub="usr_cr_audit_fail", role="control_room", division_scope="ALL")
    headers = auth_header(token)

    response = await async_client.get("/api/v1/gis/area/Siripuram/assets", headers=headers)
    assert response.status_code == 500
    assert "X-Request-ID" in response.headers
    request_id = uuid.UUID(response.headers["X-Request-ID"])

    # 1. Verify parent audit record has overall_status FAILED
    parent_res = await db_session.execute(
        text("SELECT overall_status, error_summary FROM audit.gateway_query_audit_log WHERE request_id = :id;"),
        {"id": request_id},
    )
    parent_row = parent_res.mappings().first()
    assert parent_row is not None
    assert parent_row["overall_status"] == "FAILED"
    assert "Simulated database timeout in GIS repository query" in parent_row["error_summary"]

    # 2. Verify child trace record has execution_status ERROR
    trace_res = await db_session.execute(
        text("SELECT execution_status, error_details FROM audit.tool_execution_trace WHERE request_id = :id;"),
        {"id": request_id},
    )
    trace_row = trace_res.mappings().first()
    assert trace_row is not None
    assert trace_row["execution_status"] == "ERROR"
    assert "Simulated database timeout in GIS repository query" in trace_row["error_details"]


@pytest.mark.asyncio
async def test_direct_gis_audit_persistence_failure_blocks_response(
    async_client: AsyncClient,
    monkeypatch,
):
    """Verify audit persistence failure returns HTTP 500 and prevents returning unaudited data."""
    async def fail_audit(*args, **kwargs):
        raise RuntimeError("Simulated audit disk write failure")

    monkeypatch.setattr(AuditRepository, "log_gateway_query", fail_audit)

    token = make_token(role="control_room", division_scope="ALL")
    headers = auth_header(token)

    response = await async_client.get("/api/v1/gis/area/Siripuram/assets", headers=headers)
    assert response.status_code == 500
    assert "Audit durability failure" in response.json()["detail"]


@pytest.mark.asyncio
async def test_direct_gis_audit_bounding_box_success_and_denial(
    async_client: AsyncClient,
    db_session: AsyncSession,
):
    """Verify bounding-box endpoint audit coverage for both authorized access and role denial."""
    # 1. Authorized access (control_room)
    token_cr = make_token(sub="usr_cr_bbox_audit", role="control_room", division_scope="ALL")
    res_auth = await async_client.get(
        "/api/v1/gis/bounding-box?min_latitude=17.65&max_latitude=17.75&min_longitude=83.25&max_longitude=83.35&asset_type=all&limit=500",
        headers=auth_header(token_cr),
    )
    assert res_auth.status_code == 200
    assert "X-Request-ID" in res_auth.headers
    req_id_auth = uuid.UUID(res_auth.headers["X-Request-ID"])

    parent_auth_res = await db_session.execute(
        text("SELECT resolved_intent, overall_policy_decision, overall_status FROM audit.gateway_query_audit_log WHERE request_id = :id;"),
        {"id": req_id_auth},
    )
    parent_auth = parent_auth_res.mappings().first()
    assert parent_auth is not None
    assert parent_auth["resolved_intent"] == "search_assets_by_bounding_box"
    assert parent_auth["overall_policy_decision"] == "PERMIT"
    assert parent_auth["overall_status"] == "SUCCESS"

    trace_auth_res = await db_session.execute(
        text("SELECT tool_name, tool_policy_decision, execution_status FROM audit.tool_execution_trace WHERE request_id = :id;"),
        {"id": req_id_auth},
    )
    trace_auth = trace_auth_res.mappings().first()
    assert trace_auth is not None
    assert trace_auth["tool_name"] == "search_assets_by_bounding_box"
    assert trace_auth["tool_policy_decision"] == "PERMIT"
    assert trace_auth["execution_status"] == "SUCCESS"

    # 2. Role denial (customer_service)
    token_cs = make_token(sub="usr_cs_bbox_audit", role="customer_service", division_scope="ALL")
    res_denied = await async_client.get(
        "/api/v1/gis/bounding-box?min_latitude=17.65&max_latitude=17.75&min_longitude=83.25&max_longitude=83.35",
        headers=auth_header(token_cs),
    )
    assert res_denied.status_code == 403
    assert "X-Request-ID" in res_denied.headers
    req_id_denied = uuid.UUID(res_denied.headers["X-Request-ID"])

    parent_denied_res = await db_session.execute(
        text("SELECT overall_policy_decision, overall_status, denial_reason FROM audit.gateway_query_audit_log WHERE request_id = :id;"),
        {"id": req_id_denied},
    )
    parent_denied = parent_denied_res.mappings().first()
    assert parent_denied is not None
    assert parent_denied["overall_policy_decision"] == "DENY"
    assert parent_denied["overall_status"] == "DENIED"
    assert "customer_service" in parent_denied["denial_reason"]

    trace_denied_res = await db_session.execute(
        text("SELECT tool_name, tool_policy_decision, execution_status, denial_reason FROM audit.tool_execution_trace WHERE request_id = :id;"),
        {"id": req_id_denied},
    )
    trace_denied = trace_denied_res.mappings().first()
    assert trace_denied is not None
    assert trace_denied["tool_name"] == "search_assets_by_bounding_box"
    assert trace_denied["tool_policy_decision"] == "DENY"
    assert trace_denied["execution_status"] == "DENIED"
    assert "customer_service" in trace_denied["denial_reason"]


@pytest.mark.asyncio
async def test_direct_gis_audit_areas_listing_success_and_denial(
    async_client: AsyncClient,
    db_session: AsyncSession,
):
    """Verify areas listing endpoint audit coverage for both authorized access and role denial."""
    # 1. Authorized access (control_room)
    token_cr = make_token(sub="usr_cr_areas_audit", role="control_room", division_scope="ALL")
    res_auth = await async_client.get(
        "/api/v1/gis/areas",
        headers=auth_header(token_cr),
    )
    assert res_auth.status_code == 200
    assert "X-Request-ID" in res_auth.headers
    req_id_auth = uuid.UUID(res_auth.headers["X-Request-ID"])

    parent_auth_res = await db_session.execute(
        text("SELECT resolved_intent, overall_policy_decision, overall_status FROM audit.gateway_query_audit_log WHERE request_id = :id;"),
        {"id": req_id_auth},
    )
    parent_auth = parent_auth_res.mappings().first()
    assert parent_auth is not None
    assert parent_auth["resolved_intent"] == "list_authorized_areas"
    assert parent_auth["overall_policy_decision"] == "PERMIT"
    assert parent_auth["overall_status"] == "SUCCESS"

    trace_auth_res = await db_session.execute(
        text("SELECT tool_name, tool_policy_decision, execution_status FROM audit.tool_execution_trace WHERE request_id = :id;"),
        {"id": req_id_auth},
    )
    trace_auth = trace_auth_res.mappings().first()
    assert trace_auth is not None
    assert trace_auth["tool_name"] == "list_authorized_areas"
    assert trace_auth["tool_policy_decision"] == "PERMIT"
    assert trace_auth["execution_status"] == "SUCCESS"

    # 2. Role denial (customer_service)
    token_cs = make_token(sub="usr_cs_areas_audit", role="customer_service", division_scope="ALL")
    res_denied = await async_client.get(
        "/api/v1/gis/areas",
        headers=auth_header(token_cs),
    )
    assert res_denied.status_code == 403
    assert "X-Request-ID" in res_denied.headers
    req_id_denied = uuid.UUID(res_denied.headers["X-Request-ID"])

    parent_denied_res = await db_session.execute(
        text("SELECT overall_policy_decision, overall_status, denial_reason FROM audit.gateway_query_audit_log WHERE request_id = :id;"),
        {"id": req_id_denied},
    )
    parent_denied = parent_denied_res.mappings().first()
    assert parent_denied is not None
    assert parent_denied["overall_policy_decision"] == "DENY"
    assert parent_denied["overall_status"] == "DENIED"
    assert "customer_service" in parent_denied["denial_reason"]

    trace_denied_res = await db_session.execute(
        text("SELECT tool_name, tool_policy_decision, execution_status, denial_reason FROM audit.tool_execution_trace WHERE request_id = :id;"),
        {"id": req_id_denied},
    )
    trace_denied = trace_denied_res.mappings().first()
    assert trace_denied is not None
    assert trace_denied["tool_name"] == "list_authorized_areas"
    assert trace_denied["tool_policy_decision"] == "DENY"
    assert trace_denied["execution_status"] == "DENIED"
    assert "customer_service" in trace_denied["denial_reason"]





@pytest.mark.asyncio
async def test_field_engineer_north_pole_drilldown_cross_division_isolation(
    async_client: AsyncClient,
    db_session: AsyncSession,
):
    """Regression Test: Verify strict division isolation for transformer pole drilldown.
    
    A field engineer scoped to VISAKHAPATNAM-NORTH:
    1. MUST be rejected with HTTP 403 when requesting DTS-VSP-0001 (VISAKHAPATNAM-CENTRAL).
    2. MUST be allowed with HTTP 200 when requesting a transformer returned from the North division.
    3. Confirms that a Control Room token (division_scope='ALL') would return HTTP 200 on both,
       proving that this test CANNOT accidentally pass if a Control Room token is used.
    4. Confirms parent and child audit logs record DENY/DENIED for the cross-division attempt.
    """
    token_north = make_token(
        sub="usr_fe_north_isolation",
        role="field_engineer",
        division_scope="VISAKHAPATNAM-NORTH",
    )
    headers_north = auth_header(token_north)

    # 1. North engineer requests Central transformer DTS-VSP-0001 -> MUST be 403
    res_central = await async_client.get(
        "/api/v1/gis/transformer/DTS-VSP-0001/poles",
        headers=headers_north,
    )
    assert res_central.status_code == 403, f"Expected 403 for Central transformer, got {res_central.status_code}"
    detail = res_central.json().get("detail", "")
    assert "VISAKHAPATNAM-CENTRAL" in detail
    assert "VISAKHAPATNAM-NORTH" in detail

    # Verify audit persistence for the cross-division denial
    req_id_denied = uuid.UUID(res_central.headers["X-Request-ID"])
    parent_res = await db_session.execute(
        text("SELECT overall_policy_decision, overall_status, denial_reason FROM audit.gateway_query_audit_log WHERE request_id = :id;"),
        {"id": req_id_denied},
    )
    parent = parent_res.mappings().first()
    assert parent is not None
    assert parent["overall_policy_decision"] == "DENY"
    assert parent["overall_status"] == "DENIED"

    trace_res = await db_session.execute(
        text("SELECT tool_name, tool_policy_decision, execution_status, denial_reason FROM audit.tool_execution_trace WHERE request_id = :id;"),
        {"id": req_id_denied},
    )
    trace = trace_res.mappings().first()
    assert trace is not None
    assert trace["tool_name"] == "get_poles_by_transformer"
    assert trace["execution_status"] == "DENIED"

    # 2. A North-scoped engineer must be able to retrieve a real North transformer
    # at either the test or demo scale (the generated ID range differs by scale).
    north_transformer_id = await db_session.scalar(
        text("""
            SELECT transformer_id
            FROM network_gis.transformer
            WHERE division_id = 'VISAKHAPATNAM-NORTH'
            ORDER BY transformer_id
            LIMIT 1;
        """)
    )
    assert north_transformer_id is not None
    res_north = await async_client.get(
        f"/api/v1/gis/transformer/{north_transformer_id}/poles",
        headers=headers_north,
    )
    assert res_north.status_code == 200, f"Expected 200 for North transformer {north_transformer_id}, got {res_north.status_code}"
    features = res_north.json().get("features", [])
    expected_pole_count = await db_session.scalar(
        text("SELECT COUNT(*) FROM network_gis.pole WHERE transformer_id = :transformer_id"),
        {"transformer_id": north_transformer_id},
    )
    total_poles = await db_session.scalar(text("SELECT COUNT(*) FROM network_gis.pole;"))
    profile_expected = 44 if total_poles == 13501 else 15
    assert len(features) == expected_pole_count
    assert len(features) == profile_expected
    assert all(f["properties"]["transformer_id"] == north_transformer_id for f in features)
    assert all(f["properties"]["division_id"] == "VISAKHAPATNAM-NORTH" for f in features)

    # 3. Control check: A Control Room token (division_scope='ALL') succeeds on Central DTS-VSP-0001
    token_cr = make_token(
        sub="usr_cr_control_check",
        role="control_room",
        division_scope="ALL",
    )
    res_cr = await async_client.get(
        "/api/v1/gis/transformer/DTS-VSP-0001/poles",
        headers=auth_header(token_cr),
    )
    assert res_cr.status_code == 200, "Control room token must succeed on Central transformer"
