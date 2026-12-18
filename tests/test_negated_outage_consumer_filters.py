"""Regression tests for negated vs. positive consumer outage filters & UI filter precedence."""

from datetime import datetime, timedelta, timezone
import json
from unittest.mock import patch
import jwt
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from backend.app.config import settings
from backend.app.database import async_session_factory
from backend.app.gateway.llm_service import (
    GeminiLLMService,
    MockLLMService,
    OllamaLLMService,
)
from backend.app.gateway.semantic_engine import (
    OLLAMA_SEMANTIC_FRAME_SCHEMA,
    _semantic_frame_from_dict,
    extract_consumer_supply_filter,
    has_pending_pole_allocation_intent,
    is_negated_outage_query,
)
from backend.app.gateway.tool_registry import tool_registry
from backend.app.main import app


NEGATED_OUTAGE_QUERIES = [
    "Show consumers without an active upstream outage.",
    "Can you show me the consumers where no outage is detected?",
    "Show consumers where an outage has not been detected.",
    "Show consumers with no pending outages.",
]

POSITIVE_OUTAGE_QUERIES = [
    "Show consumers with an active upstream outage.",
    "Show consumers affected by upstream outages.",
]

UI_FILTER_CONTEXTS = [
    ("no_active_ui_filter", {"division": "ALL", "connection_status": "ALL", "supply_status": "ALL"}),
    ("ui_upstream_outage_detected", {"division": "ALL", "connection_status": "ALL", "supply_status": "UPSTREAM_OUTAGE_DETECTED"}),
    ("ui_not_energized", {"division": "ALL", "connection_status": "ALL", "supply_status": "NOT_ENERGIZED_NOT_APPLICABLE"}),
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


def _auth(role: str, div: str, sub: str = "usr_neg_outage_test") -> dict:
    return {"Authorization": f"Bearer {_make_token(sub, role, div)}"}


@pytest_asyncio.fixture
async def async_client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


def test_semantic_schema_supports_supply_status_and_negations():
    props = OLLAMA_SEMANTIC_FRAME_SCHEMA["properties"]
    assert "supply_status" in props
    assert "NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED" in props["supply_status"]["enum"]
    assert "UPSTREAM_OUTAGE_DETECTED" in props["supply_status"]["enum"]
    assert "connection_status" in props
    assert "negations" in props


@pytest.mark.parametrize("query", NEGATED_OUTAGE_QUERIES)
@pytest.mark.parametrize("ui_label,active_filters", UI_FILTER_CONTEXTS)
def test_negated_outage_queries_override_ui_filters_and_resolve_negative_polarity(
    query: str, ui_label: str, active_filters: dict
):
    """Negated outage requests must resolve to NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED regardless of stale UI filter."""
    assert is_negated_outage_query(query.lower()) is True
    assert has_pending_pole_allocation_intent(query.lower()) is False
    assert extract_consumer_supply_filter(query, raw_supply_status=active_filters["supply_status"]) == "NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED"

    # Simulated Gemini output carrying stale status_filter/supply_status or omit must still resolve cleanly
    parsed_gemini_like = {
        "communicative_act": "search_filter",
        "primary_objective": query,
        "target_entity_type": "consumer",
        "reference_kind": "none",
        "status_filter": "CONNECTED",
        "supply_status": active_filters["supply_status"] if active_filters["supply_status"] != "ALL" else None,
        "do_not_navigate": False,
        "exclude_aggregates": False,
        "requires_specific_records": True,
        "requires_detail_open": False,
        "is_ambiguous": False,
        "proposed_tools": ["search_consumer_directory"],
        "confidence": 0.95,
    }
    frame = _semantic_frame_from_dict(query, parsed_gemini_like, source="gemini_semantic")
    assert frame.constraints.supply_status == "NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED"
    assert "active_upstream_outage" in frame.constraints.negations

    ctx = {
        "user_role": "customer_service",
        "role": "customer_service",
        "division_scope": "ALL",
        "active_tab": "connections",
        "active_filters": active_filters,
    }
    tools = tool_registry.list_tools_for_role("customer_service")
    plan = OllamaLLMService()._finalize_from_semantic_frame(frame, query, ctx, tools)
    assert plan.tool_name == "search_consumer_directory", f"[{ui_label}] {query} -> {plan}"
    assert plan.arguments.get("supply_status") == "NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED"
    assert plan.arguments.get("connection_status") != "PENDING_POLE_ALLOCATION"


@pytest.mark.parametrize("query", POSITIVE_OUTAGE_QUERIES)
@pytest.mark.parametrize("ui_label,active_filters", UI_FILTER_CONTEXTS)
def test_positive_outage_queries_never_collapse_with_negated_filters(
    query: str, ui_label: str, active_filters: dict
):
    """Positive outage queries must resolve to UPSTREAM_OUTAGE_DETECTED regardless of stale UI filter."""
    assert is_negated_outage_query(query.lower()) is False
    assert extract_consumer_supply_filter(query, raw_supply_status=active_filters["supply_status"]) == "UPSTREAM_OUTAGE_DETECTED"

    parsed_gemini_like = {
        "communicative_act": "search_filter",
        "primary_objective": query,
        "target_entity_type": "consumer",
        "reference_kind": "none",
        "do_not_navigate": True,
        "exclude_aggregates": False,
        "requires_specific_records": True,
        "requires_detail_open": False,
        "is_ambiguous": False,
        "proposed_tools": ["search_consumer_directory"],
        "confidence": 0.95,
    }
    frame = _semantic_frame_from_dict(query, parsed_gemini_like, source="gemini_semantic")
    assert frame.constraints.supply_status == "UPSTREAM_OUTAGE_DETECTED"

    ctx = {
        "user_role": "customer_service",
        "role": "customer_service",
        "division_scope": "ALL",
        "active_tab": "connections",
        "active_filters": active_filters,
    }
    tools = tool_registry.list_tools_for_role("customer_service")
    plan = OllamaLLMService()._finalize_from_semantic_frame(frame, query, ctx, tools)
    assert plan.tool_name == "search_consumer_directory", f"[{ui_label}] {query} -> {plan}"
    assert plan.arguments.get("supply_status") == "UPSTREAM_OUTAGE_DETECTED"


@pytest.mark.asyncio
async def test_contrasting_queries_end_to_end_db_counts_synthesis_rbac_and_audit(async_client: AsyncClient):
    """Execute contrasting queries end-to-end against PostgreSQL and verify DB counts, summary framing, WorkspaceAction, division isolation, PII minimization, and audit."""
    # Query ground-truth counts directly from PostgreSQL
    async with async_session_factory() as db:
        counts_row = (
            await db.execute(
                text(
                    """
                    WITH consumer_base AS (
                        SELECT
                            c.customer_id,
                            c.division_id,
                            COALESCE(sc.connection_status, 'PENDING_POLE_ALLOCATION') AS connection_status,
                            sc.pole_id,
                            (
                                SELECT o.outage_id
                                FROM oms.outage o
                                WHERE o.status = 'ACTIVE'
                                  AND (
                                    (o.affected_transformer_id IS NOT NULL AND o.affected_transformer_id = p.transformer_id)
                                    OR (o.affected_feeder_id IS NOT NULL AND o.affected_feeder_id = t.feeder_id)
                                  )
                                LIMIT 1
                            ) AS active_outage_id
                        FROM cis.consumer c
                        LEFT JOIN cis.service_connection sc ON c.customer_id = sc.customer_id
                        LEFT JOIN network_gis.pole p ON sc.pole_id = p.pole_id
                        LEFT JOIN network_gis.transformer t ON p.transformer_id = t.transformer_id
                    )
                    SELECT
                        SUM(CASE WHEN pole_id IS NOT NULL AND connection_status <> 'PENDING_POLE_ALLOCATION' AND active_outage_id IS NOT NULL THEN 1 ELSE 0 END) AS active_out_cnt,
                        SUM(CASE WHEN pole_id IS NOT NULL AND connection_status <> 'PENDING_POLE_ALLOCATION' AND active_outage_id IS NULL THEN 1 ELSE 0 END) AS no_out_cnt,
                        SUM(CASE WHEN division_id = 'VISAKHAPATNAM-NORTH' AND pole_id IS NOT NULL AND connection_status <> 'PENDING_POLE_ALLOCATION' AND active_outage_id IS NULL THEN 1 ELSE 0 END) AS north_no_out_cnt
                    FROM consumer_base;
                    """
                )
            )
        ).mappings().first()

    expected_active_out = int(counts_row["active_out_cnt"] or 0)
    expected_no_out = int(counts_row["no_out_cnt"] or 0)
    expected_north_no_out = int(counts_row["north_no_out_cnt"] or 0)
    assert expected_active_out > 0 and expected_no_out > 0 and expected_no_out != expected_active_out

    # Patch Gemini interpret_with_gemini to simulate Gemini response without external network in deterministic suite
    async def _fake_interpret_with_gemini(**kwargs):
        uq = kwargs["user_query"]
        gemini_payload = {
            "communicative_act": "search_filter",
            "primary_objective": uq,
            "target_entity_type": "consumer",
            "reference_kind": "none",
            "status_filter": "CONNECTED" if is_negated_outage_query(uq.lower()) else "UPSTREAM_OUTAGE_DETECTED",
            "supply_status": "UPSTREAM_OUTAGE_DETECTED" if "no " not in uq.lower() and "without" not in uq.lower() and "not " not in uq.lower() else None,
            "do_not_navigate": True,
            "exclude_aggregates": False,
            "requires_specific_records": True,
            "requires_detail_open": False,
            "is_ambiguous": False,
            "proposed_tools": ["search_consumer_directory"],
            "confidence": 0.95,
        }
        return _semantic_frame_from_dict(uq, gemini_payload, source="gemini_semantic"), json.dumps(gemini_payload)

    stale_ui_ctx = {
        "active_tab": "connections",
        "active_filters": {
            "division": "ALL",
            "connection_status": "ALL",
            "supply_status": "UPSTREAM_OUTAGE_DETECTED",
        },
    }

    with patch("backend.app.routers.gateway.get_llm_service", return_value=GeminiLLMService(api_key="AIzaDummyTestKeyValue1234567890", model="gemini-3.5-flash-lite")), \
         patch("backend.app.gateway.semantic_engine.interpret_with_gemini", side_effect=_fake_interpret_with_gemini):
        recorded_ids = []
        # Test all 4 negated queries end-to-end with Customer Service (stale UI filter = UPSTREAM_OUTAGE_DETECTED)
        for neg_q in NEGATED_OUTAGE_QUERIES:
            res = await async_client.post(
                "/api/v1/gateway/query",
                headers=_auth("customer_service", "ALL", "usr_cs_neg_test"),
                json={"query": neg_q, "session_id": "sess_neg_test", "workspace_context": stale_ui_ctx},
            )
            assert res.status_code == 200, res.text
            body = res.json()
            recorded_ids.append(body["request_id"])
            assert body["policy_decision"] == "PERMIT"
            assert body["resolved_intent"] == "search_consumer_directory"

            ev_data = body["evidence"]["data"]
            assert ev_data["supply_status_filter"] == "NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED"
            assert ev_data["total_matching"] == expected_no_out
            assert ev_data["upstream_outage_count"] == 0
            assert ev_data["no_active_outage_count"] == expected_no_out
            assert all(it["supply_status"] == "NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED" for it in ev_data["items"])
            # PII minimization for Customer Service: no pole_id, transformer_id, customer_name, contact_phone_mask
            for it in ev_data["items"]:
                assert "pole_id" not in it and "transformer_id" not in it and "customer_name" not in it

            # Response synthesis must NOT claim consumers have active upstream outages!
            exp_low = body["explanation"].lower()
            assert "with no active upstream outage detected" in exp_low
            assert "with active upstream outage" not in exp_low
            assert f"{expected_no_out:,}" in body["explanation"]

            # WorkspaceAction must synchronize UI filter to NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED
            assert body["workspace_action"]["filters"]["supply_status"] == "NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED"

        # Contrast with positive outage queries
        for pos_q in POSITIVE_OUTAGE_QUERIES:
            res_p = await async_client.post(
                "/api/v1/gateway/query",
                headers=_auth("customer_service", "ALL", "usr_cs_neg_test"),
                json={
                    "query": pos_q,
                    "session_id": "sess_pos_test",
                    "workspace_context": {
                        "active_tab": "connections",
                        "active_filters": {"supply_status": "NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED"},
                    },
                },
            )
            assert res_p.status_code == 200, res_p.text
            bp = res_p.json()
            recorded_ids.append(bp["request_id"])
            assert bp["evidence"]["data"]["supply_status_filter"] == "UPSTREAM_OUTAGE_DETECTED"
            assert bp["evidence"]["data"]["total_matching"] == expected_active_out
            assert bp["evidence"]["data"]["upstream_outage_count"] == expected_active_out
            assert bp["workspace_action"]["filters"]["supply_status"] == "UPSTREAM_OUTAGE_DETECTED"

        # Division filtering check via control_room + RBAC check for field_engineer (search_consumer_directory is not in FE allowlist)
        res_cr_north = await async_client.post(
            "/api/v1/gateway/query",
            headers=_auth("control_room", "ALL", "usr_cr_neg_north"),
            json={"query": "Can you show me the consumers in North division where no outage is detected?", "session_id": "sess_cr_north", "workspace_context": stale_ui_ctx},
        )
        assert res_cr_north.status_code == 200, res_cr_north.text
        bcr = res_cr_north.json()
        recorded_ids.append(bcr["request_id"])
        assert bcr["policy_decision"] == "PERMIT"
        assert bcr["evidence"]["data"]["division_scope"] == "VISAKHAPATNAM-NORTH"
        assert bcr["evidence"]["data"]["supply_status_filter"] == "NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED"
        assert bcr["evidence"]["data"]["total_matching"] == expected_north_no_out
        assert bcr["evidence"]["data"]["total_matching"] < expected_no_out

        res_fen = await async_client.post(
            "/api/v1/gateway/query",
            headers=_auth("field_engineer", "VISAKHAPATNAM-NORTH", "usr_fen_neg_test"),
            json={"query": "Can you show me the consumers where no outage is detected?", "session_id": "sess_fen_neg", "workspace_context": stale_ui_ctx},
        )
        assert res_fen.status_code == 200, res_fen.text
        bf = res_fen.json()
        recorded_ids.append(bf["request_id"])
        assert bf["policy_decision"] == "DENY"

    # Audit log verification
    res_aud = await async_client.get(
        "/api/v1/audit/logs",
        headers=_auth("auditor", "ALL", "usr_aud_neg_test"),
        params={"limit": 20},
    )
    assert res_aud.status_code == 200, res_aud.text
    aud_blob = json.dumps(res_aud.json())
    for rid in recorded_ids:
        assert rid in aud_blob

    # MockLLMService offline path also respects polarity
    mock_svc = MockLLMService()
    tools = tool_registry.list_tools_for_role("customer_service")
    for neg_q in NEGATED_OUTAGE_QUERIES:
        mp = await mock_svc.plan_intent(neg_q, tools, {"user_role": "customer_service", "division_scope": "ALL", **stale_ui_ctx})
        assert mp.tool_name == "search_consumer_directory"
        assert mp.arguments.get("supply_status") == "NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED"
    for pos_q in POSITIVE_OUTAGE_QUERIES:
        mp_p = await mock_svc.plan_intent(pos_q, tools, {"user_role": "customer_service", "division_scope": "ALL", **stale_ui_ctx})
        assert mp_p.tool_name == "search_consumer_directory"
        assert mp_p.arguments.get("supply_status") == "UPSTREAM_OUTAGE_DETECTED"
