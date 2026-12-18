"""Focused Regression Tests & Live Qwen Smoke Test for Profile-Aware Range Queries.

Validates:
1. Inclusive numeric ranges (SQL count + sample record validation).
2. Exclusive lower/upper boundaries vs inclusive boundary differences.
3. Date/time ranges, time-of-day windows (IST), min/max, and range comparisons.
4. Combined division + status + date interval constraint preservation.
5. Profile restrictions (Control Room, Field Engineer division/domain, CS GIS restriction, Auditor PII masking).
6. Missing/unsupported attributes, conceptual normal-range discrimination, and ambiguous bounds clarification.
7. Live natural-language Qwen3-4B-Instruct smoke test with unfamiliar range formulation.
"""

from datetime import datetime, timedelta, timezone
import jwt
import psycopg2
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from backend.app.config import settings
from backend.app.gateway.tool_registry import tool_registry
from backend.app.main import app


def _fetch_tool_traces(request_id: str) -> list[dict]:
    """Read logged tool_parameters directly from audit.tool_execution_trace on the test DB."""
    db_url = settings.ADMIN_DATABASE_URL.replace("postgresql+psycopg2://", "postgresql://")
    with psycopg2.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT tool_name, tool_parameters, tool_policy_decision, records_returned_count "
                "FROM audit.tool_execution_trace WHERE request_id = %s::uuid ORDER BY step_index ASC;",
                (request_id,),
            )
            rows = cur.fetchall()
    return [
        {
            "tool_name": r[0],
            "tool_parameters": r[1] or {},
            "tool_policy_decision": r[2],
            "records_returned_count": r[3],
        }
        for r in rows
    ]


def _make_token(sub: str, role: str, division_scope: str) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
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


def _auth(role: str = "control_room", div: str = "ALL", sub: str = "usr_range_test") -> dict:
    return {"Authorization": f"Bearer {_make_token(sub, role, div)}"}


@pytest_asyncio.fixture
async def async_client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


def test_tool_registry_inventory_unchanged():
    """Confirm all 21 total tools and 9 Customer Service tools remain intact."""
    assert len(tool_registry.list_all_tools()) == 21
    assert len(tool_registry.list_tools_for_role("customer_service")) == 9


# =============================================================================
# 1 & 2. Inclusive Numeric Ranges vs Exclusive Lower/Upper Boundaries
# =============================================================================


@pytest.mark.asyncio
async def test_inclusive_and_exclusive_numeric_consumer_load_ranges(async_client: AsyncClient):
    """Verify inclusive [25, 50] kW vs exclusive (50, 100) kW queries execute exact SQL filters and return matching rows."""
    cr = _auth("control_room", "ALL")

    r_incl = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Find consumers with sanctioned load between 25 and 50 kW."},
        headers=cr,
    )
    assert r_incl.status_code == 200
    d_incl = r_incl.json()
    assert d_incl["policy_decision"] == "PERMIT"
    assert d_incl["tools_used"] == ["search_consumer_directory"]

    rf_incl = d_incl["execution_trace"]["semantic_frame"]["constraints"]["range_filter"]
    assert rf_incl["attribute"] == "sanctioned_load_kw"
    assert rf_incl["lower_bound"] == 25.0 and rf_incl["upper_bound"] == 50.0
    assert rf_incl["lower_inclusive"] is True and rf_incl["upper_inclusive"] is True

    trace_incl = _fetch_tool_traces(d_incl["request_id"])[0]
    assert trace_incl["tool_parameters"]["min_load_kw"] == 25.0
    assert trace_incl["tool_parameters"]["max_load_kw"] == 50.0
    assert trace_incl["tool_parameters"]["min_inclusive"] is True
    assert trace_incl["tool_parameters"]["max_inclusive"] is True

    ev_incl = d_incl["evidence"]["data"]
    assert 0 < ev_incl["total_matching"] < 12001
    items_incl = ev_incl["items"]
    assert len(items_incl) > 0
    assert all(25.0 <= float(it["sanctioned_load_kw"]) <= 50.0 for it in items_incl)

    # Exclusive bounds: strictly above 50 and below 100 kW
    r_excl = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show consumers above 50 and below 100 kW."},
        headers=cr,
    )
    assert r_excl.status_code == 200
    d_excl = r_excl.json()
    assert d_excl["tools_used"] == ["search_consumer_directory"]
    trace_excl = _fetch_tool_traces(d_excl["request_id"])[0]["tool_parameters"]
    assert trace_excl["min_load_kw"] == 50.0 and trace_excl["max_load_kw"] == 100.0
    assert trace_excl["min_inclusive"] is False and trace_excl["max_inclusive"] is False
    ev_excl = d_excl["evidence"]["data"]
    assert 0 < ev_excl["total_matching"] < 12001
    assert all(50.0 < float(it["sanctioned_load_kw"]) < 100.0 for it in ev_excl["items"])


@pytest.mark.asyncio
async def test_inclusive_vs_exclusive_transformer_capacity_difference(async_client: AsyncClient):
    """Verify SQL >= 25 kVA strictly exceeds SQL > 25 kVA by the count of 25 kVA transformers, and (25, 500) excludes endpoints."""
    cr = _auth("control_room", "ALL")

    r_ge = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Count transformers with capacity at least 25 kVA."},
        headers=cr,
    )
    r_gt = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Count transformers with capacity greater than 25 kVA."},
        headers=cr,
    )
    r_strict = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Find transformers with capacity above 25 and below 500 kVA."},
        headers=cr,
    )
    assert r_ge.status_code == 200 and r_gt.status_code == 200 and r_strict.status_code == 200
    cnt_ge = r_ge.json()["evidence"]["data"]["count"]
    cnt_gt = r_gt.json()["evidence"]["data"]["count"]
    assert cnt_ge == 300
    assert cnt_gt < cnt_ge

    d_strict = r_strict.json()
    tr_strict = _fetch_tool_traces(d_strict["request_id"])[0]["tool_parameters"]
    assert tr_strict["min_value"] == 25.0 and tr_strict["max_value"] == 500.0
    assert tr_strict["min_inclusive"] is False and tr_strict["max_inclusive"] is False
    strict_samples = d_strict["evidence"]["data"].get("sample_records") or []
    assert len(strict_samples) > 0
    assert all(25.0 < float(s["capacity_kva"]) < 500.0 for s in strict_samples)


# =============================================================================
# 3. Date/Time Ranges, Min/Max & Range Comparisons
# =============================================================================


@pytest.mark.asyncio
async def test_datetime_timeofday_minmax_and_comparison_ranges(async_client: AsyncClient):
    """Test time-of-day IST window, beginning-to-end-of-month, SQL min/max, and range comparison."""
    cr = _auth("control_room", "ALL")
    cs = _auth("customer_service", "ALL")

    # 3a. Time-of-day window on complaints
    r_tod = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "How many complaints were registered between 10 AM and 2 PM?"},
        headers=cs,
    )
    assert r_tod.status_code == 200
    d_tod = r_tod.json()
    assert d_tod["policy_decision"] == "PERMIT"
    assert d_tod["tools_used"] == ["get_complaint_details"]
    tp_tod = _fetch_tool_traces(d_tod["request_id"])[0]["tool_parameters"]
    assert tp_tod["time_from"] == "10:00" and tp_tod["time_to"] == "14:00"
    assert tp_tod["timezone"] == "Asia/Kolkata"
    ev_tod = d_tod["evidence"]["data"]
    assert 0 <= ev_tod["total_count"] <= 550

    # 3b. Beginning to end of November on outages
    r_nov = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show outages from the beginning of November until the end of the month."},
        headers=cr,
    )
    assert r_nov.status_code == 200
    d_nov = r_nov.json()
    assert d_nov["tools_used"] == ["get_outage_breakdown"]
    tp_nov = _fetch_tool_traces(d_nov["request_id"])[0]["tool_parameters"]
    assert tp_nov["start_date"] == "2026-11-01" and tp_nov["end_date"] == "2026-11-30"
    ev_nov = d_nov["evidence"]["data"]
    assert 0 < ev_nov["grand_total"] < 300
    assert all(
        "2026-11-" in str(o.get("outage_start_at") or "")
        for o in (ev_nov.get("outages") or [])
    )

    # 3c. SQL minimum and maximum calculation
    r_mm = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Give me the minimum and maximum sanctioned load values for consumers."},
        headers=cs,
    )
    assert r_mm.status_code == 200
    d_mm = r_mm.json()
    rs_mm = d_mm["evidence"]["data"]["range_stats"]
    assert rs_mm["min_value"] == 1.0
    assert rs_mm["max_value"] == 99.75

    # 3d. Compare how many records fall into each range (< 50 vs >= 50 kW)
    r_cmp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Compare how many consumers have sanctioned load below 50 kW versus at least 50 kW."},
        headers=cr,
    )
    assert r_cmp.status_code == 200
    d_cmp = r_cmp.json()
    assert d_cmp["tools_used"] == ["search_consumer_directory", "search_consumer_directory"]
    s0 = d_cmp["evidence"]["steps"][0]["result"]["data"]
    s1 = d_cmp["evidence"]["steps"][1]["result"]["data"]
    assert s0["total_matching"] + s1["total_matching"] == 12001


# =============================================================================
# 4. Combined Division + Status + Date Interval Preservation
# =============================================================================


@pytest.mark.asyncio
async def test_combined_division_status_and_date_constraints_preserved(async_client: AsyncClient):
    """Verify division + status + date interval are all preserved without dropping any constraint."""
    cr = _auth("control_room", "ALL")

    r = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show me active outages in North Division between November 1 and November 30."},
        headers=cr,
    )
    assert r.status_code == 200
    d = r.json()
    assert d["policy_decision"] == "PERMIT"
    assert d["tools_used"] == ["get_outage_breakdown"]

    sf = d["execution_trace"]["semantic_frame"]
    assert sf["constraints"]["division"] == "VISAKHAPATNAM-NORTH"
    assert sf["constraints"]["status_filter"] == "ACTIVE"
    rf = sf["constraints"]["range_filter"]
    assert rf["lower_bound"] == "2026-11-01" and rf["upper_bound"] == "2026-11-30"

    tp = _fetch_tool_traces(d["request_id"])[0]["tool_parameters"]
    assert tp["division"] == "VISAKHAPATNAM-NORTH"
    assert tp["status_filter"] == "ACTIVE"
    assert tp["start_date"] == "2026-11-01" and tp["end_date"] == "2026-11-30"

    ev = d["evidence"]["data"]
    assert list(ev["breakdown"].keys()) == ["VISAKHAPATNAM-NORTH"]
    assert ev["total_restored"] == 0 or ev.get("status_filter") == "ACTIVE"
    outages = ev.get("outages") or []
    assert len(outages) > 0
    assert all(
        o["division_id"] == "VISAKHAPATNAM-NORTH"
        and o["status"] == "ACTIVE"
        and str(o["outage_start_at"]).startswith("2026-11-")
        for o in outages
    )


# =============================================================================
# 5. Profile Restrictions on Range Queries
# =============================================================================


@pytest.mark.asyncio
async def test_profile_restrictions_on_range_queries(async_client: AsyncClient):
    """Verify RBAC/division isolation, CS GIS protection, FE boundary, and Auditor PII masking on range queries."""
    cs = _auth("customer_service", "ALL", sub="usr_cs_rng")
    fe_south = _auth("field_engineer", "VISAKHAPATNAM-SOUTH", sub="usr_fes_rng")
    auditor = _auth("auditor", "ALL", sub="usr_aud_rng")

    # 5a. Customer Service must NEVER retrieve GIS transformer kVA specs or coordinates via range queries
    r_cs_gis = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Find transformers with capacity between 100 and 500 kVA."},
        headers=cs,
    )
    assert r_cs_gis.status_code == 200
    d_cs_gis = r_cs_gis.json()
    assert d_cs_gis["evidence"] is None
    assert d_cs_gis["policy_decision"] == "DENY" or "restricted" in d_cs_gis["explanation"].lower()
    assert d_cs_gis.get("visualization") is None

    # 5b. Customer Service permitted consumer load range omits GIS coordinates/pole/transformer IDs and personal PII
    r_cs_cons = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Find consumers with sanctioned load between 25 and 50 kW."},
        headers=cs,
    )
    assert r_cs_cons.status_code == 200
    d_cs_cons = r_cs_cons.json()
    assert d_cs_cons["policy_decision"] == "PERMIT"
    cs_items = d_cs_cons["evidence"]["data"]["items"]
    assert len(cs_items) > 0
    for item in cs_items:
        assert "pole_id" not in item and "transformer_id" not in item
        assert "customer_name" not in item and "billing_address" not in item
        assert 25.0 <= float(item["sanctioned_load_kw"]) <= 50.0

    # 5c. Field Engineer South requesting North Division outage date range -> DENY
    r_fe_cross = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show me active outages in North Division between November 1 and November 30."},
        headers=fe_south,
    )
    assert r_fe_cross.status_code == 200
    assert r_fe_cross.json()["policy_decision"] == "DENY"

    # 5d. Field Engineer querying complaints time range -> PolicyEngine DENY
    r_fe_cmp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "How many complaints were registered between 10 AM and 2 PM?"},
        headers=fe_south,
    )
    assert r_fe_cmp.status_code == 200
    assert r_fe_cmp.json()["policy_decision"] == "DENY"

    # 5e. Regulatory Auditor consumer load range -> PERMIT with PII masked
    r_aud = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Find consumers with sanctioned load between 25 and 50 kW."},
        headers=auditor,
    )
    assert r_aud.status_code == 200
    d_aud = r_aud.json()
    assert d_aud["policy_decision"] == "PERMIT"
    aud_items = d_aud["evidence"]["data"]["items"]
    assert len(aud_items) > 0
    assert all("customer_name" not in i and "billing_address" not in i and "contact_phone_mask" not in i for i in aud_items)


# =============================================================================
# 6. Unsupported Attributes, Conceptual Normal Range & Ambiguity Clarification
# =============================================================================


@pytest.mark.asyncio
async def test_unsupported_attribute_conceptual_range_and_ambiguity(async_client: AsyncClient):
    """Verify unsupported attributes, normal-range conceptual questions, and vague range clarification."""
    cr = _auth("control_room", "ALL")

    # 6a. Unsupported attribute (temperature telemetry)
    r_unsup = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Find transformers with oil temperature between 60 and 80 degrees."},
        headers=cr,
    )
    assert r_unsup.status_code == 200
    d_unsup = r_unsup.json()
    assert d_unsup["tools_used"] == []
    assert "temperature" in d_unsup["explanation"].lower()

    # 6b. Conceptual question asking normal operating range (not a live filter)
    r_conc = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What is the normal operating voltage range for a feeder?"},
        headers=cr,
    )
    assert r_conc.status_code == 200
    d_conc = r_conc.json()
    assert d_conc["tools_used"] == []
    rf_conc = d_conc["execution_trace"]["semantic_frame"]["constraints"]["range_filter"]
    assert rf_conc["is_conceptual_normal_range"] is True
    assert "11kv" in d_conc["explanation"].lower() or "11 kv" in d_conc["explanation"].lower()

    # 6c. Ambiguous ungrounded range prompts -> CLARIFICATION_REQUIRED with zero false execution
    for q_amb in (
        "Show me outages between these two dates.",
        "Which consumers fall within this range?",
        "Find transformers with values between X and Y.",
        "Show records above 50 and below 100.",
    ):
        r_amb = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": q_amb, "workspace_context": {"active_tab": "console"}},
            headers=cr,
        )
        assert r_amb.status_code == 200
        d_amb = r_amb.json()
        assert d_amb["tools_used"] == [], f"Expected zero tools for ambiguous '{q_amb}', got {d_amb['tools_used']}"
        assert d_amb["execution_trace"]["semantic_frame"]["is_ambiguous"] is True
        assert d_amb["workspace_action"]["outcome_expectation"] == "CLARIFICATION_REQUIRED"


# =============================================================================
# 7. Live Qwen3-4B-Instruct Natural-Language Smoke Test (Unfamiliar Range Query)
# =============================================================================


@pytest.mark.ollama_live
@pytest.mark.asyncio
async def test_qwen_live_unfamiliar_natural_language_range_smoke(async_client: AsyncClient):
    """Live Ollama Qwen3-4B-Instruct verification on an unfamiliar range formulation."""
    cs = _auth("customer_service", "ALL", sub="usr_cs_qwen_range_live")

    r = await async_client.post(
        "/api/v1/gateway/query",
        json={
            "query": "Which subscriber accounts carry a sanctioned demand strictly greater than 50 kW and under 95 kW?",
            "workspace_context": {"active_tab": "connections"},
        },
        headers=cs,
    )
    assert r.status_code == 200
    d = r.json()
    assert d["policy_decision"] == "PERMIT"
    assert d["tools_used"] == ["search_consumer_directory"]

    tp = _fetch_tool_traces(d["request_id"])[0]["tool_parameters"]
    assert tp["min_load_kw"] == 50.0 and tp["max_load_kw"] == 95.0
    assert tp["min_inclusive"] is False and tp["max_inclusive"] is False

    ev = d["evidence"]["data"]
    assert 0 < ev["total_matching"] < 12001
    items = ev["items"]
    assert len(items) > 0
    for item in items:
        assert 50.0 < float(item["sanctioned_load_kw"]) < 95.0
        assert "pole_id" not in item and "transformer_id" not in item
        assert "customer_name" not in item and "billing_address" not in item
