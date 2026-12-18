"""Tests for page-aware workspace explanations, Role/PII-safe snapshots, and resilient LLM planner failure handling."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import httpx
import jwt
import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.config import settings
from backend.app.gateway.llm_service import LLMProviderError, OllamaLLMService
from backend.app.gateway.workspace_explainer import (
    build_workspace_explanation,
    is_page_explanation_query,
    sanitize_workspace_snapshot,
)
from backend.app.main import app


def make_token(sub: str = "usr_explain_test", role: str = "control_room", division_scope: str = "ALL") -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": sub,
        "iss": "c2-07-utility-ontology-engine",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=60)).timestamp()),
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


def _sample_dashboard_snapshot(division: str = "VISAKHAPATNAM-CENTRAL") -> dict:
    return {
        "active_tab": "dashboard",
        "selected_division": division,
        "loading": False,
        "error": None,
        "metrics": {
            "grid_inventory": {
                "substations_count": 1,
                "feeders_count": 6,
                "transformers_count": 90,
                "poles_count": 4050,
                "consumers_count": 3601,
                "connections_count": 3601,
            },
            "operational_status": {
                "active_outages": 14,
                "restored_outages": 75,
                "total_work_orders": 80,
                "open_work_orders": 12,
                "total_complaints": 45,
                "active_complaints": 11,
                "conflicts_detected": 2,
            },
            "reliability_indices": {
                "saifi": 0.145,
                "saidi": 18.4,
                "caidi": 126.9,
            },
            "consumer_categories": {
                "domestic": 2800,
                "commercial": 520,
                "industrial": 120,
                "agricultural": 161,
            },
        },
        "synced_chart": {
            "title": "Active Outages Comparison",
            "labels": ["Siripuram", "Waltair Uplands"],
            "series": [8, 6],
        },
        "selected_schema": "oms",
    }


@pytest.mark.asyncio
async def test_reproduced_dashboard_what_am_i_looking_at_under_ollama_outage(async_client: AsyncClient, monkeypatch):
    """Exact reproduction: Control Room -> Grid Dashboard (Central Division) -> 'What am I looking at?' even when Ollama is unreachable."""
    token = make_token(role="control_room", division_scope="ALL")
    snapshot = _sample_dashboard_snapshot("VISAKHAPATNAM-CENTRAL")

    # Simulate Ollama unreachable / down in OllamaLLMService
    ollama_svc = OllamaLLMService(base_url="http://127.0.0.1:19999", timeout=1.0)
    with patch("backend.app.routers.gateway.get_llm_service", return_value=ollama_svc):
        resp = await async_client.post(
            "/api/v1/gateway/query",
            json={
                "query": "What am I looking at?",
                "workspace_context": {
                    "active_tab": "dashboard",
                    "workspace_snapshot": snapshot,
                },
            },
            headers=auth_header(token),
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["policy_decision"] == "PERMIT"
    assert body["resolved_intent"] is None
    assert body["tools_used"] == []
    assert body["workspace_action"]["action_type"] == "NONE"
    assert body["workspace_action"]["outcome_expectation"] == "NOT_REQUIRED"
    exp = body["explanation"]
    assert "Grid Dashboard" in exp
    assert "VISAKHAPATNAM-CENTRAL" in exp
    assert "90" in exp  # transformers_count
    assert "14" in exp  # active_outages
    assert "SAIFI=0.145" in exp
    assert "2 cross-system OMS/WFM discrepancy" in exp
    assert "Active Outages Comparison" in exp
    assert "oms" in exp


@pytest.mark.asyncio
async def test_all_19_features_page_aware_explanations(async_client: AsyncClient):
    """All 19 profile+feature tabs produce specific, accurate explanations with NOT_REQUIRED workspace sync."""
    scenarios = [
        # Control Room (1-4)
        ("control_room", "ALL", "console", {"active_tab": "console", "selected_area": "Siripuram", "map_assets_count": 48, "map_substations_count": 1, "map_feeders_count": 5, "map_transformers_count": 42, "selected_asset_id": "DTS-VSP-0001", "operational_summary": {"active_outages": 14, "restored_outages": 75, "conflicts_detected": 1}}, ["Operational Console", "Siripuram", "DTS-VSP-0001", "48"]),
        ("control_room", "ALL", "dashboard", _sample_dashboard_snapshot("VISAKHAPATNAM-CENTRAL"), ["Grid Dashboard", "VISAKHAPATNAM-CENTRAL", "4,050"]),
        ("control_room", "ALL", "topology", {"active_tab": "topology", "topology_mode": "consumer", "view_mode": "simple", "loaded_entity_id": "CONS-VSP-0003671", "loaded_entity_type": "consumer", "topology_status": "CONNECTED", "topology_counts": {"substation_id": "SUB-VSP-002", "transformer_id": "DTS-VSP-0092"}}, ["Topology Explorer", "CONS-VSP-0003671", "CONNECTED"]),
        ("control_room", "ALL", "audit", {"active_tab": "audit", "displayed_count": 25, "total_count": 400, "status_counts": {"SUCCESS": 20, "DENIED": 3, "FAILED": 2}, "filters": {"overall_status": "ALL"}}, ["Governance & Audit Trace", "25", "400", "DENIED", "FAILED"]),
        # Field Engineer North (5-8)
        ("field_engineer", "VISAKHAPATNAM-NORTH", "overview", {"active_tab": "overview", "selected_area": "Madhurawada", "map_assets_count": 55, "overview_metrics": {"substations": 1, "feeders": 6, "transformers": 90, "poles": 4050, "active_outages": 20, "open_work_orders": 14}}, ["Field Overview", "VISAKHAPATNAM-NORTH", "Madhurawada", "90"]),
        ("field_engineer", "VISAKHAPATNAM-NORTH", "gis", {"active_tab": "gis", "selected_area": "Madhurawada", "map_assets_count": 47, "map_boundaries_count": 1, "map_transformers_count": 45, "map_feeders_count": 0, "map_substations_count": 1, "selected_asset_id": "DTS-VSP-0091"}, ["Local GIS", "VISAKHAPATNAM-NORTH", "Madhurawada", "47 GeoJSON feature(s)", "1 area boundary", "DTS-VSP-0091"]),
        ("field_engineer", "VISAKHAPATNAM-NORTH", "topology", {"active_tab": "topology", "topology_mode": "consumer", "loaded_entity_id": "CONS-VSP-0003601", "loaded_entity_type": "consumer", "topology_status": "CONNECTED"}, ["Asset Topology", "VISAKHAPATNAM-NORTH", "CONS-VSP-0003601"]),
        ("field_engineer", "VISAKHAPATNAM-NORTH", "workorders", {"active_tab": "workorders", "displayed_count": 12, "total_count": 40, "summary_counts": {"open": 15, "completed": 25, "conflict": 1}, "selected_work_order_id": "WO-VSP-0101"}, ["Work Orders", "VISAKHAPATNAM-NORTH", "12", "40", "WO-VSP-0101"]),
        # Field Engineer South (9-12)
        ("field_engineer", "VISAKHAPATNAM-SOUTH", "overview", {"active_tab": "overview", "selected_area": "Gajuwaka", "map_assets_count": 62, "map_boundaries_count": 1, "map_substations_count": 1, "map_feeders_count": 0, "map_transformers_count": 60, "overview_metrics": {"substations": 2, "feeders": 8, "transformers": 120, "poles": 5400, "active_outages": 28, "open_work_orders": 18}}, ["Field Overview", "VISAKHAPATNAM-SOUTH", "Gajuwaka", "120", "1 area boundary"]),
        ("field_engineer", "VISAKHAPATNAM-SOUTH", "gis", {"active_tab": "gis", "selected_area": "Gajuwaka", "map_assets_count": 62, "map_boundaries_count": 1, "map_transformers_count": 60, "map_feeders_count": 0, "map_substations_count": 1}, ["Local GIS", "VISAKHAPATNAM-SOUTH", "Gajuwaka", "62 GeoJSON feature(s)", "1 area boundary"]),
        ("field_engineer", "VISAKHAPATNAM-SOUTH", "topology", {"active_tab": "topology", "topology_mode": "consumer", "loaded_entity_id": "CONS-VSP-0007201", "loaded_entity_type": "consumer", "topology_status": "CONNECTED"}, ["Asset Topology", "VISAKHAPATNAM-SOUTH", "CONS-VSP-0007201"]),
        ("field_engineer", "VISAKHAPATNAM-SOUTH", "workorders", {"active_tab": "workorders", "displayed_count": 18, "total_count": 56, "summary_counts": {"open": 22, "completed": 34, "conflict": 0}, "selected_work_order_id": "WO-VSP-0201"}, ["Work Orders", "VISAKHAPATNAM-SOUTH", "18", "56", "WO-VSP-0201"]),
        # Customer Service (13-16)
        ("customer_service", "ALL", "lookup", {"active_tab": "lookup", "selected_consumer": {"customer_id": "CONS-VSP-0000001", "division_id": "VISAKHAPATNAM-CENTRAL", "locality": "Siripuram", "account_status": "ACTIVE", "connection_status": "CONNECTED", "supply_status": "ENERGIZED"}}, ["Customer Lookup", "CONS-VSP-0000001", "ENERGIZED"]),
        ("customer_service", "ALL", "complaints", {"active_tab": "complaints", "displayed_count": 15, "total_count": 90, "selected_complaint_id": "CMP-VSP-00001"}, ["Complaint History", "15", "90", "CMP-VSP-00001"]),
        ("customer_service", "ALL", "connections", {"active_tab": "connections", "displayed_count": 20, "total_count": 1600, "baseline_total": 12001, "connected_count": 12000, "pending_count": 1, "page": 1, "filters": {"locality": "Madhurawada"}}, ["Consumer Directory", "20", "1,600", "12,001", "Madhurawada"]),
        ("customer_service", "ALL", "supplypath", {"active_tab": "supplypath", "topology_mode": "consumer", "loaded_entity_id": "CONS-VSP-0003671", "loaded_entity_type": "consumer", "topology_status": "CONNECTED"}, ["Supply Path", "CONS-VSP-0003671", "restricted"]),
        # Regulatory Auditor (17-19)
        ("auditor", "ALL", "audit_log", {"active_tab": "audit_log", "displayed_count": 25, "total_count": 1200, "status_counts": {"SUCCESS": 18, "DENIED": 5, "FAILED": 2}}, ["Audit Overview", "25", "1,200", "DENIED", "FAILED"]),
        ("auditor", "ALL", "governance", {"active_tab": "governance", "governance_sync": {"action_check": "write", "write_permitted": False}}, ["Access Governance", "INSERT-only", "write_permitted=False"]),
        ("auditor", "ALL", "provenance", {"active_tab": "provenance", "schemas": [{"schema_name": "network_gis", "tables_count": 5, "total_records": 15000}, {"schema_name": "oms", "tables_count": 2, "total_records": 300}], "total_records": 15300, "selected_schema": "oms"}, ["Data Provenance", "network_gis", "15,300", "oms"]),
    ]

    for role, scope, tab, snap, expected_terms in scenarios:
        tok = make_token(role=role, division_scope=scope)
        r = await async_client.post(
            "/api/v1/gateway/query",
            json={
                "query": "Explain this page",
                "workspace_context": {"active_tab": tab, "workspace_snapshot": snap},
            },
            headers=auth_header(tok),
        )
        assert r.status_code == 200, f"Failed for {role}/{scope}/{tab}: {r.text}"
        b = r.json()
        assert b["resolved_intent"] is None
        assert b["tools_used"] == []
        assert b["workspace_action"]["action_type"] == "NONE"
        assert b["workspace_action"]["outcome_expectation"] == "NOT_REQUIRED"
        for term in expected_terms:
            assert term in b["explanation"], f"Missing '{term}' in explanation for {role}/{scope}/{tab}: {b['explanation']}"


@pytest.mark.asyncio
async def test_explanation_vs_operational_and_conceptual_separation(async_client: AsyncClient):
    """Operational and conceptual queries are never hijacked by page explanations."""
    cr_tok = make_token(role="control_room", division_scope="ALL")
    aud_tok = make_token(role="auditor", division_scope="ALL")
    cs_tok = make_token(role="customer_service", division_scope="ALL")

    assert is_page_explanation_query("What am I looking at?")
    assert is_page_explanation_query("Summarize this dashboard")
    assert is_page_explanation_query("What do these numbers mean?")
    assert is_page_explanation_query("Explain these charts")
    assert is_page_explanation_query("What is this table showing?")
    assert is_page_explanation_query("Explain the selected asset")
    assert is_page_explanation_query("What does this warning mean?")
    assert is_page_explanation_query("Give me an overview of this workspace")

    assert not is_page_explanation_query("Show failed audit records.")
    assert not is_page_explanation_query("Filter consumers in Madhurawada.")
    assert not is_page_explanation_query("What is a transformer?")
    assert not is_page_explanation_query("Show transformer DTS-VSP-0001.")
    assert not is_page_explanation_query("Delete audit logs")

    # 1. Operational: Show failed audit records -> runs tool & syncs Audit Overview
    r_aud = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show failed audit records.", "workspace_context": {"active_tab": "audit_log"}},
        headers=auth_header(aud_tok),
    )
    assert r_aud.json()["resolved_intent"] == "get_audit_analytics"
    assert r_aud.json()["workspace_action"]["action_type"] == "SYNC_AUDIT_FILTERS"

    # 2. Operational: Filter consumers in Madhurawada -> runs tool & syncs directory
    r_cs = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Filter consumers in Madhurawada.", "workspace_context": {"active_tab": "connections"}},
        headers=auth_header(cs_tok),
    )
    assert r_cs.json()["workspace_action"]["action_type"] in ("APPLY_FILTERS", "SYNC_CONSUMER_DIRECTORY")

    # 3. Conceptual: What is a transformer? -> returns transformer glossary definition
    r_con = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What is a transformer?", "workspace_context": {"active_tab": "dashboard"}},
        headers=auth_header(cr_tok),
    )
    assert r_con.json()["resolved_intent"] is None
    assert "11kV feeder" in r_con.json()["explanation"]


@pytest.mark.asyncio
async def test_edge_cases_loading_empty_stale_malformed_and_pii_minimization(async_client: AsyncClient):
    """Verify loading, empty results, stale tab/division, malformed context, and CS PII/GIS sanitization."""
    cr_tok = make_token(role="control_room", division_scope="ALL")
    fe_tok = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    cs_tok = make_token(role="customer_service", division_scope="ALL")

    # 1. Async loading -> never fabricates numbers
    r_load = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What am I looking at?", "workspace_context": {"active_tab": "dashboard", "workspace_snapshot": {"active_tab": "dashboard", "loading": True}}},
        headers=auth_header(cr_tok),
    )
    assert "loading" in r_load.json()["explanation"].lower()

    # 2. Empty results -> honestly reports 0 rows
    r_empty = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What is this table showing?", "workspace_context": {"active_tab": "connections", "workspace_snapshot": {"active_tab": "connections", "displayed_count": 0, "total_count": 0, "baseline_total": 12001}}},
        headers=auth_header(cs_tok),
    )
    assert "0 visible row(s)" in r_empty.json()["explanation"]

    # 3. Stale mismatched tab snapshot
    r_stale = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Summarize this dashboard", "workspace_context": {"active_tab": "dashboard", "workspace_snapshot": {"active_tab": "audit", "total_count": 999}}},
        headers=auth_header(cr_tok),
    )
    assert "stale or mismatched" in r_stale.json()["explanation"].lower()
    assert "999" not in r_stale.json()["explanation"]

    # 4. Cross-division snapshot rejected for Field Engineer North
    fe_snap = sanitize_workspace_snapshot(
        {"active_tab": "dashboard", "selected_division": "VISAKHAPATNAM-SOUTH", "metrics": {"grid_inventory": {"transformers_count": 120}}},
        user_role="field_engineer",
        division_scope="VISAKHAPATNAM-NORTH",
        active_tab="overview",
    )
    assert fe_snap is not None and fe_snap.get("stale") is True
    assert "metrics" not in fe_snap

    # 5. Customer Service PII + restricted GIS coordinates/assets stripped before explanation
    cs_snap = sanitize_workspace_snapshot(
        {
            "active_tab": "lookup",
            "phone": "9876543210",
            "billing_address": "123 Secret Lane",
            "customer_name": "Private Citizen",
            "selected_asset_id": "DTS-VSP-0001",
            "latitude": 17.72,
            "selected_consumer": {
                "customer_id": "CONS-VSP-0000001",
                "phone": "9876543210",
                "billing_address": "Secret Street",
                "account_status": "ACTIVE",
                "supply_status": "ENERGIZED",
            },
        },
        user_role="customer_service",
        division_scope="ALL",
        active_tab="lookup",
    )
    assert cs_snap is not None
    assert "phone" not in cs_snap
    assert "selected_asset_id" not in cs_snap
    assert "latitude" not in cs_snap
    assert "phone" not in cs_snap["selected_consumer"]
    assert "billing_address" not in cs_snap["selected_consumer"]

    # 6. Malformed workspace_context never crashes
    r_mal = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Give me an overview of this workspace", "workspace_context": {"active_tab": "overview", "workspace_snapshot": "not-a-dict"}},
        headers=auth_header(fe_tok),
    )
    assert r_mal.status_code == 200
    assert "Field Overview" in r_mal.json()["explanation"]

    # 7. Follow-up question on displayed metrics / warnings
    followup = build_workspace_explanation(
        "What does this warning mean?",
        {"user_role": "control_room", "division_scope": "ALL", "active_tab": "dashboard", "workspace_snapshot": _sample_dashboard_snapshot("VISAKHAPATNAM-CENTRAL")},
    )
    assert "OMS/WFM discrepancy" in followup


@pytest.mark.asyncio
async def test_ollama_transient_retry_and_planner_fallback_on_gateway_failure(async_client: AsyncClient, monkeypatch):
    """Transient Ollama error retries once cleanly; operational failures preserve query without stack/secret leakage."""
    calls = {"count": 0}
    orig_post = httpx.AsyncClient.post

    async def flaky_post(client_self, url, *args, **kwargs):
        if "11434" in str(url):
            calls["count"] += 1
            req = httpx.Request("POST", str(url))
            if calls["count"] == 1:
                raise httpx.ConnectError("transient socket reset", request=req)
            return httpx.Response(
                200,
                json={"message": {"role": "assistant", "content": '{"decision":"call_tool","tool_name":"get_outage_breakdown","arguments":{}}'}},
                request=req,
            )
        return await orig_post(client_self, url, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "post", flaky_post)
    svc = OllamaLLMService(base_url="http://localhost:11434", timeout=10.0)
    plan = await svc.plan_intent("What are total outages?", [], {"user_role": "control_room"})
    assert calls["count"] == 2
    assert plan.tool_name == "get_outage_breakdown"

    # Gateway-level exception fallback when plan_intent fails unexpectedly on page explanation
    async def broken_plan(*args, **kwargs):
        raise LLMProviderError("simulated failure with password=secret_token")

    cr_tok = make_token(role="control_room", division_scope="ALL")
    monkeypatch.setattr(OllamaLLMService, "plan_intent", broken_plan)
    with patch("backend.app.routers.gateway.get_llm_service", return_value=OllamaLLMService()):
        # Page explanation recovers safely with HTTP 200 and NOT_REQUIRED
        r_ok = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "What am I looking at?", "workspace_context": {"active_tab": "dashboard", "workspace_snapshot": _sample_dashboard_snapshot()}},
            headers=auth_header(cr_tok),
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["workspace_action"]["outcome_expectation"] == "NOT_REQUIRED"

        # Operational query fails closed without leaking 'secret_token', preserving user query
        r_op = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "How many outages are active in Siripuram?"},
            headers=auth_header(cr_tok),
        )
        assert r_op.status_code == 500
        detail = r_op.json()["detail"]
        assert "LLM intent resolution error" in detail
        assert "How many outages are active in Siripuram?" in detail
        assert "secret_token" not in detail


@pytest.mark.asyncio
async def test_gis_map_feature_counts_reconcile_area_boundary():
    """Verify GIS explanation accounts for 1 area_boundary + 1 substation + N transformers without unaccounted features."""
    north_exp = build_workspace_explanation(
        "Explain this page",
        {
            "user_role": "field_engineer",
            "division_scope": "VISAKHAPATNAM-NORTH",
            "active_tab": "gis",
            "workspace_snapshot": {
                "active_tab": "gis",
                "selected_area": "Madhurawada",
                "map_assets_count": 47,
                "map_boundaries_count": 1,
                "map_substations_count": 1,
                "map_feeders_count": 0,
                "map_transformers_count": 45,
            },
        },
    )
    assert "47 GeoJSON feature(s) (1 area boundary, 1 substations, 0 feeders, 45 transformers)" in north_exp

    south_exp = build_workspace_explanation(
        "Explain this page",
        {
            "user_role": "field_engineer",
            "division_scope": "VISAKHAPATNAM-SOUTH",
            "active_tab": "gis",
            "workspace_snapshot": {
                "active_tab": "gis",
                "selected_area": "Gajuwaka",
                "map_assets_count": 62,
                "map_boundaries_count": 1,
                "map_substations_count": 1,
                "map_feeders_count": 0,
                "map_transformers_count": 60,
            },
        },
    )
    assert "62 GeoJSON feature(s) (1 area boundary, 1 substations, 0 feeders, 60 transformers)" in south_exp


@pytest.mark.asyncio
async def test_technical_planner_failure_not_counted_as_authorization_denial_and_real_ollama_down_fallback(
    async_client: AsyncClient, monkeypatch
):
    """Technical FAILED rows (even with overall_policy_decision='DENY') must NOT count as RBAC denials in audit analytics."""
    import uuid
    from backend.app.database import async_session_factory
    from backend.app.gateway.feature_tools import handle_get_audit_analytics

    tech_user = f"usr_tech_fail_{uuid.uuid4().hex[:8]}"
    tok_tech = make_token(sub=tech_user, role="control_room", division_scope="ALL")

    # Configure real OllamaLLMService pointing to closed port 19999 (Ollama unavailable)
    monkeypatch.setattr(settings, "APP_LLM_PROVIDER", "ollama")
    monkeypatch.setattr(settings, "OLLAMA_BASE_URL", "http://127.0.0.1:19999")
    monkeypatch.setattr(settings, "OLLAMA_TIMEOUT", 1.0)

    # 1. Operational query fails closed with HTTP 500 & persists FAILED row with overall_policy_decision='DENY'
    r_fail = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "What are the active outages right now?"},
        headers=auth_header(tok_tech),
    )
    assert r_fail.status_code == 500
    assert "LLM intent resolution error" in r_fail.json()["detail"]

    # 2. Page-explanation query succeeds cleanly with Ollama unreachable (no tool executed, NOT_REQUIRED)
    r_page = await async_client.post(
        "/api/v1/gateway/query",
        json={
            "query": "What am I looking at?",
            "workspace_context": {"active_tab": "dashboard", "workspace_snapshot": _sample_dashboard_snapshot("VISAKHAPATNAM-CENTRAL")},
        },
        headers=auth_header(tok_tech),
    )
    assert r_page.status_code == 200
    b_page = r_page.json()
    assert b_page["resolved_intent"] is None
    assert b_page["tools_used"] == []
    assert b_page["workspace_action"]["action_type"] == "NONE"
    assert b_page["workspace_action"]["outcome_expectation"] == "NOT_REQUIRED"
    assert "VISAKHAPATNAM-CENTRAL" in b_page["explanation"]

    # 3. Verify get_audit_analytics excludes technical FAILED+DENY rows from denied_queries_count
    async with async_session_factory() as session:
        res_all = await handle_get_audit_analytics(session, {}, division_scope="ALL", caller_role="auditor")
        d = res_all.data
        assert d["failed_deny_queries_count"] >= 1
        # Total breakdown sums to total_matching_queries, while denied_queries_count strictly excludes FAILED rows
        failed_deny_rows = sum(
            b["count"]
            for b in d["decision_breakdown"]
            if b["overall_status"] == "FAILED" and b["policy_decision"] == "DENY"
        )
        true_denied_rows = sum(
            b["count"]
            for b in d["decision_breakdown"]
            if b["overall_status"] == "DENIED" or (b["policy_decision"] == "DENY" and b["overall_status"] != "FAILED")
        )
        assert d["failed_deny_queries_count"] == failed_deny_rows
        assert d["denied_queries_count"] == true_denied_rows
        # Top denial reasons must never report technical 'LLM intent planning failure' as an RBAC denial
        for reason_row in d["top_denial_reasons"]:
            assert "LLM intent planning failure" not in reason_row["reason"]


@pytest.mark.asyncio
async def test_policy_engine_deny_vs_technical_failure_exact_analytics_deltas(
    async_client: AsyncClient, monkeypatch
):
    """Exact delta test: technical failure increments ONLY failed counts; genuine PolicyEngine DENY increments ONLY denied_queries_count."""
    import uuid
    from backend.app.database import async_session_factory
    from backend.app.gateway.feature_tools import handle_get_audit_analytics
    from backend.app.gateway.llm_service import ProposedToolCall

    async def _snap_counts():
        async with async_session_factory() as session:
            res = await handle_get_audit_analytics(session, {}, division_scope="ALL", caller_role="auditor")
            return res.data

    base = await _snap_counts()

    # 1. Trigger a genuine PolicyEngine DENY (Customer Service attempting GIS substation tool)
    cs_user = f"usr_pol_deny_{uuid.uuid4().hex[:8]}"
    tok_cs = make_token(sub=cs_user, role="customer_service", division_scope="ALL")

    class _PolicyDenyLLM:
        async def plan_intent(self, user_query, available_tools, user_context):
            return ProposedToolCall(
                tool_name="search_assets_by_geographic_area",
                arguments={"area_name": "Siripuram", "asset_type": "substation"},
                raw_llm_response="{}",
            )

    with patch("backend.app.routers.gateway.get_llm_service", return_value=_PolicyDenyLLM()):
        r_deny = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "Show substations in Siripuram"},
            headers=auth_header(tok_cs),
        )
        assert r_deny.status_code == 200
        assert r_deny.json()["policy_decision"] == "DENY"

    after_policy_deny = await _snap_counts()
    assert after_policy_deny["denied_queries_count"] == base["denied_queries_count"] + 1
    assert after_policy_deny["failed_queries_count"] == base["failed_queries_count"]
    assert after_policy_deny["failed_deny_queries_count"] == base["failed_deny_queries_count"]

    # 2. Trigger a technical planner failure (Ollama unavailable -> HTTP 500 -> FAILED + overall_policy_decision='DENY')
    tech_user = f"usr_tech_delta_{uuid.uuid4().hex[:8]}"
    tok_tech = make_token(sub=tech_user, role="control_room", division_scope="ALL")
    monkeypatch.setattr(settings, "APP_LLM_PROVIDER", "ollama")
    monkeypatch.setattr(settings, "OLLAMA_BASE_URL", "http://127.0.0.1:19999")
    monkeypatch.setattr(settings, "OLLAMA_TIMEOUT", 1.0)

    r_fail = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "List active outages in Siripuram"},
        headers=auth_header(tok_tech),
    )
    assert r_fail.status_code == 500

    after_tech_fail = await _snap_counts()
    assert after_tech_fail["failed_queries_count"] == after_policy_deny["failed_queries_count"] + 1
    assert after_tech_fail["failed_deny_queries_count"] == after_policy_deny["failed_deny_queries_count"] + 1
    assert after_tech_fail["denied_queries_count"] == after_policy_deny["denied_queries_count"]
