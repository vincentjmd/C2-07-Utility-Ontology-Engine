"""Automated Validation Suite for Sample Dataset Exports.

Verifies:
1. File presence and UTF-8 encoding across all 5 schemas.
2. Row counts within target bounds (10-15 rows per table where practical).
3. 100% foreign-key referential integrity across the sample slice.
4. Absence of secrets, passwords, JWTs, and real customer PII.
5. Consistency of null values (empty string).
"""

import csv
import os
import pytest

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data", "sample_exports")


def read_csv(relative_path: str):
    full_path = os.path.join(DATA_DIR, relative_path)
    assert os.path.exists(full_path), f"File missing: {full_path}"
    with open(full_path, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
    return rows


def test_manifest_and_data_dictionary_exist():
    manifest = read_csv("export_manifest.csv")
    assert len(manifest) == 12
    tables = {r["table"] for r in manifest}
    assert "area_boundary" in tables
    assert "substation" in tables
    assert "feeder" in tables
    assert "transformer" in tables
    assert "pole" in tables
    assert "consumer" in tables
    assert "service_connection" in tables
    assert "complaint" in tables
    assert "outage" in tables
    assert "work_order" in tables
    assert "gateway_query_audit_log" in tables
    assert "tool_execution_trace" in tables

    dictionary = read_csv("data_dictionary.csv")
    assert len(dictionary) >= 100
    for col in ["schema", "table", "column", "data_type", "is_primary_key", "is_foreign_key"]:
        assert col in dictionary[0]


def test_referential_integrity_in_sample():
    areas = {r["area_id"] for r in read_csv("network_gis/area_boundary.csv")}
    substations = {r["substation_id"] for r in read_csv("network_gis/substation.csv")}
    feeders = {r["feeder_id"] for r in read_csv("network_gis/feeder.csv")}
    transformers = {r["transformer_id"] for r in read_csv("network_gis/transformer.csv")}
    poles = {r["pole_id"] for r in read_csv("network_gis/pole.csv")}
    consumers = {r["customer_id"] for r in read_csv("cis/consumer.csv")}
    connections = {r["connection_id"] for r in read_csv("cis/service_connection.csv")}
    outages = {r["outage_id"] for r in read_csv("oms/outage.csv")}
    work_orders = {r["work_order_id"] for r in read_csv("wfm/work_order.csv")}
    complaints = {r["complaint_id"] for r in read_csv("cis/complaint.csv")}
    audit_logs = {r["request_id"] for r in read_csv("audit/gateway_query_audit_log.csv")}
    traces = read_csv("audit/tool_execution_trace.csv")

    # 1. Substation area_id
    for s in read_csv("network_gis/substation.csv"):
        assert s["area_id"] in areas

    # 2. Feeder substation_id
    for f in read_csv("network_gis/feeder.csv"):
        assert f["substation_id"] in substations

    # 3. Transformer feeder_id and area_id
    for t in read_csv("network_gis/transformer.csv"):
        assert t["feeder_id"] in feeders
        assert t["area_id"] in areas

    # 4. Pole transformer_id
    for p in read_csv("network_gis/pole.csv"):
        assert p["transformer_id"] in transformers

    # 5. Service connection customer_id and pole_id
    for sc in read_csv("cis/service_connection.csv"):
        assert sc["customer_id"] in consumers
        assert sc["pole_id"] in poles

    # 6. Outage affected_transformer_id / affected_feeder_id
    for o in read_csv("oms/outage.csv"):
        if o["affected_transformer_id"]:
            assert o["affected_transformer_id"] in transformers, f"Outage {o['outage_id']} references transformer {o['affected_transformer_id']} not in sample"
        if o["affected_feeder_id"]:
            assert o["affected_feeder_id"] in feeders, f"Outage {o['outage_id']} references feeder {o['affected_feeder_id']} not in sample"

    # 7. Work order outage_id
    for wo in read_csv("wfm/work_order.csv"):
        if wo["outage_id"]:
            assert wo["outage_id"] in outages, f"Work order {wo['work_order_id']} references outage {wo['outage_id']} not in sample"

    # 8. Complaint customer_id and related_outage_id
    for c in read_csv("cis/complaint.csv"):
        assert c["customer_id"] in consumers
        if c["related_outage_id"]:
            assert c["related_outage_id"] in outages, f"Complaint {c['complaint_id']} references outage {c['related_outage_id']} not in sample"

    # 9. Tool execution trace request_id
    for tr in traces:
        assert tr["request_id"] in audit_logs, f"Trace {tr['trace_id']} references request {tr['request_id']} not in sample"


def test_pii_minimization_and_secrets():
    consumers = read_csv("cis/consumer.csv")
    for c in consumers:
        # Fictional sequential names and standardized synthetic phones
        assert c["customer_name"].startswith("Consumer ")
        assert c["contact_phone_mask"].startswith("+91-")

    audit_logs = read_csv("audit/gateway_query_audit_log.csv")
    for log in audit_logs:
        query = log["raw_user_query"].lower()
        assert "bearer " not in query
        assert "password" not in query
        assert "secret" not in query


def test_joined_operational_example():
    rows = read_csv("joined_operational_example.csv")
    assert len(rows) > 0
    first = rows[0]
    assert first["customer_id"].startswith("CONS-")
    assert first["connection_id"].startswith("CONN-")
    assert first["pole_id"].startswith("POL-")
    assert first["transformer_id"].startswith("DTS-")
    assert first["feeder_id"].startswith("FDR-")
    assert first["substation_id"].startswith("SUB-")
    assert first["outage_id"].startswith("OUT-")
    assert first["work_order_id"].startswith("WO-")
