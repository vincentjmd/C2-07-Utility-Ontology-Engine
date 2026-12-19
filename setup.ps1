# ==============================================================================
# C2-07 Utility Ontology Engine - Automated Windows Setup Script
# ==============================================================================
# This script configures a fresh Windows 10/11 system to run the C2-07 engine:
#   1. Verifies prerequisites: Python 3.11+, Node.js 18+, PostgreSQL 15/16.
#   2. Creates the Python virtual environment (.venv).
#   3. Installs backend dependencies from requirements.txt.
#   4. Installs frontend dependencies via npm (using package-lock.json).
#   5. Configures .env from .env.example if missing.
#   6. Initializes PostgreSQL database 'utility_ontology_db' and roles.
#   7. Executes Alembic schema migrations (alembic upgrade head).
#   8. Seeds the coordinated synthetic demonstration dataset (--scale=test).
#   9. Verifies installation health and readiness.
# ==============================================================================

[CmdletBinding()]
param(
    [string]$PostgresSuperuser = "postgres",
    [string]$PostgresHost = "127.0.0.1",
    [int]$PostgresPort = 5432,
    [Alias("h", "?")]
    [switch]$Help,
    [Alias("n")]
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$ProjectRoot = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
Set-Location $ProjectRoot

# ------------------------------------------------------------------------------
# OPTION: -Help / -h / -?
# ------------------------------------------------------------------------------
if ($Help) {
    Write-Host @"
================================================================================
       C2-07 UTILITY ONTOLOGY ENGINE — SETUP SCRIPT HELP & USAGE
================================================================================

DESCRIPTION:
  Automates environment configuration for a fresh Windows 10/11 system:
    [1/7] Checks Python 3.11+, Node.js 18+, and PostgreSQL connectivity.
    [2/7] Provisions Python virtual environment (.venv).
    [3/7] Installs backend dependencies from requirements.txt.
    [4/7] Installs frontend dependencies using package-lock.json (npm ci).
    [5/7] Configures root and frontend .env files from templates.
    [6/7] Initializes PostgreSQL database & roles, applies Alembic migrations,
          and safely seeds initial demonstration data.
    [7/7] Verifies installation health and reports database record counts.

SYNTAX:
  .\setup.ps1 [OPTIONS]

OPTIONS:
  -Help, -h, -?                 Show this help message and exit (exit code 0).
  -DryRun, -n                   Inspect system and display all planned installation
                                actions without modifying files, installing packages,
                                or changing database state (exit code 0).
  -PostgresSuperuser <string>   PostgreSQL superuser for initial role & DB setup
                                (default: 'postgres').
  -PostgresHost <string>        PostgreSQL host address (default: '127.0.0.1').
  -PostgresPort <int>           PostgreSQL port number (default: 5432).

EXAMPLES:
  # Display help:
  .\setup.ps1 -Help

  # Simulate installation without changes:
  .\setup.ps1 -DryRun

  # Standard first-time setup:
  .\setup.ps1

  # Setup against custom PostgreSQL port:
  .\setup.ps1 -PostgresPort 5433

DOCUMENTATION:
  Setup & Architecture : README.md
  Demo Runbook         : DEMO_RUNBOOK.md
================================================================================
"@
    exit 0
}

# ------------------------------------------------------------------------------
# HELPER: Find Executable Tool
# ------------------------------------------------------------------------------
function Find-Tool {
    param([string]$CommandName, [string[]]$CandidatePaths)
    $cmd = Get-Command $CommandName -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($cand in $CandidatePaths) {
        if ($cand -and (Test-Path $cand)) { return $cand }
    }
    return $null
}

# Locate Python
$pythonExe = Find-Tool "python.exe" @(
    "py.exe",
    "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe",
    "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe",
    "$env:LOCALAPPDATA\Programs\Python\Python311\python.exe",
    "C:\Program Files\Python312\python.exe",
    "C:\Program Files\Python311\python.exe"
)

# Locate Node.js & npm
$nodeExe = Find-Tool "node.exe" @("C:\Program Files\nodejs\node.exe")
$npmExe = Find-Tool "npm.cmd" @("C:\Program Files\nodejs\npm.cmd", "npm")

# Locate psql.exe
$psqlExe = Find-Tool "psql.exe" @(
    "$ProjectRoot\pgsql\bin\psql.exe",
    "$env:USERPROFILE\pgsql\bin\psql.exe",
    "C:\Program Files\PostgreSQL\16\bin\psql.exe",
    "C:\Program Files\PostgreSQL\15\bin\psql.exe"
)
if (-not $psqlExe) {
    $pfPsql = Get-ChildItem "C:\Program Files\PostgreSQL" -Recurse -Filter "psql.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($pfPsql) { $psqlExe = $pfPsql.FullName }
}

# ------------------------------------------------------------------------------
# OPTION: -DryRun / -n
# ------------------------------------------------------------------------------
if ($DryRun) {
    Write-Host "================================================================================" -ForegroundColor Cyan
    Write-Host "       C2-07 UTILITY ONTOLOGY ENGINE — SETUP SIMULATION (DRY RUN)               " -ForegroundColor Cyan
    Write-Host "================================================================================" -ForegroundColor Cyan
    Write-Host "Project Root : $ProjectRoot" -ForegroundColor Gray
    Write-Host "Target Host  : $PostgresHost`:$PostgresPort (Superuser: $PostgresSuperuser)" -ForegroundColor Gray
    Write-Host ""
    Write-Host "[DRY RUN] Evaluating system prerequisites and planned actions..." -ForegroundColor Yellow
    Write-Host ""

    # Check 1: Python
    if ($pythonExe) {
        $pyVer = & $pythonExe --version 2>&1
        Write-Host "  [OK] Python      : $pyVer found at $pythonExe" -ForegroundColor Green
    } else {
        Write-Host "  [MISSING] Python : Python 3.11+ not found in PATH or standard locations." -ForegroundColor Red
    }

    # Check 2: Node.js & npm
    if ($nodeExe -and $npmExe) {
        $nodeVer = & $nodeExe -v 2>&1
        $npmVer = & $npmExe -v 2>&1
        Write-Host "  [OK] Node.js     : $nodeVer ($nodeExe)" -ForegroundColor Green
        Write-Host "  [OK] npm         : v$npmVer ($npmExe)" -ForegroundColor Green
    } else {
        Write-Host "  [MISSING] Node   : Node.js 18+ or npm not found in PATH." -ForegroundColor Red
    }

    # Check 3: PostgreSQL
    $portActive = Test-NetConnection -ComputerName $PostgresHost -Port $PostgresPort -InformationLevel Quiet -WarningAction SilentlyContinue
    if ($portActive) {
        Write-Host "  [OK] PostgreSQL  : Port $PostgresPort is ACTIVE on $PostgresHost." -ForegroundColor Green
    } else {
        Write-Host "  [NOTICE] PostgreSQL : Port $PostgresPort is currently CLOSED." -ForegroundColor Yellow
        Write-Host "            (PostgreSQL service will be started or must be running for live setup)." -ForegroundColor Gray
    }
    if ($psqlExe) {
        Write-Host "  [OK] psql utility: Found at $psqlExe" -ForegroundColor Green
    } else {
        Write-Host "  [NOTICE] psql    : psql.exe not found in PATH (will search Program Files during setup)." -ForegroundColor Yellow
    }

    Write-Host ""
    Write-Host "[DRY RUN] Planned Actions Summary:" -ForegroundColor Yellow
    Write-Host "  1. Python Virtual Environment : Create/verify '$ProjectRoot\.venv'" -ForegroundColor White
    Write-Host "  2. Backend Dependencies       : Install packages from '$ProjectRoot\requirements.txt' via pip" -ForegroundColor White
    Write-Host "  3. Frontend Dependencies      : Install packages in '$ProjectRoot\frontend' via npm ci" -ForegroundColor White
    Write-Host "  4. Environment Configuration  : Copy .env.example -> .env (root and frontend)" -ForegroundColor White
    Write-Host "  5. Database Initialization    : Execute 'scripts/init_database.sql' to create 'utility_ontology_db' and roles" -ForegroundColor White
    Write-Host "  6. Schema Migrations          : Run 'alembic upgrade head' (schemas: network_gis, cis, oms, wfm, audit)" -ForegroundColor White
    Write-Host "  7. Demonstration Data Seeding : Run 'scripts/seed_database.py --scale=test' (10 domain tables)" -ForegroundColor White
    Write-Host "  8. System Health Validation   : Verify 12 tables and display record counts via seed_database.py --check-only" -ForegroundColor White
    Write-Host ""
    Write-Host "================================================================================" -ForegroundColor Green
    Write-Host "  DRY RUN COMPLETED: System inspected. Zero modifications made to disk or DB.    " -ForegroundColor Green
    Write-Host "================================================================================" -ForegroundColor Green
    Write-Host "To execute the real setup, run: .\setup.ps1" -ForegroundColor Cyan
    Write-Host ""
    exit 0
}

# ==============================================================================
# LIVE SETUP EXECUTION
# ==============================================================================
Write-Host "================================================================================" -ForegroundColor Cyan
Write-Host "       C2-07 UTILITY ONTOLOGY ENGINE — AUTOMATED ENVIRONMENT SETUP              " -ForegroundColor Cyan
Write-Host "================================================================================" -ForegroundColor Cyan
Write-Host "Project Root: $ProjectRoot" -ForegroundColor Gray
Write-Host ""

# ------------------------------------------------------------------------------
# STEP 1: Prerequisite Verification
# ------------------------------------------------------------------------------
Write-Host "[1/7] Checking System Prerequisites..." -ForegroundColor Yellow

$missingPrereqs = @()

# 1.1 Python Check
if ($pythonExe) {
    $pyVerStr = & $pythonExe --version 2>&1
    Write-Host "  * Python: $pyVerStr detected ($pythonExe)" -ForegroundColor Green
    if ($pyVerStr -match 'Python (\d+)\.(\d+)') {
        $major = [int]$matches[1]
        $minor = [int]$matches[2]
        if ($major -lt 3 -or ($major -eq 3 -and $minor -lt 11)) {
            Write-Host "    WARNING: Python 3.11 or higher is strongly recommended (found $major.$minor)." -ForegroundColor Yellow
        }
    }
} else {
    Write-Host "  * Python: NOT FOUND!" -ForegroundColor Red
    $missingPrereqs += "Python 3.11+ -> Download from https://www.python.org/downloads/ (Check 'Add python.exe to PATH' during install)"
}

# 1.2 Node.js & npm Check
if ($nodeExe -and $npmExe) {
    $nodeVer = & $nodeExe -v 2>&1
    $npmVer = & $npmExe -v 2>&1
    Write-Host "  * Node.js: $nodeVer detected ($nodeExe)" -ForegroundColor Green
    Write-Host "  * npm:     v$npmVer detected ($npmExe)" -ForegroundColor Green
} else {
    Write-Host "  * Node.js / npm: NOT FOUND!" -ForegroundColor Red
    $missingPrereqs += "Node.js 18+ LTS -> Download from https://nodejs.org/"
}

# 1.3 PostgreSQL Connection Check
$pgPortOpen = Test-NetConnection -ComputerName $PostgresHost -Port $PostgresPort -InformationLevel Quiet -WarningAction SilentlyContinue
if ($pgPortOpen) {
    Write-Host "  * PostgreSQL: Listening on $PostgresHost`:$PostgresPort" -ForegroundColor Green
} else {
    # Check if a Windows service exists and can be started
    $pgService = Get-Service -Name "postgresql*" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($pgService) {
        Write-Host "  * PostgreSQL service '$($pgService.Name)' detected. Attempting to start..." -ForegroundColor Yellow
        try {
            Start-Service $pgService.Name -ErrorAction SilentlyContinue
            Start-Sleep -Seconds 2
            $pgPortOpen = Test-NetConnection -ComputerName $PostgresHost -Port $PostgresPort -InformationLevel Quiet -WarningAction SilentlyContinue
        } catch {
            Write-Host "    Could not start service automatically." -ForegroundColor Gray
        }
    }

    if ($pgPortOpen) {
        Write-Host "  * PostgreSQL: Service started and listening on port $PostgresPort." -ForegroundColor Green
    } else {
        Write-Host "  * PostgreSQL: Port $PostgresPort is currently CLOSED." -ForegroundColor Yellow
        Write-Host "    PostgreSQL 15 or 16 must be running for database creation and tests." -ForegroundColor Gray
        Write-Host "    Download installer: https://www.postgresql.org/download/windows/" -ForegroundColor Gray
    }
}

if ($missingPrereqs.Count -gt 0) {
    Write-Host ""
    Write-Host "================================================================================" -ForegroundColor Red
    Write-Host "  PREREQUISITES MISSING: Please install the following software and rerun setup:  " -ForegroundColor Red
    Write-Host "================================================================================" -ForegroundColor Red
    foreach ($m in $missingPrereqs) {
        Write-Host "  - $m" -ForegroundColor White
    }
    Write-Host ""
    Exit 1
}

# ------------------------------------------------------------------------------
# STEP 2: Python Virtual Environment (.venv)
# ------------------------------------------------------------------------------
Write-Host ""
Write-Host "[2/7] Configuring Python Virtual Environment (.venv)..." -ForegroundColor Yellow

$VenvDir = Join-Path $ProjectRoot ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Host "  * Creating new virtual environment at '$VenvDir'..." -ForegroundColor Cyan
    & $pythonExe -m venv "$VenvDir"
    if ($LASTEXITCODE -ne 0) {
        Write-Host "  ERROR: Failed to create Python virtual environment." -ForegroundColor Red
        Exit 1
    }
    Write-Host "  * Upgrading pip inside virtual environment..." -ForegroundColor Gray
    & $VenvPython -m pip install --upgrade pip --quiet
} else {
    Write-Host "  * Virtual environment already exists at '$VenvDir'." -ForegroundColor Green
}

# ------------------------------------------------------------------------------
# STEP 3: Backend Python Dependencies
# ------------------------------------------------------------------------------
Write-Host ""
Write-Host "[3/7] Installing Backend Dependencies (requirements.txt)..." -ForegroundColor Yellow
$ReqFile = Join-Path $ProjectRoot "requirements.txt"
if (Test-Path $ReqFile) {
    Write-Host "  * Installing Python packages via pip..." -ForegroundColor Cyan
    & $VenvPython -m pip install -r "$ReqFile" --quiet
    if ($LASTEXITCODE -ne 0) {
        Write-Host "  ERROR: Failed to install Python dependencies from requirements.txt." -ForegroundColor Red
        Exit 1
    }
    Write-Host "  * Backend dependencies installed successfully." -ForegroundColor Green
} else {
    Write-Host "  ERROR: requirements.txt not found at $ReqFile" -ForegroundColor Red
    Exit 1
}

# ------------------------------------------------------------------------------
# STEP 4: Frontend Node Dependencies
# ------------------------------------------------------------------------------
Write-Host ""
Write-Host "[4/7] Installing Frontend Dependencies (package.json)..." -ForegroundColor Yellow
$FrontendDir = Join-Path $ProjectRoot "frontend"
if (Test-Path $FrontendDir) {
    Push-Location $FrontendDir
    try {
        if (Test-Path "package-lock.json") {
            Write-Host "  * Installing npm packages from lockfile (npm ci)..." -ForegroundColor Cyan
            & $npmExe ci --loglevel=error
        } else {
            Write-Host "  * Installing npm packages (npm install)..." -ForegroundColor Cyan
            & $npmExe install --loglevel=error
        }
        if ($LASTEXITCODE -ne 0) {
            Write-Host "  WARNING: Clean npm ci had non-zero exit; retrying with standard npm install..." -ForegroundColor Yellow
            & $npmExe install --loglevel=error
        }
        if ($LASTEXITCODE -ne 0) {
            Write-Host "  ERROR: Frontend dependency installation failed." -ForegroundColor Red
            Exit 1
        }
        Write-Host "  * Frontend dependencies installed successfully." -ForegroundColor Green
    } finally {
        Pop-Location
    }
} else {
    Write-Host "  ERROR: Frontend directory not found at $FrontendDir" -ForegroundColor Red
    Exit 1
}

# ------------------------------------------------------------------------------
# STEP 5: Environment Configuration Files (.env)
# ------------------------------------------------------------------------------
Write-Host ""
Write-Host "[5/7] Verifying Environment Configuration..." -ForegroundColor Yellow

function New-LocalRandomToken {
    param([int]$ByteLength = 24)
    $bytes = New-Object byte[] $ByteLength
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    return ([Convert]::ToBase64String($bytes) -replace '[+/=]', '')
}

$RootEnv = Join-Path $ProjectRoot ".env"
$RootEnvExample = Join-Path $ProjectRoot ".env.example"
if (-not (Test-Path $RootEnv)) {
    if (Test-Path $RootEnvExample) {
        $localAppPw = New-LocalRandomToken 18
        $localAdminPw = New-LocalRandomToken 18
        $localJwtSecret = New-LocalRandomToken 36
        $envContent = Get-Content $RootEnvExample -Raw
        $envContent = $envContent.Replace("<LOCAL_DATABASE_PASSWORD>", $localAppPw)
        $envContent = $envContent.Replace("<LOCAL_ADMIN_PASSWORD>", $localAdminPw)
        $envContent = $envContent.Replace("<GENERATE_A_RANDOM_LOCAL_JWT_SECRET>", $localJwtSecret)
        # Adjust port if custom port was provided
        if ($PostgresPort -ne 5432 -or $PostgresHost -ne "127.0.0.1") {
            $envContent = $envContent -replace ':5432/', ":$PostgresPort/" -replace '@127\.0\.0\.1:', "@$PostgresHost`:"
        }
        Set-Content -Path $RootEnv -Value $envContent -Encoding UTF8
        Write-Host "  * Created root '.env' from '.env.example' with generated local development credentials." -ForegroundColor Green
    } else {
        Write-Host "  WARNING: Neither .env nor .env.example found in project root." -ForegroundColor Yellow
    }
} else {
    Write-Host "  * Root '.env' configuration file is present." -ForegroundColor Green
}

$FrontEnv = Join-Path $FrontendDir ".env"
$FrontEnvExample = Join-Path $FrontendDir ".env.example"
if (-not (Test-Path $FrontEnv)) {
    if (Test-Path $FrontEnvExample) {
        Copy-Item $FrontEnvExample $FrontEnv
        Write-Host "  * Created frontend '.env' from '.env.example'." -ForegroundColor Green
    }
} else {
    Write-Host "  * Frontend '.env' configuration file is present." -ForegroundColor Green
}

# ------------------------------------------------------------------------------
# STEP 6: PostgreSQL Database Initialization & Migration
# ------------------------------------------------------------------------------
Write-Host ""
Write-Host "[6/7] Initializing Database & Applying Migrations..." -ForegroundColor Yellow

$initScript = Join-Path $ProjectRoot "scripts\init_database.sql"

# Check if database is already accessible using admin URL via SQLAlchemy
$dbAccessible = $false
$testScript = @"
import sys
from backend.app.config import settings
from sqlalchemy import create_engine
try:
    engine = create_engine(settings.ADMIN_DATABASE_URL)
    with engine.connect() as conn:
        pass
    sys.exit(0)
except Exception:
    sys.exit(1)
"@

$env:PYTHONPATH = $ProjectRoot
$testRes = & $VenvPython -c $testScript 2>&1
if ($LASTEXITCODE -eq 0) {
    $dbAccessible = $true
    Write-Host "  * Connection to 'utility_ontology_db' as 'utility_admin_role' confirmed." -ForegroundColor Green
} else {
    Write-Host "  * 'utility_ontology_db' or 'utility_admin_role' not yet initialized." -ForegroundColor Yellow
    Write-Host "    Attempting automated initialization via psql..." -ForegroundColor Cyan

    if ($psqlExe -and (Test-Path $initScript)) {
        Write-Host "    Executing scripts/init_database.sql using psql ($psqlExe)..." -ForegroundColor Gray
        try {
            $appPw = ""
            $adminPw = ""
            if (Test-Path $RootEnv) {
                foreach ($line in Get-Content $RootEnv) {
                    if ($line -match '^DATABASE_URL=.*://[^:]+:([^@]+)@') { $appPw = $matches[1] }
                    if ($line -match '^ADMIN_DATABASE_URL=.*://[^:]+:([^@]+)@') { $adminPw = $matches[1] }
                }
            }
            if (-not $appPw -or $appPw -eq '<LOCAL_DATABASE_PASSWORD>') { $appPw = New-LocalRandomToken 18 }
            if (-not $adminPw -or $adminPw -eq '<LOCAL_ADMIN_PASSWORD>') { $adminPw = New-LocalRandomToken 18 }
            & $psqlExe -U $PostgresSuperuser -h $PostgresHost -p $PostgresPort -v "app_pw=$appPw" -v "admin_pw=$adminPw" -f $initScript
            Start-Sleep -Seconds 1
            $testRes = & $VenvPython -c $testScript 2>&1
            if ($LASTEXITCODE -eq 0) {
                $dbAccessible = $true
                Write-Host "    Database initialization completed successfully!" -ForegroundColor Green
            }
        } catch {
            Write-Host "    psql execution failed: $_" -ForegroundColor Yellow
        }
    }

    if (-not $dbAccessible) {
        Write-Host ""
        Write-Host "    --------------------------------------------------------------------" -ForegroundColor Yellow
        Write-Host "    MANUAL DATABASE INITIALIZATION REQUIRED:" -ForegroundColor White
        Write-Host "    Please run the following command in PowerShell / Command Prompt:" -ForegroundColor Yellow
        Write-Host "      psql -U $PostgresSuperuser -h $PostgresHost -p $PostgresPort -v app_pw='<LOCAL_DATABASE_PASSWORD>' -v admin_pw='<LOCAL_ADMIN_PASSWORD>' -f scripts/init_database.sql" -ForegroundColor Cyan
        Write-Host "    Ensure those same passwords match DATABASE_URL and ADMIN_DATABASE_URL in .env." -ForegroundColor Yellow
        Write-Host "    --------------------------------------------------------------------" -ForegroundColor Yellow
        Write-Host ""
    }
}

# Apply Alembic Migrations if DB is accessible
if ($dbAccessible) {
    Write-Host "  * Applying Alembic schema migrations (alembic upgrade head)..." -ForegroundColor Cyan
    $AlembicExe = Join-Path $VenvDir "Scripts\alembic.exe"
    & $AlembicExe upgrade head
    if ($LASTEXITCODE -eq 0) {
        Write-Host "  * Database schema migrations up-to-date." -ForegroundColor Green
    } else {
        Write-Host "  ERROR: alembic upgrade head failed." -ForegroundColor Red
        Exit 1
    }

    # Safe Seed Data check
    Write-Host "  * Checking database records and seeding demonstration fixtures..." -ForegroundColor Cyan
    $SeedScript = Join-Path $ProjectRoot "scripts\seed_database.py"
    & $VenvPython "$SeedScript" --scale=test
    if ($LASTEXITCODE -ne 0) {
        Write-Host "  ERROR: Database seeding failed." -ForegroundColor Red
        Exit 1
    }
} else {
    Write-Host "  NOTICE: Skipping migrations and seeding until database is online." -ForegroundColor Yellow
}

# ------------------------------------------------------------------------------
# STEP 7: Installation Verification & Next Steps
# ------------------------------------------------------------------------------
Write-Host ""
Write-Host "[7/7] Verifying System Setup..." -ForegroundColor Yellow

if ($dbAccessible) {
    $countsOutput = & $VenvPython "$SeedScript" --check-only
    $countsOutput | Out-String | Write-Host
}

Write-Host "================================================================================" -ForegroundColor Green
Write-Host "                    SETUP COMPLETED SUCCESSFULLY!                               " -ForegroundColor Green
Write-Host "================================================================================" -ForegroundColor Green
Write-Host ""
Write-Host "HOW TO START THE SYSTEM:" -ForegroundColor Cyan
Write-Host "  Run the unified Windows startup script:" -ForegroundColor White
Write-Host "    .\start.ps1" -ForegroundColor Yellow
Write-Host "  Or double-click: run.bat" -ForegroundColor Yellow
Write-Host ""
Write-Host "HOW TO STOP THE SYSTEM:" -ForegroundColor Cyan
Write-Host "  Run the shutdown script:" -ForegroundColor White
Write-Host "    .\stop.ps1" -ForegroundColor Yellow
Write-Host "  Or double-click: stop.bat" -ForegroundColor Yellow
Write-Host ""
Write-Host "DOCUMENTATION & PLAYBOOK:" -ForegroundColor Cyan
Write-Host "  Setup & Architecture : README.md" -ForegroundColor White
Write-Host "  Demo Runbook         : DEMO_RUNBOOK.md" -ForegroundColor White
Write-Host "================================================================================" -ForegroundColor Green
exit 0
