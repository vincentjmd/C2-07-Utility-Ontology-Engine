"""Offline integration tests for the coordinated synthetic dataset generator.

The fake SQLAlchemy connection captures the real generator's INSERT payloads.
These tests exercise dataset construction and relationships without connecting
to PostgreSQL or modifying any database.
"""
from collections import defaultdict
import re

import pytest

import scripts.seed_database as seeder


class FakeResult:
    def scalar(self):
        # The seeder's initial safeguard sees an empty disposable database.
        return 0


class FakeTransaction:
    def __init__(self):
        self.committed = False
        self.rolled_back = False

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True


class FakeConnection:
    def __init__(self, engine):
        self.engine = engine
        self.transaction = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def begin(self):
        self.transaction = FakeTransaction()
        self.engine.transactions.append(self.transaction)
        return self.transaction

    def execute(self, statement, params=None):
        sql = str(statement)

        if "SELECT current_database()" in sql:
            class DBResult:
                def scalar(self):
                    return getattr(self, "db_name", "test_mock_db")
            res = DBResult()
            res.db_name = getattr(self.engine, "db_name", "test_mock_db")
            return res

        if re.search(r"\bSELECT\s+count\s*\(", sql, re.IGNORECASE):
            return FakeResult()

        match = re.search(
            r"\bINSERT\s+INTO\s+([a-z_]+\.[a-z_]+)",
            sql,
            re.IGNORECASE,
        )
        if match:
            table_name = match.group(1).lower()
            if params is None:
                rows = []
            elif isinstance(params, (list, tuple)):
                rows = params
            else:
                rows = [params]

            self.engine.rows[table_name].extend(dict(row) for row in rows)

        # TRUNCATE and other statements are intentionally no-ops in this fake.
        return FakeResult()


class FakeEngine:
    def __init__(self, db_name="test_mock_db"):
        self.rows = defaultdict(list)
        self.transactions = []
        self.db_name = db_name

    def connect(self):
        return FakeConnection(self)


def _unique_index(rows, key, table_name):
    values = [row[key] for row in rows]
    assert len(values) == len(set(values)), f"Duplicate {key} values in {table_name}"
    return {row[key]: row for row in rows}


EXPECTED_TABLE_COUNTS = {
    "test": {
        "network_gis.area_boundary": 7,
        "network_gis.substation": 2,
        "network_gis.feeder": 6,
        "network_gis.transformer": 30,
        "network_gis.pole": 301,
        "cis.consumer": 1501,
        "cis.service_connection": 1501,
        "oms.outage": 34,
        "wfm.work_order": 31,
        "cis.complaint": 61,
    },
    "demo": {
        "network_gis.area_boundary": 7,
        "network_gis.substation": 4,
        "network_gis.feeder": 16,
        "network_gis.transformer": 160,
        "network_gis.pole": 2401,
        "cis.consumer": 12001,
        "cis.service_connection": 12001,
        "oms.outage": 164,
        "wfm.work_order": 161,
        "cis.complaint": 301,
    },
    "expanded": {
        "network_gis.area_boundary": 7,
        "network_gis.substation": 4,
        "network_gis.feeder": 20,
        "network_gis.transformer": 300,
        "network_gis.pole": 13501,
        "cis.consumer": 12001,
        "cis.service_connection": 12001,
        "oms.outage": 300,
        "wfm.work_order": 300,
        "cis.complaint": 550,
    },
}


@pytest.mark.parametrize("scale_name", ["test", "demo", "expanded"])
def test_complete_seed_generation_is_consistent_without_postgres(
    scale_name,
    monkeypatch,
):
    fake_engine = FakeEngine(db_name="test_mock_db")
    monkeypatch.setattr(seeder, "sync_admin_engine", fake_engine)

    returned_counts = seeder.seed_database(
        scale_name=scale_name,
        force_reset=False,
        check_only=False,
        target_engine=fake_engine,
    )

    expected = EXPECTED_TABLE_COUNTS[scale_name]
    expected_sum = 3474 if scale_name == "test" else (27216 if scale_name == "demo" else 38984)
    assert sum(expected.values()) == expected_sum

    for table_name, expected_count in expected.items():
        assert len(fake_engine.rows[table_name]) == expected_count, table_name

    assert returned_counts == {
        table_name.rsplit(".", 1)[1]: count
        for table_name, count in expected.items()
    }
    assert len(fake_engine.transactions) == 1
    assert fake_engine.transactions[0].committed
    assert not fake_engine.transactions[0].rolled_back

    areas = _unique_index(
        fake_engine.rows["network_gis.area_boundary"], "area_id", "area_boundary"
    )
    substations = _unique_index(
        fake_engine.rows["network_gis.substation"], "substation_id", "substation"
    )
    feeders = _unique_index(
        fake_engine.rows["network_gis.feeder"], "feeder_id", "feeder"
    )
    transformers = _unique_index(
        fake_engine.rows["network_gis.transformer"], "transformer_id", "transformer"
    )
    poles = _unique_index(fake_engine.rows["network_gis.pole"], "pole_id", "pole")
    consumers = _unique_index(fake_engine.rows["cis.consumer"], "customer_id", "consumer")
    connections = _unique_index(
        fake_engine.rows["cis.service_connection"], "connection_id", "service_connection"
    )
    outages = _unique_index(fake_engine.rows["oms.outage"], "outage_id", "outage")
    work_orders = _unique_index(
        fake_engine.rows["wfm.work_order"], "work_order_id", "work_order"
    )
    complaints = _unique_index(
        fake_engine.rows["cis.complaint"], "complaint_id", "complaint"
    )

    # The parent-circle boundary must enclose every configured locality.
    circle = areas["AREA-VSP-CIRCLE"]
    for area in areas.values():
        assert circle["min_lat"] <= area["min_lat"]
        assert circle["max_lat"] >= area["max_lat"]
        assert circle["min_lon"] <= area["min_lon"]
        assert circle["max_lon"] >= area["max_lon"]

    # Substation -> feeder -> transformer hierarchy and division consistency.
    for substation in substations.values():
        area = areas[substation["area_id"]]
        assert circle["min_lat"] <= substation["latitude"] <= circle["max_lat"]
        assert circle["min_lon"] <= substation["longitude"] <= circle["max_lon"]
        assert substation["division_id"] == area["division_id"]
        seeder.validate_coordinate_in_area(
            substation["latitude"],
            substation["longitude"],
            area,
            substation["substation_id"],
        )

    for feeder in feeders.values():
        parent = substations[feeder["substation_id"]]
        assert feeder["division_id"] == parent["division_id"]

    for transformer in transformers.values():
        parent_feeder = feeders[transformer["feeder_id"]]
        parent_substation = substations[parent_feeder["substation_id"]]
        assert transformer["division_id"] == parent_feeder["division_id"]
        assert areas[transformer["area_id"]]["division_id"] == parent_substation["division_id"]
        if scale_name != "expanded":
            assert transformer["area_id"] == parent_substation["area_id"]

    # Pole -> transformer mapping and coordinate safety.
    unmapped_poles = [row for row in poles.values() if row["transformer_id"] is None]
    assert len(unmapped_poles) == 1
    assert unmapped_poles[0]["mapping_status"] == "UNRESOLVED_SURVEY"

    for pole in poles.values():
        assert circle["min_lat"] <= pole["latitude"] <= circle["max_lat"]
        assert circle["min_lon"] <= pole["longitude"] <= circle["max_lon"]
        if pole["transformer_id"] is not None:
            parent_transformer = transformers[pole["transformer_id"]]
            assert pole["division_id"] == parent_transformer["division_id"]
            pole_area = areas[parent_transformer["area_id"]]
            seeder.validate_coordinate_in_area(
                pole["latitude"], pole["longitude"], pole_area, pole["pole_id"]
            )

    # Consumer and service-connection 1:1 binding and division consistency.
    assert len(consumers) == len(connections)
    consumer_ids_from_connections = [
        row["customer_id"] for row in connections.values()
    ]
    assert len(consumer_ids_from_connections) == len(set(consumer_ids_from_connections))
    assert set(consumer_ids_from_connections) == set(consumers.keys())

    pending_connections = [
        row for row in connections.values() if row["pole_id"] is None
    ]
    assert len(pending_connections) == 1
    assert pending_connections[0]["connection_status"] == "PENDING_POLE_ALLOCATION"

    for connection in connections.values():
        consumer = consumers[connection["customer_id"]]
        assert connection["division_id"] == consumer["division_id"]
        if connection["pole_id"] is not None:
            parent_pole = poles[connection["pole_id"]]
            assert connection["division_id"] == parent_pole["division_id"]

    # Outage -> transformer/feeder and work-order relationships.
    for outage in outages.values():
        parent_transformer = transformers[outage["affected_transformer_id"]]
        assert outage["affected_feeder_id"] == parent_transformer["feeder_id"]
        assert outage["division_id"] == parent_transformer["division_id"]

    for work_order in work_orders.values():
        parent_outage = outages[work_order["outage_id"]]
        assert work_order["division_id"] == parent_outage["division_id"]

    # Complaint -> consumer/outage relationships and division consistency.
    for complaint in complaints.values():
        parent_consumer = consumers[complaint["customer_id"]]
        assert complaint["division_id"] == parent_consumer["division_id"]
        if complaint["related_outage_id"] is not None:
            parent_outage = outages[complaint["related_outage_id"]]
            assert complaint["division_id"] == parent_outage["division_id"]

    # Required edge-case records must be present in all supported scales.
    assert {
        "OUT-CONFLICT-01",
        "OUT-STALE-01",
        "OUT-ACTIVE-NOETA",
        "OUT-TEST-NOWORKORDER-01",
    }.issubset(outages)
    assert "WO-CONFLICT-01" in work_orders
    assert "CMP-TEST-DEL-01" in complaints


def test_expanded_profile_exact_division_allocations(monkeypatch):
    """Verify Option A division arithmetic, pole modeling, and event allocations."""
    fake_engine = FakeEngine(db_name="utility_ontology_expanded")
    monkeypatch.setattr(seeder, "sync_admin_engine", fake_engine)

    seeder.seed_database(
        scale_name="expanded",
        force_reset=False,
        check_only=False,
        target_engine=fake_engine,
    )

    poles = fake_engine.rows["network_gis.pole"]
    consumers = fake_engine.rows["cis.consumer"]
    connections = fake_engine.rows["cis.service_connection"]
    outages = fake_engine.rows["oms.outage"]
    work_orders = fake_engine.rows["wfm.work_order"]
    complaints = fake_engine.rows["cis.complaint"]

    # Division counts
    central_poles = [p for p in poles if p["division_id"] == "VISAKHAPATNAM-CENTRAL"]
    north_poles = [p for p in poles if p["division_id"] == "VISAKHAPATNAM-NORTH"]
    south_poles = [p for p in poles if p["division_id"] == "VISAKHAPATNAM-SOUTH"]
    assert len(central_poles) == 4001
    assert len(north_poles) == 4000
    assert len(south_poles) == 5500
    assert len(poles) == 13501

    central_consumers = [c for c in consumers if c["division_id"] == "VISAKHAPATNAM-CENTRAL"]
    north_consumers = [c for c in consumers if c["division_id"] == "VISAKHAPATNAM-NORTH"]
    south_consumers = [c for c in consumers if c["division_id"] == "VISAKHAPATNAM-SOUTH"]
    assert len(central_consumers) == 3601
    assert len(north_consumers) == 3600
    assert len(south_consumers) == 4800
    assert len(consumers) == 12001

    # Connections mapped to poles: exactly 2,700 tap-off poles carry connections
    connected_pole_ids = {c["pole_id"] for c in connections if c["pole_id"] is not None}
    assert len(connected_pole_ids) == 2700

    # In-line poles carry 0 connections: 13,500 base poles - 2,700 tap-off = 10,800 in-line
    mapped_poles_without_conn = [
        p for p in poles
        if p["pole_id"] not in connected_pole_ids and p["transformer_id"] is not None
    ]
    assert len(mapped_poles_without_conn) == 10800

    # Active vs Restored Outages
    active_outages = [o for o in outages if o["status"] == "ACTIVE"]
    restored_outages = [o for o in outages if o["status"] == "RESTORED"]
    assert len(active_outages) == 70
    assert len(restored_outages) == 230
    assert len(outages) == 300

    assert len(work_orders) == 300
    assert len(complaints) == 550


def test_fail_closed_guard_rejects_staging_database(monkeypatch):
    """Verify that the fail-closed guard strictly prevents writes to utility_ontology_staging."""
    fake_staging_engine = FakeEngine(db_name="utility_ontology_staging")
    monkeypatch.setattr(seeder, "sync_admin_engine", fake_staging_engine)

    with pytest.raises(RuntimeError, match="FAIL-CLOSED GUARD TRIGGERED"):
        seeder.seed_database(
            scale_name="expanded",
            target_engine=fake_staging_engine,
            allow_staging=False,
        )
