"""Unseen-Paraphrase Semantic Understanding Benchmark & Minimal-Pair Verification Suite.

Evaluates semantic understanding across four separate dimensions required by
the C2-07 Universal Semantic Understanding Engine specification:
  1. Semantic Interpretation Accuracy (SemanticFrame meaning, negation, act, focus)
  2. Operational Plan Construction Accuracy (tools, args, no premature heuristics)
  3. Tool & UI Action Execution Verification (PolicyEngine, WorkspaceAction contracts)
  4. Final Grounded Response Accuracy (DB facts, causal answers, visual legend truth)
"""

from datetime import datetime, timedelta, timezone
import uuid

import jwt
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, text

from backend.app.config import settings
from backend.app.gateway.semantic_engine import (
    SemanticFrame,
    parse_semantic_frame_offline,
    resolve_and_plan_from_frame,
)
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


def _auth(role: str = "control_room", div: str = "ALL", sub: str = "usr_sem_bench") -> dict:
    return {"Authorization": f"Bearer {_make_token(sub, role, div)}"}


@pytest_asyncio.fixture
async def async_client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


# =============================================================================
# Dimension 1 & 2: Deterministic Semantic Frame & Plan Verification (Offline/Mock)
# =============================================================================

@pytest.mark.asyncio
async def test_semantic_4_dimensions_minimal_pairs_and_examples(async_client: AsyncClient):
    """Verify all 5 word-'open' minimal pairs, Examples A-E, & Section 7 regressions deterministically."""
    # Seed isolated transient DENY/ROLE vs DENY/DIVISION audit rows in disposable test DB via admin role
    req_role_deny = uuid.UUID("eeeeeeee-0000-4000-8000-000000000001")
    req_div_deny = uuid.UUID("eeeeeeee-0000-4000-8000-000000000002")
    admin_engine = create_engine(settings.ADMIN_DATABASE_URL)
    with admin_engine.begin() as conn:
        conn.execute(
            text("DELETE FROM audit.tool_execution_trace WHERE request_id IN (:r1, :r2);"),
            {"r1": req_role_deny, "r2": req_div_deny},
        )
        conn.execute(
            text("DELETE FROM audit.gateway_query_audit_log WHERE request_id IN (:r1, :r2);"),
            {"r1": req_role_deny, "r2": req_div_deny},
        )
        conn.execute(
            text(
                "INSERT INTO audit.gateway_query_audit_log "
                "(request_id, session_id, user_id, user_role, division_scope, raw_user_query, resolved_intent, "
                "overall_policy_decision, denial_reason, overall_status, total_execution_time_ms, retrieved_at) VALUES "
                "(:r1, 'sem-bench', 'usr_cs_b', 'customer_service', 'ALL', 'Inspect pole P-00001', 'get_pole_details', "
                "'DENY', 'Role customer_service is not authorized for tool get_pole_details under RBAC allowlist.', 'DENIED', 18, NOW()), "
                "(:r2, 'sem-bench', 'usr_fen_b', 'field_engineer', 'VISAKHAPATNAM-NORTH', 'Check transformer DTS-VSP-0001', 'get_transformer_hierarchy', "
                "'DENY', 'Access denied: DTS-VSP-0001 belongs to VISAKHAPATNAM-CENTRAL outside division scope VISAKHAPATNAM-NORTH.', 'DENIED', 21, NOW());"
            ),
            {"r1": req_role_deny, "r2": req_div_deny},
        )

    try:
        # 1. Word 'open' minimal pairs
        tools_cr = tool_registry.list_tools_for_role("control_room")
        f_nav = parse_semantic_frame_offline("Open the Grid Dashboard", {"active_tab": "console"}, tools_cr)
        assert f_nav.communicative_act == "navigation"
        assert f_nav.target_feature == "dashboard"

        f_ins = parse_semantic_frame_offline(
            "Open the details of this outage",
            {"active_tab": "console", "last_discussed_entities": [{"type": "outage", "id": "OUT-VSP-ACT-0001"}]},
            tools_cr,
        )
        assert f_ins.communicative_act == "record_inspection"
        assert f_ins.entity.entity_type == "outage"
        p_ins = resolve_and_plan_from_frame(f_ins, {"active_tab": "console", "last_discussed_entities": [{"type": "outage", "id": "OUT-VSP-ACT-0001"}]}, tools_cr)
        assert p_ins and p_ins.steps[0]["tool_name"] == "get_outage_details"
        assert p_ins.steps[0]["arguments"]["outage_id"] == "OUT-VSP-ACT-0001"

        # Top one in denied records uses visible UI ordering + sets require_detail_open
        r_top = await async_client.post(
            "/api/v1/gateway/query",
            json={
                "query": "Can you open the top one in the denied records?",
                "workspace_context": {
                    "active_tab": "audit_log",
                    "workspace_snapshot": {
                        "active_tab": "audit_log",
                        "filters": {"policy_decision": "DENY"},
                        "visible_rows": [
                            {"request_id": str(req_div_deny), "overall_status": "DENIED", "overall_policy_decision": "DENY"},
                            {"request_id": str(req_role_deny), "overall_status": "DENIED", "overall_policy_decision": "DENY"},
                        ],
                    },
                },
            },
            headers=_auth("auditor", "ALL"),
        )
        assert r_top.status_code == 200
        d_top = r_top.json()
        assert d_top["workspace_action"]["action_type"] == "SYNC_AUDIT_FILTERS"
        assert d_top["workspace_action"]["selected_id"] == str(req_div_deny)
        assert d_top["workspace_action"]["result_payload"]["require_detail_open"] is True

        # "Can you tell me what is open right now?" respects active Work Orders context
        r_wo_open = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "Can you tell me what is open right now?", "workspace_context": {"active_tab": "workorders"}},
            headers=_auth("field_engineer", "VISAKHAPATNAM-NORTH"),
        )
        assert r_wo_open.status_code == 200
        assert r_wo_open.json()["resolved_intent"] == "get_work_order_details"

        # 2. Visual map legend -> ZERO false GIS DB call
        r_blue = await async_client.post(
            "/api/v1/gateway/query",
            json={
                "query": "What are the blue marks visible on the map?",
                "workspace_context": {
                    "active_tab": "console",
                    "locality": "Siripuram",
                    "workspace_snapshot": {
                        "active_tab": "console",
                        "selected_area": "Siripuram",
                        "highlighted_count": 3,
                        "map_poles_count": 44,
                        "map_boundaries_count": 1,
                        "active_legend": [
                            {"color": "Blue Star", "label": "Query Highlight (Blue ★)", "category": "highlight", "active_count": 3},
                            {"color": "Blue Circle", "label": "In-Line Routing Pole", "category": "marker", "active_count": 36},
                        ],
                    },
                },
            },
            headers=_auth("control_room", "ALL"),
        )
        assert r_blue.status_code == 200
        d_blue = r_blue.json()
        assert d_blue["resolved_intent"] is None
        assert d_blue["tools_used"] == []
        assert d_blue["workspace_action"]["outcome_expectation"] == "NOT_REQUIRED"
        assert "query highlight" in d_blue["explanation"].lower()

        # 3. Negated navigation ("Please don't open the dashboard; just tell me what SAIDI means")
        r_neg_nav = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "Please don't open the dashboard; just tell me what SAIDI stands for.", "workspace_context": {"active_tab": "console"}},
            headers=_auth("control_room", "ALL"),
        )
        assert r_neg_nav.status_code == 200
        d_neg = r_neg_nav.json()
        assert d_neg["workspace_action"]["target_tab"] is None
        assert d_neg["workspace_action"]["action_type"] == "NONE"
        assert "SAIDI" in d_neg["explanation"]

        # 4. Unavailable SCADA amps mentioning feeder 8 -> must NOT call get_feeder_downstream_tree!
        r_amps = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "How many amps of current are flowing through feeder 8 right this second?", "workspace_context": {"active_tab": "overview"}},
            headers=_auth("field_engineer", "VISAKHAPATNAM-NORTH"),
        )
        assert r_amps.status_code == 200
        assert r_amps.json()["resolved_intent"] is None
        assert "unavailable" in r_amps.json()["explanation"].lower()

        # 5. Example A: composite nav + division + active filter
        r_ex_a = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": "Take me to the dashboard, but only show active outages in the North Division.", "workspace_context": {"active_tab": "console"}},
            headers=_auth("control_room", "ALL"),
        )
        assert r_ex_a.status_code == 200
        d_ex_a = r_ex_a.json()
        assert d_ex_a["workspace_action"]["action_type"] == "NAVIGATE_TO_FEATURE"
        assert d_ex_a["workspace_action"]["target_tab"] == "dashboard"
        assert d_ex_a["workspace_action"]["follow_up_actions"][0]["division_scope"] == "VISAKHAPATNAM-NORTH"

        # 6. Example B: consumer -> transformer & upstream vs local outage
        r_ex_b = await async_client.post(
            "/api/v1/gateway/query",
            json={
                "query": "Show me the transformer that feeds this consumer, and explain whether the outage affecting it is upstream or local.",
                "workspace_context": {"active_tab": "topology", "selected_consumer_id": "CONS-VSP-0000001"},
            },
            headers=_auth("control_room", "ALL"),
        )
        assert r_ex_b.status_code == 200
        d_ex_b = r_ex_b.json()
        assert set(d_ex_b["tools_used"]) == {"get_consumer_upstream_hierarchy", "get_consumer_outage_status"}
        assert "DTS-VSP-0001" in d_ex_b["explanation"] or "TR-0001" in d_ex_b["explanation"]
        assert "local transformer outage" in d_ex_b["explanation"].lower() or "upstream feeder outage" in d_ex_b["explanation"].lower()

        # 7. Example C: Role vs Division denial distinction
        r_ex_c1 = await async_client.post(
            "/api/v1/gateway/query",
            json={
                "query": "Why was this request rejected, and was it because of my role or because the record belongs to another division?",
                "workspace_context": {"active_tab": "audit_log", "selected_audit_request_id": str(req_role_deny)},
            },
            headers=_auth("auditor", "ALL"),
        )
        assert r_ex_c1.status_code == 200
        assert "role permissions" in r_ex_c1.json()["explanation"].lower()

        r_ex_c2 = await async_client.post(
            "/api/v1/gateway/query",
            json={
                "query": "Why was this request rejected, and was it because of my role or because the record belongs to another division?",
                "workspace_context": {"active_tab": "audit_log", "selected_audit_request_id": str(req_div_deny)},
            },
            headers=_auth("auditor", "ALL"),
        )
        assert r_ex_c2.status_code == 200
        assert "geographic division boundary" in r_ex_c2.json()["explanation"].lower()

        # 8. Example D: Exclude aggregate numbers, return specific planner failure records
        r_ex_d = await async_client.post(
            "/api/v1/gateway/query",
            json={
                "query": "Don't give me the overall numbers. I want to know which specific requests failed because of the planner.",
                "workspace_context": {"active_tab": "audit_log"},
            },
            headers=_auth("auditor", "ALL"),
        )
        assert r_ex_d.status_code == 200
        d_ex_d = r_ex_d.json()
        assert "omitting aggregate totals" in d_ex_d["explanation"].lower()
        assert "governance audit summary" not in d_ex_d["explanation"].lower()

        # 9. Example E: Correction ("The second one is not what I meant. Open the other transformer.")
        r_ex_e = await async_client.post(
            "/api/v1/gateway/query",
            json={
                "query": "The second one is not what I meant. Open the other transformer.",
                "workspace_context": {
                    "active_tab": "topology",
                    "candidate_entities": [
                        {"entity_type": "transformer", "id": "DTS-VSP-0001"},
                        {"entity_type": "transformer", "id": "DTS-VSP-0002"},
                    ],
                },
            },
            headers=_auth("control_room", "ALL"),
        )
        assert r_ex_e.status_code == 200
        d_ex_e = r_ex_e.json()
        assert "DTS-VSP-0001" in d_ex_e["explanation"]
        assert "excluded `dts-vsp-0002`" in d_ex_e["explanation"].lower()
    finally:
        with admin_engine.begin() as conn:
            conn.execute(
                text("DELETE FROM audit.tool_execution_trace WHERE request_id IN (:r1, :r2);"),
                {"r1": req_role_deny, "r2": req_div_deny},
            )
            conn.execute(
                text("DELETE FROM audit.gateway_query_audit_log WHERE request_id IN (:r1, :r2);"),
                {"r1": req_role_deny, "r2": req_div_deny},
            )
        admin_engine.dispose()


# =============================================================================
# Live Qwen3-4B Unseen Paraphrase Semantic Benchmark (All 4 Dimensions)
# =============================================================================

@pytest.mark.ollama_live
@pytest.mark.asyncio
async def test_qwen_unseen_paraphrase_4_dimension_benchmark(async_client: AsyncClient):
    """Evaluate unseen natural-language paraphrases, minimal pairs, negations, corrections, and context awareness with live Qwen3-4B-Instruct."""
    unseen_cases = [
        # 1. Word 'open' unseen navigation vs inspection vs top-denied vs open-items
        {
            "id": "MP-OPEN-NAV",
            "role": "control_room",
            "div": "ALL",
            "query": "Open the Grid Dashboard",
            "ctx": {"active_tab": "console"},
            "check": lambda d: d["workspace_action"]["action_type"] == "NAVIGATE_TO_FEATURE" and d["workspace_action"]["target_tab"] == "dashboard",
        },
        {
            "id": "MP-OPEN-OUTAGE-DETAIL",
            "role": "control_room",
            "div": "ALL",
            "query": "Open the details of this outage",
            "ctx": {"active_tab": "console", "last_discussed_entities": [{"type": "outage", "id": "OUT-VSP-ACT-0001"}]},
            "check": lambda d: d["resolved_intent"] == "get_outage_details" and "OUT-VSP-ACT-0001" in d["explanation"],
        },
        {
            "id": "MP-WHAT-IS-OPEN",
            "role": "field_engineer",
            "div": "VISAKHAPATNAM-NORTH",
            "query": "Could you show me everything still open in my repair queue right now?",
            "ctx": {"active_tab": "workorders"},
            "check": lambda d: d["resolved_intent"] == "get_work_order_details",
        },
        # 2. Unseen paraphrase of map legend symbology
        {
            "id": "UNSEEN-BLUE-SYMBOLS",
            "role": "control_room",
            "div": "ALL",
            "query": "What do the blue colored icons and markings visible on this map represent?",
            "ctx": {
                "active_tab": "console",
                "locality": "Siripuram",
                "workspace_snapshot": {
                    "active_tab": "console",
                    "selected_area": "Siripuram",
                    "highlighted_count": 2,
                    "active_legend": [{"color": "Blue Star", "label": "Query Highlight (Blue ★)", "active_count": 2}],
                },
            },
            "check": lambda d: d["resolved_intent"] is None and d["tools_used"] == [] and "blue" in d["explanation"].lower(),
        },
        # 3. Unseen paraphrase of Example B (consumer upstream transformer & local vs feeder fault)
        {
            "id": "UNSEEN-EX-B",
            "role": "control_room",
            "div": "ALL",
            "query": "Which distribution transformer supplies this household, and is the power cut happening at that transformer or higher up on the feeder?",
            "ctx": {"active_tab": "topology", "selected_consumer_id": "CONS-VSP-0000001"},
            "check": lambda d: set(d["tools_used"]) == {"get_consumer_upstream_hierarchy", "get_consumer_outage_status"} and ("local transformer outage" in d["explanation"].lower() or "upstream feeder outage" in d["explanation"].lower()),
        },
        # 4. Unseen paraphrase of Example D (negated summary totals -> specific planner failure records)
        {
            "id": "UNSEEN-EX-D",
            "role": "auditor",
            "div": "ALL",
            "query": "Skip the summary statistics — give me the exact individual request IDs where the intent planner broke.",
            "ctx": {"active_tab": "audit_log"},
            "check": lambda d: d["resolved_intent"] == "get_audit_analytics" and "omitting aggregate totals" in d["explanation"].lower(),
        },
        # 5. Unseen paraphrase of Example E (correction / rejection)
        {
            "id": "UNSEEN-EX-E",
            "role": "control_room",
            "div": "ALL",
            "query": "Not the second one — pull up the other transformer we looked at.",
            "ctx": {
                "active_tab": "topology",
                "candidate_entities": [
                    {"entity_type": "transformer", "id": "DTS-VSP-0001"},
                    {"entity_type": "transformer", "id": "DTS-VSP-0002"},
                ],
            },
            "check": lambda d: "DTS-VSP-0001" in d["explanation"] and "DTS-VSP-0002" in d["explanation"],
        },
        # 6. Negated navigation with conceptual question
        {
            "id": "UNSEEN-NEG-NAV",
            "role": "control_room",
            "div": "ALL",
            "query": "Without switching tabs to Grid Dashboard, briefly explain what SAIDI indicates.",
            "ctx": {"active_tab": "console"},
            "check": lambda d: d["workspace_action"]["target_tab"] is None and "SAIDI" in d["explanation"],
        },
        # 7. Distracting feeder ID + unavailable real-time SCADA amps
        {
            "id": "UNSEEN-SCADA-DISTRACTOR",
            "role": "field_engineer",
            "div": "VISAKHAPATNAM-NORTH",
            "query": "What is the real-time current flow in amperes passing through feeder 8 right now?",
            "ctx": {"active_tab": "overview"},
            "check": lambda d: d["resolved_intent"] is None and d["tools_used"] == [],
        },
        # 8. Unseen paraphrase of Example A (composite navigation + constraint)
        {
            "id": "UNSEEN-EX-A",
            "role": "control_room",
            "div": "ALL",
            "query": "Switch me to the Grid Dashboard and restrict the view to active outages in North division.",
            "ctx": {"active_tab": "console"},
            "check": lambda d: d["workspace_action"]["action_type"] == "NAVIGATE_TO_FEATURE" and d["workspace_action"]["target_tab"] == "dashboard",
        },
    ]

    for c in unseen_cases:
        resp = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": c["query"], "workspace_context": c["ctx"]},
            headers=_auth(c["role"], c["div"], sub=f"usr_qwen_unseen_{c['id']}"),
        )
        assert resp.status_code == 200, f"{c['id']} failed HTTP: {resp.text}"
        body = resp.json()
        assert c["check"](body), (
            f"Unseen semantic case {c['id']} failed!\nQuery: {c['query']}\n"
            f"Intent={body.get('resolved_intent')} Tools={body.get('tools_used')} "
            f"WA={body.get('workspace_action')} Expl={body.get('explanation')[:220]}"
        )


@pytest.mark.asyncio
async def test_explicit_subject_vs_unrelated_recent_denial_and_composite_filters_deterministic(
    async_client: AsyncClient,
):
    """USUE Regression: Section 1 (explicit subject overrides unrelated LDC across 7 domains) + Section 2 (all composite active filters)."""
    cs_headers = _auth("customer_service", "ALL", sub="usr_cs_coh")
    cr_headers = _auth("control_room", "ALL", sub="usr_cr_comp")
    fen_headers = _auth("field_engineer", "VISAKHAPATNAM-NORTH", sub="usr_fen_comp")

    # --- SECTION 1A: Exact CS failing sequence ---
    tools_cs = tool_registry.list_tools_for_role("customer_service")
    f_cs_why = parse_semantic_frame_offline(
        "Why is this consumer lookup denied?",
        {"active_tab": "lookup"},
        tools_cs,
    )
    assert f_cs_why.communicative_act == "causal_explanation"
    assert f_cs_why.entity.entity_type == "consumer", f"Must preserve explicit consumer subject, got {f_cs_why.entity}"

    cs_ctx = {
        "active_tab": "lookup",
        "selected_consumer_id": "CONS-VSP-0004132",
        "last_discussed_entities": [{"type": "consumer", "id": "CONS-VSP-0004132"}],
        "last_denied_context": {
            "query": "Open Audit Overview",
            "policy_decision": "DENY",
            "denial_reason": "**Audit Overview** is not available under Customer Service Agent; provided by Regulatory Auditor.",
            "resolved_intent": "navigate_to_feature",
        },
        "recent_messages": [
            {"role": "user", "content": "hey could u check if power is off for customer account ending 4132"},
            {
                "role": "assistant",
                "content": "Consumer CONS-VSP-0004132 in Madhurawada is ACTIVE / CONNECTED (UPSTREAM_OUTAGE_DETECTED).",
                "resolved_intent": "search_consumer_directory+get_consumer_outage_status",
                "policy_decision": "PERMIT",
                "entity_ids": ["CONS-VSP-0004132"],
            },
            {"role": "user", "content": "Open Audit Overview"},
            {
                "role": "assistant",
                "content": "Audit Overview is restricted for Customer Service.",
                "resolved_intent": None,
                "policy_decision": "DENY",
                "denial_reason": "**Audit Overview** is not available under Customer Service Agent.",
            },
        ],
    }
    r_cs_conflict = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Why is this consumer lookup denied?", "workspace_context": cs_ctx},
        headers=cs_headers,
    )
    assert r_cs_conflict.status_code == 200
    d_conf = r_cs_conflict.json()
    exp_low = d_conf["explanation"].lower()
    assert d_conf["resolved_intent"] is None
    assert d_conf["tools_used"] == []
    assert d_conf["workspace_action"]["outcome_expectation"] == "CLARIFICATION_REQUIRED"
    assert d_conf["execution_trace"]["semantic_meta"]["subject_denial_conflict"] is True
    assert d_conf["execution_trace"]["semantic_frame"]["entity"]["entity_type"] == "consumer"
    assert "consumer lookup" in exp_low and "cons-vsp-0004132" in exp_low
    assert "not denied" in exp_low and "succeeded" in exp_low
    assert "open audit overview" in exp_low and "denied" in exp_low
    assert "did you mean" in exp_low

    # --- SECTION 1B: Unambiguous implicit reference MUST still explain the recent denial ---
    r_cs_implicit = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Why was my last request denied?", "workspace_context": cs_ctx},
        headers=cs_headers,
    )
    assert r_cs_implicit.status_code == 200
    d_imp = r_cs_implicit.json()
    assert "open audit overview" in d_imp["explanation"].lower()
    assert "not denied" not in d_imp["explanation"].lower()

    # --- SECTION 1C: Generalized across transformer, feeder, complaint, outage, work_order, audit ---
    domain_cases = [
        (
            "transformer",
            "Why was transformer DTS-VSP-0091 denied?",
            "get_transformer_hierarchy",
            "DTS-VSP-0091",
            "Open Audit Overview",
            "DTS-VSP-0091",
            fen_headers,
        ),
        (
            "feeder",
            "Why was feeder FDR-VSP-007 blocked?",
            "get_feeder_downstream_tree",
            "FDR-VSP-007",
            "Show transformer DTS-VSP-0051",
            "FDR-VSP-007",
            fen_headers,
        ),
        (
            "complaint",
            "Why was complaint CMP-VSP-0001 denied?",
            "get_complaint_details",
            "CMP-VSP-0001",
            "Open Audit Overview",
            "CMP-VSP-0001",
            cs_headers,
        ),
        (
            "outage",
            "Why was outage OUT-VSP-ACT-0001 denied?",
            "get_outage_details",
            "OUT-VSP-ACT-0001",
            "Open Access Governance",
            "OUT-VSP-ACT-0001",
            fen_headers,
        ),
        (
            "work_order",
            "Why was work order WO-VSP-0001 rejected?",
            "get_work_order_details",
            "WO-VSP-0001",
            "Show transformer DTS-VSP-0051",
            "WO-VSP-0001",
            fen_headers,
        ),
    ]
    for dom, q_text, intent_name, rec_id, denied_q, expected_tok, hdrs in domain_cases:
        ctx_d = {
            "active_tab": "overview",
            "last_discussed_entities": [{"type": dom, "id": rec_id}],
            "last_denied_context": {
                "query": denied_q,
                "policy_decision": "DENY",
                "denial_reason": f"Access denied for {denied_q}.",
            },
            "recent_messages": [
                {"role": "user", "content": f"Check {rec_id}"},
                {
                    "role": "assistant",
                    "content": f"{rec_id} inspected successfully (ACTIVE).",
                    "resolved_intent": intent_name,
                    "policy_decision": "PERMIT",
                    "entity_ids": [rec_id],
                },
                {"role": "user", "content": denied_q},
                {
                    "role": "assistant",
                    "content": f"Denied: {denied_q}",
                    "policy_decision": "DENY",
                    "denial_reason": f"Access denied for {denied_q}.",
                },
            ],
        }
        r_dom = await async_client.post("/api/v1/gateway/query", json={"query": q_text, "workspace_context": ctx_d}, headers=hdrs)
        assert r_dom.status_code == 200, dom
        dj = r_dom.json()
        assert expected_tok.lower() in dj["explanation"].lower(), f"{dom}: {dj['explanation']}"
        assert "not denied" in dj["explanation"].lower() and "succeeded" in dj["explanation"].lower(), f"{dom}: {dj['explanation']}"
        assert denied_q.lower() in dj["explanation"].lower(), f"{dom}: {dj['explanation']}"
        assert dj["workspace_action"]["outcome_expectation"] == "CLARIFICATION_REQUIRED", dom

    # Matching denied subject DOES explain that denial directly (no false conflict)
    ctx_match_deny = {
        "active_tab": "overview",
        "last_denied_context": {
            "query": "Show details for transformer DTS-VSP-0051",
            "resolved_intent": "get_transformer_details",
            "policy_decision": "DENY",
            "denial_reason": "Access denied: DTS-VSP-0051 belongs to VISAKHAPATNAM-CENTRAL outside VISAKHAPATNAM-NORTH.",
        },
        "recent_messages": [
            {"role": "user", "content": "Show details for transformer DTS-VSP-0051"},
            {
                "role": "assistant",
                "content": "Denied for DTS-VSP-0051.",
                "resolved_intent": "get_transformer_details",
                "policy_decision": "DENY",
                "denial_reason": "Access denied: DTS-VSP-0051 belongs to VISAKHAPATNAM-CENTRAL outside VISAKHAPATNAM-NORTH.",
                "entity_ids": ["DTS-VSP-0051"],
            },
        ],
    }
    r_md = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Why was transformer DTS-VSP-0051 denied?", "workspace_context": ctx_match_deny},
        headers=fen_headers,
    )
    assert r_md.status_code == 200
    assert "visakhapatnam-central" in r_md.json()["explanation"].lower()
    assert "not denied" not in r_md.json()["explanation"].lower()

    # --- SECTION 2: End-to-End Composite Active-Only Constraint Propagation (Scenario A & B) ---
    r_dash_a = await async_client.post(
        "/api/v1/gateway/query",
        json={
            "query": "Take me to the dashboard, but only show active outages in the North Division.",
            "workspace_context": {"active_tab": "console"},
        },
        headers=cr_headers,
    )
    assert r_dash_a.status_code == 200
    da = r_dash_a.json()
    sfa = da["execution_trace"]["semantic_frame"]
    assert sfa["target_feature"] == "dashboard"
    assert sfa["constraints"]["division"] == "VISAKHAPATNAM-NORTH"
    assert sfa["constraints"]["status_filter"] == "ACTIVE"
    wa_a = da["workspace_action"]
    assert wa_a["action_type"] == "NAVIGATE_TO_FEATURE" and wa_a["target_tab"] == "dashboard"
    sub_dash = wa_a["follow_up_actions"][0]
    assert sub_dash["action_type"] == "SYNC_DASHBOARD_METRICS"
    assert sub_dash["division_scope"] == "VISAKHAPATNAM-NORTH"
    assert sub_dash["filters"]["division"] == "VISAKHAPATNAM-NORTH"
    assert sub_dash["filters"]["status_filter"] == "ACTIVE"

    r_gis_b = await async_client.post(
        "/api/v1/gateway/query",
        json={
            "query": "Open Local GIS and show active outages in Madhurawada.",
            "workspace_context": {"active_tab": "overview"},
        },
        headers=fen_headers,
    )
    assert r_gis_b.status_code == 200
    gb = r_gis_b.json()
    sfb = gb["execution_trace"]["semantic_frame"]
    assert sfb["target_feature"] == "gis"
    assert sfb["constraints"]["locality"] == "Madhurawada"
    assert sfb["constraints"]["status_filter"] == "ACTIVE"
    assert "get_outage_affected_transformers" in gb["tools_used"]
    assert "search_assets_by_geographic_area" not in gb["tools_used"]
    viz_b = gb["visualization"]
    assert viz_b["action"] == "HIGHLIGHT_AFFECTED_ASSETS"
    assert viz_b["area_name"] == "Madhurawada"
    assert viz_b["status_filter"] == "ACTIVE"
    assert len(viz_b["asset_ids"]) == 20
    assert all(v == "OUTAGE_ACTIVE" for v in (viz_b.get("status_styling") or {}).values())
    wa_b = gb["workspace_action"]
    assert wa_b["action_type"] == "NAVIGATE_TO_FEATURE" and wa_b["target_tab"] == "gis"
    sub_gis = wa_b["follow_up_actions"][0]
    assert sub_gis["filters"]["area_name"] == "Madhurawada"
    assert sub_gis["filters"]["status_filter"] == "ACTIVE"
    assert len(sub_gis["entity_ids"]) == 20


@pytest.mark.ollama_live
@pytest.mark.asyncio
async def test_qwen_subject_conflict_and_composite_filters_live(async_client: AsyncClient):
    """Live Qwen3-4B-Instruct verification for Section 1 subject coherence, Section 2 active filters, & genuine ambiguity."""
    cs_headers = _auth("customer_service", "ALL", sub="usr_cs_live_coh")
    cr_headers = _auth("control_room", "ALL", sub="usr_cr_live_comp")
    fen_headers = _auth("field_engineer", "VISAKHAPATNAM-NORTH", sub="usr_fen_live_comp")

    # Live Turn 1 -> 2 -> 3 for CS conflict
    r1 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "hey could u check if power is off for customer account ending 4132", "workspace_context": {"active_tab": "lookup"}},
        headers=cs_headers,
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert "CONS-VSP-0004132" in d1["explanation"]

    r2 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Open Audit Overview", "workspace_context": {"active_tab": "lookup"}},
        headers=cs_headers,
    )
    assert r2.status_code == 200 and r2.json()["policy_decision"] == "DENY"
    d2 = r2.json()

    ctx3 = {
        "active_tab": "lookup",
        "selected_consumer_id": "CONS-VSP-0004132",
        "last_discussed_entities": [{"type": "consumer", "id": "CONS-VSP-0004132"}],
        "last_denied_context": {
            "request_id": d2["request_id"],
            "query": "Open Audit Overview",
            "policy_decision": "DENY",
            "denial_reason": d2["explanation"],
            "resolved_intent": d2["resolved_intent"],
        },
        "recent_messages": [
            {"role": "user", "content": "hey could u check if power is off for customer account ending 4132"},
            {
                "role": "assistant",
                "content": d1["explanation"][:350],
                "resolved_intent": d1["resolved_intent"],
                "policy_decision": d1["policy_decision"],
                "entity_ids": ["CONS-VSP-0004132"],
            },
            {"role": "user", "content": "Open Audit Overview"},
            {
                "role": "assistant",
                "content": d2["explanation"][:350],
                "resolved_intent": d2["resolved_intent"],
                "policy_decision": "DENY",
                "denial_reason": d2["explanation"][:220],
            },
        ],
    }
    r3 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Why is this consumer lookup denied?", "workspace_context": ctx3},
        headers=cs_headers,
    )
    assert r3.status_code == 200
    d3 = r3.json()
    e3 = d3["explanation"].lower()
    assert "cons-vsp-0004132" in e3 and "not denied" in e3 and "succeeded" in e3
    assert "open audit overview" in e3 and "did you mean" in e3

    # Live Composite A: Dashboard + North + Active
    ra = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Take me to the dashboard, but only show active outages in the North Division.", "workspace_context": {"active_tab": "console"}},
        headers=cr_headers,
    )
    assert ra.status_code == 200
    da = ra.json()
    assert da["workspace_action"]["action_type"] == "NAVIGATE_TO_FEATURE" and da["workspace_action"]["target_tab"] == "dashboard"
    assert da["workspace_action"]["follow_up_actions"][0]["filters"]["status_filter"] == "ACTIVE"
    assert da["workspace_action"]["follow_up_actions"][0]["division_scope"] == "VISAKHAPATNAM-NORTH"

    # Live Composite B: Local GIS + Madhurawada + Active
    rb = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Open Local GIS and show active outages in Madhurawada.", "workspace_context": {"active_tab": "overview"}},
        headers=fen_headers,
    )
    assert rb.status_code == 200
    db_json = rb.json()
    assert db_json["workspace_action"]["action_type"] == "NAVIGATE_TO_FEATURE" and db_json["workspace_action"]["target_tab"] == "gis"
    assert db_json["workspace_action"]["follow_up_actions"][0]["filters"]["status_filter"] == "ACTIVE"
    assert db_json["workspace_action"]["follow_up_actions"][0]["filters"]["area_name"] == "Madhurawada"
    assert len(db_json["workspace_action"]["follow_up_actions"][0]["entity_ids"]) == 20

    # Live genuine ambiguity
    ramb = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Can you pull up the details for that record?", "workspace_context": {"active_tab": "console"}},
        headers=cr_headers,
    )
    assert ramb.status_code == 200
    assert ramb.json()["workspace_action"]["outcome_expectation"] == "CLARIFICATION_REQUIRED"
