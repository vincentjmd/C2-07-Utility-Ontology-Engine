"""Focused Deterministic & Live Qwen Regression Tests for Targeted USUE Update.

Covers all 9 required checks:
1. Consumer locality ID minimum, maximum and total count.
2. Exact numeric consumer identifier normalization and retrieval.
3. No substring false positives for numeric consumer IDs (and explicit contains opt-in).
4. Field Engineer North access-scope count and locality list.
5. Customer Service access-scope response without GIS leakage.
6. Explicit Local GIS navigation.
7. MVP Colony outage lookup.
8. Locality plus active-status filtering.
9. Structured result counts consistency (MVP Colony 0 active / 45 restored vs 95 North total).
10. One live Qwen3-4B-Instruct test per capability against utility_ontology_expanded_test.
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


def _auth(role: str = "control_room", div: str = "ALL", sub: str = "usr_usue_focused") -> dict:
    return {"Authorization": f"Bearer {_make_token(sub, role, div)}"}


def _fetch_tool_traces(request_id: str) -> list[dict]:
    db_url = settings.ADMIN_DATABASE_URL.replace("postgresql+psycopg2://", "postgresql://")
    with psycopg2.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT tool_name, tool_parameters, tool_policy_decision, records_returned_count, source_record_ids "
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
            "source_record_ids": r[4] or [],
        }
        for r in rows
    ]


@pytest_asyncio.fixture
async def async_client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


def test_tool_registry_inventory_unchanged():
    """Confirm all 21 tools and 9 Customer Service allowlist tools remain preserved."""
    assert len(tool_registry.list_all_tools()) == 21
    assert len(tool_registry.list_tools_for_role("customer_service")) == 9


# =============================================================================
# 1. Consumer ID Range & Account Count by Locality
# =============================================================================


@pytest.mark.asyncio
async def test_consumer_locality_id_range_and_counts(async_client: AsyncClient):
    """Verify locality consumer ID minimum, maximum, total count, contextual locality, and ambiguity clarification."""
    cr = _auth("control_room", "ALL")
    cs = _auth("customer_service", "ALL")

    for query_text, extra_ctx in [
        ("Which range of consumers exist in Madhurawada?", {}),
        ("From which consumer to which consumer exist in Madhurawada?", {}),
        ("What is the first and last consumer account in this locality?", {"map_area": "Madhurawada"}),
        ("How many consumer accounts are registered in Madhurawada?", {}),
    ]:
        r = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": query_text, "workspace_context": {"active_tab": "console", **extra_ctx}},
            headers=cr,
        )
        assert r.status_code == 200
        d = r.json()
        assert d["policy_decision"] == "PERMIT"
        assert d["tools_used"] == ["search_consumer_directory"]
        ev = d["evidence"]["data"]
        assert ev["total_matching"] == 1600
        assert ev["min_customer_id"] == "CONS-VSP-0003601"
        assert ev["max_customer_id"] == "CONS-VSP-0005200"
        assert ev["locality_filter"] == "Madhurawada"
        assert "CONS-VSP-0003601" in d["explanation"] and "CONS-VSP-0005200" in d["explanation"]

    # Customer Service gets same aggregate ID range with zero GIS coordinates or PII leaked
    r_cs = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Which range of consumers exist in Madhurawada?"},
        headers=cs,
    )
    assert r_cs.status_code == 200
    d_cs = r_cs.json()
    assert d_cs["evidence"]["data"]["min_customer_id"] == "CONS-VSP-0003601"
    assert d_cs["evidence"]["data"]["max_customer_id"] == "CONS-VSP-0005200"
    assert all("pole_id" not in it and "transformer_id" not in it for it in d_cs["evidence"]["data"]["items"])

    # Ambiguous wording between ID range vs load range prompts concise clarification
    r_amb = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What is the consumer range in Madhurawada?"},
        headers=cr,
    )
    assert r_amb.status_code == 200
    assert r_amb.json()["tools_used"] == []
    assert r_amb.json()["workspace_action"]["outcome_expectation"] == "CLARIFICATION_REQUIRED"


# =============================================================================
# 2 & 3. Exact Numeric Consumer Identifier Normalization & Zero Substring Leak
# =============================================================================


@pytest.mark.asyncio
async def test_exact_numeric_consumer_normalization_and_no_substring_false_positives(async_client: AsyncClient):
    """Verify consumer 832/1832/4132 resolve to exact single canonical records with zero substring matches."""
    cs = _auth("customer_service", "ALL", sub="usr_cs_exact_cid")

    cases = [
        ("What is the status of consumer 832?", "832", "CONS-VSP-0000832"),
        ("Show consumer 1832.", "1832", "CONS-VSP-0001832"),
        ("Find consumer 4132.", "4132", "CONS-VSP-0004132"),
        ("Inspect CONS-VSP-0000832.", "CONS-VSP-0000832", "CONS-VSP-0000832"),
    ]
    for query_text, expected_orig, expected_cid in cases:
        for tab in ("lookup", "connections"):
            r = await async_client.post(
                "/api/v1/gateway/query",
                json={"query": query_text, "workspace_context": {"active_tab": tab}},
                headers=cs,
            )
            assert r.status_code == 200
            d = r.json()
            assert d["policy_decision"] == "PERMIT"
            assert expected_cid in d["explanation"]
            assert "CONS-VSP-0002832" not in d["explanation"]
            assert "CONS-VSP-0003832" not in d["explanation"]
            if d["tools_used"] == ["search_consumer_directory"]:
                items = d["evidence"]["data"]["items"]
                assert len(items) == 1
                assert items[0]["customer_id"] == expected_cid
                tp = _fetch_tool_traces(d["request_id"])[0]["tool_parameters"]
                assert tp["match_mode"] == "exact" and tp["query"] == expected_cid
            else:
                cust = d["evidence"]["data"]["customer"]
                assert cust["customer_id"] == expected_cid
            meta = d["execution_trace"]["semantic_meta"]
            assert meta.get("normalized_consumer_id") == expected_cid
            assert meta.get("original_input_id") == expected_orig

    # Supply Path context routes consumer 832 to exact get_consumer_upstream_hierarchy
    r_sp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What is the status of consumer 832?", "workspace_context": {"active_tab": "supplypath"}},
        headers=cs,
    )
    assert r_sp.status_code == 200
    assert r_sp.json()["tools_used"] == ["get_consumer_upstream_hierarchy"]
    assert r_sp.json()["evidence"]["data"]["consumer"]["customer_id"] == "CONS-VSP-0000832"

    # Explicit substring request ("whose IDs contain 832") opts into contains matching across multiple accounts
    r_contains = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show me consumers whose IDs contain 832."},
        headers=cs,
    )
    assert r_contains.status_code == 200
    d_c = r_contains.json()
    assert d_c["tools_used"] == ["search_consumer_directory"]
    tp_c = _fetch_tool_traces(d_c["request_id"])[0]["tool_parameters"]
    assert tp_c["match_mode"] == "contains" and tp_c["query"] == "832"
    c_ids = [it["customer_id"] for it in d_c["evidence"]["data"]["items"]]
    assert len(c_ids) > 1 and all("832" in cid for cid in c_ids)

    # Unknown exact identifier -> truthful not-found with zero unfiltered directory fallback
    r_unk = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Inspect CONS-VSP-9999999.", "workspace_context": {"active_tab": "connections"}},
        headers=cs,
    )
    assert r_unk.status_code == 200
    d_unk = r_unk.json()
    if d_unk.get("evidence") and isinstance(d_unk["evidence"].get("data"), dict):
        assert d_unk["evidence"]["data"]["total_matching"] == 0
        assert d_unk["evidence"]["data"]["items"] == []


# =============================================================================
# 4 & 5. Profile-Aware Access-Scope Queries (FE North & Customer Service)
# =============================================================================


@pytest.mark.asyncio
async def test_access_scope_field_engineer_and_customer_service(async_client: AsyncClient):
    """Verify JWT-authoritative localities, count, area permission checks, and CS GIS minimization."""
    fen = _auth("field_engineer", "VISAKHAPATNAM-NORTH", sub="usr_fen_scope")
    fes = _auth("field_engineer", "VISAKHAPATNAM-SOUTH", sub="usr_fes_scope")
    cs = _auth("customer_service", "ALL", sub="usr_cs_scope")

    for q_text in (
        "How many areas do I have access to?",
        "Which localities am I authorized to inspect?",
        "What parts of the network can I access?",
        "Which division am I assigned to?",
    ):
        r = await async_client.post(
            "/api/v1/gateway/query",
            # Untrusted client context trying to mention Siripuram must never alter JWT scope
            json={"query": q_text, "workspace_context": {"active_tab": "gis", "map_area": "Siripuram"}},
            headers=fen,
        )
        assert r.status_code == 200
        d = r.json()
        assert d["tools_used"] == ["lookup_session_permissions"]
        ev = d["evidence"]["data"]
        assert ev["assigned_division"] == "VISAKHAPATNAM-NORTH"
        assert ev["authorized_localities_count"] == 2
        assert sorted(ev["authorized_localities"]) == ["MVP Colony", "Madhurawada"]
        assert "Siripuram" not in ev["authorized_localities"]
        assert "2 localities" in d["explanation"].lower() or "(2" in d["explanation"].lower()

    # Specific area permission check: FE North -> MVP Colony ALLOWED; FE South -> MVP Colony DENIED_DIVISION
    r_allow = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Am I allowed to inspect MVP Colony?"},
        headers=fen,
    )
    assert r_allow.status_code == 200
    assert r_allow.json()["evidence"]["data"]["target_area_check"]["decision"] == "ALLOWED"

    r_deny = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Am I allowed to inspect MVP Colony?"},
        headers=fes,
    )
    assert r_deny.status_code == 200
    assert r_deny.json()["evidence"]["data"]["target_area_check"]["decision"] == "DENIED_DIVISION"

    # Customer Service access scope discloses 0 GIS localities and zero coordinates/GIS leakage
    r_cs = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "How many areas do I have access to?"},
        headers=cs,
    )
    assert r_cs.status_code == 200
    d_cs = r_cs.json()
    assert d_cs["tools_used"] == ["lookup_session_permissions"]
    ev_cs = d_cs["evidence"]["data"]
    assert ev_cs["gis_access_restricted"] is True
    assert ev_cs["authorized_localities"] == []
    assert ev_cs["authorized_localities_count"] == 0
    assert "restricted" in d_cs["explanation"].lower()


# =============================================================================
# 6, 7, 8 & 9. Explicit Local GIS Navigation, MVP Colony & Active Outages
# =============================================================================


@pytest.mark.asyncio
async def test_local_gis_navigation_mvp_colony_outages_and_count_consistency(async_client: AsyncClient):
    """Verify Local GIS navigation, MVP Colony 45 restored outages, Madhurawada active sync, and 95 vs 0 count parity."""
    fen = _auth("field_engineer", "VISAKHAPATNAM-NORTH", sub="usr_fen_gis")
    cs = _auth("customer_service", "ALL", sub="usr_cs_gis_nav")

    # 6a. Explicit Local GIS / local map navigation for FE North
    for nav_q in ("Show me on the Local GIS.", "Open the local map."):
        r_nav = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": nav_q, "workspace_context": {"active_tab": "overview"}},
            headers=fen,
        )
        assert r_nav.status_code == 200
        wa = r_nav.json()["workspace_action"]
        assert wa["action_type"] == "NAVIGATE_TO_FEATURE"
        assert wa["target_tab"] == "gis"
        assert wa["outcome_expectation"] == "APPLY"

    # 6b. Customer Service Local GIS navigation is denied cleanly without leaking map views
    r_cs_nav = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show me on the Local GIS.", "workspace_context": {"active_tab": "lookup"}},
        headers=cs,
    )
    assert r_cs_nav.status_code == 200
    assert r_cs_nav.json()["policy_decision"] == "DENY"

    # 7. MVP Colony outages lookup returns all 45 restored outages (not 0)
    r_mvp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show me the outages in MVP Colony."},
        headers=fen,
    )
    assert r_mvp.status_code == 200
    d_mvp = r_mvp.json()
    assert d_mvp["tools_used"] == ["get_outage_affected_transformers"]
    tp_mvp = _fetch_tool_traces(d_mvp["request_id"])[0]["tool_parameters"]
    assert tp_mvp["area_name"] == "MVP Colony" and tp_mvp["status_filter"] == "ALL"
    assert d_mvp["evidence"]["data"]["matching_outage_records_count"] == 45

    # 8. Combined Local GIS navigation + Madhurawada active outages highlight
    r_mad = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Take me to Local GIS and highlight active outages in Madhurawada.", "workspace_context": {"active_tab": "overview"}},
        headers=fen,
    )
    assert r_mad.status_code == 200
    d_mad = r_mad.json()
    wa_mad = d_mad["workspace_action"]
    assert wa_mad["action_type"] == "NAVIGATE_TO_FEATURE" and wa_mad["target_tab"] == "gis"
    assert d_mad["visualization"]["action"] == "HIGHLIGHT_AFFECTED_ASSETS"
    assert d_mad["visualization"]["status_filter"] == "ACTIVE"
    assert len(d_mad["visualization"]["asset_ids"]) == 20

    # 9. Count utility entities MVP Colony ACTIVE explicitly disambiguates 0 filtered active from 95 division total
    r_cnt_mvp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "How many active outages are in MVP Colony?"},
        headers=fen,
    )
    assert r_cnt_mvp.status_code == 200
    ev_cnt = r_cnt_mvp.json()["evidence"]["data"]
    assert ev_cnt["count"] == 0
    assert ev_cnt["active_count"] == 0
    assert ev_cnt["restored_count"] == 45
    assert ev_cnt["total_domain_records"] == 95
    assert "0 active, 45 restored" in r_cnt_mvp.json()["explanation"].lower()


# =============================================================================
# 10. Live Qwen3-4B-Instruct End-to-End Verification per Capability
# =============================================================================


@pytest.mark.ollama_live
@pytest.mark.asyncio
async def test_qwen_live_usue_targeted_capabilities(async_client: AsyncClient):
    """Live Qwen3-4B-Instruct verification against utility_ontology_expanded_test for all capabilities."""
    cs = _auth("customer_service", "ALL", sub="usr_cs_live_832")
    fen = _auth("field_engineer", "VISAKHAPATNAM-NORTH", sub="usr_fen_live_cov")

    # Cap A: Live Consumer 832 exact resolution (ZERO substring matches)
    r_832 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What is the status of consumer 832?", "workspace_context": {"active_tab": "lookup"}},
        headers=cs,
    )
    assert r_832.status_code == 200
    d_832 = r_832.json()
    assert d_832["policy_decision"] == "PERMIT"
    assert "CONS-VSP-0000832" in d_832["explanation"]
    assert "CONS-VSP-0001832" not in d_832["explanation"]
    if d_832["tools_used"] == ["search_consumer_directory"]:
        assert [it["customer_id"] for it in d_832["evidence"]["data"]["items"]] == ["CONS-VSP-0000832"]
    else:
        assert d_832["evidence"]["data"]["customer"]["customer_id"] == "CONS-VSP-0000832"

    # Cap B: Live locality consumer ID range query
    r_loc = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Which range of consumers exist in Madhurawada?", "workspace_context": {"active_tab": "connections"}},
        headers=cs,
    )
    assert r_loc.status_code == 200
    d_loc = r_loc.json()
    assert d_loc["tools_used"] == ["search_consumer_directory"]
    assert d_loc["evidence"]["data"]["total_matching"] == 1600
    assert d_loc["evidence"]["data"]["min_customer_id"] == "CONS-VSP-0003601"
    assert d_loc["evidence"]["data"]["max_customer_id"] == "CONS-VSP-0005200"

    # Cap C: Live FE North access-scope query
    r_acc = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "How many areas do I have access to?", "workspace_context": {"active_tab": "overview"}},
        headers=fen,
    )
    assert r_acc.status_code == 200
    d_acc = r_acc.json()
    assert d_acc["tools_used"] == ["lookup_session_permissions"]
    assert sorted(d_acc["evidence"]["data"]["authorized_localities"]) == ["MVP Colony", "Madhurawada"]
    assert d_acc["evidence"]["data"]["authorized_localities_count"] == 2

    # Cap D: Live FE North Local GIS + Madhurawada outages navigation + highlight
    r_gis = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Take me to Local GIS and highlight active outages in Madhurawada.", "workspace_context": {"active_tab": "overview"}},
        headers=fen,
    )
    assert r_gis.status_code == 200
    d_gis = r_gis.json()
    assert d_gis["workspace_action"]["action_type"] == "NAVIGATE_TO_FEATURE"
    assert d_gis["workspace_action"]["target_tab"] == "gis"
    assert len(d_gis["visualization"]["asset_ids"]) == 20
