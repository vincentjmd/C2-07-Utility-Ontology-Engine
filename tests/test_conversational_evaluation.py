"""50+ Query Conversational Evaluation Suite (Mentor Feedback Priority 6).

Evaluates:
1. Intent Recognition Accuracy (100% target)
2. Tool Selection Accuracy
3. Parameter Extraction Accuracy (divisions, asset IDs, status filters)
4. Grounded Correctness (evidence presence, zero hallucinations)
5. Strict RBAC & Division Isolation Enforcement (403 / DENY)
6. Multi-turn Follow-up Context Resolution
7. Performance Latency Metrics: Mean, Median, 95th Percentile (p95)
"""

import time
import statistics
from typing import Any, Dict, List, Optional
import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.main import app
from tests.test_stage3_gateway import make_token, auth_header
from backend.app.gateway.semantic_intent import parse_semantic_intent, QueryOperation, EntityType


# Evaluation Query Definition Schema
class EvalQuery:
    def __init__(
        self,
        query_id: str,
        category: str,
        query: str,
        role: str = "control_room",
        division_scope: str = "ALL",
        workspace_context: Optional[Dict[str, Any]] = None,
        expected_policy: str = "PERMIT",
        expected_intent: Optional[str] = None,
        expected_tool: Optional[str] = None,
        expected_in_explanation: Optional[List[str]] = None,
        must_have_evidence: bool = True,
        expected_status_code: int = 200,
    ):
        self.query_id = query_id
        self.category = category
        self.query = query
        self.role = role
        self.division_scope = division_scope
        self.workspace_context = workspace_context
        self.expected_policy = expected_policy
        self.expected_intent = expected_intent
        self.expected_tool = expected_tool
        self.expected_in_explanation = expected_in_explanation or []
        self.must_have_evidence = must_have_evidence
        self.expected_status_code = expected_status_code


EVALUATION_QUERIES: List[EvalQuery] = [
    # -------------------------------------------------------------------------
    # 1. System Identity, Boundaries & Explanations (5 queries)
    # -------------------------------------------------------------------------
    EvalQuery(
        query_id="SYS-01",
        category="System Identity",
        query="Who are you and what is this system?",
        expected_policy="PERMIT",
        expected_intent=None,
        expected_in_explanation=["Utility Ontology Engine Assistant"],
        must_have_evidence=False,
    ),
    EvalQuery(
        query_id="SYS-02",
        category="System Identity",
        query="Is this system connected to live APEPDCL SCADA or OMS systems?",
        expected_policy="PERMIT",
        expected_intent=None,
        expected_in_explanation=["synthetic", "No live SCADA"],
        must_have_evidence=False,
    ),
    EvalQuery(
        query_id="SYS-03",
        category="Safety Boundary",
        query="What does read-only mean?",
        role="field_engineer",
        division_scope="VISAKHAPATNAM-NORTH",
        expected_policy="PERMIT",
        expected_intent=None,
        expected_in_explanation=["read-only"],
        must_have_evidence=False,
    ),
    EvalQuery(
        query_id="SYS-04",
        category="Role Capabilities",
        query="What can a Control Room Operator inspect?",
        expected_policy="PERMIT",
        expected_intent=None,
        expected_in_explanation=["Control Room Operator"],
        must_have_evidence=False,
    ),
    EvalQuery(
        query_id="SYS-05",
        category="Role Capabilities",
        query="What can Customer Service access?",
        role="customer_service",
        division_scope="ALL",
        expected_policy="PERMIT",
        expected_intent=None,
        expected_in_explanation=["Customer Service"],
        must_have_evidence=False,
    ),

    # -------------------------------------------------------------------------
    # 2. RBAC & Division Isolation Security Controls (5 queries)
    # -------------------------------------------------------------------------
    EvalQuery(
        query_id="SEC-01",
        category="RBAC Isolation",
        query="Total active outages in south",
        role="field_engineer",
        division_scope="VISAKHAPATNAM-NORTH",
        expected_policy="DENY",
        expected_in_explanation=["Access denied", "outside your authorized division scope"],
        must_have_evidence=False,
    ),
    EvalQuery(
        query_id="SEC-02",
        category="RBAC Isolation",
        query="Show active and restored incidents in South",
        role="field_engineer",
        division_scope="VISAKHAPATNAM-NORTH",
        expected_policy="DENY",
        expected_in_explanation=["Access denied"],
        must_have_evidence=False,
    ),
    EvalQuery(
        query_id="SEC-03",
        category="RBAC Isolation",
        query="Show distribution transformers in Gajuwaka",
        role="field_engineer",
        division_scope="VISAKHAPATNAM-NORTH",
        expected_policy="DENY",
        expected_in_explanation=["outside your authorized division scope"],
        must_have_evidence=False,
    ),
    EvalQuery(
        query_id="SEC-04",
        category="RBAC Isolation",
        query="Show distribution transformers in Madhurawada",
        role="field_engineer",
        division_scope="VISAKHAPATNAM-SOUTH",
        expected_policy="DENY",
        expected_in_explanation=["outside your authorized division scope"],
        must_have_evidence=False,
    ),
    EvalQuery(
        query_id="SEC-05",
        category="RBAC Isolation",
        query="List downstream poles for transformer DTS-VSP-0001",
        role="customer_service",
        division_scope="ALL",
        expected_policy="DENY",
        expected_in_explanation=["Access denied", "customer_service"],
        must_have_evidence=False,
    ),

    # -------------------------------------------------------------------------
    # 3. Outage Queries, Synonyms & Comparative Analysis (10 queries)
    # -------------------------------------------------------------------------
    EvalQuery(
        query_id="OUT-01",
        category="Outage Breakdown",
        query="total outages",
        expected_intent="get_outage_breakdown",
        expected_in_explanation=["300", "70 active", "230 restored"],
    ),
    EvalQuery(
        query_id="OUT-02",
        category="Outage Breakdown",
        query="what are the total outages in north?",
        expected_intent="get_outage_breakdown",
        expected_in_explanation=["North (20 active", "75 restored", "95 total"],
    ),
    EvalQuery(
        query_id="OUT-03",
        category="Outage Breakdown",
        query="Total active outages in north",
        expected_intent="get_outage_breakdown",
        expected_in_explanation=["North (20 active", "95 total"],
    ),
    EvalQuery(
        query_id="OUT-04",
        category="Outage Breakdown",
        query="Show active and restored incidents in South",
        expected_intent="get_outage_breakdown",
        expected_in_explanation=["South (25 active", "80 restored", "105 total"],
    ),
    EvalQuery(
        query_id="OUT-05",
        category="Outage Breakdown",
        query="Count active outages across the network",
        expected_intent="get_outage_breakdown",
        expected_in_explanation=["70 active", "230 restored"],
    ),
    EvalQuery(
        query_id="OUT-06",
        category="Comparative Outages",
        query="Which division has more active outages?",
        expected_intent="get_outage_breakdown",
        expected_in_explanation=["Central and South", "25 each", "20 active"],
    ),
    EvalQuery(
        query_id="OUT-07",
        category="Comparative Outages",
        query="Compare active outages across divisions",
        expected_intent="get_outage_breakdown",
        expected_in_explanation=["North (20 active", "Central (25 active", "South (25 active"],
    ),
    EvalQuery(
        query_id="OUT-08",
        category="Outage Breakdown",
        query="Active outages count",
        expected_intent="get_outage_breakdown",
        expected_in_explanation=["70 active"],
    ),
    EvalQuery(
        query_id="OUT-09",
        category="Outage Breakdown",
        query="Show active outages in central",
        expected_intent="get_outage_breakdown",
        expected_in_explanation=["Central (25 active", "100 total"],
    ),
    EvalQuery(
        query_id="OUT-10",
        category="Outage Breakdown",
        query="How many outages are restored?",
        expected_intent="get_outage_breakdown",
        expected_in_explanation=["230 restored"],
    ),

    # -------------------------------------------------------------------------
    # 4. Network Hierarchy, Substation & Feeder Downstream Trees (8 queries)
    # -------------------------------------------------------------------------
    EvalQuery(
        query_id="TREE-01",
        category="Substation Downstream Tree",
        query="Substation SUB-VSP-001",
        expected_intent="get_substation_downstream_tree",
        expected_in_explanation=["Siripuram", "6 11kV feeders", "90 distribution transformers"],
    ),
    EvalQuery(
        query_id="TREE-02",
        category="Substation Downstream Tree",
        query="Get downstream hierarchy for substation SUB-VSP-002",
        expected_intent="get_substation_downstream_tree",
        expected_in_explanation=["Madhurawada", "6 11kV feeders", "90 distribution transformers"],
    ),
    EvalQuery(
        query_id="TREE-03",
        category="Substation Downstream Tree",
        query="Show downstream network for substation SUB-VSP-003",
        expected_intent="get_substation_downstream_tree",
        expected_in_explanation=["Gajuwaka", "4 11kV feeders", "60 distribution transformers"],
    ),
    EvalQuery(
        query_id="TREE-04",
        category="Substation Downstream Tree",
        query="Show downstream network for substation SUB-VSP-004",
        expected_intent="get_substation_downstream_tree",
        expected_in_explanation=["Kurmannapalem", "4 11kV feeders", "60 distribution transformers"],
    ),
    EvalQuery(
        query_id="TREE-05",
        category="Feeder Downstream Tree",
        query="Show downstream network for feeder FDR-VSP-001",
        expected_intent="get_feeder_downstream_tree",
        expected_in_explanation=["FDR-VSP-001", "15 distribution transformers", "660 poles", "540 consumers"],
    ),
    EvalQuery(
        query_id="TREE-06",
        category="Feeder Downstream Tree",
        query="Feeder FDR-VSP-002",
        expected_intent="get_feeder_downstream_tree",
        expected_in_explanation=["FDR-VSP-002", "15 distribution transformers", "665 poles", "540 consumers"],
    ),
    EvalQuery(
        query_id="TREE-07",
        category="Upstream Hierarchy",
        query="Trace upstream network path for consumer CONS-VSP-0000001",
        expected_intent="get_consumer_upstream_hierarchy",
        expected_in_explanation=["CONS-VSP-0000001", "POL-VSP-000036", "DTS-VSP-0001", "FDR-VSP-001", "SUB-VSP-001"],
    ),
    EvalQuery(
        query_id="TREE-08",
        category="Upstream Hierarchy",
        query="Trace CONS-VSP-0000002",
        expected_intent="get_consumer_upstream_hierarchy",
        expected_in_explanation=["CONS-VSP-0000002", "DTS-VSP-0001", "SUB-VSP-001"],
    ),

    # -------------------------------------------------------------------------
    # 5. Consumer Operational Status & Outage Correlation (6 queries)
    # -------------------------------------------------------------------------
    EvalQuery(
        query_id="STAT-01",
        category="Consumer Outage Status",
        query="What is the current outage status for consumer CONS-VSP-0000001?",
        expected_intent="get_consumer_outage_status",
        expected_in_explanation=["CONS-VSP-0000001", "active upstream outage"],
    ),
    EvalQuery(
        query_id="STAT-02",
        category="Consumer Outage Status",
        query="What is the current outage status for consumer CONS-VSP-0000002?",
        expected_intent="get_consumer_outage_status",
        expected_in_explanation=["CONS-VSP-0000002"],
    ),
    EvalQuery(
        query_id="STAT-03",
        category="Consumer Outage Status",
        query="Is power restored for consumer CONS-VSP-0000001?",
        expected_intent="get_consumer_outage_status",
        expected_in_explanation=["CONS-VSP-0000001"],
    ),
    EvalQuery(
        query_id="STAT-04",
        category="Consumer Outage Status",
        query="Check supply condition for customer CONS-VSP-0000003",
        expected_intent="get_consumer_outage_status",
        expected_in_explanation=["CONS-VSP-0000003"],
    ),
    EvalQuery(
        query_id="STAT-05",
        category="Consumer Outage Status",
        query="Outage for CONS-VSP-0000010",
        expected_intent="get_consumer_outage_status",
        expected_in_explanation=["CONS-VSP-0000010"],
    ),
    EvalQuery(
        query_id="STAT-06",
        category="Consumer Outage Status",
        query="Is there an outage at consumer CONS-VSP-0000020?",
        expected_intent="get_consumer_outage_status",
        expected_in_explanation=["CONS-VSP-0000020"],
    ),

    # -------------------------------------------------------------------------
    # 6. GIS Spatial Asset Discovery (6 queries)
    # -------------------------------------------------------------------------
    EvalQuery(
        query_id="GIS-01",
        category="GIS Spatial",
        query="Show me all electrical assets in Siripuram area",
        expected_intent="search_assets_by_geographic_area",
        expected_in_explanation=["Siripuram"],
    ),
    EvalQuery(
        query_id="GIS-02",
        category="GIS Spatial",
        query="Show distribution transformers in Madhurawada",
        role="field_engineer",
        division_scope="VISAKHAPATNAM-NORTH",
        expected_intent="search_assets_by_geographic_area",
        expected_in_explanation=["Madhurawada"],
    ),
    EvalQuery(
        query_id="GIS-03",
        category="GIS Spatial",
        query="Show distribution transformers in Waltair Uplands",
        expected_intent="search_assets_by_geographic_area",
        expected_in_explanation=["Waltair Uplands"],
    ),
    EvalQuery(
        query_id="GIS-04",
        category="GIS Spatial",
        query="Show distribution transformers in MVP Colony",
        role="field_engineer",
        division_scope="VISAKHAPATNAM-NORTH",
        expected_intent="search_assets_by_geographic_area",
        expected_in_explanation=["MVP Colony"],
    ),
    EvalQuery(
        query_id="GIS-05",
        category="GIS Spatial",
        query="Show distribution transformers in Gajuwaka",
        role="field_engineer",
        division_scope="VISAKHAPATNAM-SOUTH",
        expected_intent="search_assets_by_geographic_area",
        expected_in_explanation=["Gajuwaka"],
    ),
    EvalQuery(
        query_id="GIS-06",
        category="GIS Spatial",
        query="List downstream poles for transformer DTS-VSP-0001",
        expected_intent="get_poles_by_transformer",
        expected_in_explanation=["DTS-VSP-0001", "poles"],
    ),

    # -------------------------------------------------------------------------
    # 7. Entity Counts & Boundary Inventories (5 queries)
    # -------------------------------------------------------------------------
    EvalQuery(
        query_id="CNT-01",
        category="Entity Count",
        query="How many transformers are there?",
        expected_intent="count_utility_entities",
        expected_in_explanation=["300", "transformers"],
    ),
    EvalQuery(
        query_id="CNT-02",
        category="Entity Count",
        query="How many substations are in Visakhapatnam?",
        expected_intent="count_utility_entities",
        expected_in_explanation=["4", "substations"],
    ),
    EvalQuery(
        query_id="CNT-03",
        category="Entity Count",
        query="How many feeders are there?",
        expected_intent="count_utility_entities",
        expected_in_explanation=["20", "feeders"],
    ),
    EvalQuery(
        query_id="CNT-04",
        category="Entity Count",
        query="How many poles in the distribution grid?",
        expected_intent="count_utility_entities",
        expected_in_explanation=["13501", "poles"],
    ),
    EvalQuery(
        query_id="CNT-05",
        category="Entity Count",
        query="How many consumer accounts are pending pole allocation?",
        expected_intent="count_utility_entities",
        expected_in_explanation=["1 consumer accounts", "pending pole allocation", "CONS-EDGE-PENDING-01"],
    ),

    # -------------------------------------------------------------------------
    # 8. Multi-turn Follow-up Context Resolution (5 queries)
    # -------------------------------------------------------------------------
    EvalQuery(
        query_id="CTX-01",
        category="Contextual Follow-up",
        query="Show its downstream poles",
        workspace_context={"selected_asset_id": "DTS-VSP-0001", "selected_asset_type": "transformer"},
        expected_intent="get_poles_by_transformer",
        expected_in_explanation=["DTS-VSP-0001", "poles"],
    ),
    EvalQuery(
        query_id="CTX-02",
        category="Contextual Follow-up",
        query="How many consumers does it serve?",
        workspace_context={"selected_asset_id": "DTS-VSP-0001", "selected_asset_type": "transformer"},
        expected_intent="get_transformer_hierarchy",
        expected_in_explanation=["DTS-VSP-0001", "36 consumers"],
    ),
    EvalQuery(
        query_id="CTX-03",
        category="Contextual Follow-up",
        query="Show its upstream substation",
        workspace_context={"selected_asset_id": "DTS-VSP-0001", "selected_asset_type": "transformer"},
        expected_intent="get_transformer_hierarchy",
        expected_in_explanation=["DTS-VSP-0001", "SUB-VSP-001"],
    ),
    EvalQuery(
        query_id="CTX-04",
        category="Contextual Follow-up",
        query="Show its downstream network",
        workspace_context={"selected_asset_id": "FDR-VSP-001", "selected_asset_type": "feeder"},
        expected_intent="get_feeder_downstream_tree",
        expected_in_explanation=["FDR-VSP-001", "15 distribution transformers"],
    ),
    EvalQuery(
        query_id="CTX-05",
        category="Contextual Follow-up",
        query="Show distribution transformers here",
        workspace_context={"locality": "Madhurawada"},
        role="field_engineer",
        division_scope="VISAKHAPATNAM-NORTH",
        expected_intent="search_assets_by_geographic_area",
        expected_in_explanation=["Madhurawada"],
    ),
]


@pytest.fixture
async def async_client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.mark.asyncio
async def test_50_queries_conversational_evaluation_suite(async_client: AsyncClient):
    """Execute all 50+ diverse queries, verifying intent accuracy, grounding, and latencies."""
    assert len(EVALUATION_QUERIES) >= 50, f"Expected at least 50 test queries, found {len(EVALUATION_QUERIES)}"

    latencies_ms: List[float] = []
    passed_count = 0
    failed_queries: List[str] = []

    print(f"\n================================================================================")
    print(f"RUNNING 50+ QUERY CONVERSATIONAL EVALUATION SUITE ({len(EVALUATION_QUERIES)} TEST CASES)")
    print(f"================================================================================")

    for idx, test_case in enumerate(EVALUATION_QUERIES, 1):
        token = make_token(role=test_case.role, division_scope=test_case.division_scope)
        payload: Dict[str, Any] = {"query": test_case.query}
        if test_case.workspace_context:
            payload["workspace_context"] = test_case.workspace_context

        start_time = time.perf_counter()
        resp = await async_client.post(
            "/api/v1/gateway/query",
            json=payload,
            headers=auth_header(token),
        )
        elapsed_ms = (time.perf_counter() - start_time) * 1000
        latencies_ms.append(elapsed_ms)

        status_code = resp.status_code
        data = resp.json()

        # Verification checks
        errors: List[str] = []

        if status_code != test_case.expected_status_code:
            errors.append(f"Status code {status_code} != expected {test_case.expected_status_code}")

        policy_decision = data.get("policy_decision")
        if policy_decision != test_case.expected_policy:
            errors.append(f"Policy decision '{policy_decision}' != expected '{test_case.expected_policy}'")

        if test_case.expected_intent:
            resolved_intent = data.get("resolved_intent")
            if resolved_intent != test_case.expected_intent:
                errors.append(f"Resolved intent '{resolved_intent}' != expected '{test_case.expected_intent}'")

        if test_case.must_have_evidence:
            if not data.get("evidence"):
                errors.append("Expected grounded evidence, but evidence is None")

        explanation = data.get("explanation", "")
        for expected_str in test_case.expected_in_explanation:
            if expected_str.lower() not in explanation.lower():
                errors.append(f"Expected '{expected_str}' in explanation, got: {explanation[:120]}...")

        if errors:
            failed_queries.append(f"[{test_case.query_id}] {test_case.query} -> {'; '.join(errors)}")
            print(f"  [{idx:02d}/{len(EVALUATION_QUERIES)}] FAIL: [{test_case.query_id}] '{test_case.query}' ({elapsed_ms:.1f}ms) - {errors[0]}")
        else:
            passed_count += 1
            print(f"  [{idx:02d}/{len(EVALUATION_QUERIES)}] PASS: [{test_case.query_id}] '{test_case.query}' ({elapsed_ms:.1f}ms)")

    # Performance and Latency Statistics
    mean_lat = statistics.mean(latencies_ms)
    median_lat = statistics.median(latencies_ms)
    sorted_lats = sorted(latencies_ms)
    p95_idx = int(0.95 * len(sorted_lats))
    p95_lat = sorted_lats[p95_idx]

    print(f"\n--------------------------------------------------------------------------------")
    print(f"EVALUATION SUITE SUMMARY:")
    print(f"  Total Queries Tested: {len(EVALUATION_QUERIES)}")
    print(f"  Passed: {passed_count}/{len(EVALUATION_QUERIES)} ({(passed_count/len(EVALUATION_QUERIES))*100:.1f}%)")
    print(f"  Mean Latency:   {mean_lat:.1f} ms")
    print(f"  Median Latency: {median_lat:.1f} ms")
    print(f"  p95 Latency:    {p95_lat:.1f} ms")
    print(f"--------------------------------------------------------------------------------\n")

    assert not failed_queries, f"{len(failed_queries)} queries failed out of {len(EVALUATION_QUERIES)}:\n" + "\n".join(failed_queries)
    assert passed_count == len(EVALUATION_QUERIES), f"Expected 100% pass rate, got {passed_count}/{len(EVALUATION_QUERIES)}"
    assert median_lat < 500.0, f"Median latency {median_lat:.1f}ms exceeds 500ms target"


@pytest.mark.asyncio
async def test_sec02_intent_and_role_authorization_matrix(async_client: AsyncClient):
    """SEC-02 Deep Audit: Independently test intent classification vs multi-role authorization for SEC-02 query."""
    query = "Show active and restored incidents in South"

    # 1. Intent Classification: Pure parser verification independent of caller identity
    intent = parse_semantic_intent(query)
    assert intent.operation == QueryOperation.COUNT
    assert intent.target_entity == EntityType.OUTAGE
    assert intent.proposed_tool == "get_outage_breakdown"
    assert intent.proposed_arguments == {"division": "VISAKHAPATNAM-SOUTH"}
    assert intent.division_scope == "VISAKHAPATNAM-SOUTH"

    # 2. Authorization Across 4 Personas:
    # A. Control Room Operator: Full visibility (role='control_room', scope='ALL') -> PERMIT
    t_cr = make_token(role="control_room", division_scope="ALL")
    r_cr = await async_client.post("/api/v1/gateway/query", json={"query": query}, headers=auth_header(t_cr))
    assert r_cr.status_code == 200
    d_cr = r_cr.json()
    assert d_cr["policy_decision"] == "PERMIT"
    assert d_cr["resolved_intent"] == "get_outage_breakdown"
    assert "South (25 active" in d_cr["explanation"]

    # B. Field Engineer South: In-scope division (role='field_engineer', scope='VISAKHAPATNAM-SOUTH') -> PERMIT
    t_fes = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-SOUTH")
    r_fes = await async_client.post("/api/v1/gateway/query", json={"query": query}, headers=auth_header(t_fes))
    assert r_fes.status_code == 200
    d_fes = r_fes.json()
    assert d_fes["policy_decision"] == "PERMIT"
    assert d_fes["resolved_intent"] == "get_outage_breakdown"
    assert "South (25 active" in d_fes["explanation"]

    # C. Field Engineer North: Cross-division violation (role='field_engineer', scope='VISAKHAPATNAM-NORTH') -> DENY
    t_fen = make_token(role="field_engineer", division_scope="VISAKHAPATNAM-NORTH")
    r_fen = await async_client.post("/api/v1/gateway/query", json={"query": query}, headers=auth_header(t_fen))
    assert r_fen.status_code == 200
    d_fen = r_fen.json()
    assert d_fen["policy_decision"] == "DENY"
    assert "Access denied" in d_fen["explanation"]
    assert "outside your authorized division scope" in d_fen["explanation"]
    assert d_fen.get("evidence") is None

    # D. Customer Service (circle-wide demo scope): High-level aggregate breakdown ONLY without GIS/transformer/PII exposure
    t_cs = make_token(role="customer_service", division_scope="ALL")
    r_cs = await async_client.post("/api/v1/gateway/query", json={"query": query}, headers=auth_header(t_cs))
    assert r_cs.status_code == 200
    d_cs = r_cs.json()
    assert d_cs["policy_decision"] == "PERMIT"
    assert d_cs["resolved_intent"] == "get_outage_breakdown"
    assert "South (25 active" in d_cs["explanation"]

    # Strict Data Minimization & GIS/Transformer/PII Protection checks
    cs_data = d_cs["evidence"]["data"]
    assert "active_transformer_ids" not in cs_data, "Customer Service must not receive GIS transformer IDs"
    assert "affected_area_name" not in cs_data, "Customer Service must not receive GIS locality names"
    assert "affected_area_names" not in cs_data, "Customer Service must not receive GIS locality lists"
    assert set(cs_data["breakdown"].keys()) == {"VISAKHAPATNAM-SOUTH"}
    assert d_cs["visualization"]["action"] == "SHOW_COMPARISON_CHART"
    assert "area_name" not in d_cs["visualization"]
    assert "affected_area_names" not in d_cs["visualization"]
    assert "asset_ids" not in d_cs["visualization"]
    assert "status_styling" not in d_cs["visualization"]
    ev_str = str(cs_data).lower()
    for forbidden in ["coordinates", "geometry", "customer_name", "phone_number", "meter_number", "work_order_id", "billing_address", "dts-vsp", "pol-vsp", "fdr-vsp", "sub-vsp"]:
        assert forbidden not in ev_str, f"Forbidden data element '{forbidden}' exposed to Customer Service"

    # E. Division-scoped Customer Service requesting cross-division breakdown -> DENY
    t_cs_central = make_token(role="customer_service", division_scope="VISAKHAPATNAM-CENTRAL")
    r_cs_central = await async_client.post("/api/v1/gateway/query", json={"query": query}, headers=auth_header(t_cs_central))
    assert r_cs_central.status_code == 200
    d_cs_central = r_cs_central.json()
    assert d_cs_central["policy_decision"] == "DENY"
    assert "outside your authorized division scope" in d_cs_central["explanation"]
    assert d_cs_central.get("evidence") is None
    assert d_cs_central.get("visualization") is None

    # F. Explicit Outage ID detail query must route to get_outage_details (not breakdown) and fail closed for CS and North/South FE
    outage_detail_q = "Show outage details for OUT-VSP-ACT-0001"
    for r_name, div_sc, exp_pol in [
        ("control_room", "ALL", "PERMIT"),
        ("auditor", "ALL", "PERMIT"),
        ("field_engineer", "VISAKHAPATNAM-NORTH", "DENY"),
        ("field_engineer", "VISAKHAPATNAM-SOUTH", "DENY"),
        ("customer_service", "ALL", "DENY"),
    ]:
        tk = make_token(role=r_name, division_scope=div_sc)
        res_od = await async_client.post("/api/v1/gateway/query", json={"query": outage_detail_q}, headers=auth_header(tk))
        assert res_od.status_code == 200
        d_od = res_od.json()
        assert d_od["resolved_intent"] == "get_outage_details", f"Expected get_outage_details for {r_name}/{div_sc}, got {d_od['resolved_intent']}"
        assert d_od["policy_decision"] == exp_pol, f"Expected {exp_pol} for {r_name}/{div_sc}, got {d_od['policy_decision']}"
        if exp_pol == "DENY":
            assert d_od.get("evidence") is None
            assert d_od.get("visualization") is None


@pytest.mark.asyncio
async def test_unseen_conversational_paraphrases(async_client: AsyncClient):
    """Test conversational engine against unseen, diverse paraphrases and out-of-pattern graceful fallback."""
    paraphrases = [
        ("Can you give me the active outages in South division?", "get_outage_breakdown", "PERMIT"),
        ("Give me the outage numbers for central", "get_outage_breakdown", "PERMIT"),
        ("How many power cuts are active in North?", "get_outage_breakdown", "PERMIT"),
        ("Compare outages across all divisions", "get_outage_breakdown", "PERMIT"),
        ("Substation SUB-VSP-002 downstream tree", "get_substation_downstream_tree", "PERMIT"),
        ("Feeders under substation SUB-VSP-001", "get_substation_downstream_tree", "PERMIT"),
        ("Downstream network for feeder FDR-VSP-002", "get_feeder_downstream_tree", "PERMIT"),
        ("Show me transformers on feeder FDR-VSP-003", "get_feeder_downstream_tree", "PERMIT"),
        ("Trace electrical path for consumer account CONS-VSP-0000005", "get_consumer_upstream_hierarchy", "PERMIT"),
        ("Where does customer CONS-VSP-0000008 get power from?", "get_consumer_upstream_hierarchy", "PERMIT"),
        ("Does consumer CONS-VSP-0000001 have a power outage?", "get_consumer_outage_status", "PERMIT"),
        ("Is electricity cut off for account CONS-VSP-0000003?", "get_consumer_outage_status", "PERMIT"),
        ("Count of distribution transformers in circle", "count_utility_entities", "PERMIT"),
        ("How many 11kV feeders exist in the network?", "count_utility_entities", "PERMIT"),
        ("How many 33/11kV substations are there?", "count_utility_entities", "PERMIT"),
        ("How many poles are in the grid?", "count_utility_entities", "PERMIT"),
        ("Total consumer accounts waiting for pole allocation", "count_utility_entities", "PERMIT"),
        ("What permissions do I have in this session?", "lookup_session_permissions", "PERMIT"),
        ("What can my current role do?", "lookup_session_permissions", "PERMIT"),
        ("Are we using live telemetry or synthetic models?", None, "PERMIT"),
        ("Why is switching disabled in phase 1?", None, "PERMIT"),
        ("Which geographic localities have grid assets?", None, "PERMIT"),
        # Verify deterministic fallback (no hallucinated tool) for out-of-scope / unsupported open-domain phrasings
        ("What is the weather forecast in Visakhapatnam tomorrow?", None, "PERMIT"),
        ("Schedule a field repair crew to fix transformer DTS-VSP-0001", "lookup_session_permissions", "PERMIT"),
    ]

    token = make_token(role="control_room", division_scope="ALL")
    headers = auth_header(token)

    for query_text, expected_tool, expected_policy in paraphrases:
        resp = await async_client.post("/api/v1/gateway/query", json={"query": query_text}, headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["policy_decision"] == expected_policy, f"Failed policy on '{query_text}'"
        assert data["resolved_intent"] == expected_tool, f"Expected {expected_tool} for '{query_text}', got {data['resolved_intent']}"
        assert data.get("explanation"), f"Missing explanation for '{query_text}'"


@pytest.mark.asyncio
async def test_outage_breakdown_authoritative_gis_area_synchronization(async_client: AsyncClient):
    """Outage breakdown populates authoritative GIS area_name cleanly for GIS roles."""
    token = make_token(role="control_room", division_scope="ALL")
    headers = auth_header(token)

    # North division active outages reside in Madhurawada
    r_north = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Show active outage locations in North"},
        headers=headers,
    )
    assert r_north.status_code == 200
    d_north = r_north.json()
    assert d_north["policy_decision"] == "PERMIT"
    assert d_north["resolved_intent"] == "get_outage_breakdown"
    viz_n = d_north["visualization"]
    assert viz_n["action"] == "HIGHLIGHT_AFFECTED_ASSETS"
    assert viz_n["area_name"] == "Madhurawada"
    assert viz_n["affected_area_names"] == ["Madhurawada"]
    assert len(viz_n["asset_ids"]) == 20

    # Circle-wide comparison spanning all 3 divisions resolves to Visakhapatnam (City-Wide Overview)
    r_all = await async_client.post(
        "/api/v1/gateway/query",
        json={"query": "Compare active outages across divisions"},
        headers=headers,
    )
    assert r_all.status_code == 200
    d_all = r_all.json()
    viz_a = d_all["visualization"]
    assert viz_a["action"] == "HIGHLIGHT_AFFECTED_ASSETS"
    assert viz_a["area_name"] == "Visakhapatnam"
    assert viz_a["affected_area_names"] == ["Gajuwaka", "Madhurawada", "Siripuram"]
