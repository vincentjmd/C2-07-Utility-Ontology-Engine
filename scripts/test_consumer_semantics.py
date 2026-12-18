import httpx

client = httpx.Client(base_url="http://127.0.0.1:8000")

res_login = client.post("/api/v1/auth/demo-session", json={"profile_id": "customer_service_agent"})
assert res_login.status_code == 200, f"Login failed: {res_login.status_code}"
token = res_login.json()["access_token"]
headers = {"Authorization": f"Bearer {token}"}

# 1. Total unfiltered
r_all = client.get("/api/v1/network/consumers?limit=5", headers=headers)
assert r_all.status_code == 200, f"Get consumers failed: {r_all.status_code}"
d_all = r_all.json()
print("All accounts total:", d_all["total"], "total_accounts:", d_all["total_accounts"], "connected:", d_all["connected_count"], "pending:", d_all["pending_count"])
assert d_all["total"] == 12001
assert d_all["total_accounts"] == 12001
assert d_all["connected_count"] == 12000
assert d_all["pending_count"] == 1

# 2. Filter: CONNECTED
r_conn = client.get("/api/v1/network/consumers?status=CONNECTED&limit=5", headers=headers)
assert r_conn.status_code == 200
d_conn = r_conn.json()
print("Connected filter count:", d_conn["total"])
assert d_conn["total"] == 12000, f"Expected 12000, got {d_conn['total']}"

# 3. Filter: PENDING_POLE_ALLOCATION
r_pend = client.get("/api/v1/network/consumers?status=PENDING_POLE_ALLOCATION", headers=headers)
assert r_pend.status_code == 200
d_pend = r_pend.json()
print("Pending filter count:", d_pend["total"])
assert d_pend["total"] == 1, f"Expected 1, got {d_pend['total']}"
pend_item = d_pend["items"][0]
print("Pending account details:", pend_item["customer_id"], "Connection:", pend_item["connection_status"], "Supply:", pend_item["supply_status"], "Pole:", pend_item["pole_id"])
assert pend_item["customer_id"] == "CONS-EDGE-PENDING-01"
assert pend_item["connection_status"] == "PENDING_POLE_ALLOCATION"
assert pend_item["supply_status"] == "NOT_ENERGIZED_NOT_APPLICABLE"
assert pend_item["pole_id"] is None

# 4. Filter: UPSTREAM_OUTAGE_DETECTED
r_out = client.get("/api/v1/network/consumers?supply_status=UPSTREAM_OUTAGE_DETECTED&limit=5", headers=headers)
assert r_out.status_code == 200
d_out = r_out.json()
print("Upstream outage filter count:", d_out["total"])
if d_out["items"]:
    item = d_out["items"][0]
    print("Sample outage consumer:", item["customer_id"], "Connection:", item["connection_status"], "Supply:", item["supply_status"], "Outage ID:", item["active_outage_id"])
    assert item["supply_status"] == "UPSTREAM_OUTAGE_DETECTED"
    assert item["connection_status"] == "CONNECTED"
    assert item["active_outage_id"] is not None

# 5. Filter: NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED
r_no_out = client.get("/api/v1/network/consumers?supply_status=NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED&limit=5", headers=headers)
assert r_no_out.status_code == 200
d_no_out = r_no_out.json()
print("No active outage filter count:", d_no_out["total"])
if d_no_out["items"]:
    item = d_no_out["items"][0]
    print("Sample normal consumer:", item["customer_id"], "Connection:", item["connection_status"], "Supply:", item["supply_status"])
    assert item["supply_status"] == "NO_ACTIVE_UPSTREAM_OUTAGE_DETECTED"
    assert item["connection_status"] == "CONNECTED"

print("ALL API SEMANTIC CHECKS PASSED!")
