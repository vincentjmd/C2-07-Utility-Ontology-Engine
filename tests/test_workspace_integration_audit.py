"""Regression tests for product-wide conversational & workspace synchronization (D1-D4 + WorkspaceAction)."""

import json
from datetime import datetime, timezone, timedelta
from unittest.mock import patch

import jwt
import pytest
from httpx import AsyncClient, ASGITransport

from backend.app.config import settings
from backend.app.gateway.llm_service import OllamaLLMService, ProposedToolCall, ProposedToolStep
from backend.app.main import app


def make_token(sub: str = "usr_integ_test", role: str = "control_room", division_scope: str = "ALL") -> str:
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


class _ScriptedLLM:
    def __init__(self, plan):
        self._plan = plan

    async def plan_intent(self, user_query, available_tools, user_context):
        return self._plan

    async def synthesize_response(self, user_query, tool_name, tool_result, user_context):
        from backend.app.gateway.llm_service import MockLLMService
        return await MockLLMService().synthesize_response(user_query, tool_name, tool_result, user_context)

    async def synthesize_multi_step_response(self, user_query, step_results, user_context):
        from backend.app.gateway.llm_service import MockLLMService
        return await MockLLMService().synthesize_multi_step_response(user_query, step_results, user_context)


@pytest.mark.asyncio
async def test_d1_cs_directory_sync_partial_id_and_ordinal_selection(async_client: AsyncClient):
    """D1: CS Consumer Directory queries emit SYNC_CONSUMER_DIRECTORY, resolve partial IDs (0/1/>1<=5), and ordinal selection."""
    svc = OllamaLLMService()
    cs_token = make_token(role="customer_service", division_scope="ALL")
    cs_ctx = {"user_role": "customer_service", "role": "customer_service", "active_tab": "connections"}

    # 1. Locality filter syncs Consumer Directory (Madhurawada = 1600)
    plan_loc = svc._finalize_structured_plan(
        {"decision": "call_tool", "tool_name": "search_assets_by_geographic_area", "arguments": {"area_name": "Madhurawada"}},
        "Show me consumers in Madhurawada",
        cs_ctx,
        "{}",
    )
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_loc)):
        res = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "Show me consumers in Madhurawada", "workspace_context": cs_ctx},
            headers=auth_header(cs_token),
        )
        assert res.status_code == 200
        body = res.json()
        assert body["evidence"]["data"]["total_matching"] == 1600
        assert body["workspace_action"]["action_type"] == "APPLY_FILTERS"
        assert body["workspace_action"]["target_tab"] == "connections"
        assert body["workspace_action"]["outcome_expectation"] == "APPLY"
        assert body["workspace_action"]["filters"]["locality"] == "Madhurawada"

    # 2. Unique partial consumer ID 0000001 -> CONS-VSP-0000001 + selected_consumer_id
    plan_u = svc._finalize_structured_plan({"decision": "clarify", "tool_name": None, "arguments": {}}, "Find 0000001", cs_ctx, "{}")
    assert plan_u.tool_name == "search_consumer_directory"
    assert plan_u.arguments["query"] == "0000001"
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_u)):
        res_u = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "Find 0000001", "workspace_context": cs_ctx},
            headers=auth_header(cs_token),
        )
        body_u = res_u.json()
        assert body_u["evidence"]["data"]["total_matching"] == 1
        assert body_u["evidence"]["data"]["selected_consumer_id"] == "CONS-VSP-0000001"
        assert body_u["workspace_action"]["selected_id"] == "CONS-VSP-0000001"

    # 2b. Exact normalized suffix 00001 -> uniquely CONS-VSP-0000001 (prevents 1,112 filler substring hits)
    plan_s5 = svc._finalize_structured_plan({"decision": "clarify", "tool_name": None, "arguments": {}}, "Search consumer 00001", cs_ctx, "{}")
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_s5)):
        res_s5 = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "Search consumer 00001", "workspace_context": cs_ctx},
            headers=auth_header(cs_token),
        )
        body_s5 = res_s5.json()
        assert body_s5["evidence"]["data"]["total_matching"] == 1
        assert body_s5["evidence"]["data"]["selected_consumer_id"] == "CONS-VSP-0000001"
        assert body_s5["workspace_action"]["selected_id"] == "CONS-VSP-0000001"

    # 3. Shared suffix partial ID 0001 -> <= 5 redacted candidates + ordinal follow-up "the second one"
    plan_m = svc._finalize_structured_plan({"decision": "clarify", "tool_name": None, "arguments": {}}, "Search consumer 0001", cs_ctx, "{}")
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_m)):
        res_m = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "Search consumer 0001", "workspace_context": cs_ctx},
            headers=auth_header(cs_token),
        )
        body_m = res_m.json()
        cands = body_m["evidence"]["data"]["candidate_consumer_ids"]
        assert 2 <= len(cands) <= 5
        assert "second one" in body_m["explanation"].lower()

    ord_plan = svc._finalize_structured_plan(
        {"decision": "clarify", "tool_name": None, "arguments": {}},
        "Check outage status for the second one",
        {**cs_ctx, "candidate_consumer_ids": cands},
        "{}",
    )
    assert ord_plan.tool_name == "get_consumer_outage_status"
    assert ord_plan.arguments["customer_id"] == cands[1]

    # 4. Zero-match partial ID 9999999 -> honest 0 match disclosure
    plan_z = svc._finalize_structured_plan({"decision": "clarify", "tool_name": None, "arguments": {}}, "Find 9999999", cs_ctx, "{}")
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_z)):
        res_z = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "Find 9999999", "workspace_context": cs_ctx},
            headers=auth_header(cs_token),
        )
        assert res_z.json()["evidence"]["data"]["total_matching"] == 0


@pytest.mark.asyncio
async def test_d2_cs_broad_locality_clarification_vs_strict_gis_denial(async_client: AsyncClient):
    """D2: CS broad locality asks permitted CS clarification without GIS leakage; explicit GIS queries still DENY."""
    svc = OllamaLLMService()
    cs_token = make_token(role="customer_service", division_scope="ALL")
    cs_ctx = {"user_role": "customer_service", "role": "customer_service", "active_tab": "lookup"}

    # Broad underspecified locality request -> CLARIFICATION_REQUIRED (no GIS tool execution)
    plan_broad = svc._finalize_structured_plan(
        {"decision": "call_tool", "tool_name": "search_assets_by_geographic_area", "arguments": {"area_name": "Siripuram"}},
        "Can you get me the details of Siripuram area?",
        cs_ctx,
        "{}",
    )
    assert plan_broad.tool_name is None
    assert "restricted" in plan_broad.raw_llm_response.lower()
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_broad)):
        res_broad = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "Can you get me the details of Siripuram area?", "workspace_context": cs_ctx},
            headers=auth_header(cs_token),
        )
        b = res_broad.json()
        assert b["policy_decision"] == "PERMIT"
        assert b["workspace_action"]["outcome_expectation"] == "CLARIFICATION_REQUIRED"

    # Explicit restricted GIS request -> STILL strictly hits PolicyEngine DENY
    plan_gis = svc._finalize_structured_plan(
        {"decision": "call_tool", "tool_name": "search_assets_by_geographic_area", "arguments": {"area_name": "Siripuram", "asset_type": "transformer"}},
        "List transformers in Siripuram",
        cs_ctx,
        "{}",
    )
    assert plan_gis.tool_name == "search_assets_by_geographic_area"
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_gis)):
        res_deny = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "List transformers in Siripuram", "workspace_context": cs_ctx},
            headers=auth_header(cs_token),
        )
        assert res_deny.json()["policy_decision"] == "DENY"
        assert res_deny.json()["workspace_action"]["outcome_expectation"] == "DENIED"


@pytest.mark.asyncio
async def test_d3_real_work_orders_complaints_and_compound_outage_lookup(async_client: AsyncClient):
    """D3: Live DB /work-orders and /complaints endpoints obey division/role RBAC; compound outage+WO handles real and missing OMS outages."""
    fen_token = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    fes_token = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-SOUTH")
    cs_token = make_token(role="customer_service", division_scope="ALL")

    # 1. FE North gets North work orders (WO-VSP-0100..)
    r_wo_n = await async_client.get("/api/v1/operational/work-orders", headers=auth_header(fen_token))
    assert r_wo_n.status_code == 200
    d_n = r_wo_n.json()
    assert d_n["total_matching"] >= 50
    assert all(it["division_id"] == "VISAKHAPATNAM-NORTH" for it in d_n["items"])
    first_wo = d_n["items"][0]

    # 2. FE South gets South work orders only
    r_wo_s = await async_client.get("/api/v1/operational/work-orders", headers=auth_header(fes_token))
    assert r_wo_s.status_code == 200
    assert all(it["division_id"] == "VISAKHAPATNAM-SOUTH" for it in r_wo_s.json()["items"])

    # 3. CS denied /work-orders, permitted /complaints
    r_wo_cs = await async_client.get("/api/v1/operational/work-orders", headers=auth_header(cs_token))
    assert r_wo_cs.status_code == 403
    r_cmp_cs = await async_client.get("/api/v1/network/complaints", headers=auth_header(cs_token))
    assert r_cmp_cs.status_code == 200
    assert r_cmp_cs.json()["total_matching"] >= 100

    # 4. Inspect real North WO + linked outage through gateway -> PERMIT + SELECT_WORK_ORDER
    svc = OllamaLLMService()
    fe_ctx = {"user_role": "field_engineer", "division_scope": "VISAKHAPATNAM-NORTH", "active_tab": "workorders"}
    q_real = f"Inspect work order {first_wo['work_order_id']} and linked outage {first_wo['outage_id']}"
    plan_real = svc._finalize_structured_plan({"decision": "clarify", "tool_name": None, "arguments": {}}, q_real, fe_ctx, "{}")
    assert [s.tool_name for s in plan_real.steps] == ["get_work_order_details", "get_outage_details"]
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_real)):
        r_gw = await async_client.post("/api/v1/gateway/query", json={"query": q_real, "workspace_context": fe_ctx}, headers=auth_header(fen_token))
        b_gw = r_gw.json()
        assert b_gw["policy_decision"] == "PERMIT"
        assert b_gw["workspace_action"]["action_type"] == "SELECT_TABLE_ROW"
        assert b_gw["workspace_action"]["entity_type"] == "work_order"
        assert b_gw["workspace_action"]["selected_id"] == first_wo["work_order_id"]

    # 5. Missing/ungrounded outage OUT-VSP-0098 with linked work orders -> honest missing OMS disclosure, no fake crash
    q_miss = "Check status of outage OUT-VSP-0098 and linked work orders"
    plan_miss = svc._finalize_structured_plan({"decision": "clarify", "tool_name": None, "arguments": {}}, q_miss, fe_ctx, "{}")
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_miss)):
        r_miss = await async_client.post("/api/v1/gateway/query", json={"query": q_miss, "workspace_context": fe_ctx}, headers=auth_header(fen_token))
        b_miss = r_miss.json()
        assert b_miss["policy_decision"] == "PERMIT"
        assert "0 wfm work order" in b_miss["explanation"].lower()
        assert "out-vsp-0098" in b_miss["explanation"].lower()


@pytest.mark.asyncio
async def test_d4_auditor_failed_queries_context_and_audit_filter_sync(async_client: AsyncClient):
    """D4: Auditor 'How many have failed?' on audit_log counts overall_status='FAILED' & emits SYNC_AUDIT_FILTERS."""
    svc = OllamaLLMService()
    aud_token = make_token(role="auditor", division_scope="ALL")
    aud_ctx = {"user_role": "auditor", "role": "auditor", "active_tab": "audit_log"}

    plan_fail = svc._finalize_structured_plan(
        {"decision": "call_tool", "tool_name": "get_outage_breakdown", "arguments": {}},
        "How many have failed?",
        aud_ctx,
        "{}",
    )
    assert plan_fail.tool_name == "get_audit_analytics"
    assert plan_fail.arguments.get("overall_status") == "FAILED"

    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_fail)):
        res = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "How many have failed?", "workspace_context": aud_ctx},
            headers=auth_header(aud_token),
        )
        b = res.json()
        assert b["policy_decision"] == "PERMIT"
        assert b["resolved_intent"] == "get_audit_analytics"
        assert b["evidence"]["data"]["filters_applied"]["overall_status"] == "FAILED"
        assert b["evidence"]["data"]["failed_queries_count"] == b["evidence"]["data"]["total_matching_queries"]
        assert b["workspace_action"]["action_type"] == "SYNC_AUDIT_FILTERS"
        assert b["workspace_action"]["filters"]["overall_status"] == "FAILED"


@pytest.mark.asyncio
async def test_universal_19_feature_endpoints_and_canonical_workspace_actions(async_client: AsyncClient):
    """Verify extended REST filters, suffix/prefix consumer ordering, dashboard division isolation, and canonical WorkspaceActions."""
    cr_token = make_token(role="control_room", division_scope="ALL")
    fen_token = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    fes_token = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-SOUTH")
    cs_token = make_token(role="customer_service", division_scope="ALL")
    aud_token = make_token(role="auditor", division_scope="ALL")

    # 1. Dashboard division filter: CR permitted for DIV-NORTH; FE South denied cross-division DIV-NORTH
    r_dash = await async_client.get("/api/v1/dashboard/metrics?division=DIV-NORTH", headers=auth_header(cr_token))
    assert r_dash.status_code == 200
    d_dash = r_dash.json()
    assert d_dash["division_scope"] in ("DIV-NORTH", "VISAKHAPATNAM-NORTH")
    assert d_dash["grid_inventory"]["substations_count"] == 1

    r_dash_cross = await async_client.get("/api/v1/dashboard/metrics?division=DIV-NORTH", headers=auth_header(fes_token))
    assert r_dash_cross.status_code == 403

    # 2. Partial consumer ID suffix/prefix prioritization ("00001" -> CONS-VSP-0000001 first; "3601" -> CONS-VSP-0003601 first)
    r_c1 = await async_client.get("/api/v1/network/consumers?query=00001&limit=5", headers=auth_header(cs_token))
    assert r_c1.status_code == 200
    assert r_c1.json()["items"][0]["customer_id"] == "CONS-VSP-0000001"

    r_c2 = await async_client.get("/api/v1/network/consumers?query=3601&limit=5", headers=auth_header(cs_token))
    assert r_c2.status_code == 200
    assert r_c2.json()["items"][0]["customer_id"] == "CONS-VSP-0003601"

    r_c_none = await async_client.get("/api/v1/network/consumers?query=9999999&limit=5", headers=auth_header(cs_token))
    assert r_c_none.status_code == 200
    assert r_c_none.json()["total"] == 0

    # 3. Work Orders priority & locality filtering + Complaints search/locality filtering + Audit search
    r_wo = await async_client.get("/api/v1/operational/work-orders?priority=HIGH&locality=Madhurawada", headers=auth_header(fen_token))
    assert r_wo.status_code == 200
    assert all((w.get("priority") == "HIGH" and w.get("area_name") == "Madhurawada") for w in r_wo.json()["items"])

    r_cmp = await async_client.get("/api/v1/network/complaints?locality=Madhurawada&status=OPEN", headers=auth_header(cs_token))
    assert r_cmp.status_code == 200
    assert all(c.get("locality") == "Madhurawada" for c in r_cmp.json()["items"])

    r_aud = await async_client.get("/api/v1/audit/logs?search=SIRIPURAM&limit=10", headers=auth_header(aud_token))
    assert r_aud.status_code == 200

    # 4. Canonical WorkspaceActions: SYNC_PROVENANCE_VIEW, SYNC_PERMISSION_VIEW, CLEAR_RELEVANT_FILTERS, SYNC_TOPOLOGY_VIEW (transformer)
    svc = OllamaLLMService()
    aud_prov_ctx = {"user_role": "auditor", "role": "auditor", "active_tab": "provenance"}
    plan_prov = ProposedToolCall(tool_name="get_system_provenance", arguments={"schema_name": "oms"}, raw_llm_response="{}")
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_prov)):
        rp = await async_client.post("/api/v1/gateway/query", json={"query": "Inspect oms schema provenance", "workspace_context": aud_prov_ctx}, headers=auth_header(aud_token))
        bp = rp.json()
        assert bp["workspace_action"]["action_type"] == "SYNC_PROVENANCE_VIEW"
        assert bp["workspace_action"]["selected_id"] == "oms"

    aud_gov_ctx = {"user_role": "auditor", "role": "auditor", "active_tab": "governance"}
    plan_perm = ProposedToolCall(tool_name="lookup_session_permissions", arguments={"check_action": "write"}, raw_llm_response="{}")
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_perm)):
        rg = await async_client.post("/api/v1/gateway/query", json={"query": "Can I delete audit logs?", "workspace_context": aud_gov_ctx}, headers=auth_header(aud_token))
        bg = rg.json()
        assert bg["workspace_action"]["action_type"] == "SYNC_PERMISSION_VIEW"
        assert bg["workspace_action"]["target_tab"] == "governance"

    fe_wo_ctx = {"user_role": "field_engineer", "division_scope": "VISAKHAPATNAM-NORTH", "active_tab": "workorders"}
    plan_clr = svc._finalize_structured_plan({"decision": "clarify", "tool_name": None, "arguments": {}}, "Clear filters", fe_wo_ctx, "{}")
    assert plan_clr.tool_name == "get_work_order_details"
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_clr)):
        rc = await async_client.post("/api/v1/gateway/query", json={"query": "Clear filters", "workspace_context": fe_wo_ctx}, headers=auth_header(fen_token))
        bc = rc.json()
        assert bc["workspace_action"]["action_type"] == "CLEAR_RELEVANT_FILTERS"
        assert bc["workspace_action"]["target_tab"] == "workorders"

    cr_topo_ctx = {"user_role": "control_room", "role": "control_room", "active_tab": "topology"}
    plan_tx = ProposedToolCall(tool_name="get_transformer_hierarchy", arguments={"transformer_id": "DTS-VSP-0001"}, raw_llm_response="{}")
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_tx)):
        rt = await async_client.post("/api/v1/gateway/query", json={"query": "Show hierarchy for transformer DTS-VSP-0001", "workspace_context": cr_topo_ctx}, headers=auth_header(cr_token))
        bt = rt.json()
        assert bt["workspace_action"]["action_type"] == "SYNC_TOPOLOGY_VIEW"
        assert bt["workspace_action"]["entity_type"] == "transformer"
        assert bt["workspace_action"]["selected_id"] == "DTS-VSP-0001"


@pytest.mark.asyncio
async def test_topology_consumer_selection_sync_across_profiles(async_client: AsyncClient):
    """Topology Explorer & Supply Path partial/full consumer lookup chains hierarchy and fails closed on 0/multi/cross-division."""
    cr_token = make_token(role="control_room", division_scope="ALL")
    fen_token = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    fes_token = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-SOUTH")
    cs_token = make_token(role="customer_service", division_scope="ALL")

    cr_topo_ctx = {"user_role": "control_room", "role": "control_room", "active_tab": "topology"}

    # 1. Control Room on Topology Explorer -> unique partial consumer 3671 chains hierarchy + emits SYNC_TOPOLOGY_VIEW
    plan_3671 = ProposedToolCall(
        tool_name="search_consumer_directory",
        arguments={"query": "3671"},
        raw_llm_response="{}",
    )
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_3671)):
        r_cr = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "Show me the details of consumer 3671", "workspace_context": cr_topo_ctx},
            headers=auth_header(cr_token),
        )
        assert r_cr.status_code == 200
        b_cr = r_cr.json()
        assert b_cr["policy_decision"] == "PERMIT"
        assert b_cr["resolved_intent"] == "search_consumer_directory+get_consumer_upstream_hierarchy"
        wa_cr = b_cr["workspace_action"]
        assert wa_cr["action_type"] == "SYNC_TOPOLOGY_VIEW"
        assert wa_cr["target_tab"] == "topology"
        assert wa_cr["entity_type"] == "consumer"
        assert wa_cr["selected_id"] == "CONS-VSP-0003671"
        assert wa_cr["filters"]["mode"] == "consumer"
        assert wa_cr["outcome_expectation"] == "APPLY"

    # 2. Multi-match partial query (00001 -> matches multiple IDs ending/containing 00001? Wait: test with '000' -> multiple)
    plan_multi = ProposedToolCall(
        tool_name="search_consumer_directory",
        arguments={"query": "0001"},
        raw_llm_response="{}",
    )
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_multi)):
        r_multi = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "Show me details of consumer 0001", "workspace_context": cr_topo_ctx},
            headers=auth_header(cr_token),
        )
        b_multi = r_multi.json()
        assert b_multi["workspace_action"]["action_type"] == "NONE"
        assert b_multi["workspace_action"]["outcome_expectation"] == "CLARIFICATION_REQUIRED"

    # 3. Nonexistent consumer -> FAILED (never emits APPLY)
    plan_none = ProposedToolCall(
        tool_name="search_consumer_directory",
        arguments={"query": "9999999"},
        raw_llm_response="{}",
    )
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_none)):
        r_none = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "Show me details of consumer 9999999", "workspace_context": cr_topo_ctx},
            headers=auth_header(cr_token),
        )
        b_none = r_none.json()
        assert b_none["workspace_action"]["action_type"] == "NONE"
        assert b_none["workspace_action"]["outcome_expectation"] == "FAILED"

    # 4. Field Engineer North authorized consumer (both explicit ID & D1b partial ID) vs cross-division denial
    fen_ctx = {"user_role": "field_engineer", "role": "field_engineer", "division_scope": "VISAKHAPATNAM-NORTH", "active_tab": "topology"}
    plan_north = ProposedToolCall(tool_name="get_consumer_upstream_hierarchy", arguments={"customer_id": "CONS-VSP-0003601"}, raw_llm_response="{}")
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_north)):
        r_fn = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "Show me consumer CONS-VSP-0003601", "workspace_context": fen_ctx},
            headers=auth_header(fen_token),
        )
        assert r_fn.json()["workspace_action"]["selected_id"] == "CONS-VSP-0003601"
        assert r_fn.json()["workspace_action"]["action_type"] == "SYNC_TOPOLOGY_VIEW"

    svc_d1b = OllamaLLMService()
    plan_fe_partial = svc_d1b._resolve_workspace_and_defect_guards("Show consumer 3601", fen_ctx)
    assert plan_fe_partial is not None
    assert plan_fe_partial.steps[0].tool_name == "get_consumer_upstream_hierarchy"
    assert plan_fe_partial.steps[0].arguments == {"customer_id": "CONS-VSP-0003601"}

    plan_xdiv = ProposedToolCall(tool_name="get_consumer_upstream_hierarchy", arguments={"customer_id": "CONS-VSP-0007201"}, raw_llm_response="{}")
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_xdiv)):
        r_xdiv = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "Trace supply path for CONS-VSP-0007201", "workspace_context": fen_ctx},
            headers=auth_header(fen_token),
        )
        bx = r_xdiv.json()
        assert bx["policy_decision"] == "DENY"
        assert bx["workspace_action"]["outcome_expectation"] == "DENIED"

    # 5. Field Engineer South authorized consumer + Customer Service Supply Path partial ID
    fes_ctx = {"user_role": "field_engineer", "role": "field_engineer", "division_scope": "VISAKHAPATNAM-SOUTH", "active_tab": "topology"}
    plan_south = ProposedToolCall(tool_name="get_consumer_upstream_hierarchy", arguments={"customer_id": "CONS-VSP-0007201"}, raw_llm_response="{}")
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_south)):
        r_fs = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "Show me consumer CONS-VSP-0007201", "workspace_context": fes_ctx},
            headers=auth_header(fes_token),
        )
        assert r_fs.json()["workspace_action"]["selected_id"] == "CONS-VSP-0007201"
        assert r_fs.json()["workspace_action"]["action_type"] == "SYNC_TOPOLOGY_VIEW"

    cs_sp_ctx = {"user_role": "customer_service", "role": "customer_service", "active_tab": "supplypath"}
    with patch("backend.app.routers.gateway.get_llm_service", return_value=_ScriptedLLM(plan_3671)):
        r_cs = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "Show me the details of consumer 3671", "workspace_context": cs_sp_ctx},
            headers=auth_header(cs_token),
        )
        b_cs = r_cs.json()
        assert b_cs["workspace_action"]["action_type"] == "SYNC_TOPOLOGY_VIEW"
        assert b_cs["workspace_action"]["target_tab"] == "supplypath"
        assert b_cs["workspace_action"]["selected_id"] == "CONS-VSP-0003671"
