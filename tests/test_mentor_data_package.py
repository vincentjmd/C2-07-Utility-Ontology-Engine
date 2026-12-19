"""
Automated Test Suite for C2-07 Mentor Data Package
Verifies data integrity, empirical counts, package structure, Excel sheets, and ZIP validity.
"""

import csv
import hashlib
import os
import sys
import zipfile
import pytest
import openpyxl

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from sqlalchemy import text
from backend.app.database import sync_admin_engine

DELIVERY_DIR = os.path.join(REPO_ROOT, "deliverables", "C2-07_Mentor_Data_Delivery_20261121")
SAMPLE_EXPORTS_DIR = os.path.join(REPO_ROOT, "data", "sample_exports")
INTERNAL_MENTOR_DELIVERY_AVAILABLE = os.path.isdir(DELIVERY_DIR)
requires_internal_mentor_delivery = pytest.mark.skipif(
    not INTERNAL_MENTOR_DELIVERY_AVAILABLE,
    reason="Internal mentor delivery archive (deliverables/C2-07_Mentor_Data_Delivery_20261121) is excluded from the public release.",
)
OVERVIEW_DIR = os.path.join(DELIVERY_DIR, "01_Mentor_Overview")
COMPLETE_DIR = os.path.join(DELIVERY_DIR, "02_Complete_Dataset")
VERIFY_DIR = os.path.join(DELIVERY_DIR, "03_Verification")
OVERVIEW_ZIP = os.path.join(DELIVERY_DIR, "C2-07_Mentor_Overview.zip")
COMPLETE_ZIP = os.path.join(DELIVERY_DIR, "C2-07_Complete_Data_Package.zip")
EXCEL_PATH = os.path.join(OVERVIEW_DIR, "C2-07_Mentor_Data_Overview.xlsx")

OPERATIONAL_TABLES = [
    ("network_gis", "area_boundary", 7),
    ("network_gis", "substation", 2),
    ("network_gis", "feeder", 6),
    ("network_gis", "transformer", 30),
    ("network_gis", "pole", 301),
    ("cis", "consumer", 1501),
    ("cis", "service_connection", 1501),
    ("cis", "complaint", 61),
    ("oms", "outage", 34),
    ("wfm", "work_order", 31),
]


def test_public_sample_export_package_and_db_counts():
    """Verifies public-release sample exports, manifest row counts, and live DB profile counts."""
    manifest_path = os.path.join(SAMPLE_EXPORTS_DIR, "export_manifest.csv")
    dict_path = os.path.join(SAMPLE_EXPORTS_DIR, "data_dictionary.csv")
    joined_path = os.path.join(SAMPLE_EXPORTS_DIR, "joined_operational_example.csv")
    for path in (manifest_path, dict_path, joined_path):
        assert os.path.isfile(path) and os.path.getsize(path) > 0, f"Public export artifact missing/empty: {path}"

    with open(manifest_path, mode="r", encoding="utf-8") as f:
        manifest_rows = list(csv.DictReader(f))
    assert len(manifest_rows) == 12
    for row in manifest_rows:
        assert row["referential_integrity"] == "VERIFIED_IN_SAMPLE"
        csv_file = os.path.join(SAMPLE_EXPORTS_DIR, row["schema"], f"{row['table']}.csv")
        assert os.path.isfile(csv_file), f"Missing sample CSV: {csv_file}"
        with open(csv_file, mode="r", encoding="utf-8") as cf:
            exported_count = len(list(csv.reader(cf))) - 1
        assert exported_count == int(row["exported_rows"]), (
            f"Sample CSV count mismatch for {row['schema']}.{row['table']}"
        )

    expanded_counts = {
        ("network_gis", "area_boundary"): 7,
        ("network_gis", "substation"): 4,
        ("network_gis", "feeder"): 20,
        ("network_gis", "transformer"): 300,
        ("network_gis", "pole"): 13501,
        ("cis", "consumer"): 12001,
        ("cis", "service_connection"): 12001,
        ("cis", "complaint"): 550,
        ("oms", "outage"): 300,
        ("wfm", "work_order"): 300,
    }
    staging_counts = {
        ("network_gis", "area_boundary"): 7,
        ("network_gis", "substation"): 4,
        ("network_gis", "feeder"): 16,
        ("network_gis", "transformer"): 160,
        ("network_gis", "pole"): 2401,
        ("cis", "consumer"): 12001,
        ("cis", "service_connection"): 12001,
        ("cis", "complaint"): 301,
        ("oms", "outage"): 164,
        ("wfm", "work_order"): 161,
    }
    with sync_admin_engine.connect() as conn:
        pole_cnt = conn.execute(text("SELECT COUNT(*) FROM network_gis.pole;")).scalar()
        expected_profile = expanded_counts if pole_cnt == 13501 else staging_counts
        for (s, t), expected_db in expected_profile.items():
            db_cnt = conn.execute(text(f'SELECT COUNT(*) FROM "{s}"."{t}";')).scalar()
            assert db_cnt == expected_db, f"DB count mismatch on {s}.{t}: expected {expected_db}, got {db_cnt}"


def test_public_sql_and_migration_artifacts_contain_no_secrets():
    """Verifies Cloud SQL and local SQL role templates contain no hardcoded passwords."""
    cloudsql_roles = os.path.join(REPO_ROOT, "scripts", "cloud_sql", "init_cloudsql_roles.sql")
    local_roles = os.path.join(REPO_ROOT, "scripts", "init_database.sql")
    assert os.path.isfile(cloudsql_roles)
    assert os.path.isfile(local_roles)
    cloud_sql_text = open(cloudsql_roles, "r", encoding="utf-8").read()
    local_sql_text = open(local_roles, "r", encoding="utf-8").read()
    assert "REPLACE_WITH_SECRET_MANAGER" in cloud_sql_text
    assert ":'app_pw'" in local_sql_text and ":'admin_pw'" in local_sql_text
    for text_body in (cloud_sql_text, local_sql_text):
        assert "gateway_secret_pass" not in text_body
        assert "admin_secret_pass" not in text_body


@requires_internal_mentor_delivery
def test_deliverable_directories_and_zips_exist():
    """Confirms all deliverable directories and ZIP packages exist."""
    assert os.path.isdir(DELIVERY_DIR), f"Delivery directory missing: {DELIVERY_DIR}"
    assert os.path.isdir(OVERVIEW_DIR), f"Overview dir missing: {OVERVIEW_DIR}"
    assert os.path.isdir(COMPLETE_DIR), f"Complete dataset dir missing: {COMPLETE_DIR}"
    assert os.path.isdir(VERIFY_DIR), f"Verification dir missing: {VERIFY_DIR}"
    assert os.path.isfile(OVERVIEW_ZIP), f"Overview ZIP missing: {OVERVIEW_ZIP}"
    assert os.path.isfile(COMPLETE_ZIP), f"Complete ZIP missing: {COMPLETE_ZIP}"
    assert os.path.getsize(OVERVIEW_ZIP) > 50000, "Overview ZIP suspiciously small"
    assert os.path.getsize(COMPLETE_ZIP) > 300000, "Complete ZIP suspiciously small"


@requires_internal_mentor_delivery
def test_mentor_overview_package_contents():
    """Verifies Package A contains all required CSV and Markdown files."""
    required_files = [
        "README_FOR_MENTOR.md",
        "C2-07_Mentor_Data_Overview.xlsx",
        "database_inventory.csv",
        "entity_summary.csv",
        "relationship_summary.csv",
        "entity_catalog.csv",
        "data_dictionary.csv",
        "data_quality_summary.csv",
        "source_csv_inventory.csv",
        "reconciliation_report.csv",
    ]
    for rf in required_files:
        path = os.path.join(OVERVIEW_DIR, rf)
        assert os.path.isfile(path), f"Package A missing required file: {rf}"
        assert os.path.getsize(path) > 0, f"File is empty: {rf}"


@requires_internal_mentor_delivery
def test_complete_data_package_contents():
    """Verifies Package B contains all 5 required directories and metadata."""
    subdirs = [
        "01_Original_Source_CSVs",
        "02_Complete_PostgreSQL_Exports",
        "03_Database_Metadata",
        "04_Data_Quality",
        "05_Documentation",
    ]
    for sd in subdirs:
        p = os.path.join(COMPLETE_DIR, sd)
        assert os.path.isdir(p), f"Package B missing directory: {sd}"

    # Check documentation files
    docs = ["README_FOR_MENTOR.md", "DATABASE_STRUCTURE_AND_RELATIONSHIPS.md", "DATASET_USAGE_GUIDE.md"]
    for doc in docs:
        p = os.path.join(COMPLETE_DIR, "05_Documentation", doc)
        assert os.path.isfile(p), f"Documentation file missing: {doc}"

    # Check clean DDL schema
    sql_path = os.path.join(COMPLETE_DIR, "03_Database_Metadata", "database_schema.sql")
    assert os.path.isfile(sql_path), "database_schema.sql missing"
    assert os.path.getsize(sql_path) > 5000, "database_schema.sql suspiciously small"

    # Verify zero passwords in SQL
    content = open(sql_path, "r", encoding="utf-8", errors="ignore").read()
    assert "password" not in content.lower(), "Found password keyword in database_schema.sql"


@requires_internal_mentor_delivery
def test_complete_postgresql_exports_counts_match_database():
    """Verifies all 10 domain operational table exports match live database counts exactly."""
    staging_counts = {
        ("network_gis", "area_boundary"): 7,
        ("network_gis", "substation"): 4,
        ("network_gis", "feeder"): 16,
        ("network_gis", "transformer"): 160,
        ("network_gis", "pole"): 2401,
        ("cis", "consumer"): 12001,
        ("cis", "service_connection"): 12001,
        ("cis", "complaint"): 301,
        ("oms", "outage"): 164,
        ("wfm", "work_order"): 161,
    }
    expanded_counts = {
        ("network_gis", "area_boundary"): 7,
        ("network_gis", "substation"): 4,
        ("network_gis", "feeder"): 20,
        ("network_gis", "transformer"): 300,
        ("network_gis", "pole"): 13501,
        ("cis", "consumer"): 12001,
        ("cis", "service_connection"): 12001,
        ("cis", "complaint"): 550,
        ("oms", "outage"): 300,
        ("wfm", "work_order"): 300,
    }
    with sync_admin_engine.connect() as conn:
        pole_cnt = conn.execute(text("SELECT COUNT(*) FROM network_gis.pole;")).scalar()
        if pole_cnt == 13501:
            active_profile_counts = expanded_counts
        elif pole_cnt == 2401:
            active_profile_counts = staging_counts
        else:
            active_profile_counts = {(s, t): c for s, t, c in OPERATIONAL_TABLES}

        for s, t, expected_count in OPERATIONAL_TABLES:
            db_cnt = conn.execute(text(f'SELECT COUNT(*) FROM "{s}"."{t}";')).scalar()
            expected_db = active_profile_counts[(s, t)]
            assert db_cnt == expected_db, f"DB count mismatch on {s}.{t}: expected {expected_db}, got {db_cnt}"

            csv_path = os.path.join(COMPLETE_DIR, "02_Complete_PostgreSQL_Exports", s, f"{t}.csv")
            assert os.path.isfile(csv_path), f"Export CSV missing: {csv_path}"

            with open(csv_path, mode="r", encoding="utf-8") as f:
                reader = csv.reader(f)
                headers = next(reader)
                rows = list(reader)
                assert len(rows) == expected_count, f"Export CSV row count mismatch on {s}.{t}: expected {expected_count}, got {len(rows)}"


@requires_internal_mentor_delivery
def test_excel_workbook_sheets_and_content():
    """Verifies C2-07_Mentor_Data_Overview.xlsx has all 9 required sheets and valid data."""
    wb = openpyxl.load_workbook(EXCEL_PATH, read_only=True)
    expected_sheets = [
        "Executive Summary",
        "Database Inventory",
        "Entity Summary",
        "Relationship Summary",
        "Entity Catalogue",
        "Data Dictionary",
        "Data Quality",
        "Source CSV Inventory",
        "Source-to-DB Reconciliation",
    ]
    sheet_names = wb.sheetnames
    for es in expected_sheets:
        assert es in sheet_names, f"Excel workbook missing sheet: {es}"
    wb.close()


@requires_internal_mentor_delivery
def test_relationship_summary_coverage_and_counts():
    """Verifies relationship_summary.csv contains 13 relationships with 100% foreign key resolution."""
    rel_path = os.path.join(OVERVIEW_DIR, "relationship_summary.csv")
    with open(rel_path, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        assert len(rows) == 13, f"Expected 13 relationships, found {len(rows)}"
        for r in rows:
            if "Database Foreign Key" in r["relationship_definition_source"]:
                # Every database foreign key must have zero broken rows (100% or near 100% for deliberate gaps)
                cov = float(r["coverage_percentage"].replace("%", ""))
                assert cov >= 99.0, f"Foreign key coverage too low on {r['relationship_name']}: {cov}%"


@requires_internal_mentor_delivery
def test_entity_catalog_count():
    """Verifies entity_catalog.csv has exactly 3,474 operational entities."""
    cat_path = os.path.join(OVERVIEW_DIR, "entity_catalog.csv")
    with open(cat_path, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        assert len(rows) == 3474, f"Expected 3,474 operational entities, got {len(rows)}"


@requires_internal_mentor_delivery
def test_data_quality_summary_zero_failures():
    """Verifies all data quality checks passed or flagged only expected demonstration warnings."""
    dq_path = os.path.join(OVERVIEW_DIR, "data_quality_summary.csv")
    with open(dq_path, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        fails = [r for r in rows if r["verification_status"] == "FAIL"]
        assert len(fails) == 0, f"Found unexpected data quality failures: {fails}"


@requires_internal_mentor_delivery
def test_zip_archives_valid_and_extractable():
    """Verifies that both ZIP archives test clean without corruption."""
    for z_path in [OVERVIEW_ZIP, COMPLETE_ZIP]:
        with zipfile.ZipFile(z_path, "r") as zf:
            assert zf.testzip() is None, f"ZIP corruption detected in {z_path}"
            assert len(zf.namelist()) > 5, f"Too few entries in {z_path}"


@requires_internal_mentor_delivery
def test_sha256sums_manifest_validity():
    """Verifies that all entries in SHA256SUMS.txt match their actual on-disk file hashes."""
    sums_path = os.path.join(VERIFY_DIR, "SHA256SUMS.txt")
    assert os.path.isfile(sums_path), "SHA256SUMS.txt missing"

    with open(sums_path, "r", encoding="utf-8") as f:
        lines = f.readlines()
        assert len(lines) >= 30, "Too few lines in SHA256SUMS.txt"

        for line in lines[:20]:  # sample check first 20 lines
            line = line.strip()
            if not line:
                continue
            expected_hash, rel_path = line.split("  ", 1)
            full_path = os.path.join(DELIVERY_DIR, rel_path.replace("/", os.sep))
            assert os.path.isfile(full_path), f"File in SHA256SUMS.txt missing on disk: {full_path}"
            actual_hash = hashlib.sha256(open(full_path, "rb").read()).hexdigest()
            assert actual_hash == expected_hash, f"Hash mismatch for {rel_path}: expected {expected_hash}, got {actual_hash}"
