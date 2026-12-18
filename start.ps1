# ==============================================================================
# C2-07 Utility Ontology Engine - Unified Startup Script
# ==============================================================================
# This script starts PostgreSQL, FastAPI Backend, and Vite Frontend
# in dedicated terminal windows and opens your browser to the web app.
# ==============================================================================

$ProjectRoot = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
$PgBin = "$env:USERPROFILE\pgsql\bin\postgres.exe"
$PgData = "$env:USERPROFILE\pgsql\data"
if (-not (Test-Path $PgBin)) {
    $PgBin = "$ProjectRoot\pgsql\bin\postgres.exe"
    $PgData = "$ProjectRoot\pgsql\data"
}
if (-not (Test-Path $PgBin)) {
    $pfPg = Get-ChildItem "C:\Program Files\PostgreSQL" -Recurse -Filter "postgres.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($pfPg) {
        $PgBin = $pfPg.FullName
        $binDir = Split-Path (Split-Path $PgBin -Parent)
        $candData = Join-Path $binDir "data"
        if (Test-Path $candData) { $PgData = $candData }
    }
}
$VenvPython = "$ProjectRoot\.venv\Scripts\python.exe"
$VenvUvicorn = "$ProjectRoot\.venv\Scripts\uvicorn.exe"
$FrontendDir = "$ProjectRoot\frontend"

# Helper for non-blocking, accurate port connectivity checks
function Test-FastPort([string]$HostName = "127.0.0.1", [int]$Port, [int]$TimeoutMs = 500) {
    $tcp = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $tcp.BeginConnect($HostName, $Port, $null, $null)
        $wait = $iar.AsyncWaitHandle.WaitOne($TimeoutMs, $false)
        if ($wait) {
            try {
                $tcp.EndConnect($iar)
                $tcp.Close()
                return $true
            } catch {
                $tcp.Close()
                return $false
            }
        }
        $tcp.Close()
        return $false
    } catch {
        return $false
    }
}

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "  Starting C2-07 Utility Ontology Engine System...       " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

# ------------------------------------------------------------------------------
# 1. Start PostgreSQL (Port 5432)
# ------------------------------------------------------------------------------
$pgPortCheck = Test-FastPort -Port 5432
if ($pgPortCheck) {
    Write-Host "[1/3] PostgreSQL is already running on port 5432." -ForegroundColor Green
    $extMarker = Join-Path $ProjectRoot ".pg_external_service"
    Set-Content -Path $extMarker -Value "EXTERNAL" -Force
} else {
    Write-Host "[1/3] Starting PostgreSQL server..." -ForegroundColor Yellow
    # Check if a Windows service exists and attempt to start it
    $pgService = Get-Service -Name "postgresql*" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($pgService -and ($pgService.Status -ne 'Running')) {
        Write-Host "      Attempting to start PostgreSQL Windows Service ($($pgService.Name))..." -ForegroundColor Gray
        try {
            Start-Service $pgService.Name -ErrorAction SilentlyContinue
            Start-Sleep -Seconds 2
        } catch {}
    }

    if (Test-FastPort -Port 5432) {
        Write-Host "      PostgreSQL is now online on port 5432." -ForegroundColor Green
    } elseif ($PgBin -and (Test-Path $PgBin)) {
        # Clean up stale postmaster.pid lock files if process is dead
        $candidateDataDirs = @("$env:USERPROFILE\pgsql\data", "$ProjectRoot\pgsql\data", $PgData) | Select-Object -Unique
        foreach ($dataDir in $candidateDataDirs) {
            if ($dataDir -and (Test-Path $dataDir)) {
                $pidFile = "$dataDir\postmaster.pid"
                if (Test-Path $pidFile) {
                    $stalePid = (Get-Content $pidFile -First 1 -ErrorAction SilentlyContinue)
                    $procExists = $false
                    if ($stalePid -and ($stalePid.Trim() -match '^\d+$')) {
                        $pidInt = [int]$stalePid.Trim()
                        $proc = Get-Process -Id $pidInt -ErrorAction SilentlyContinue
                        if ($proc -and $proc.ProcessName -eq 'postgres') {
                            $procExists = $true
                        }
                    }
                    if (-not $procExists) {
                        Write-Host "      Cleaning stale postmaster.pid lock file in $dataDir..." -ForegroundColor Gray
                        Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
                    }
                }
            }
        }

        Start-Process -FilePath $PgBin -ArgumentList "-D `"$PgData`"" -WindowStyle Minimized
        $appMarker = Join-Path $ProjectRoot ".pg_started_by_app"
        Set-Content -Path $appMarker -Value "$PgData" -Force
        
        # Wait up to 15 seconds for PostgreSQL to accept connections
        $attempts = 0
        $pgStarted = $false
        while ($attempts -lt 15) {
            Start-Sleep -Seconds 1
            $attempts++
            if (Test-FastPort -Port 5432) {
                $pgStarted = $true
                break
            }
        }
        if ($pgStarted) {
            Write-Host "      PostgreSQL is now online on port 5432." -ForegroundColor Green
        } else {
            Write-Host "      ERROR: PostgreSQL failed to start on port 5432 within 15 seconds." -ForegroundColor Red
            Exit 1
        }
    } else {
        Write-Host "      ERROR: PostgreSQL is not running on port 5432, and postgres.exe was not found." -ForegroundColor Red
        Write-Host "      Please start the PostgreSQL service or configure the database before starting." -ForegroundColor Yellow
        Exit 1
    }
}

# ------------------------------------------------------------------------------
# 2. Start FastAPI Backend (Port 8000)
# ------------------------------------------------------------------------------
$backendCheck = Test-FastPort -Port 8000
if ($backendCheck) {
    Write-Host "[2/3] Backend API is already running on port 8000." -ForegroundColor Green
} else {
    Write-Host "[2/3] Starting FastAPI backend on http://127.0.0.1:8000..." -ForegroundColor Yellow
    Start-Process powershell.exe -WorkingDirectory $ProjectRoot -ArgumentList "-NoExit", "-ExecutionPolicy", "Bypass", "-Command", "& '$VenvUvicorn' backend.app.main:app --host 127.0.0.1 --port 8000 --reload" -WindowStyle Normal
    
    # Wait up to 15 seconds for backend to start
    $attempts = 0
    $backendStarted = $false
    while ($attempts -lt 15) {
        Start-Sleep -Seconds 1
        $attempts++
        if (Test-FastPort -Port 8000) {
            $backendStarted = $true
            break
        }
    }
    if ($backendStarted) {
        Write-Host "      FastAPI backend is now online on port 8000." -ForegroundColor Green
    } else {
        Write-Host "      ERROR: FastAPI backend failed to start on port 8000 within 10 seconds." -ForegroundColor Red
        Exit 1
    }
}

# ------------------------------------------------------------------------------
# 3. Start React Vite Frontend (Port 5173)
# ------------------------------------------------------------------------------
$frontendCheck = Test-FastPort -Port 5173
if ($frontendCheck) {
    Write-Host "[3/3] Frontend is already running on port 5173." -ForegroundColor Green
} else {
    Write-Host "[3/3] Starting Vite frontend dev server on http://127.0.0.1:5173..." -ForegroundColor Yellow

    # Ensure stale or ReadOnly Vite pre-bundling cache on Windows is cleared before launch
    $viteCacheDir = Join-Path $FrontendDir "node_modules\.vite"
    if (Test-Path $viteCacheDir) {
        try {
            $dirItem = Get-Item -LiteralPath $viteCacheDir -Force -ErrorAction SilentlyContinue
            if ($dirItem -and ($dirItem.Attributes -band [System.IO.FileAttributes]::ReadOnly)) {
                $dirItem.Attributes = $dirItem.Attributes -band -bnot [System.IO.FileAttributes]::ReadOnly
            }
            Get-ChildItem -Path $viteCacheDir -Recurse -Force -ErrorAction SilentlyContinue | ForEach-Object {
                if ($_.Attributes -band [System.IO.FileAttributes]::ReadOnly) {
                    $_.Attributes = $_.Attributes -band -bnot [System.IO.FileAttributes]::ReadOnly
                }
            }
            $viteDeps = Join-Path $viteCacheDir "deps"
            if (Test-Path $viteDeps) {
                Remove-Item -Recurse -Force $viteDeps -ErrorAction SilentlyContinue
            }
        } catch { }
    }

    Start-Process powershell.exe -WorkingDirectory $FrontendDir -ArgumentList "-NoExit", "-ExecutionPolicy", "Bypass", "-Command", "npm run dev -- --host 127.0.0.1 --port 5173" -WindowStyle Normal
    
    # Wait up to 20 seconds for frontend to start
    $attempts = 0
    $frontendStarted = $false
    while ($attempts -lt 20) {
        Start-Sleep -Seconds 1
        $attempts++
        if (Test-FastPort -Port 5173) {
            $frontendStarted = $true
            break
        }
    }
    if ($frontendStarted) {
        Write-Host "      Vite frontend is now online on port 5173." -ForegroundColor Green
    } else {
        Write-Host "      ERROR: Vite frontend failed to start on port 5173 within 20 seconds." -ForegroundColor Red
        Write-Host "      Check the popup PowerShell window for any npm or Vite error messages." -ForegroundColor Yellow
        Exit 1
    }
}

Write-Host ""
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "  System Successfully Launched!                          " -ForegroundColor Green
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "  Web Application (Frontend) : http://127.0.0.1:5173" -ForegroundColor White
Write-Host "  Backend API / Health       : http://127.0.0.1:8000/health" -ForegroundColor White
Write-Host "  Interactive OpenAPI Docs   : http://127.0.0.1:8000/docs" -ForegroundColor White
Write-Host "  PostgreSQL Database        : 127.0.0.1:5432 (postgres)" -ForegroundColor White
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "To shut down all services, run .\stop.ps1" -ForegroundColor Gray
Write-Host ""

# Automatically open the browser
Start-Process "http://127.0.0.1:5173"
