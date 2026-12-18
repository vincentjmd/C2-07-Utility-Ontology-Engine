# ==============================================================================
# C2-07 Utility Ontology Engine - Unified Shutdown Script
# ==============================================================================
# Gracefully stops Frontend (Port 5173), FastAPI Backend (Port 8000),
# and any application-owned PostgreSQL instance.
# ==============================================================================

Write-Host "==========================================================" -ForegroundColor Yellow
Write-Host "  Stopping C2-07 Utility Ontology Engine Services...     " -ForegroundColor Yellow
Write-Host "==========================================================" -ForegroundColor Yellow

$ProjectRoot = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
$extMarker = Join-Path $ProjectRoot ".pg_external_service"
$appStartedMarker = Join-Path $ProjectRoot ".pg_started_by_app"
$candidateDataDirs = @("$env:USERPROFILE\pgsql\data", "$ProjectRoot\pgsql\data") | Select-Object -Unique

# ------------------------------------------------------------------------------
# 1. Stop Frontend on Port 5173
# ------------------------------------------------------------------------------
$viteConn = Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue
if ($viteConn) {
    Write-Host "[1/3] Stopping Frontend dev server (Port 5173)..." -ForegroundColor Yellow
    foreach ($conn in $viteConn) {
        $vPid = $conn.OwningProcess
        $curr = $vPid
        $topVitePid = $curr
        while ($curr) {
            $p = Get-CimInstance Win32_Process -Filter "ProcessId = $curr" -ErrorAction SilentlyContinue
            if ($p -and $p.ParentProcessId) {
                $parent = Get-Process -Id $p.ParentProcessId -ErrorAction SilentlyContinue
                if ($parent -and ($parent.ProcessName -match 'node|npm|cmd')) {
                    $topVitePid = $parent.Id
                    $curr = $parent.Id
                    continue
                }
            }
            break
        }
        & taskkill.exe /F /T /PID $topVitePid 2>$null | Out-Null
    }
    Get-NetTCPConnection -LocalPort 5173 -ErrorAction SilentlyContinue | ForEach-Object {
        if ($_.OwningProcess -gt 0) {
            Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue
        }
    }
    Start-Sleep -Seconds 1
    Write-Host "      Frontend stopped." -ForegroundColor Green
} else {
    Write-Host "[1/3] Frontend is not running." -ForegroundColor Gray
}

# ------------------------------------------------------------------------------
# 2. Stop FastAPI Backend on Port 8000
# ------------------------------------------------------------------------------
$backendConn = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
if ($backendConn) {
    Write-Host "[2/3] Stopping FastAPI Backend (Port 8000)..." -ForegroundColor Yellow
    foreach ($conn in $backendConn) {
        $bPid = $conn.OwningProcess
        $curr = $bPid
        $topBackendPid = $curr
        while ($curr) {
            $p = Get-CimInstance Win32_Process -Filter "ProcessId = $curr" -ErrorAction SilentlyContinue
            if ($p -and $p.ParentProcessId) {
                $parent = Get-Process -Id $p.ParentProcessId -ErrorAction SilentlyContinue
                if ($parent -and ($parent.ProcessName -match 'python|uvicorn')) {
                    $topBackendPid = $parent.Id
                    $curr = $parent.Id
                    continue
                }
            }
            break
        }
        & taskkill.exe /F /T /PID $topBackendPid 2>$null | Out-Null
    }
    Get-NetTCPConnection -LocalPort 8000 -ErrorAction SilentlyContinue | ForEach-Object {
        if ($_.OwningProcess -gt 0) {
            Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue
        }
    }
    Start-Sleep -Seconds 1
    Write-Host "      Backend stopped." -ForegroundColor Green
} else {
    Write-Host "[2/3] Backend is not running." -ForegroundColor Gray
}

# ------------------------------------------------------------------------------
# 3. Stop PostgreSQL (Safe & Scoped Shutdown)
# ------------------------------------------------------------------------------
$pgService = Get-Service -Name "postgresql*" -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'Running' } | Select-Object -First 1
$isIndependent = $false

if ($pgService) {
    Write-Host "[3/3] PostgreSQL is running as Windows Service '$($pgService.Name)' — preserving service." -ForegroundColor Cyan
    $isIndependent = $true
} elseif (Test-Path $extMarker) {
    Write-Host "[3/3] PostgreSQL was running prior to application launch — preserving external instance." -ForegroundColor Cyan
    $isIndependent = $true
    Remove-Item $extMarker -Force -ErrorAction SilentlyContinue
} else {
    # Discover only postgres master processes that took -D with an application candidate directory
    $allPgProcs = Get-CimInstance Win32_Process -Filter "Name = 'postgres.exe'" -ErrorAction SilentlyContinue
    $appOwnedMasterProcs = @()

    foreach ($proc in $allPgProcs) {
        $cmd = $proc.CommandLine
        if ($cmd -and ($cmd -like "*-D*")) {
            foreach ($dir in $candidateDataDirs) {
                $normDir = $dir.TrimEnd('\', '/')
                $altNormDir = $normDir.Replace('\', '/')
                if ($cmd -like "*$normDir*" -or $cmd -like "*$altNormDir*") {
                    $appOwnedMasterProcs += $proc
                    break
                }
            }
        }
    }

    if ($appOwnedMasterProcs.Count -gt 0) {
        Write-Host "[3/3] Stopping application-owned PostgreSQL instance..." -ForegroundColor Yellow

        # Try clean shutdown via pg_ctl first
        $pgCtl = "$env:USERPROFILE\pgsql\bin\pg_ctl.exe"
        if (-not (Test-Path $pgCtl)) { $pgCtl = "$ProjectRoot\pgsql\bin\pg_ctl.exe" }
        $gracefulStopped = $false

        if ($pgCtl -and (Test-Path $pgCtl)) {
            foreach ($dir in $candidateDataDirs) {
                if (Test-Path "$dir\postmaster.pid") {
                    try {
                        & $pgCtl stop -D "$dir" -m fast -s 2>$null
                        $gracefulStopped = $true
                    } catch {}
                }
            }
        }

        # If pg_ctl was unavailable or process remains, terminate only the specific app-owned process tree
        if (-not $gracefulStopped) {
            foreach ($mp in $appOwnedMasterProcs) {
                & taskkill.exe /F /T /PID $mp.ProcessId 2>$null | Out-Null
            }
        }

        Start-Sleep -Seconds 1
        Write-Host "      Application-owned PostgreSQL stopped." -ForegroundColor Green
    } else {
        $pgPortInUse = Test-NetConnection -ComputerName 127.0.0.1 -Port 5432 -InformationLevel Quiet -WarningAction SilentlyContinue
        if ($pgPortInUse) {
            Write-Host "[3/3] PostgreSQL on port 5432 is not owned by this application — preserving independent instance." -ForegroundColor Cyan
            $isIndependent = $true
        } else {
            Write-Host "[3/3] PostgreSQL is not running." -ForegroundColor Gray
        }
    }
}

if (Test-Path $appStartedMarker) {
    Remove-Item $appStartedMarker -Force -ErrorAction SilentlyContinue
}

# Clean lock files ONLY for application data directories if the process is confirmed dead
foreach ($dataDir in $candidateDataDirs) {
    if (Test-Path $dataDir) {
        $pidFile = "$dataDir\postmaster.pid"
        if (Test-Path $pidFile) {
            $stalePid = (Get-Content $pidFile -First 1 -ErrorAction SilentlyContinue)
            if ($stalePid -and ($stalePid.Trim() -match '^\d+$')) {
                $pidInt = [int]$stalePid.Trim()
                $proc = Get-Process -Id $pidInt -ErrorAction SilentlyContinue
                if (-not $proc) {
                    Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
                }
            }
        }
    }
}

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

Write-Host ""
Write-Host "Verifying port release status..." -ForegroundColor Gray
Start-Sleep -Seconds 1
$p5173 = Test-FastPort -Port 5173
$p8000 = Test-FastPort -Port 8000
$p5432 = Test-FastPort -Port 5432

Write-Host ("  Port 5173 (Frontend) : " + $(if (-not $p5173) { "RELEASED" } else { "STILL IN USE" })) -ForegroundColor $(if (-not $p5173) { "Green" } else { "Red" })
Write-Host ("  Port 8000 (Backend)  : " + $(if (-not $p8000) { "RELEASED" } else { "STILL IN USE" })) -ForegroundColor $(if (-not $p8000) { "Green" } else { "Red" })

if (-not $p5432) {
    Write-Host "  Port 5432 (Postgres) : RELEASED" -ForegroundColor Green
} elseif ($isIndependent) {
    Write-Host "  Port 5432 (Postgres) : ACTIVE (Independent Service Preserved)" -ForegroundColor Cyan
} else {
    Write-Host "  Port 5432 (Postgres) : STILL IN USE" -ForegroundColor Red
}

Write-Host "==========================================================" -ForegroundColor Green
Write-Host "  Services stopped successfully.                         " -ForegroundColor Green
Write-Host "==========================================================" -ForegroundColor Green
