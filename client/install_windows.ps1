# Installs the Jarvis desktop client and starts it automatically when you log in to Windows.
# Run in PowerShell from the client folder:  powershell -ExecutionPolicy Bypass -File .\install_windows.ps1
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here

if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
    throw "Python mangler. Installer Python 3.11+ fra python.org (kryss av 'Add to PATH')."
}

if (-not (Test-Path .venv)) { py -3 -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install --quiet --upgrade pip websockets psutil

if (-not (Test-Path .env)) {
    @"
JARVIS_URL=wss://DIN-APP.onrender.com
JARVIS_DEVICE_TOKEN=lim-inn-JARVIS_DEVICE_TOKEN-her
JARVIS_DEVICE_NAME=desktop
"@ | Set-Content -Encoding UTF8 .env
    Write-Host "Opprettet .env - fyll inn URL og token, og kjør skriptet igjen." -ForegroundColor Yellow
    notepad .env
    exit
}
if (-not (Test-Path apps.json)) { Copy-Item apps.example.json apps.json; Write-Host "Opprettet apps.json - tilpass stiene." -ForegroundColor Yellow }

# Only you (and SYSTEM/Administrators) may read the token file
icacls .env /inheritance:r /grant:r "$($env:USERNAME):(R,W)" "SYSTEM:(F)" "Administrators:(F)" | Out-Null

$pythonw = Join-Path $here ".venv\Scripts\pythonw.exe"
$script  = Join-Path $here "jarvis_client.py"
$action  = New-ScheduledTaskAction -Execute $pythonw -Argument "`"$script`"" -WorkingDirectory $here
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName "JARVIS Client" -Action $action -Trigger $trigger -Settings $settings `
    -Description "J.A.R.V.I.S. uplink" -Force | Out-Null
Start-ScheduledTask -TaskName "JARVIS Client"
Write-Host "JARVIS Client er installert og kjører. Logg: $here\jarvis_client.log" -ForegroundColor Green
