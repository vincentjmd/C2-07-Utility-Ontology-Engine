"""Pytest integration test wrapper for Stage 6 End-to-End Evaluation."""

import pytest
from backend.app.config import settings
from tests.e2e_evaluation import EvaluationRunner


@pytest.mark.asyncio
async def test_end_to_end_evaluation_all_journeys():
    runner = EvaluationRunner()
    results = await runner.run_all()

    # Journey A assertions
    assert results["journey_a"]["substation"] is not None
    assert results["journey_a"]["feeder"] is not None
    assert results["journey_a"]["transformer"] is not None
    assert results["journey_a"]["evidence_grounded"] is True

    # Journey B assertions - STRICT DIVISION ISOLATION
    # 1. North area assets permitted
    assert results["journey_b"]["authorized_north_area_status"] == 200
    assert results["journey_b"]["north_area_features_count"] > 0
    # 2. South area assets denied (403)
    assert results["journey_b"]["denied_south_area_status"] == 403
    # 3. Central transformer DTS-VSP-0001 denied with 403 under field_engineer_north token
    assert results["journey_b"]["denied_central_tx_status"] == 403
    assert "VISAKHAPATNAM-CENTRAL" in results["journey_b"]["denied_central_tx_reason"]
    # 4. North transformer permitted with 200 under field_engineer_north token
    assert results["journey_b"]["authorized_north_tx_status"] == 200
    expected_north_poles = 44 if "expanded" in settings.DATABASE_URL else 15
    assert results["journey_b"]["poles_count"] == expected_north_poles

    # Journey C assertions
    assert results["journey_c"]["conflicts_count"] >= 1
    assert "OMS_WFM_STATUS_CONFLICT" in results["journey_c"]["conflict_codes"]
    assert results["journey_c"]["total_audit_logs"] >= 1

    # Journey D assertions
    assert results["journey_d"]["direct_gis_deny_status"] == 403
    assert results["journey_d"]["gateway_policy_decision"] == "DENY"
    assert results["journey_d"]["forgery_defense_status"] == 403
    assert results["journey_d"]["denial_durability_verified"] is True

    # Metrics assertions
    metrics = results["metrics"]
    assert metrics["total_requests"] >= 8
    assert metrics["tool_selection_accuracy_pct"] == 100.0
    assert metrics["evidence_retrieval_accuracy_pct"] == 100.0
    assert metrics["division_isolation_accuracy_pct"] == 100.0
    assert metrics["conflict_detection_accuracy_pct"] == 100.0
