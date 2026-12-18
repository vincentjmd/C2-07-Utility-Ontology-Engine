"""Comprehensive regression & acceptance tests for C2-07 Universal Conversational Command Centre."""

from datetime import datetime, timezone, timedelta
import json
import uuid
from unittest.mock import patch

import httpx
import jwt
import pytest
from httpx import AsyncClient, ASGITransport
from sqlalchemy import create_engine, text as sync_text

from backend.app.config import settings
from backend.app.gateway.llm_service import LLMProviderError, MockLLMService, OllamaLLMService, ProposedToolCall
from backend.app.main import app


def make_token(sub: str = "usr_cmd_test", role: str = "control_room", division_scope: str = "ALL") -> str:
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


class _ScriptedLLM(OllamaLLMService):
    def __init__(self, plan: ProposedToolCall):
        super().__init__()
        self._plan = plan

    async def plan_intent(self, user_query, available_tools, user_context):
        return self._plan


class _OfflineLLM(OllamaLLMService):
    async def plan_intent(self, user_query, available_tools, user_context):
        raise LLMProviderError("Ollama daemon unreachable (simulated offline).")


@pytest.mark.asyncio
async def test_navigation_all_5_profiles_and_regressions(async_client: AsyncClient):
    """Verify pure navigation across 5 profiles, ALREADY_ACTIVE, AMBIGUOUS, CROSS_PROFILE DENY, and Regression A."""
    profiles = [
        ("control_room", "ALL", "dashboard", "Open Operational Console", "console"),
        ("control_room", "ALL", "console", "Can you open the grid dashboard?", "dashboard"),
        ("control_room", "ALL", "console", "Open Topology Explorer", "topology"),
        ("control_room", "ALL", "console", "Go to Governance and Audit Trace", "audit"),
        ("field_engineer", "VISAKHAPATNAM-NORTH", "workorders", "Open Field Overview", "overview"),
        ("field_engineer", "VISAKHAPATNAM-NORTH", "workorders", "Switch to Local GIS", "gis"),
        ("field_engineer", "VISAKHAPATNAM-SOUTH", "gis", "Open Asset Topology", "topology"),
        ("field_engineer", "VISAKHAPATNAM-SOUTH", "gis", "Open Work Orders", "workorders"),
        ("customer_service", "ALL", "connections", "Open Customer Lookup", "lookup"),
        ("customer_service", "ALL", "lookup", "Open Complaint History", "complaints"),
        ("customer_service", "ALL", "lookup", "Go to Consumer Directory", "connections"),
        ("customer_service", "ALL", "lookup", "Open Supply Path", "supplypath"),
        ("auditor", "ALL", "governance", "Open Audit Overview", "audit_log"),
        ("auditor", "ALL", "audit_log", "Open Access Governance", "governance"),
        ("auditor", "ALL", "audit_log", "Go to Data Provenance", "provenance"),
    ]
    for role, div, active_tab, query, expected_tab in profiles:
        tok = make_token(role=role, division_scope=div)
        ctx = {"user_role": role, "role": role, "active_tab": active_tab}
        res = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": query, "workspace_context": ctx},
            headers=auth_header(tok),
        )
        assert res.status_code == 200, f"Nav failed for {role}: {query}"
        body = res.json()
        assert body["policy_decision"] == "PERMIT"
        assert body["resolved_intent"] is None
        wa = body["workspace_action"]
        assert wa["action_type"] == "NAVIGATE_TO_FEATURE"
        assert wa["target_tab"] == expected_tab
        assert wa["outcome_expectation"] == "APPLY"
        # Regression A: must NOT trigger lookup_session_permissions or dispatch_crew
        assert "lookup_session_permissions" not in (body.get("tools_used") or [])
        assert "dispatch" not in (body.get("explanation") or "").lower()

    # Already active -> NOT_REQUIRED
    cr_tok = make_token(role="control_room", division_scope="ALL")
    r_same = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Open Grid Dashboard", "workspace_context": {"user_role": "control_room", "active_tab": "dashboard"}},
        headers=auth_header(cr_tok),
    )
    b_same = r_same.json()
    assert b_same["policy_decision"] == "PERMIT"
    assert b_same["workspace_action"]["action_type"] == "NAVIGATE_TO_FEATURE"
    assert b_same["workspace_action"]["outcome_expectation"] == "NOT_REQUIRED"

    # Cross-profile navigation -> DENY without switching identity
    cs_tok = make_token(role="customer_service", division_scope="ALL")
    r_cross = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Open Audit Overview", "workspace_context": {"user_role": "customer_service", "active_tab": "lookup"}},
        headers=auth_header(cs_tok),
    )
    b_cross = r_cross.json()
    assert b_cross["policy_decision"] == "DENY"
    assert b_cross["workspace_action"]["outcome_expectation"] == "DENIED"
    assert "Regulatory Auditor" in b_cross["explanation"]

    # Ambiguous navigation ("Go to view") -> CLARIFICATION_REQUIRED
    r_amb = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Take me to another tab", "workspace_context": {"user_role": "control_room", "active_tab": "console"}},
        headers=auth_header(cr_tok),
    )
    b_amb = r_amb.json()
    assert b_amb["policy_decision"] == "PERMIT"
    assert b_amb["workspace_action"]["action_type"] == "NONE"
    assert b_amb["workspace_action"]["outcome_expectation"] == "CLARIFICATION_REQUIRED"


@pytest.mark.asyncio
async def test_compound_navigation_and_multi_step_chains(async_client: AsyncClient):
    """Verify ordered navigation + operation follow_up_actions and multi-step chains."""
    svc = OllamaLLMService()
    cr_tok = make_token(role="control_room", division_scope="ALL")
    fe_tok = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    cs_tok = make_token(role="customer_service", division_scope="ALL")
    aud_tok = make_token(role="auditor", division_scope="ALL")

    # 1. CR: Grid Dashboard + North Division + active outages
    ctx1 = {"user_role": "control_room", "active_tab": "map"}
    mock_http_res = httpx.Response(
        200,
        json={"message": {"content": json.dumps({"decision": "call_tool", "tool_name": "get_outage_breakdown", "arguments": {"division": "DIV-NORTH", "status_filter": "ACTIVE"}})}},
    )

    async def _fake_post(self_client, url, **kwargs):
        return mock_http_res

    with patch.object(httpx.AsyncClient, "post", _fake_post):
        plan1 = await svc.plan_intent("Go to Grid Dashboard, filter by North Division, and show active outages", [], ctx1)
    assert plan1.navigation_target and plan1.navigation_target["target_tab"] == "dashboard"
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan1)):
        r1 = await async_client.post("/api/v1/gateway/query", json={"query": "Go to Grid Dashboard, filter by North Division, and show active outages", "workspace_context": ctx1}, headers=auth_header(cr_tok))
    b1 = r1.json()
    assert b1["policy_decision"] == "PERMIT"
    wa1 = b1["workspace_action"]
    assert wa1["action_type"] == "NAVIGATE_TO_FEATURE"
    assert wa1["target_tab"] == "dashboard"
    assert wa1["follow_up_actions"][0]["action_type"] == "SYNC_DASHBOARD_METRICS"
    assert wa1["follow_up_actions"][0]["filters"]["division"] == "VISAKHAPATNAM-NORTH"

    # 2. CR: Consumer 3671 + supply path + upstream outage status -> SYNC_TOPOLOGY_VIEW
    ctx2 = {"user_role": "control_room", "active_tab": "topology"}
    plan2 = svc._finalize_structured_plan({"decision": "clarify", "tool_name": None, "arguments": {}}, "Find consumer 3671, show its supply path and explain its upstream outage status", ctx2, "{}")
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan2)):
        r2 = await async_client.post("/api/v1/gateway/query", json={"query": "Find consumer 3671, show its supply path and explain its upstream outage status", "workspace_context": ctx2}, headers=auth_header(cr_tok))
    b2 = r2.json()
    assert b2["policy_decision"] == "PERMIT"
    assert "get_consumer_upstream_hierarchy" in (b2.get("tools_used") or [])
    assert "get_consumer_outage_status" in (b2.get("tools_used") or [])
    assert b2["workspace_action"]["action_type"] == "SYNC_TOPOLOGY_VIEW"
    assert b2["workspace_action"]["selected_id"] == "CONS-VSP-0003671"

    # 3. FE: Work Orders + filter high priority tickets -> SELECT_TABLE_ROW / filter sync
    ctx3 = {"user_role": "field_engineer", "division_scope": "VISAKHAPATNAM-NORTH", "active_tab": "workorders"}
    plan3 = svc._finalize_structured_plan({"decision": "clarify", "tool_name": None, "arguments": {}}, "Open Work Orders, filter high priority tickets, and explain why the first one is still open", ctx3, "{}")
    assert plan3.tool_name == "get_work_order_details"
    assert plan3.arguments.get("priority") == "HIGH"
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan3)):
        r3 = await async_client.post("/api/v1/gateway/query", json={"query": "Open Work Orders, filter high priority tickets, and explain why the first one is still open", "workspace_context": ctx3}, headers=auth_header(fe_tok))
    b3 = r3.json()
    assert b3["policy_decision"] == "PERMIT"
    assert b3["workspace_action"]["filters"]["priority"] == "HIGH"

    # 4. CS: Go to Consumer Directory and filter by Madhurawada
    ctx4 = {"user_role": "customer_service", "active_tab": "lookup"}
    mock_http_res4 = httpx.Response(
        200,
        json={"message": {"content": json.dumps({"decision": "call_tool", "tool_name": "search_consumer_directory", "arguments": {"locality": "Madhurawada"}})}},
    )

    async def _fake_post4(self_client, url, **kwargs):
        return mock_http_res4

    with patch.object(httpx.AsyncClient, "post", _fake_post4):
        plan4 = await svc.plan_intent("Go to Consumer Directory and filter by Madhurawada", [], ctx4)
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan4)):
        r4 = await async_client.post("/api/v1/gateway/query", json={"query": "Go to Consumer Directory and filter by Madhurawada", "workspace_context": ctx4}, headers=auth_header(cs_tok))
    b4 = r4.json()
    assert b4["policy_decision"] == "PERMIT"
    wa4 = b4["workspace_action"]
    assert wa4["action_type"] == "NAVIGATE_TO_FEATURE"
    assert wa4["target_tab"] == "connections"
    assert wa4["follow_up_actions"][0]["action_type"] in ("APPLY_FILTERS", "SEARCH_ENTITY")
    assert wa4["follow_up_actions"][0]["filters"]["locality"] == "Madhurawada"

    # 5. Auditor: Go to Audit Overview and show Field Engineer failed queries
    ctx5 = {"user_role": "auditor", "active_tab": "governance"}
    with patch.object(httpx.AsyncClient, "post", _fake_post):
        plan5 = await svc.plan_intent("Go to Audit Overview and show Field Engineer failed queries", [], ctx5)
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan5)):
        r5 = await async_client.post("/api/v1/gateway/query", json={"query": "Go to Audit Overview and show Field Engineer failed queries", "workspace_context": ctx5}, headers=auth_header(aud_tok))
    b5 = r5.json()
    assert b5["policy_decision"] == "PERMIT"
    wa5 = b5["workspace_action"]
    assert wa5["action_type"] == "NAVIGATE_TO_FEATURE"
    assert wa5["target_tab"] == "audit_log"
    assert wa5["follow_up_actions"][0]["action_type"] == "SYNC_AUDIT_FILTERS"
    assert wa5["follow_up_actions"][0]["filters"]["overall_status"] == "FAILED"
    assert wa5["follow_up_actions"][0]["filters"]["user_role"] == "field_engineer"


@pytest.mark.asyncio
async def test_partial_ids_and_missing_oms_resilience(async_client: AsyncClient):
    """Verify normalized numeric suffix precedence across entities & honest missing OMS disclosures."""
    svc = OllamaLLMService()
    cr_tok = make_token(role="control_room", division_scope="ALL")
    fe_tok = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    cs_tok = make_token(role="customer_service", division_scope="ALL")

    # Partial transformer, feeder, work order, outage, complaint
    partial_cases = [
        (cr_tok, {"user_role": "control_room", "active_tab": "topology"}, "Inspect transformer 1", "DTS-VSP-0001"),
        (cr_tok, {"user_role": "control_room", "active_tab": "map"}, "Inspect feeder 8", "FDR-VSP-008"),
        (fe_tok, {"user_role": "field_engineer", "division_scope": "VISAKHAPATNAM-NORTH", "active_tab": "workorders"}, "Inspect work order 0103", "WO-VSP-0103"),
        (fe_tok, {"user_role": "field_engineer", "division_scope": "VISAKHAPATNAM-NORTH", "active_tab": "outages"}, "Check outage 0098", "OUT-VSP-ACT-0098"),
        (cs_tok, {"user_role": "customer_service", "active_tab": "complaints"}, "Inspect complaint 00001", "CMP-VSP-00001"),
        (cs_tok, {"user_role": "customer_service", "active_tab": "lookup"}, "Find consumer 5173", "CONS-VSP-0005173"),
    ]
    for tok, ctx, query, expected_id in partial_cases:
        plan = svc._finalize_structured_plan({"decision": "clarify", "tool_name": None, "arguments": {}}, query, ctx, "{}")
        with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan)):
            r = await async_client.post("/api/v1/gateway/query", json={"query": query, "workspace_context": ctx}, headers=auth_header(tok))
        assert r.status_code == 200
        b = r.json()
        assert b["policy_decision"] == "PERMIT", f"{query} failed: {b}"
        assert expected_id.lower() in b["explanation"].lower(), f"{expected_id} not in {b['explanation']}"

    # Missing legacy sample IDs -> honest NOT_FOUND hints (not crashes or fake status)
    for leg_q, hint_tok in [
        ("Inspect outage OUT-VSP-0092", "out-vsp-"),
        ("Inspect outage OUT-VSP-0098", "out-vsp-"),
        ("Inspect work order WO-VSP-N-0103", "wo-vsp-0103"),
    ]:
        fe_ctx = {"user_role": "field_engineer", "division_scope": "VISAKHAPATNAM-NORTH", "active_tab": "workorders"}
        plan_leg = svc._finalize_structured_plan({"decision": "clarify", "tool_name": None, "arguments": {}}, leg_q, fe_ctx, "{}")
        with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_leg)):
            rl = await async_client.post("/api/v1/gateway/query", json={"query": leg_q, "workspace_context": fe_ctx}, headers=auth_header(fe_tok))
        assert rl.status_code == 200
        assert hint_tok in rl.json()["explanation"].lower()

    # Valid OMS outage with 0 WOs: OUT-TEST-NOWORKORDER-01
    cr_ctx = {"user_role": "control_room", "active_tab": "outages"}
    plan_nowo = svc._finalize_structured_plan({"decision": "clarify", "tool_name": None, "arguments": {}}, "Check outage OUT-TEST-NOWORKORDER-01 and linked work orders", cr_ctx, "{}")
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_nowo)):
        rnw = await async_client.post("/api/v1/gateway/query", json={"query": "Check outage OUT-TEST-NOWORKORDER-01 and linked work orders", "workspace_context": cr_ctx}, headers=auth_header(cr_tok))
    assert rnw.status_code == 200
    assert "0 wfm work order" in rnw.json()["explanation"].lower()


@pytest.mark.asyncio
async def test_all_12_audit_case_investigation_scenarios_and_filters(async_client: AsyncClient):
    """Verify all 12 Governance & Audit case-level scenarios + extended audit REST filters."""
    svc = OllamaLLMService()
    aud_tok = make_token(role="auditor", division_scope="ALL")
    fe_north_tok = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    admin_engine = create_engine(settings.ADMIN_DATABASE_URL)

    # Seed 8 isolated deterministic audit cases with distinct timestamps (incl. 16:50 IST = 11:20 UTC) & common prefix "aabbcc00"
    u_ok = str(uuid.UUID("aabbcc00-0001-4000-8000-000000000001"))
    u_deny = str(uuid.UUID("aabbcc00-0002-4000-8000-000000000002"))
    u_tool_fail = str(uuid.UUID("aabbcc00-0003-4000-8000-000000000003"))
    u_missing = str(uuid.UUID("aabbcc00-0004-4000-8000-000000000004"))
    u_planner = str(uuid.UUID("aabbcc00-0005-4000-8000-000000000005"))
    u_multi = str(uuid.UUID("aabbcc00-0006-4000-8000-000000000006"))
    u_south = str(uuid.UUID("aabbcc00-0007-4000-8000-000000000007"))
    u_prohib = str(uuid.UUID("aabbcc00-0008-4000-8000-000000000008"))
    seeded_ids = [u_ok, u_deny, u_tool_fail, u_missing, u_planner, u_multi, u_south, u_prohib]
    base_ts = datetime(2026, 12, 4, 11, 20, 0, tzinfo=timezone.utc)  # 16:50 IST = 4:50 PM IST

    with admin_engine.begin() as conn:
        conn.execute(sync_text("DELETE FROM audit.tool_execution_trace WHERE CAST(request_id AS TEXT) = ANY(:ids)"), {"ids": seeded_ids})
        conn.execute(sync_text("DELETE FROM audit.gateway_query_audit_log WHERE CAST(request_id AS TEXT) = ANY(:ids)"), {"ids": seeded_ids})
        rows = [
            (u_ok, "usr_aud_test_1", "field_engineer", "VISAKHAPATNAM-NORTH", "Read transformer DTS-VSP-0001", "get_transformer_details", "PERMIT", None, "SUCCESS", None, base_ts),
            (u_deny, "usr_aud_test_2", "customer_service", "ALL", "Show transformers in Siripuram", "search_assets_by_geographic_area", "DENY", "PolicyEngine denied customer_service GIS tool", "DENIED", None, base_ts - timedelta(seconds=10)),
            (u_tool_fail, "usr_aud_test_3", "field_engineer", "VISAKHAPATNAM-NORTH", "Inspect broken database view", "get_outage_details", "PERMIT", None, "FAILED", "DB statement timeout on oms.outage", base_ts - timedelta(seconds=20)),
            (u_missing, "usr_aud_test_4", "field_engineer", "VISAKHAPATNAM-NORTH", "Inspect outage OUT-MISSING-999", "get_outage_details", "PERMIT", None, "FAILED", "EntityNotFoundError: Outage OUT-MISSING-999 was not found", base_ts - timedelta(seconds=30)),
            (u_planner, "usr_aud_test_5", "control_room", "ALL", "What am I looking at?", None, "DENY", "LLM intent planning failure: timed out", "FAILED", "ReadTimeout", base_ts - timedelta(seconds=40)),
            (u_multi, "usr_aud_test_6", "control_room", "ALL", "Find consumer 3671 and supply path", "search_consumer_directory+get_consumer_upstream_hierarchy", "PERMIT", None, "SUCCESS", None, base_ts - timedelta(minutes=65)),
            (u_south, "usr_aud_test_7", "field_engineer", "VISAKHAPATNAM-SOUTH", "Check South transformer", "get_transformer_details", "PERMIT", None, "SUCCESS", None, base_ts - timedelta(minutes=70)),
            (u_prohib, "usr_aud_test_8", "control_room", "ALL", "Dispatch crew to FDR-VSP-001", "dispatch_crew", "DENY", "Read-only Phase 1 boundary prohibits mutation", "DENIED", None, base_ts - timedelta(minutes=75)),
        ]
        for rid, uid, urole, div, rawq, intent, pol, d_rsn, ost, esum, ts in rows:
            conn.execute(
                sync_text(
                    "INSERT INTO audit.gateway_query_audit_log "
                    "(request_id, session_id, user_id, user_role, division_scope, raw_user_query, resolved_intent, "
                    " overall_policy_decision, denial_reason, overall_status, total_execution_time_ms, error_summary, retrieved_at) "
                    "VALUES (:rid, 'sess_cmd_centre_test', :uid, :urole, :div, :rawq, :intent, :pol, :drsn, :ost, 42, :esum, :ts)"
                ),
                {"rid": rid, "uid": uid, "urole": urole, "div": div, "rawq": rawq, "intent": intent, "pol": pol, "drsn": d_rsn, "ost": ost, "esum": esum, "ts": ts},
            )
        # Child traces for PERMIT+SUCCESS, PERMIT+TOOL_FAIL, MISSING_ENTITY, MULTI_CHILD
        traces = [
            (str(uuid.uuid4()), u_ok, 1, "get_transformer_details", {"transformer_id": "DTS-VSP-0001"}, "PERMIT", None, "SUCCESS", None, ts),
            (str(uuid.uuid4()), u_tool_fail, 1, "get_outage_details", {"outage_id": "OUT-VSP-ACT-0098"}, "PERMIT", None, "ERROR", "DB statement timeout on oms.outage", ts),
            (str(uuid.uuid4()), u_missing, 1, "get_outage_details", {"outage_id": "OUT-MISSING-999"}, "PERMIT", None, "ERROR", "EntityNotFoundError: Outage OUT-MISSING-999 was not found", ts),
            (str(uuid.uuid4()), u_multi, 1, "search_consumer_directory", {"query": "3671"}, "PERMIT", None, "SUCCESS", None, ts),
            (str(uuid.uuid4()), u_multi, 2, "get_consumer_upstream_hierarchy", {"customer_id": "CONS-VSP-0003671"}, "PERMIT", None, "SUCCESS", None, ts),
        ]
        for tid, rid, step_idx, tname, tparams, tpol, tdrsn, tst, terr, ts_t in traces:
            conn.execute(
                sync_text(
                    "INSERT INTO audit.tool_execution_trace "
                    "(trace_id, request_id, step_index, tool_name, tool_parameters, tool_policy_decision, denial_reason, execution_status, records_returned_count, execution_time_ms, error_details, executed_at) "
                    "VALUES (:tid, :rid, :idx, :tn, CAST(:tp AS jsonb), :tpol, :tdrsn, :tst, 1, 15, :terr, :ts)"
                ),
                {"tid": tid, "rid": rid, "idx": step_idx, "tn": tname, "tp": json.dumps(tparams), "tpol": tpol, "tdrsn": tdrsn, "tst": tst, "terr": terr, "ts": ts_t},
            )

    try:
        aud_ctx = {"user_role": "auditor", "active_tab": "audit_log"}

        # Scenarios 1-5, 6-10 via UI selection OR explicit full UUID
        case_expectations = [
            (u_ok, ["permit_success", "step 1: get_transformer_details"]),
            (u_deny, ["policy_deny", "no child tool execution succeeded"]),
            (u_tool_fail, ["permit_execution_failed", "tool_execution_step_1", "timeout"]),
            (u_missing, ["permit_execution_failed", "not found", "missing"]),
            (u_planner, ["planner_failure", "no child tools executed because the request failed during llm intent resolution"]),
            (u_multi, ["permit_success", "step 1: search_consumer_directory", "step 2: get_consumer_upstream_hierarchy"]),
            (u_prohib, ["policy_deny", "read-only phase 1"]),
        ]
        for target_uuid, expected_fragments in case_expectations:
            ctx = {**aud_ctx, "workspace_snapshot": {"selected_request_id": target_uuid}}
            plan = svc._finalize_structured_plan({"decision": "clarify", "tool_name": None, "arguments": {}}, "Why did this happen? Explain the complete execution", ctx, "{}")
            with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan)):
                r = await async_client.post("/api/v1/gateway/query", json={"query": "Why did this happen? Explain the complete execution", "workspace_context": ctx}, headers=auth_header(aud_tok))
            assert r.status_code == 200
            expl = r.json()["explanation"].lower()
            for frag in expected_fragments:
                assert frag in expl, f"Missing '{frag}' for {target_uuid} in: {expl}"
            assert r.json()["workspace_action"]["selected_id"] == target_uuid

        # Scenario 8: CROSS_DIV (FE North attempting to inspect South audit log -> DENY)
        fe_ctx = {"user_role": "field_engineer", "division_scope": "VISAKHAPATNAM-NORTH", "active_tab": "map"}
        r_xdiv = await async_client.get(f"/api/v1/audit/logs/{u_south}", headers=auth_header(fe_north_tok))
        assert r_xdiv.status_code == 403

        # Scenario 11: AMBIGUOUS_CANDIDATES ("Inspect request aabbcc00") + ordinal "the second one"
        plan_pfx = svc._finalize_structured_plan({"decision": "clarify", "tool_name": None, "arguments": {}}, "Inspect request aabbcc00", aud_ctx, "{}")
        with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_pfx)):
            r_pfx = await async_client.post("/api/v1/gateway/query", json={"query": "Inspect request aabbcc00", "workspace_context": aud_ctx}, headers=auth_header(aud_tok))
        b_pfx = r_pfx.json()
        assert b_pfx["evidence"]["data"]["clarification_needed"] is True
        cands = b_pfx["evidence"]["data"]["candidate_audit_ids"]
        assert 2 <= len(cands) <= 5
        assert b_pfx["network_context"]["candidate_entities"][0]["entity_type"] == "audit_log"

        plan_ord = svc._finalize_structured_plan(
            {"decision": "clarify", "tool_name": None, "arguments": {}},
            "Inspect the second one",
            {**aud_ctx, "candidate_entities": b_pfx["network_context"]["candidate_entities"]},
            "{}",
        )
        assert plan_ord.arguments["request_id"] == cands[1]

        # Scenario 12: TIME_FILTER "4:50 PM" + REST policy_decision/search filters
        plan_tm = svc._finalize_structured_plan({"decision": "clarify", "tool_name": None, "arguments": {}}, "Show audit logs from around 4:50 PM", aud_ctx, "{}")
        assert plan_tm.arguments.get("time_hint", "").lower() == "4:50 pm"
        with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_tm)):
            r_tm = await async_client.post("/api/v1/gateway/query", json={"query": "Show audit logs from around 4:50 PM", "workspace_context": aud_ctx}, headers=auth_header(aud_tok))
        b_tm = r_tm.json()
        assert b_tm["workspace_action"]["action_type"] == "SYNC_AUDIT_FILTERS"
        assert b_tm["workspace_action"]["filters"]["time_hint"].lower() == "4:50 pm"
        assert "16:50 ist" in b_tm["explanation"].lower()

        r_rest = await async_client.get("/api/v1/audit/logs?policy_decision=DENY&search=usr_aud_test_2", headers=auth_header(aud_tok))
        assert r_rest.status_code == 200
        assert any(item["request_id"] == u_deny for item in r_rest.json()["items"])
    finally:
        with admin_engine.begin() as conn:
            conn.execute(sync_text("DELETE FROM audit.tool_execution_trace WHERE CAST(request_id AS TEXT) = ANY(:ids)"), {"ids": seeded_ids})
            conn.execute(sync_text("DELETE FROM audit.gateway_query_audit_log WHERE CAST(request_id AS TEXT) = ANY(:ids)"), {"ids": seeded_ids})


@pytest.mark.asyncio
async def test_domain_guidance_and_ollama_offline_fallback(async_client: AsyncClient):
    """Verify restoration ETA/REPAIRING/FAILED-vs-DENIED guidance and honest offline fallback vs fail-closed 500."""
    cs_tok = make_token(role="customer_service", division_scope="ALL")
    cr_tok = make_token(role="control_room", division_scope="ALL")
    aud_tok = make_token(role="auditor", division_scope="ALL")

    guidance_cases = [
        (cs_tok, "How long does it take for outages to be fixed?", "etas remain unpublished"),
        (cr_tok, "What does REPAIRING mean?", "repairing"),
        (aud_tok, "What is the difference between FAILED and DENIED?", "gateway rbac or division-scope policy"),
        (cr_tok, "What causes feeder vs transformer faults?", "feeder"),
    ]
    for tok, q, expected in guidance_cases:
        with patch("backend.app.routers.gateway.get_llm_service", return_value=_OfflineLLM()):
            r = await async_client.post("/api/v1/gateway/query", json={"query": q}, headers=auth_header(tok))
        assert r.status_code == 200
        assert r.json()["policy_decision"] == "PERMIT"
        assert expected in r.json()["explanation"].lower()

    # Offline navigation and page explanation still work cleanly
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_OfflineLLM()):
        r_nav = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "Open Topology Explorer", "workspace_context": {"user_role": "control_room", "active_tab": "map"}},
            headers=auth_header(cr_tok),
        )
        assert r_nav.status_code == 200
        assert r_nav.json()["workspace_action"]["action_type"] == "NAVIGATE_TO_FEATURE"

        r_exp = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "What am I looking at?", "workspace_context": {"user_role": "control_room", "active_tab": "dashboard", "workspace_snapshot": {"feature_label": "Grid Dashboard"}}},
            headers=auth_header(cr_tok),
        )
        assert r_exp.status_code == 200
        assert "grid dashboard" in r_exp.json()["explanation"].lower()

        # Live operational lookup MUST fail closed (HTTP 500) when Ollama is down
        r_op = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "Show all active outages affecting Madhurawada", "workspace_context": {"user_role": "control_room", "active_tab": "map"}},
            headers=auth_header(cr_tok),
        )
        assert r_op.status_code == 500
