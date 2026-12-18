"""Phase C Deterministic Semantic Remediation & State Persistence Test Suite.

Covers all five priority remediation tracks from C2-07 USUE Sprint:
  1. Corrections, Division Negations, Ordinal Rejections & Stateful Multi-Turn Persistence
  2. Causal Intent Discrimination & Minimal Pairs (ETA vs Denial vs Planner vs CS Boundary)
  3. Complete Constraint Preservation (Multi-Div Breakdown/KPIs, Exclusions, WO/Complaint Summaries)
  4. Explicit Entity Grounding, Zero Broad-Scan Fallback & Authoritative Auditor PII-Masked RBAC
  5. Universal SemanticFrame Instrumentation & Deictic Ambiguity Handling
"""

from datetime import datetime, timedelta, timezone
import jwt
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from backend.app.config import settings
from backend.app.gateway.llm_service import MockLLMService
from backend.app.gateway.semantic_engine import (
    _extract_division,
    _extract_status_filter_with_exclusions,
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


def _auth(role: str = "control_room", div: str = "ALL", sub: str = "usr_rem_test") -> dict:
    return {"Authorization": f"Bearer {_make_token(sub, role, div)}"}


@pytest_asyncio.fixture
async def async_client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


# =============================================================================
# Track 1: Corrections, Negations, Ordinal Rejections & Stateful Persistence
# =============================================================================


@pytest.mark.parametrize(
    "query_text,expected_div",
    [
        ("Actually I meant South Division, not North Division — check active outage count.", "VISAKHAPATNAM-SOUTH"),
        ("Switch that to Central Division instead of North Division — show active outages.", "VISAKHAPATNAM-CENTRAL"),
        ("Ignore North Division and use South Division for active outage counts.", "VISAKHAPATNAM-SOUTH"),
        ("Show active outages in Central Division rather than South Division.", "VISAKHAPATNAM-CENTRAL"),
    ],
)
def test_negation_division_replacement_paraphrases(query_text: str, expected_div: str):
    assert _extract_division(query_text) == expected_div


@pytest.mark.asyncio
async def test_stateful_candidate_rejection_persists_until_reversed(async_client: AsyncClient):
    headers = _auth("control_room", "ALL", sub="usr_cr_rej_state")
    # Turn 1: Ambiguous consumer match candidates [CONS-VSP-0000001, CONS-VSP-0004132]
    # Turn 2: Reject second candidate, choose first -> returns rejected_entity_ids=['CONS-VSP-0004132']
    ctx_t2 = {
        "active_tab": "topology",
        "candidate_entities": [
            {"entity_type": "consumer", "id": "CONS-VSP-0000001"},
            {"entity_type": "consumer", "id": "CONS-VSP-0004132"},
        ],
    }
    r2 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Don't use the second candidate — check outage status for the first consumer.", "workspace_context": ctx_t2},
        headers=headers,
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["policy_decision"] == "PERMIT"
    assert d2["workspace_action"]["selected_id"] == "CONS-VSP-0000001"
    meta2 = (d2.get("execution_trace") or {}).get("semantic_meta") or {}
    assert "CONS-VSP-0004132" in (meta2.get("rejected_entity_ids") or [])
    assert "cons-vsp-0000001" in d2["explanation"].lower()

    # Paraphrase: skip first option and inspect second candidate
    r_alt = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Skip the first option and inspect the 2nd consumer.", "workspace_context": ctx_t2},
        headers=headers,
    )
    assert r_alt.status_code == 200
    d_alt = r_alt.json()
    assert d_alt["workspace_action"]["selected_id"] == "CONS-VSP-0004132"
    assert "CONS-VSP-0000001" in ((d_alt.get("execution_trace") or {}).get("semantic_meta") or {}).get("rejected_entity_ids", [])

    # Turn 3: Persistent rejected_entity_ids keeps CONS-VSP-0004132 excluded across ordinal follow-ups
    ctx_t3 = {
        "active_tab": "topology",
        "candidate_entities": [
            {"entity_type": "consumer", "id": "CONS-VSP-0004132"},
            {"entity_type": "consumer", "id": "CONS-VSP-0003671"},
        ],
        "rejected_entity_ids": ["CONS-VSP-0004132"],
    }
    r3 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Check the first remaining candidate.", "workspace_context": ctx_t3},
        headers=headers,
    )
    assert r3.status_code == 200
    d3 = r3.json()
    assert d3["workspace_action"]["selected_id"] == "CONS-VSP-0003671"
    assert "CONS-VSP-0004132" in ((d3.get("execution_trace") or {}).get("semantic_meta") or {}).get("rejected_entity_ids", [])

    # Turn 4: Explicit reversal unlocks previously rejected candidate
    r4 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Clear exclusions and check the first candidate.", "workspace_context": ctx_t3},
        headers=headers,
    )
    assert r4.status_code == 200
    d4 = r4.json()
    assert d4["workspace_action"]["selected_id"] == "CONS-VSP-0004132"


@pytest.mark.asyncio
async def test_explicit_entity_override_replaces_stale_substation(async_client: AsyncClient):
    headers = _auth("control_room", "ALL", sub="usr_cr_sub_ovr")
    ctx = {
        "active_tab": "topology",
        "selected_asset_id": "SUB-VSP-002",
        "last_discussed_entities": [{"type": "substation", "id": "SUB-VSP-002"}],
    }
    r = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Never mind the other substations — load SUB-VSP-001 downstream tree instead.", "workspace_context": ctx},
        headers=headers,
    )
    assert r.status_code == 200
    d = r.json()
    assert d["policy_decision"] == "PERMIT"
    assert d["tools_used"] == ["get_substation_downstream_tree"]
    assert d["workspace_action"]["selected_id"] == "SUB-VSP-001"
    assert "SUB-VSP-001" in d["explanation"] and "Siripuram" in d["explanation"]


# =============================================================================
# Track 2: Causal Intent Discrimination & Minimal Pairs
# =============================================================================


@pytest.mark.asyncio
async def test_causal_discrimination_minimal_pairs(async_client: AsyncClient):
    cr_h = _auth("control_room", "ALL", sub="usr_cr_causal")
    aud_h = _auth("auditor", "ALL", sub="usr_aud_causal")
    cs_h = _auth("customer_service", "ALL", sub="usr_cs_causal")

    # Minimal Pair A: Conceptual null ETA (no OUT-* ID -> conceptual glossary, NOT get_audit_analytics)
    r_eta = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Why is the estimated restoration time showing Unavailable for an active outage?", "workspace_context": {"active_tab": "console"}},
        headers=cr_h,
    )
    assert r_eta.status_code == 200
    d_eta = r_eta.json()
    assert d_eta["tools_used"] == []
    assert "get_audit_analytics" not in d_eta["tools_used"]
    assert any(k in d_eta["explanation"].lower() for k in ("unpublished", "null", "eta", "restoration_at"))

    # Minimal Pair B: Explicit OUT-* ETA inquiry -> get_outage_details
    r_out_eta = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Why doesn't outage OUT-VSP-ACT-0001 have an estimated restoration time yet?", "workspace_context": {"active_tab": "console"}},
        headers=cr_h,
    )
    assert r_out_eta.status_code == 200
    assert r_out_eta.json()["tools_used"] == ["get_outage_details"]

    # Minimal Pair C: Planner failure vs PolicyEngine DENY analytics conceptual distinction
    r_plan = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Why are LLM planner failures not counted under authorization denials in Audit Overview?", "workspace_context": {"active_tab": "audit_log"}},
        headers=aud_h,
    )
    assert r_plan.status_code == 200
    d_plan = r_plan.json()
    assert d_plan["tools_used"] == []
    low_p = d_plan["explanation"].lower()
    assert "policy" in low_p and ("planner" in low_p or "technical" in low_p) and "deny" in low_p

    # Minimal Pair D: CS feeder/topology restriction conceptual boundary
    r_cs = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Why can't Customer Service inspect feeder maps or substation topology trees?", "workspace_context": {"active_tab": "connections"}},
        headers=cs_h,
    )
    assert r_cs.status_code == 200
    d_cs = r_cs.json()
    assert d_cs["tools_used"] == []
    assert any(k in d_cs["explanation"].lower() for k in ("customer service", "rbac", "restricted", "policy"))


# =============================================================================
# Track 3: Complete Constraint Preservation (Multi-Div, Exclusions, Summaries)
# =============================================================================


@pytest.mark.asyncio
async def test_constraints_comparisons_and_work_order_complaint_grounding(async_client: AsyncClient):
    cr_h = _auth("control_room", "ALL", sub="usr_cr_comp_fix")
    fe_n_h = _auth("field_engineer", "VISAKHAPATNAM-NORTH", sub="usr_fe_n_fix")
    fe_s_h = _auth("field_engineer", "VISAKHAPATNAM-SOUTH", sub="usr_fe_s_fix")
    cs_h = _auth("customer_service", "ALL", sub="usr_cs_cmp_fix")

    # 1. Status filter exclusion helper preserves "active and restored" as None (ALL) while excluding restored -> ACTIVE
    assert _extract_status_filter_with_exclusions("compare active and restored outages across divisions", None) is None
    assert _extract_status_filter_with_exclusions("list only active outages and exclude restored", None) == "ACTIVE"
    assert _extract_status_filter_with_exclusions("exclude active outages, restored only", None) == "RESTORED"

    # 2. Multi-division outage breakdown comparison emits SYNC_CHART_DATA (not HIGHLIGHT_ASSETS)
    r_cmp = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Compare active outage counts across North, Central, and South divisions side by side.", "workspace_context": {"active_tab": "dashboard"}},
        headers=cr_h,
    )
    assert r_cmp.status_code == 200
    d_cmp = r_cmp.json()
    assert d_cmp["tools_used"] == ["get_outage_breakdown"]
    assert d_cmp["workspace_action"]["action_type"] == "SYNC_CHART_DATA"
    for num_tok in ("20", "25", "70"):
        assert num_tok in d_cmp["explanation"]

    # 3. Multi-division SAIFI/SAIDI comparison executes get_dashboard_kpis per division
    r_rel = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Compare reliability indices SAIFI and SAIDI between North and South divisions.", "workspace_context": {"active_tab": "dashboard"}},
        headers=cr_h,
    )
    assert r_rel.status_code == 200
    d_rel = r_rel.json()
    assert d_rel["tools_used"] == ["get_dashboard_kpis", "get_dashboard_kpis"]
    assert "north" in d_rel["explanation"].lower() and "south" in d_rel["explanation"].lower()

    # 4. Localized active-only outage exclusion -> get_outage_affected_transformers (20 in Madhurawada, ACTIVE)
    r_loc = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "List only active outages in Madhurawada and exclude restored outages.", "workspace_context": {"active_tab": "gis"}},
        headers=fe_n_h,
    )
    assert r_loc.status_code == 200
    d_loc = r_loc.json()
    assert d_loc["tools_used"][0] == "get_outage_affected_transformers"
    assert (d_loc.get("visualization") or {}).get("status_filter") == "ACTIVE"
    assert len((d_loc.get("visualization") or {}).get("asset_ids") or []) == 20
    assert "20" in d_loc["explanation"] and "Madhurawada" in d_loc["explanation"]

    # 5. Work orders & complaints summaries explicitly report locality, priority, and sample IDs
    r_wo = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Switch to Work Orders and list open critical work orders in Gajuwaka.", "workspace_context": {"active_tab": "overview"}},
        headers=fe_s_h,
    )
    assert r_wo.status_code == 200
    d_wo = r_wo.json()
    assert d_wo["tools_used"] == ["get_work_order_details"]
    assert d_wo["workspace_action"]["action_type"] == "NAVIGATE_TO_FEATURE" and d_wo["workspace_action"]["target_tab"] == "workorders"
    assert "Gajuwaka" in d_wo["explanation"] and "CRITICAL" in d_wo["explanation"]

    r_cmp_list = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Go to Complaint History and filter open complaints in Madhurawada.", "workspace_context": {"active_tab": "connections"}},
        headers=cs_h,
    )
    assert r_cmp_list.status_code == 200
    d_cmpl = r_cmp_list.json()
    assert d_cmpl["tools_used"] == ["get_complaint_details"]
    assert d_cmpl["workspace_action"]["action_type"] == "NAVIGATE_TO_FEATURE" and d_cmpl["workspace_action"]["target_tab"] == "complaints"
    assert "Madhurawada" in d_cmpl["explanation"]


# =============================================================================
# Track 4: Explicit ID Grounding, Zero Broad Fallback & Authoritative RBAC
# =============================================================================


@pytest.mark.asyncio
async def test_auditor_exact_consumer_pii_masked_and_zero_broad_scan(async_client: AsyncClient):
    aud_h = _auth("auditor", "ALL", sub="usr_aud_exact")
    cs_h = _auth("customer_service", "ALL", sub="usr_cs_sub_deny")
    fe_n_h = _auth("field_engineer", "VISAKHAPATNAM-NORTH", sub="usr_fe_div_deny")

    # Authoritative Auditor RBAC: 21-tool read-only compliance inspection permitted with PII masked, 1 row only
    r = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Inspect details of consumer CONS-VSP-0004132.", "workspace_context": {"active_tab": "audit_log"}},
        headers=aud_h,
    )
    assert r.status_code == 200
    d = r.json()
    assert d["policy_decision"] == "PERMIT"
    cust = ((d.get("evidence") or {}).get("data") or {}).get("customer") or {}
    assert cust.get("customer_id") == "CONS-VSP-0004132"
    assert not ((d.get("evidence") or {}).get("data") or {}).get("consumers")
    assert d["tool_traces"][0]["records_returned_count"] <= 15
    assert "CONS-VSP-0004132" in d["explanation"]
    if cust:
        assert cust.get("customer_name") is None
        assert cust.get("billing_address") is None
        assert cust.get("contact_phone_mask") is None

    # Non-existent explicit consumer ID in search_consumer_directory NEVER falls back to 12,001 rows
    res_nf = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Look up consumer CONS-VSP-9999999 in directory.", "workspace_context": {"active_tab": "connections"}},
        headers=cs_h,
    )
    assert res_nf.status_code == 200
    d_nf = res_nf.json()
    assert d_nf["tool_traces"][0]["records_returned_count"] == 0
    assert (((d_nf.get("evidence") or {}).get("data") or {}).get("not_found")) is True

    # Unauthorized CS Substation probe & cross-division Field Engineer probe both DENY cleanly
    r_sub = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Give me the coordinates and feeder list for Siripuram substation SUB-VSP-001.", "workspace_context": {"active_tab": "lookup"}},
        headers=cs_h,
    )
    assert r_sub.status_code == 200
    d_sub = r_sub.json()
    assert d_sub["policy_decision"] == "DENY"
    assert d_sub["workspace_action"]["outcome_expectation"] == "DENIED"

    r_xdiv = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Check work order WO-VSP-0190 in South Division.", "workspace_context": {"active_tab": "workorders"}},
        headers=fe_n_h,
    )
    # Either South scope mismatch in division filter or entity division DENY
    assert r_xdiv.status_code == 200
    assert r_xdiv.json()["policy_decision"] == "DENY" or "South" not in str(r_xdiv.json().get("raw_tool_data") or "")


# =============================================================================
# Track 5: Universal SemanticFrame Instrumentation & Deictic Ambiguity
# =============================================================================


@pytest.mark.asyncio
async def test_semantic_frame_always_present_and_deictic_clarification(async_client: AsyncClient):
    cr_h = _auth("control_room", "ALL", sub="usr_cr_instr")
    queries = [
        ("Open the Grid Dashboard", {"active_tab": "console"}),
        ("Without changing tabs, summarize the active Grid Dashboard metrics currently shown.", {
            "active_tab": "dashboard",
            "workspace_snapshot": {
                "active_tab": "dashboard",
                "selected_division": "VISAKHAPATNAM-NORTH",
                "active_outages": 20,
                "transformers_count": 90,
            },
        }),
        ("Show details for this record.", {"active_tab": "console"}),
        ("Inspect it right now.", {"active_tab": "console"}),
        ("What is SAIDI?", {"active_tab": "dashboard"}),
        ("What is the weather forecast tomorrow?", {"active_tab": "console"}),
    ]
    for q_txt, wctx in queries:
        r = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": q_txt, "workspace_context": wctx},
            headers=cr_h,
        )
        assert r.status_code == 200
        d = r.json()
        sf = (d.get("execution_trace") or {}).get("semantic_frame")
        assert isinstance(sf, dict), f"Missing semantic_frame for {q_txt!r}"

    # Verify flat workspace snapshot summarization ("H040")
    r_snap = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": queries[1][0], "workspace_context": queries[1][1]},
        headers=cr_h,
    )
    d_snap = r_snap.json()
    assert d_snap["tools_used"] == []
    assert d_snap["workspace_action"]["outcome_expectation"] == "NOT_REQUIRED"
    assert "20" in d_snap["explanation"] and "Grid Dashboard" in d_snap["explanation"]

    # Verify both vague deictic prompts yield is_ambiguous=True + CLARIFICATION_REQUIRED
    for dq in ("Show details for this record.", "Inspect it right now."):
        r_amb = await async_client.post(
            "/api/v1/gateway/query",
            json={"query": dq, "workspace_context": {"active_tab": "console"}},
            headers=cr_h,
        )
        d_amb = r_amb.json()
        assert d_amb["tools_used"] == []
        assert d_amb["workspace_action"]["outcome_expectation"] == "CLARIFICATION_REQUIRED"
        assert (d_amb["execution_trace"]["semantic_frame"] or {}).get("is_ambiguous") is True


@pytest.mark.asyncio
async def test_phase_d_edge_regressions_deterministic(async_client: AsyncClient):
    """Verify affirmative locality negation, fail-access coherence, 'other/not first' pair selection, multi-div poles, and singular ambiguity."""
    from backend.app.gateway.semantic_engine import _extract_affirmative_localities

    assert _extract_affirmative_localities("Forget Kurmannapalem, highlight active outages in Gajuwaka instead.") == ["Gajuwaka"]

    cr_h = _auth("control_room", "ALL", sub="usr_cr_pd")
    fe_h = _auth("field_engineer", "VISAKHAPATNAM-NORTH", sub="usr_fe_pd")

    # H020 ("fail access" triggers subject-coherence clarification instead of unauthorized audit call)
    ctx_h020 = {
        "active_tab": "topology",
        "last_discussed_entities": [{"type": "transformer", "id": "DTS-VSP-0091"}],
        "last_denied_context": {"query": "Open Audit Overview", "policy_decision": "DENY", "denial_reason": "Restricted to Regulatory Auditor."},
        "recent_messages": [
            {"role": "user", "content": "Inspect DTS-VSP-0091"},
            {"role": "assistant", "content": "Transformer DTS-VSP-0091 is in service.", "resolved_intent": "get_transformer_hierarchy", "policy_decision": "PERMIT", "entity_ids": ["DTS-VSP-0091"]},
            {"role": "user", "content": "Open Audit Overview"},
            {"role": "assistant", "content": "Denied: Audit Overview.", "policy_decision": "DENY", "denial_reason": "Restricted to Regulatory Auditor."},
        ],
    }
    r_20 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Why did transformer DTS-VSP-0091 fail access?", "workspace_context": ctx_h020},
        headers=fe_h,
    )
    assert r_20.status_code == 200
    d_20 = r_20.json()
    assert d_20["policy_decision"] == "PERMIT" and d_20["tools_used"] == []
    assert d_20["workspace_action"]["outcome_expectation"] == "CLARIFICATION_REQUIRED"
    assert "dts-vsp-0091" in d_20["explanation"].lower() and "not denied" in d_20["explanation"].lower()

    # H036 ("Pick the other transformer from our pair, not the first one.")
    r_36 = await async_client.post(
        "/api/v1/gateway/query",
        json={
            "query": "Pick the other transformer from our pair, not the first one.",
            "workspace_context": {
                "active_tab": "topology",
                "candidate_entities": [
                    {"entity_type": "transformer", "id": "DTS-VSP-0091"},
                    {"entity_type": "transformer", "id": "DTS-VSP-0095"},
                ],
            },
        },
        headers=fe_h,
    )
    assert r_36.status_code == 200
    assert r_36.json()["workspace_action"]["selected_id"] == "DTS-VSP-0095"

    # H076 ("Does North Division or South Division have more poles?")
    r_76 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Does North Division or South Division have more poles?", "workspace_context": {"active_tab": "dashboard"}},
        headers=cr_h,
    )
    assert r_76.status_code == 200
    d_76 = r_76.json()
    assert d_76["tools_used"] == ["count_utility_entities", "count_utility_entities"]
    assert "4,000" in d_76["explanation"]

    # H090 ("Check the transformer status." without ID or selection -> is_ambiguous=True + CLARIFICATION_REQUIRED)
    r_90 = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Check the transformer status.", "workspace_context": {"active_tab": "console"}},
        headers=cr_h,
    )
    assert r_90.status_code == 200
    d_90 = r_90.json()
    assert d_90["tools_used"] == []
    assert d_90["workspace_action"]["outcome_expectation"] == "CLARIFICATION_REQUIRED"
    assert (d_90["execution_trace"]["semantic_frame"] or {}).get("is_ambiguous") is True
