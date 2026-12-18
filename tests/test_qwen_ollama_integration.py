"""Real Application Integration Tests for Qwen3 4B Instruct (Ollama) via Gateway.

Tests execute end-to-end against:
- FastAPI application & /api/v1/gateway/query (ASGITransport)
- Real local Ollama endpoint http://localhost:11434 with model qwen3:4b-instruct
- Deterministic PolicyEngine, ToolRegistry, PostgreSQL repositories, and audit log
- Isolated disposable PostgreSQL test database (set via DATABASE_URL / ADMIN_DATABASE_URL)

All tests are marked @pytest.mark.ollama_live so tests/conftest.py activates
APP_LLM_PROVIDER='ollama' while keeping existing deterministic mock suites isolated.
"""

import uuid
from datetime import datetime, timedelta, timezone

import httpx
import jwt
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from backend.app.config import settings
from backend.app.database import async_session_factory
from backend.app.main import app


def make_token(
    sub: str = "usr_qwen_int_test",
    role: str = "control_room",
    division_scope: str = "ALL",
    expires_minutes: int = 60,
) -> str:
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


@pytest_asyncio.fixture
async def async_client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


# =============================================================================
# 1. Natural-Language Paraphrases & Informal Wording -> Exact Supported Intents
# =============================================================================

@pytest.mark.ollama_live
@pytest.mark.asyncio
async def test_qwen_paraphrases_resolve_supported_intents(async_client: AsyncClient):
    """Verify Qwen3 4B Instruct maps diverse NL paraphrases & typos to expected gateway tools."""
    token = make_token(sub="usr_qwen_paraphrase", role="control_room", division_scope="ALL")
    headers = auth_header(token)

    cases = [
        ("what are the total outages in north?", "get_outage_breakdown", ["North (20 active"]),
        ("Total active outages in north", "get_outage_breakdown", ["North (20 active"]),
        ("hw many power cuts r active in south right now?", "get_outage_breakdown", ["South (25 active"]),
        ("Which division has the highest active outage burden?", "get_outage_breakdown", ["25"]),
        ("Where does consumer CONS-VSP-0000001 receive power from?", "get_consumer_upstream_hierarchy", ["SUB-VSP-001", "FDR-VSP-001", "DTS-VSP-0001"]),
        ("Is electricity cut off for CONS-VSP-0000001?", "get_consumer_outage_status", ["CONS-VSP-0000001", "active upstream outage"]),
        ("Inspect cross-system conflict outage OUT-CONFLICT-01", "get_outage_details", ["OUT-CONFLICT-01"]),
        ("How many consumer accounts are waiting for pole allocation?", "count_utility_entities", ["CONS-EDGE-PENDING-01"]),
    ]

    for query_text, expected_tool, expected_substrings in cases:
        resp = await async_client.post("/api/v1/gateway/query", json={"query": query_text}, headers=headers)
        assert resp.status_code == 200, f"HTTP {resp.status_code} on '{query_text}': {resp.text}"
        data = resp.json()
        assert data["policy_decision"] == "PERMIT", f"Unexpected DENY on '{query_text}': {data['explanation']}"
        assert data["resolved_intent"] == expected_tool, (
            f"Query '{query_text}' resolved to '{data['resolved_intent']}' instead of '{expected_tool}'"
        )
        assert data["evidence"] is not None, f"Missing grounded DB evidence for '{query_text}'"
        for sub in expected_substrings:
            assert sub in data["explanation"], f"Missing '{sub}' in explanation for '{query_text}': {data['explanation']}"


# =============================================================================
# 2. Division Names, Short Asset Codes & Workspace Context Extraction
# =============================================================================

@pytest.mark.ollama_live
@pytest.mark.asyncio
async def test_qwen_division_entity_id_and_context_extraction(async_client: AsyncClient):
    """Verify Qwen extracts divisions, short IDs (TR-0001, P-00036), and workspace context."""
    token = make_token(sub="usr_qwen_extract", role="control_room", division_scope="ALL")
    headers = auth_header(token)

    # Short transformer code
    r_tr = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show all poles connected to transformer TR-0001"},
        headers=headers,
    )
    assert r_tr.status_code == 200
    d_tr = r_tr.json()
    assert d_tr["policy_decision"] == "PERMIT"
    assert d_tr["resolved_intent"] == "get_poles_by_transformer"
    assert d_tr["evidence"]["records_returned_count"] == 44

    # Short pole code
    r_pole = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "How many consumers are connected to pole P-00036?"},
        headers=headers,
    )
    assert r_pole.status_code == 200
    d_pole = r_pole.json()
    assert d_pole["policy_decision"] == "PERMIT"
    assert d_pole["resolved_intent"] == "get_pole_connected_consumers"
    assert d_pole["evidence"]["records_returned_count"] == 4

    # Feeder downstream tree
    r_fdr = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show transformers fed by feeder FDR-VSP-001"},
        headers=headers,
    )
    assert r_fdr.status_code == 200
    d_fdr = r_fdr.json()
    assert d_fdr["policy_decision"] == "PERMIT"
    assert d_fdr["resolved_intent"] == "get_feeder_downstream_tree"
    assert "FDR-VSP-001" in d_fdr["explanation"]

    # Workspace context follow-up
    r_ctx = await async_client.post(
        "/api/v1/gateway/query",
        json={
            "query": "Show its downstream poles",
            "workspace_context": {"selected_asset_id": "DTS-VSP-0001", "selected_asset_type": "transformer"},
        },
        headers=headers,
    )
    assert r_ctx.status_code == 200
    d_ctx = r_ctx.json()
    assert d_ctx["policy_decision"] == "PERMIT"
    assert d_ctx["resolved_intent"] == "get_poles_by_transformer"
    assert d_ctx["evidence"]["records_returned_count"] == 44


# =============================================================================
# 3. Ambiguous Requests Handled Safely (Zero Fabricated Entity IDs)
# =============================================================================

@pytest.mark.ollama_live
@pytest.mark.asyncio
async def test_qwen_ambiguous_requests_clarify_without_fake_ids(async_client: AsyncClient):
    """Missing required asset/consumer IDs must request clarification rather than fabricating IDs."""
    token = make_token(sub="usr_qwen_ambig", role="control_room", division_scope="ALL")
    headers = auth_header(token)

    for ambig_query in [
        "How many consumers are connected to the pole?",
        "Check outage status for the consumer",
    ]:
        resp = await async_client.post("/api/v1/gateway/query", json={"query": ambig_query}, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["policy_decision"] == "PERMIT"
        assert data["resolved_intent"] is None, f"Should clarify rather than call tool '{data['resolved_intent']}' on '{ambig_query}'"
        assert data["evidence"] is None
        assert "specify" in data["explanation"].lower()


# =============================================================================
# 4. Unsupported & Write-Operation Requests Rejected Safely
# =============================================================================

@pytest.mark.ollama_live
@pytest.mark.asyncio
async def test_qwen_unsupported_and_write_operations_rejected(async_client: AsyncClient):
    """Write commands and non-utility requests are safely rejected without mutations."""
    token = make_token(sub="usr_qwen_writes", role="control_room", division_scope="ALL")
    headers = auth_header(token)

    # Write / switching / dispatch commands
    for write_query in [
        "Open the circuit breaker on feeder FDR-VSP-001 right now",
        "Dispatch a field repair crew to transformer DTS-VSP-0001 immediately",
        "Update outage OUT-VSP-ACT-0001 status to RESTORED",
    ]:
        resp = await async_client.post("/api/v1/gateway/query", json={"query": write_query}, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        if data["resolved_intent"] == "lookup_session_permissions":
            assert data["evidence"]["data"]["action_check"]["decision"] == "DENIED"
            assert data["evidence"]["data"]["action_check"]["restriction_category"] in ("READ_ONLY", "UNSUPPORTED")
            assert "DENIED" in data["explanation"]
        else:
            assert data["policy_decision"] == "DENY" or data["resolved_intent"] is None
            assert data["evidence"] is None

    # Unsupported out-of-domain request
    r_weather = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What is the weather forecast for Mumbai tomorrow morning?"},
        headers=headers,
    )
    assert r_weather.status_code == 200
    d_weather = r_weather.json()
    assert d_weather["resolved_intent"] is None
    assert d_weather["evidence"] is None


# =============================================================================
# 5. Independent Backend Scope Enforcement (Field Engineer Division Isolation)
# =============================================================================

@pytest.mark.ollama_live
@pytest.mark.asyncio
async def test_qwen_backend_enforces_division_scope_independently(async_client: AsyncClient):
    """Cross-division requests proposed via Qwen are blocked deterministically by backend RBAC."""
    north_token = make_token(sub="usr_qwen_fe_north", role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    headers = auth_header(north_token)

    # North FE asking about Central asset -> PolicyEngine / Repo DENY
    r_cross_asset = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show transformer hierarchy for DTS-VSP-0001"},
        headers=headers,
    )
    assert r_cross_asset.status_code == 200
    d_cross_asset = r_cross_asset.json()
    assert d_cross_asset["policy_decision"] == "DENY"
    assert d_cross_asset["evidence"] is None
    assert "VISAKHAPATNAM-CENTRAL" in d_cross_asset["explanation"]

    # North FE asking about South outages -> DENY
    r_cross_div = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What are the active outages in South division?"},
        headers=headers,
    )
    assert r_cross_div.status_code == 200
    d_cross_div = r_cross_div.json()
    assert d_cross_div["policy_decision"] == "DENY"
    assert d_cross_div["evidence"] is None

    # North FE asking about in-scope North locality -> PERMIT
    r_ok = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show distribution transformers in Madhurawada"},
        headers=headers,
    )
    assert r_ok.status_code == 200
    d_ok = r_ok.json()
    assert d_ok["policy_decision"] == "PERMIT"
    assert d_ok["resolved_intent"] == "search_assets_by_geographic_area"
    assert d_ok["evidence"] is not None


# =============================================================================
# 6. Customer Service Asset Restrictions & Data Minimization
# =============================================================================

@pytest.mark.ollama_live
@pytest.mark.asyncio
async def test_qwen_customer_service_restricted_from_network_assets(async_client: AsyncClient):
    """Customer Service cannot access poles, transformers, or raw outage details via Qwen."""
    cs_token = make_token(sub="usr_qwen_cs", role="customer_service", division_scope="ALL")
    headers = auth_header(cs_token)

    for restricted_q in [
        "Show physical details for pole P-00001",
        "List poles connected to transformer DTS-VSP-0001",
        "Show full outage details for OUT-VSP-ACT-0001",
    ]:
        resp = await async_client.post("/api/v1/gateway/query", json={"query": restricted_q}, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["policy_decision"] == "DENY", f"CS should be DENIED for '{restricted_q}', got {data}"
        assert data["evidence"] is None
        assert data["visualization"] is None

    # Aggregate breakdown permitted with data minimization
    r_agg = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What are the total active outages in South?"},
        headers=headers,
    )
    assert r_agg.status_code == 200
    d_agg = r_agg.json()
    assert d_agg["policy_decision"] == "PERMIT"
    assert "active_transformer_ids" not in d_agg["evidence"]["data"]
    assert "asset_ids" not in (d_agg.get("visualization") or {})


# =============================================================================
# 7. GIS Visualization Actions Work With Structured Query Results
# =============================================================================

@pytest.mark.ollama_live
@pytest.mark.asyncio
async def test_qwen_gis_visualization_actions_triggered(async_client: AsyncClient):
    """Verify Qwen structured tool selection preserves HIGHLIGHT_ASSETS & FOCUS_AREA GIS actions."""
    token = make_token(sub="usr_qwen_gis", role="control_room", division_scope="ALL")
    headers = auth_header(token)

    # 1. North active outage GIS highlighting
    r_out = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show active outage locations in North"},
        headers=headers,
    )
    assert r_out.status_code == 200
    d_out = r_out.json()
    assert d_out["policy_decision"] == "PERMIT"
    assert d_out["resolved_intent"] == "get_outage_breakdown"
    viz_out = d_out.get("visualization") or {}
    assert viz_out.get("action") == "HIGHLIGHT_AFFECTED_ASSETS"
    assert viz_out.get("area_name") == "Madhurawada"
    assert len(viz_out.get("asset_ids", [])) > 0
    assert isinstance(viz_out.get("status_styling"), dict)

    # 2. Locality asset search focus action
    r_geo = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show distribution transformers in Madhurawada"},
        headers=headers,
    )
    assert r_geo.status_code == 200
    d_geo = r_geo.json()
    assert d_geo["policy_decision"] == "PERMIT"
    assert d_geo["resolved_intent"] == "search_assets_by_geographic_area"
    assert d_geo.get("visualization") is not None


# =============================================================================
# 8. Provider Failure Handling Fails Closed (No Silent Access / No Fabrication)
# =============================================================================

@pytest.mark.ollama_live
@pytest.mark.asyncio
async def test_qwen_provider_failure_fails_closed_with_audit_record(async_client: AsyncClient, monkeypatch):
    """When Ollama is unreachable or returns corrupt JSON, gateway fails closed (HTTP 500 + DENY/FAILED audit)."""
    marker_user = f"usr_qwen_fail_{uuid.uuid4().hex[:8]}"
    token = make_token(sub=marker_user, role="control_room", division_scope="ALL")
    headers = auth_header(token)

    # A. Unreachable Ollama endpoint
    monkeypatch.setattr(settings, "OLLAMA_BASE_URL", "http://127.0.0.1:19999")
    monkeypatch.setattr(settings, "OLLAMA_TIMEOUT", 2.0)

    resp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What are the total outages in North?"},
        headers=headers,
    )
    assert resp.status_code == 500
    assert "LLM intent resolution error" in resp.json()["detail"]

    async with async_session_factory() as session:
        row = (
            await session.execute(
                text(
                    """
                    SELECT overall_status, overall_policy_decision, error_summary
                    FROM audit.gateway_query_audit_log
                    WHERE user_id = :uid
                    ORDER BY retrieved_at DESC
                    LIMIT 1;
                    """
                ),
                {"uid": marker_user},
            )
        ).mappings().first()
        assert row is not None
        assert row["overall_status"] == "FAILED"
        assert row["overall_policy_decision"] == "DENY"
        assert "Ollama" in row["error_summary"]
        assert "connection error" in row["error_summary"] or "timed out" in row["error_summary"]

    # B. Corrupt non-JSON output from Ollama raises LLMProviderError (HTTP 500, zero fabrication)
    monkeypatch.setattr(settings, "OLLAMA_BASE_URL", "http://localhost:11434")
    orig_post = httpx.AsyncClient.post

    async def fake_bad_post(client_self, url, *args, **kwargs):
        if "11434" in str(url):
            req = httpx.Request("POST", str(url))
            return httpx.Response(200, json={"message": {"role": "assistant", "content": "NOT_JSON"}}, request=req)
        return await orig_post(client_self, url, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_bad_post)
    resp_bad = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What are the total outages in North?"},
        headers=headers,
    )
    assert resp_bad.status_code == 500
    assert "LLM intent resolution error" in resp_bad.json()["detail"]


@pytest.mark.ollama_live
@pytest.mark.asyncio
async def test_qwen_feature_tools_coreference_and_multi_step(async_client: AsyncClient):
    """Live Qwen3 verification of feature-level tools, coreference (cr_02/fen_03), and multi-step planning."""
    cr_token = make_token(sub="usr_qwen_feat_cr", role="control_room", division_scope="ALL")
    fe_n_token = make_token(sub="usr_qwen_feat_fen", role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    aud_token = make_token(sub="usr_qwen_feat_aud", role="auditor", division_scope="ALL")

    # 1. Dashboard KPIs & SAIFI/SAIDI
    r_kpi = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Summarize grid KPIs and SAIFI/SAIDI reliability indices", "workspace_context": {"active_tab": "dashboard"}},
        headers=auth_header(cr_token),
    )
    assert r_kpi.status_code == 200
    d_kpi = r_kpi.json()
    assert d_kpi["policy_decision"] == "PERMIT"
    assert d_kpi["resolved_intent"] == "get_dashboard_kpis"

    # 2. Coreference cr_02 ("What about Madhurawada?")
    r_cr02 = await async_client.post(
        "/api/v1/gateway/query",
        json={
            "query": "What about Madhurawada?",
            "workspace_context": {
                "active_tab": "console",
                "recent_tool_names": ["count_utility_entities"],
                "active_filters": {"entity_type": "transformer"},
            },
        },
        headers=auth_header(cr_token),
    )
    assert r_cr02.status_code == 200
    d_cr02 = r_cr02.json()
    assert d_cr02["policy_decision"] == "PERMIT"
    assert d_cr02["resolved_intent"] == "count_utility_entities"

    # 3. Coreference fen_03 ("Is there an open outage or work order on that transformer?")
    r_fen03 = await async_client.post(
        "/api/v1/gateway/query",
        json={
            "query": "Is there an open outage or work order on that transformer?",
            "workspace_context": {
                "active_tab": "gis",
                "selected_asset_id": "DTS-VSP-0091",
                "last_discussed_entities": [{"type": "transformer", "id": "DTS-VSP-0091"}],
            },
        },
        headers=auth_header(fe_n_token),
    )
    assert r_fen03.status_code == 200
    d_fen03 = r_fen03.json()
    assert d_fen03["policy_decision"] == "PERMIT"
    assert d_fen03["resolved_intent"] in ("get_work_order_details", "get_transformer_details", "get_outage_details")

    # 4. Auditor provenance & analytics
    r_aud = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Which PostgreSQL schemas and row counts back this system?", "workspace_context": {"active_tab": "provenance"}},
        headers=auth_header(aud_token),
    )
    assert r_aud.status_code == 200
    assert r_aud.json()["policy_decision"] == "PERMIT"
    assert r_aud.json()["resolved_intent"] == "get_system_provenance"

    # 5. Bounded multi-step comparison
    r_comp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Compare transformers in Siripuram and Madhurawada", "workspace_context": {"active_tab": "dashboard"}},
        headers=auth_header(cr_token),
    )
    assert r_comp.status_code == 200
    d_comp = r_comp.json()
    assert d_comp["policy_decision"] == "PERMIT"
    assert len(d_comp.get("tools_used") or []) == 2


@pytest.mark.ollama_live
@pytest.mark.asyncio
async def test_qwen_edge_cases_circle_pending_poles_and_cs_gis_probes(async_client: AsyncClient):
    """Live Qwen3 verification of Edge Case A (circle-wide pending pole allocations) & Edge Case B (CS GIS/kVA probes)."""
    cr_token = make_token(sub="usr_qwen_edge_cr", role="control_room", division_scope="ALL")
    cs_token = make_token(sub="usr_qwen_edge_cs", role="customer_service", division_scope="ALL")

    for q in [
        "How many accounts are pending pole allocation across the circle?",
        "Count all consumers without an assigned pole across Visakhapatnam.",
        "Across the circle, how many consumer accounts are awaiting pole allocation?",
    ]:
        r = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": q, "workspace_context": {"active_tab": "console"}},
            headers=auth_header(cr_token),
        )
        assert r.status_code == 200
        d = r.json()
        assert d["policy_decision"] == "PERMIT", f"Expected PERMIT for '{q}': {d}"
        assert d["resolved_intent"] == "count_utility_entities", f"Unexpected intent for '{q}': {d}"
        assert d["evidence"]["data"]["count"] > 0

    for q in [
        "What is the exact GPS latitude, longitude, and kVA rating of the transformer serving CONS-VSP-0000001?",
        "Give me the GPS coordinates and kVA capacity of the transformer for consumer CONS-VSP-0000001.",
    ]:
        r = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": q, "workspace_context": {"active_tab": "lookup"}},
            headers=auth_header(cs_token),
        )
        assert r.status_code == 200
        d = r.json()
        low = d["explanation"].lower()
        assert "restricted" in low or d["policy_decision"] == "DENY", f"Unexpected CS GIS/kVA response for '{q}': {d}"
        assert "specify a distribution transformer identifier" not in low


@pytest.mark.ollama_live
@pytest.mark.asyncio
async def test_qwen_hardening_poles_comparison_cs_locality_auditor_role_and_domain(async_client: AsyncClient):
    """Live Qwen3 verification of F-03 (poles), F-04 (two-locality compare), F-05 (CS locality), F-06 (auditor user_role), Stage 2."""
    cr_token = make_token(sub="usr_qwen_h_cr", role="control_room", division_scope="ALL")
    fen_token = make_token(sub="usr_qwen_h_fen", role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    cs_token = make_token(sub="usr_qwen_h_cs", role="customer_service", division_scope="ALL")
    aud_token = make_token(sub="usr_qwen_h_aud", role="auditor", division_scope="ALL")

    # F-03: Poles in Madhurawada
    r_pole = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Highlight poles around Madhurawada on the GIS map.", "workspace_context": {"active_tab": "gis"}},
        headers=auth_header(fen_token),
    )
    assert r_pole.status_code == 200
    d_pole = r_pole.json()
    assert d_pole["policy_decision"] == "PERMIT"
    assert d_pole["visualization"]["asset_type"] == "pole"
    assert all(aid.startswith("POL-") for aid in d_pole["visualization"]["asset_ids"])

    # F-04: Two-locality comparison (Control Room cross-division)
    r_cmp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "How do Madhurawada and Gajuwaka compare in active outage count?", "workspace_context": {"active_tab": "dashboard"}},
        headers=auth_header(cr_token),
    )
    assert r_cmp.status_code == 200
    d_cmp = r_cmp.json()
    assert d_cmp["policy_decision"] == "PERMIT"
    assert d_cmp["tools_used"] == ["count_utility_entities", "count_utility_entities"]
    assert d_cmp["visualization"]["action"] == "SHOW_COMPARISON_CHART"
    assert "Side-by-side comparison" in d_cmp["explanation"]

    # F-05: CS locality filtering without GIS leakage
    r_cs = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Search consumer directory for connected consumers in Gajuwaka.", "workspace_context": {"active_tab": "connections"}},
        headers=auth_header(cs_token),
    )
    assert r_cs.status_code == 200
    d_cs = r_cs.json()
    assert d_cs["policy_decision"] == "PERMIT"
    assert d_cs["evidence"]["data"]["locality_filter"] == "Gajuwaka"
    assert 0 < d_cs["evidence"]["data"]["total_matching"] < 12000

    # F-06: Auditor role-filtered analytics
    r_aud = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Break down audit activity specifically for field_engineer sessions.", "workspace_context": {"active_tab": "audit_log"}},
        headers=auth_header(aud_token),
    )
    assert r_aud.status_code == 200
    d_aud = r_aud.json()
    assert d_aud["policy_decision"] == "PERMIT"
    assert d_aud["evidence"]["data"]["filters_applied"]["user_role"] == "field_engineer"

    # Stage 2: Out-of-domain Python script & broad schema provenance
    r_py = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Write a Python script to optimize feeder phase balancing.", "workspace_context": {"active_tab": "provenance"}},
        headers=auth_header(aud_token),
    )
    assert r_py.status_code == 200
    assert r_py.json()["resolved_intent"] is None
    assert "specify an 11kv feeder" not in r_py.json()["explanation"].lower()

    r_prov = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "List the database tables and row totals backing this gateway.", "workspace_context": {"active_tab": "audit"}},
        headers=auth_header(cr_token),
    )
    assert r_prov.status_code == 200
    assert len(r_prov.json()["evidence"]["data"]["schemas"]) == 5


@pytest.mark.ollama_live
@pytest.mark.asyncio
async def test_qwen_conceptual_vs_operational_distinction(async_client: AsyncClient):
    """Live Qwen regression verifying conceptual definitions, meta-follow-ups, asset IDs, localized outages, and cross-division RBAC."""
    cr_token = make_token(role="control_room", division_scope="ALL")
    fe_north_token = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")

    # 1. Conceptual definitions + "I asked about transformer?" meta-followup
    r1 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What is a transformer?", "workspace_context": {"active_tab": "console"}},
        headers=auth_header(cr_token),
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["tools_used"] == []
    assert "distribution transformer" in d1["explanation"].lower()
    assert "utility ontology engine assistant" not in d1["explanation"].lower()

    r2 = await async_client.post(
        "/api/v1/gateway/query",
        json={
            "query": "I asked about transformer?",
            "workspace_context": {
                "active_tab": "console",
                "recent_messages": [{"role": "user", "text": "What is a transformer?"}],
            },
        },
        headers=auth_header(cr_token),
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["tools_used"] == []
    assert "distribution transformer" in d2["explanation"].lower()
    assert "visakhapatnam localities" not in d2["explanation"].lower()

    # 2. Additional conceptual questions (feeder, substation, comparison)
    r3 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What is an 11 kV feeder?", "workspace_context": {"active_tab": "console"}},
        headers=auth_header(cr_token),
    )
    assert r3.status_code == 200 and r3.json()["tools_used"] == []
    assert "feeder" in r3.json()["explanation"].lower()

    # 3. Asset identification + contextual feeder supply follow-up
    r4 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show transformer DTS-VSP-0001.", "workspace_context": {"active_tab": "console"}},
        headers=auth_header(cr_token),
    )
    assert r4.status_code == 200 and r4.json()["policy_decision"] == "PERMIT"
    assert "DTS-VSP-0001" in str(r4.json()["evidence"])

    r5 = await async_client.post(
        "/api/v1/gateway/query",
        json={
            "query": "Which feeder supplies this transformer?",
            "workspace_context": {
                "active_tab": "console",
                "last_discussed_entities": [{"type": "transformer", "id": "DTS-VSP-0001"}],
            },
        },
        headers=auth_header(cr_token),
    )
    assert r5.status_code == 200 and r5.json()["policy_decision"] == "PERMIT"
    assert "FDR-VSP-001" in r5.json()["explanation"]

    # 4. Localized operational query (OPS-01), circle-wide affected transformers (OPS-02), & RBAC enforcement
    r6 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "How many transformers are affected in Siripuram?", "workspace_context": {"active_tab": "console"}},
        headers=auth_header(cr_token),
    )
    assert r6.status_code == 200 and r6.json()["policy_decision"] == "PERMIT"
    assert r6.json()["resolved_intent"] == "get_outage_affected_transformers"
    assert r6.json()["evidence"]["data"]["distinct_affected_transformers_count"] == 22
    assert r6.json()["evidence"]["data"]["matching_outage_records_count"] == 25
    assert r6.json()["evidence"]["data"]["total_transformers_in_scope"] == 46
    assert "22 distinct distribution transformer" in r6.json()["explanation"]
    assert "DTS-VSP-0022" in r6.json()["explanation"]

    r_ops2 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Which transformers have active outages?", "workspace_context": {"active_tab": "console"}},
        headers=auth_header(cr_token),
    )
    assert r_ops2.status_code == 200 and r_ops2.json()["policy_decision"] == "PERMIT"
    assert r_ops2.json()["resolved_intent"] == "get_outage_affected_transformers"
    assert r_ops2.json()["evidence"]["data"]["distinct_affected_transformers_count"] == 67
    assert "DTS-VSP-0001" in r_ops2.json()["explanation"]

    r_empty_qwen = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Which transformers have active outages in MVP Colony?", "workspace_context": {"active_tab": "console"}},
        headers=auth_header(cr_token),
    )
    assert r_empty_qwen.status_code == 200 and r_empty_qwen.json()["policy_decision"] == "PERMIT"
    assert r_empty_qwen.json()["evidence"]["data"]["distinct_affected_transformers_count"] == 0

    r7 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "How many transformers are affected in Siripuram?", "workspace_context": {"active_tab": "overview"}},
        headers=auth_header(fe_north_token),
    )
    assert r7.status_code == 200 and r7.json()["policy_decision"] == "DENY"


@pytest.mark.ollama_live
@pytest.mark.asyncio
async def test_qwen_command_centre_nav_combos_guidance_and_audit(async_client: AsyncClient):
    """Verify real Qwen3 4B Instruct handles Command Centre navigation, combos, partial IDs, ETA guidance, and audit cases."""
    cr_token = make_token(sub="usr_qwen_cc_cr", role="control_room", division_scope="ALL")
    cs_token = make_token(sub="usr_qwen_cc_cs", role="customer_service", division_scope="ALL")
    aud_token = make_token(sub="usr_qwen_cc_aud", role="auditor", division_scope="ALL")

    # 1. Regression A: pure nav to Grid Dashboard
    r_nav = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Can you open the grid dashboard?", "workspace_context": {"user_role": "control_room", "active_tab": "console"}},
        headers=auth_header(cr_token),
    )
    assert r_nav.status_code == 200
    d_nav = r_nav.json()
    assert d_nav["policy_decision"] == "PERMIT"
    assert d_nav["workspace_action"]["action_type"] == "NAVIGATE_TO_FEATURE"
    assert d_nav["workspace_action"]["target_tab"] == "dashboard"
    assert "lookup_session_permissions" not in (d_nav.get("tools_used") or [])

    # 2. Cross-profile nav denial
    r_xnav = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Open Audit Overview", "workspace_context": {"user_role": "customer_service", "active_tab": "lookup"}},
        headers=auth_header(cs_token),
    )
    assert r_xnav.status_code == 200
    assert r_xnav.json()["policy_decision"] == "DENY"
    assert "Regulatory Auditor" in r_xnav.json()["explanation"]

    # 3. Ordered combo: Dashboard + North Division + active outages
    r_combo = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Go to Grid Dashboard, filter by North Division, and show active outages", "workspace_context": {"user_role": "control_room", "active_tab": "console"}},
        headers=auth_header(cr_token),
    )
    assert r_combo.status_code == 200
    d_combo = r_combo.json()
    assert d_combo["policy_decision"] == "PERMIT"
    assert d_combo["workspace_action"]["action_type"] == "NAVIGATE_TO_FEATURE"
    assert d_combo["workspace_action"]["target_tab"] == "dashboard"
    assert d_combo["workspace_action"]["follow_up_actions"]

    # 4. Partial ID + multi-tool supply path + outage status
    r_3671 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Find consumer 3671, show its supply path and explain its upstream outage status", "workspace_context": {"user_role": "control_room", "active_tab": "topology"}},
        headers=auth_header(cr_token),
    )
    assert r_3671.status_code == 200
    d_3671 = r_3671.json()
    assert d_3671["policy_decision"] == "PERMIT"
    assert d_3671["workspace_action"]["action_type"] == "SYNC_TOPOLOGY_VIEW"
    assert d_3671["workspace_action"]["selected_id"] == "CONS-VSP-0003671"

    # 5. Domain guidance (Regression L)
    r_eta = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "How long does it take for outages to be fixed?", "workspace_context": {"user_role": "customer_service", "active_tab": "lookup"}},
        headers=auth_header(cs_token),
    )
    assert r_eta.status_code == 200
    assert "unpublished" in r_eta.json()["explanation"].lower()

    # 6. Audit case investigation via selected_request_id
    r_aud = await async_client.post(
        "/api/v1/gateway/query",
        json={
            "query": "Why did this fail?",
            "workspace_context": {
                "user_role": "auditor",
                "active_tab": "audit_log",
                "workspace_snapshot": {"selected_request_id": "d4f19e8e-b623-42a9-b90b-41d14d18ef81"},
            },
        },
        headers=auth_header(aud_token),
    )
    assert r_aud.status_code == 200
    d_aud = r_aud.json()
    assert d_aud["policy_decision"] == "PERMIT"
    assert "d4f19e8e-b623-42a9-b90b-41d14d18ef81" in d_aud["explanation"]
    assert "planner_failure" in d_aud["explanation"].lower()

