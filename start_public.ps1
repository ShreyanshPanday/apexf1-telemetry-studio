# Start ApexF1 Telemetry Studio locally and expose a public HTTPS URL via Cloudflare Tunnel
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$server = Start-Process -FilePath ".\.venv\Scripts\python.exe" -ArgumentList "run.py" -PassThru -NoNewWindow
Write-Host "Started ApexF1 server (PID $($server.Id)) on http://127.0.0.1:8000"

try {
    .\tools\cloudflared.exe tunnel --url http://127.0.0.1:8000 --no-autoupdate
} finally {
    Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue
}
