import os
import sys
import psycopg2

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from backend.app.config import settings

db_url = os.getenv("DATABASE_URL") or settings.DATABASE_URL
sync_url = db_url.replace("postgresql+asyncpg://", "postgresql://", 1).replace("postgresql+psycopg2://", "postgresql://", 1)
conn = psycopg2.connect(sync_url)
cur = conn.cursor()

# Check sample consumer join with service_connection, pole, transformer, area
cur.execute("""
    SELECT 
        c.customer_id,
        c.division_id,
        c.account_status,
        c.consumer_category,
        c.sanctioned_load_kw,
        sc.connection_id,
        sc.pole_id,
        sc.meter_number,
        sc.connection_status,
        sc.phase_type,
        p.transformer_id,
        t.feeder_id,
        t.area_id
    FROM cis.consumer c
    LEFT JOIN cis.service_connection sc ON c.customer_id = sc.customer_id AND c.division_id = sc.division_id
    LEFT JOIN network_gis.pole p ON sc.pole_id = p.pole_id AND sc.division_id = p.division_id
    LEFT JOIN network_gis.transformer t ON p.transformer_id = t.transformer_id AND p.division_id = t.division_id
    LIMIT 5;
""")
print('\nSample joined rows:')
for row in cur.fetchall():
    print(row)

# Check the pending connection
cur.execute("""
    SELECT c.customer_id, c.division_id, c.account_status, c.billing_address, sc.connection_id, sc.pole_id, sc.connection_status
    FROM cis.consumer c
    JOIN cis.service_connection sc ON c.customer_id = sc.customer_id
    WHERE sc.pole_id IS NULL OR sc.connection_status != 'ENERGIZED';
""")
print('\nPending / unassigned connection:', cur.fetchall())

# Check distinct divisions and localities
cur.execute("""
    SELECT c.division_id, COALESCE(t.area_id, 'UNASSIGNED') as area_id, count(*)
    FROM cis.consumer c
    LEFT JOIN cis.service_connection sc ON c.customer_id = sc.customer_id
    LEFT JOIN network_gis.pole p ON sc.pole_id = p.pole_id
    LEFT JOIN network_gis.transformer t ON p.transformer_id = t.transformer_id
    GROUP BY c.division_id, t.area_id
    ORDER BY c.division_id, t.area_id
""")
print('\nDistribution by division and area:')
for row in cur.fetchall():
    print(row)

# Check complaints table
cur.execute("""
    SELECT column_name, data_type 
    FROM information_schema.columns 
    WHERE table_schema = 'cis' AND table_name = 'complaint'
    ORDER BY ordinal_position
""")
print('\nComplaint columns:', cur.fetchall())

cur.execute("""
    SELECT complaint_id, customer_id, division_id, category, description, status, registered_at, resolved_at 
    FROM cis.complaint 
    LIMIT 3
""")
print('\nSample complaints:')
for row in cur.fetchall():
    print(row)

cur.execute("SELECT count(*) FROM cis.complaint")
print('Total complaints in cis.complaint:', cur.fetchone()[0])

conn.close()
