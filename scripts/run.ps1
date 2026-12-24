# Starts the API (port 8020) and the dashboard (port 8501). Close the two windows to stop.
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

Start-Process powershell -ArgumentList '-NoExit', '-Command', "Set-Location '$root'; uv run uvicorn ecosystem.api.main:app --host 127.0.0.1 --port 8020"
Start-Sleep -Seconds 3
Start-Process powershell -ArgumentList '-NoExit', '-Command', "Set-Location '$root'; uv run streamlit run src/ecosystem/dashboard/app.py --server.port 8501"

Write-Host 'API:        http://127.0.0.1:8020/docs'
Write-Host 'Dashboard:  http://127.0.0.1:8501'
