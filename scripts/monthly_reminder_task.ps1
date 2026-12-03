<#
.SYNOPSIS
    Comprueba el recordatorio mensual de carga de CSV, arranca solo lo necesario
    en Docker, envía el correo si faltan datos del mes anterior y apaga lo que
    haya encendido al terminar.

.DESCRIPTION
    Pensado para ejecutarse automáticamente desde el Programador de tareas de
    Windows los días 1, 3 y 7 de cada mes a las 09:00 (con StartWhenAvailable
    activado por si el PC estaba apagado).
#>

$ErrorActionPreference = "Continue"

$ProjectDir = Split-Path -Parent $PSScriptRoot
$LogDir = Join-Path $ProjectDir "backups"
$LogFile = Join-Path $LogDir "reminder_task.log"

if (-not (Test-Path $LogDir)) {
    New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
}

function Write-Log {
    param([string]$Message)
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Add-Content -Path $LogFile -Value "[$ts] $Message" -Encoding UTF8
}

Set-Location $ProjectDir
Write-Log "=== Inicio de tarea programada: aviso mensual ==="

# 1. Comprobamos si Docker ya estaba encendido; si no, arrancamos Docker Desktop
$dockerWasRunning = $false
docker info *> $null
if ($LASTEXITCODE -eq 0) {
    $dockerWasRunning = $true
    Write-Log "Docker ya estaba activo."
} else {
    $dockerExe = "C:\Program Files\Docker\Docker\Docker Desktop.exe"
    if (Test-Path $dockerExe) {
        Write-Log "Arrancando Docker Desktop..."
        Start-Process -FilePath $dockerExe -WindowStyle Minimized
    } else {
        Write-Log "ERROR: No se encontró Docker Desktop en '$dockerExe'."
        exit 1
    }

    # Esperamos hasta 120 segundos a que el motor de Docker responda
    $ready = $false
    for ($i = 0; $i -lt 24; $i++) {
        Start-Sleep -Seconds 5
        docker info *> $null
        if ($LASTEXITCODE -eq 0) {
            $ready = $true
            break
        }
    }
    if (-not $ready) {
        Write-Log "ERROR: Docker no respondió tras 120 segundos."
        exit 1
    }
    Write-Log "Docker listo."
}

# 2. Comprobamos si PostgreSQL ya estaba corriendo para saber si debemos apagarlo al final
$dbRunningBefore = (docker ps --filter "name=gastos_postgres" --filter "status=running" --format "{{.Names}}")
$startedDbHere = $false

if (-not $dbRunningBefore) {
    Write-Log "Encendiendo contenedor de PostgreSQL (db)..."
    docker compose up -d db *>> $LogFile
    $startedDbHere = $true

    # Esperamos a que PostgreSQL acepte conexiones
    for ($i = 0; $i -lt 20; $i++) {
        docker compose exec -T db pg_isready -U gastos_user -d gastos_db *> $null
        if ($LASTEXITCODE -eq 0) {
            break
        }
        Start-Sleep -Seconds 3
    }
}

# 3. Ejecutamos la comprobación condicional: solo manda correo si faltan datos del mes anterior
Write-Log "Comprobando si faltan movimientos del mes anterior..."
$venvPython = Join-Path $ProjectDir ".venv\Scripts\python.exe"

if (Test-Path $venvPython) {
    $output = & $venvPython -m src.notify.cli --check-reminder 2>&1
    $exitCode = $LASTEXITCODE
} else {
    $output = docker compose run --rm --no-deps --entrypoint python dagster -m src.notify.cli --check-reminder 2>&1
    $exitCode = $LASTEXITCODE
}

Write-Log "Resultado (exit=$exitCode): $output"

# 4. Apagamos lo que hayamos encendido para dejar el PC ligero
if ($startedDbHere) {
    Write-Log "Deteniendo contenedor de PostgreSQL (db)..."
    docker compose stop db *>> $LogFile
}

if (-not $dockerWasRunning) {
    Write-Log "Cerrando Docker Desktop (lo habíamos arrancado solo para esta tarea)..."
    Get-Process "Docker Desktop" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
}

Write-Log "=== Fin de tarea programada ==="
exit $exitCode
