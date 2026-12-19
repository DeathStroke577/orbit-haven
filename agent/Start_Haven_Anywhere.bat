@echo off
title Orbit Haven Agent - Anywhere Access
color 0B
cd /d "%~dp0"
echo This starts Haven Agent plus a free https tunnel, so the
echo Vercel web app can reach your laptop from any network.
echo Requires cloudflared:  winget install Cloudflare.cloudflared
echo.
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" haven_agent.py --tunnel
) else (
    echo Haven Agent is not installed yet. Run Install_Haven_Agent.bat first.
    pause
)
