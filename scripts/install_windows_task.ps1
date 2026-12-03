<#
.SYNOPSIS
    Registra la tarea programada 'GestorGastos_AvisoMensual' en Windows.

.DESCRIPTION
    Programa la ejecución de `scripts/monthly_reminder_task.ps1` los días
    1, 3 y 7 de cada mes a las 09:00, con:
    - StartWhenAvailable activado (si el PC estaba apagado a las 09:00, la lanza
      en cuanto se encienda).
    - Ejecución permitida con batería (portátiles).
    - Ventana oculta para no molestar mientras trabajas.
#>

$ErrorActionPreference = "Stop"

$TaskName = "GestorGastos_AvisoMensual"
$ProjectDir = Split-Path -Parent $PSScriptRoot
$ScriptPath = Join-Path $ProjectDir "scripts\monthly_reminder_task.ps1"

if (-not (Test-Path $ScriptPath)) {
    throw "No se encontró el script: $ScriptPath"
}

# Usamos schtasks + XML o ScheduledTasks cmdlets; con XML definimos exactamente
# los días 1, 3 y 7 de todos los meses del año en un único trigger mensual nativo.
$currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name

$taskXml = @"
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Enciende PostgreSQL en local, comprueba si faltan los movimientos bancarios del mes anterior, envía correo de aviso solo si faltan y vuelve a apagarlo. Se ejecuta los días 1, 3 y 7 a las 09:00.</Description>
    <Author>$currentUser</Author>
  </RegistrationInfo>
  <Triggers>
    <CalendarTrigger>
      <StartBoundary>2026-01-01T09:00:00</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByMonth>
        <DaysOfMonth>
          <Day>1</Day>
          <Day>3</Day>
          <Day>7</Day>
        </DaysOfMonth>
        <Months>
          <January /><February /><March /><April /><May /><June />
          <July /><August /><September /><October /><November /><December />
        </Months>
      </ScheduleByMonth>
    </CalendarTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>$currentUser</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT10M</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>powershell.exe</Command>
      <Arguments>-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "$ScriptPath"</Arguments>
      <WorkingDirectory>$ProjectDir</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"@

Register-ScheduledTask -TaskName $TaskName -Xml $taskXml -Force | Out-Null
Write-Host "Tarea programada '$TaskName' registrada correctamente (días 1, 3 y 7 a las 09:00)."
Get-ScheduledTask -TaskName $TaskName | Select-Object TaskName, State
