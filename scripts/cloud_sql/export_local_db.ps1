<#
.SYNOPSIS
Non-destructive export of the local persistent C2-07 PostgreSQL 16 database
('utility_ontology_expanded') for Cloud SQL migration.
Never runs force-reset or seed_database.py.
#>
param(
    [string]$DbHost = "127.0.0.1",
    [int]$DbPort = 5432,
    [string]$DbName = "utility_ontology_expanded",
    [string]$DbUser = "postgres",
    [string]$OutputDir = "$PSScriptRoot\..\..\.pg_backups"
)

$ErrorActionPreference = "Stop"

$PgDump = Join-Path (Resolve-Path "$PSScriptRoot\..\..").Path "pgsql\bin\pg_dump.exe"
if (-not (Test-Path $PgDump)) {
    $PgDump = "$env:USERPROFILE\pgsql\bin\pg_dump.exe"
}
if (-not (Test-Path $PgDump)) {
    throw "pg_dump.exe not found. Ensure PostgreSQL 16 binaries are installed."
}

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
$Timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$PlainSql = Join-Path $OutputDir "${DbName}_${Timestamp}_cloudsql.sql"
$CustomDump = Join-Path $OutputDir "${DbName}_${Timestamp}_cloudsql.dump"

Write-Host "Exporting read-only snapshot from '$DbName' (schemas: network_gis, cis, oms, wfm, audit, public.alembic_version)..."

# Plain SQL (--no-owner --no-acl --clean=false) is directly compatible with `gcloud sql import sql`
& $PgDump `
    -h $DbHost -p $DbPort -U $DbUser -d $DbName `
    --no-owner --no-acl `
    --schema=network_gis --schema=cis --schema=oms --schema=wfm --schema=audit --schema=public `
    --file=$PlainSql
if ($LASTEXITCODE -ne 0) { throw "pg_dump SQL export failed." }

# Custom archive for fast pg_restore over Cloud SQL Auth Proxy
& $PgDump `
    -h $DbHost -p $DbPort -U $DbUser -d $DbName `
    --format=custom --no-owner --no-acl `
    --schema=network_gis --schema=cis --schema=oms --schema=wfm --schema=audit --schema=public `
    --file=$CustomDump
if ($LASTEXITCODE -ne 0) { throw "pg_dump custom archive export failed." }

Write-Host "Created Cloud SQL migration artifacts:"
Write-Host "  SQL dump : $PlainSql"
Write-Host "  Custom   : $CustomDump"
Write-Host "Next after Cloud SQL Auth Proxy starts: pg_restore --no-owner --no-acl -d utility_ontology_expanded $CustomDump"
Write-Host "Then run scripts/cloud_sql/init_cloudsql_roles.sql to configure least-privilege gateway_app_role."
