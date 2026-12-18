"""Comprehensive Regression Suite: Universal Domain Entity Resolution & Fine-Grained Retrieval.

Tests all 11 entity types, canonical/display/numeric ID forms (0129, TR-0129, DTS-VSP-0129,
P-05686, 832 vs ending-in-832, SUB-002, FDR-009, OUT/WO/CMP/MTR), fine-grained attribute &
relationship queries, 5 user profiles (CR, FE North, FE South, CS, Auditor), electrical
terminology distinctions, missing telemetry honesty, ambiguity & failure classification,
and live Qwen3 4B Instruct end-to-end execution against isolated utility_ontology_expanded_test.
"""

from datetime import datetime, timedelta, timezone
import jwt
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.app.config import settings
from backend.app.gateway.domain_catalog import (
    DOMAIN_ENTITY_CATALOG,
    match_attribute_intent,
    normalize_identifier_candidate,
)
from backend.app.gateway.entity_resolver import (
    AmbiguousEntityError,
    UniversalEntityResolver,
)
from backend.app.gateway.policy_engine import policy_engine
from backend.app.gateway.tool_registry import tool_registry
from backend.app.main import app


def _auth(role: str, division_scope: str = "ALL", sub: str = "usr_entity_suite") -> dict[str, str]:
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "sub": sub,
            "iss": "c2-07-utility-ontology-engine",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=60)).timestamp()),
            "role": role,
            "division_scope": division_scope,
        },
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def async_client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


@pytest.fixture
async def db_session():
    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        yield session
    await engine.dispose()


# =============================================================================
# 1. Domain Catalog, Tool Invariants & Normalization Tests
# =============================================================================


def test_domain_catalog_and_registry_invariants():
    """Preserve exact 21 tools and 9 CS allowlist tools while cataloging all 11 domain entities."""
    assert len(tool_registry._tools) == 21
    cs_tools = sorted(t["function"]["name"] for t in tool_registry.list_tools_for_role("customer_service"))
    assert len(cs_tools) == 9

    expected_entities = {
        "substation", "feeder", "transformer", "pole", "consumer",
        "service_connection", "outage", "work_order", "complaint",
        "area_boundary", "audit_log",
    }
    assert expected_entities.issubset(set(DOMAIN_ENTITY_CATALOG.keys()))

    # Entity-specific normalization avoids blind cross-entity guessing
    tx_norm = normalize_identifier_candidate("transformer", "0129")
    assert tx_norm["exact_candidates"][:2] == ["DTS-VSP-0129", "TR-0129"]

    pol_norm = normalize_identifier_candidate("pole", "5686")
    assert pol_norm["exact_candidates"][:2] == ["POL-VSP-005686", "P-05686"]

    cons_norm = normalize_identifier_candidate("consumer", "832")
    assert cons_norm["exact_candidates"] == ["CONS-VSP-0000832"]

    sub_norm = normalize_identifier_candidate("substation", "2")
    assert sub_norm["exact_candidates"] == ["SUB-VSP-002"]

    fdr_norm = normalize_identifier_candidate("feeder", "9")
    assert fdr_norm["exact_candidates"] == ["FDR-VSP-009"]


def test_policy_engine_validation_failure_classification_vs_rbac():
    """Invalid param formats never pretend to be RBAC permission denials."""
    extra_dec = policy_engine.evaluate_tool_call(
        tool_name="get_poles_by_transformer",
        tool_arguments={"transformer_id": "0129", "extra_hack": "1"},
        user_role="control_room",
        user_division_scope="ALL",
    )
    assert not extra_dec.allowed
    assert extra_dec.failure_kind == "EXTRA_FORBIDDEN"

    # Canonical DTS-VSP-0129 passes schema validation cleanly, while TR-0129 / 0129 normalize at gateway before PolicyEngine
    ok_dec = policy_engine.evaluate_tool_call(
        tool_name="get_poles_by_transformer",
        tool_arguments={"transformer_id": "DTS-VSP-0129"},
        user_role="field_engineer",
        user_division_scope="VISAKHAPATNAM-NORTH",
    )
    assert ok_dec.allowed
    assert ok_dec.decision == "PERMITTED"

    val_dec = policy_engine.evaluate_tool_call(
        tool_name="get_poles_by_transformer",
        tool_arguments={"transformer_id": "TR-0129"},
        user_role="control_room",
        user_division_scope="ALL",
    )
    assert not val_dec.allowed
    assert val_dec.failure_kind == "VALIDATION_ERROR"

    rbac_dec = policy_engine.evaluate_tool_call(
        tool_name="get_poles_by_transformer",
        tool_arguments={"transformer_id": "DTS-VSP-0129"},
        user_role="customer_service",
        user_division_scope="ALL",
    )
    assert not rbac_dec.allowed
    assert rbac_dec.failure_kind == "RBAC_DENIED"


def test_attribute_and_concept_distinction_matching():
    """Distinguish stored ratings from unavailable SCADA / live loading telemetry."""
    tx_cap = match_attribute_intent("What is the kVA capacity and status of transformer 0129?", "transformer")
    assert "capacity_kva" in tx_cap["stored_attributes"]
    assert not tx_cap["unavailable_attributes"]

    fdr_load = match_attribute_intent("What is the loading and ampacity of feeder FDR-VSP-001?", "feeder")
    assert "max_capacity_amps" in fdr_load["stored_attributes"]
    assert any(u["attribute"] == "live_feeder_loading" for u in fdr_load["unavailable_attributes"])
    assert any(d["key"] == "feeder_ampacity_vs_live_current" for d in fdr_load["distinctions"])

    sub_pwr = match_attribute_intent("What is the power of substation SUB-VSP-002?", "substation")
    assert any(u["attribute"] == "live_power_mw" for u in sub_pwr["unavailable_attributes"])


# =============================================================================
# 2. Universal Entity Resolver Live DB Precedence Tests
# =============================================================================


@pytest.mark.asyncio
async def test_universal_resolver_all_tiers_and_ambiguity(db_session: AsyncSession):
    cr_res = UniversalEntityResolver(db_session, division_scope="ALL", caller_role="control_room")

    # Transformer 0129 -> TR-0129 -> DTS-VSP-0129
    for token, exp_tier in [
        ("DTS-VSP-0129", "exact_canonical_id"),
        ("TR-0129", "exact_display_code"),
        ("0129", "normalized_entity_id"),
        ("129", "normalized_entity_id"),
    ]:
        r = await cr_res.resolve(token, expected_entity_type="transformer")
        assert r.status == "RESOLVED"
        assert r.canonical_id == "DTS-VSP-0129"
        assert r.display_code == "TR-0129"
        assert r.resolution_tier == exp_tier

    # Pole P-05686 / 5686 / POL-VSP-005686
    for p_tok in ("POL-VSP-005686", "P-05686", "5686"):
        r_p = await cr_res.resolve(p_tok, expected_entity_type="pole")
        assert r_p.status == "RESOLVED"
        assert r_p.canonical_id == "POL-VSP-005686"

    # Cross-division block: Field Engineer South cannot resolve transformer 0129 (North)
    fe_south = UniversalEntityResolver(db_session, division_scope="VISAKHAPATNAM-SOUTH", caller_role="field_engineer")
    r_cross = await fe_south.resolve("0129", expected_entity_type="transformer")
    assert r_cross.status == "CROSS_DIVISION_DENIED"
    assert "VISAKHAPATNAM-NORTH" in (r_cross.denial_reason or "")

    # Customer Service restricted from physical transformers
    cs_res = UniversalEntityResolver(db_session, division_scope="ALL", caller_role="customer_service")
    r_cs = await cs_res.resolve("0129", expected_entity_type="transformer")
    assert r_cs.status == "ROLE_RESTRICTED"

    # Ambiguous suffix '832' with suffix_only=True returns max 5 candidates
    r_amb = await cr_res.resolve("832", expected_entity_type="consumer", suffix_only=True)
    assert r_amb.status == "AMBIGUOUS"
    assert len(r_amb.candidates) == 5

    # Missing ID -> clean NOT_FOUND
    r_miss = await cr_res.resolve("9999", expected_entity_type="transformer")
    assert r_miss.status == "NOT_FOUND"


# =============================================================================
# 3. End-to-End API Matrix Across Entities, Attributes & 5 Profiles
# =============================================================================


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "role,scope,query,expected_intent,expected_policy,expected_substrings",
    [
        # Transformer 0129 regression fix + attribute retrieval across authorized profiles
        ("control_room", "ALL", "What poles are connected to transformer 0129?", "get_poles_by_transformer", "PERMIT", ["DTS-VSP-0129", "TR-0129", "45"]),
        ("field_engineer", "VISAKHAPATNAM-NORTH", "Which poles are connected to transformer TR-0129?", "get_poles_by_transformer", "PERMIT", ["DTS-VSP-0129", "45"]),
        ("control_room", "ALL", "What is the capacity in kVA and status of transformer 0129?", "get_transformer_details", "PERMIT", ["DTS-VSP-0129", "63", "IN_SERVICE"]),
        ("auditor", "ALL", "What is the location, coordinates, and feeder of transformer 0129?", "get_transformer_details", "PERMIT", ["Madhurawada", "FDR-VSP-009", "DTS-VSP-0129"]),
        # Cross-division Field Engineer South -> DENY
        ("field_engineer", "VISAKHAPATNAM-SOUTH", "What poles are connected to transformer 0129?", "get_poles_by_transformer", "DENY", ["VISAKHAPATNAM-NORTH", "VISAKHAPATNAM-SOUTH"]),
        # Customer Service infrastructure block -> DENY
        ("customer_service", "ALL", "What poles are connected to transformer 0129?", "get_poles_by_transformer", "DENY", ["not authorized"]),
        # Pole attributes (canonical, short code P-05686, numeric 5686)
        ("field_engineer", "VISAKHAPATNAM-NORTH", "Show details and coordinates of pole P-05686.", "get_pole_details", "PERMIT", ["POL-VSP-005686", "P-05686", "DTS-VSP-0129"]),
        # Feeder attributes + derived thermal ceiling + unavailable live loading disclosure
        ("control_room", "ALL", "What is the operating voltage and max_capacity_amps of feeder FDR-VSP-009?", "get_feeder_downstream_tree", "PERMIT", ["FDR-VSP-009", "11.00", "400.00", "7.62 MVA"]),
        ("field_engineer", "VISAKHAPATNAM-NORTH", "What is the loading of feeder FDR-VSP-009?", "get_feeder_downstream_tree", "PERMIT", ["FDR-VSP-009", "400.00", "not available"]),
        # Substation attributes + unavailable live MW power disclosure
        ("auditor", "ALL", "What is the rated capacity and voltage of substation 002?", "get_substation_downstream_tree", "PERMIT", ["SUB-VSP-002", "33.00", "15.00"]),
        ("control_room", "ALL", "What is the power of substation SUB-VSP-002?", "get_substation_downstream_tree", "PERMIT", ["SUB-VSP-002", "15.00 MVA", "Not Available"]),
        # Consumer 832 normalized + role-based sanctioned_load_kw / PII handling
        ("field_engineer", "VISAKHAPATNAM-CENTRAL", "What is the sanctioned load and tariff category of consumer 832?", "get_consumer_outage_status", "PERMIT", ["CONS-VSP-0000832", "kW"]),
        ("customer_service", "ALL", "What is the sanctioned load of consumer 832?", "get_consumer_outage_status", "PERMIT", ["CONS-VSP-0000832", "redacted/unavailable"]),
        # Outage & Work Order via numeric / canonical forms
        ("control_room", "ALL", "Inspect outage 1 details and cause.", "get_outage_details", "PERMIT", ["OUT-VSP-ACT-0001"]),
        ("field_engineer", "VISAKHAPATNAM-CENTRAL", "Show crew and priority for work order 1.", "get_work_order_details", "PERMIT", ["WO-VSP-0001"]),
        ("customer_service", "ALL", "Show complaint 1 status.", "get_complaint_details", "PERMIT", ["CMP-VSP-00001"]),
    ],
)
async def test_data_driven_entity_attribute_matrix(
    async_client: AsyncClient,
    role: str,
    scope: str,
    query: str,
    expected_intent: str,
    expected_policy: str,
    expected_substrings: list[str],
):
    res = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": query, "workspace_context": {"active_tab": "console"}},
        headers=_auth(role, scope, sub=f"usr_{role}_{scope}"),
    )
    assert res.status_code == 200
    body = res.json()
    assert body["policy_decision"] == expected_policy
    assert body["resolved_intent"] == expected_intent
    expl_low = body["explanation"].lower()
    for sub in expected_substrings:
        assert sub.lower() in expl_low, f"Expected '{sub}' in explanation: {body['explanation']}"


@pytest.mark.asyncio
async def test_failure_classification_and_missing_id_no_directory_fallback(async_client: AsyncClient):
    """Missing entities return NOT_FOUND cleanly without arbitrary fallback or false DENY."""
    res_miss = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What poles are connected to transformer 9999?"},
        headers=_auth("control_room", "ALL"),
    )
    assert res_miss.status_code == 200
    d_miss = res_miss.json()
    assert d_miss["policy_decision"] == "PERMIT"
    assert d_miss["operational_status"] == "NOT_FOUND"
    assert d_miss["workspace_action"]["execution_status"] == "NOT_FOUND"
    assert "9999" in d_miss["explanation"]

    # Ambiguous suffix 'ending 832' surfaces <=5 candidates for clarification
    res_amb = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show customer accounts ending 832"},
        headers=_auth("control_room", "ALL"),
    )
    assert res_amb.status_code == 200
    d_amb = res_amb.json()
    assert d_amb["policy_decision"] == "PERMIT"
    assert len(d_amb["evidence"]["data"]["items"]) <= 5

    # Pure instantaneous SCADA telemetry returns DATA_UNAVAILABLE and zero false tools
    res_scada = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What is the live voltage reading and earth resistance on transformer 0129 right this second?"},
        headers=_auth("control_room", "ALL"),
    )
    assert res_scada.status_code == 200
    d_scada = res_scada.json()
    assert d_scada["policy_decision"] == "PERMIT"
    assert d_scada["resolved_intent"] is None
    assert d_scada["operational_status"] == "DATA_UNAVAILABLE"


# =============================================================================
# 4. Live Qwen3:4b-instruct End-to-End Verification
# =============================================================================


@pytest.mark.ollama_live
@pytest.mark.asyncio
async def test_live_qwen_transformer_0129_poles_and_feeder_distinction(async_client: AsyncClient):
    """Real Qwen3 4B Instruct resolves transformer 0129 poles & feeder loading honestly."""
    r1 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What poles are connected to transformer 0129?", "workspace_context": {"active_tab": "console"}},
        headers=_auth("control_room", "ALL", sub="usr_live_cr_0129"),
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["policy_decision"] == "PERMIT"
    assert d1["resolved_intent"] == "get_poles_by_transformer"
    assert "45" in d1["explanation"]
    assert "DTS-VSP-0129" in d1["explanation"]

    r2 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What is the capacity in kVA and feeder of transformer 0129?", "workspace_context": {"active_tab": "console"}},
        headers=_auth("field_engineer", "VISAKHAPATNAM-NORTH", sub="usr_live_fe_0129"),
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["policy_decision"] == "PERMIT"
    assert "DTS-VSP-0129" in d2["explanation"]
    assert "63" in d2["explanation"]
    assert "FDR-VSP-009" in d2["explanation"]
