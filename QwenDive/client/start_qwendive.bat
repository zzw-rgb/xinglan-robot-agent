@echo off
setlocal
set "PYTHONUTF8=1"

REM Stop any previously running QwenDive instance cleanly
powershell -NoProfile -WindowStyle Hidden -Command "Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and $_.CommandLine -like '*qwendive_app.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1

REM Reads QWENDIVE_SERVER and QWENDIVE_TOKEN automatically from ..\.env or CLI args (`--server ... --token ...`)
where pythonw >nul 2>&1
if %ERRORLEVEL%==0 (
    start "" pythonw "%~dp0qwendive_app.py" %*
) else (
    start "" python "%~dp0qwendive_app.py" %*
)
