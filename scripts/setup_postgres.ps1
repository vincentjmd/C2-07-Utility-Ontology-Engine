# PowerShell helper script to start the local portable PostgreSQL 16 server
$RootDir = Split-Path -Parent $PSScriptRoot
$PgBin = "$RootDir\pgsql\bin"
$PgData = "$RootDir\pgsql\data"

if (-not (Test-Path "$PgBin\postgres.exe")) {
    $PgBin = "$env:USERPROFILE\pgsql\bin"
    $PgData = "$env:USERPROFILE\pgsql\data"
}

if (-not (Test-Path "$PgBin\postgres.exe")) {
    Write-Host "PostgreSQL binaries not found at $PgBin"
    exit 1
}

$running = Get-Process postgres -ErrorAction SilentlyContinue
if ($running) {
    Write-Host "PostgreSQL is already running (PID: $($running[0].Id))"
} else {
    Write-Host "Starting PostgreSQL 16..."
    Start-Process "$PgBin\postgres.exe" -ArgumentList "-D `"$PgData`"" -WindowStyle Hidden
    Start-Sleep -Seconds 2
    Write-Host "PostgreSQL 16 started on 127.0.0.1:5432"
}
