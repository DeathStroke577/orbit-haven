@echo off
setlocal
title Orbit Haven Agent v2 - Install
color 0B
echo ============================================================
echo   ORBIT HAVEN AGENT v2 - one-time install
echo   This lets your phone control this laptop through the
echo   isometric house web app. Delete operations stay locked.
echo ============================================================
cd /d "%~dp0"

set "SYS_PY="
for %%P in ("python" "py -3" "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" "%LOCALAPPDATA%\Programs\Python\Python311\python.exe") do (
    if not defined SYS_PY (
        %%~P -c "import sys; assert sys.version_info >= (3, 10)" >nul 2>nul
        if not errorlevel 1 set "SYS_PY=%%~P"
    )
)
if not defined SYS_PY (
    echo [!] Python 3.12 not found. Installing via winget...
    winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
    echo [!] Close this window and double-click Install_Haven_Agent.bat again.
    pause
    exit /b 1
)

echo [1/3] Creating private environment...
if not exist ".venv\Scripts\python.exe" %SYS_PY% -m venv .venv
call ".venv\Scripts\activate.bat"

echo [2/3] Installing Pillow (live screen) and qrcode (scan-to-pair)...
python -m pip install --upgrade pip --quiet
python -m pip install --upgrade Pillow qrcode --quiet

echo [3/3] Verifying agent...
python -m py_compile haven_agent.py
if errorlevel 1 (
    echo [!] Agent failed verification. Please send a screenshot of this window.
    pause
    exit /b 1
)

echo.
echo ============================================================
echo   SUCCESS! Starting Haven Agent now...
echo   Note the phone address and 6-digit pairing code it shows.
echo   Windows may ask to allow Python on your private network:
echo   click Allow, or your phone cannot reach the laptop.
echo ============================================================
echo.
python haven_agent.py
pause
