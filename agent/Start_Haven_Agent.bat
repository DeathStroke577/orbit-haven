@echo off
title Orbit Haven Agent
color 0B
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" haven_agent.py %*
) else (
    echo Haven Agent is not installed yet. Run Install_Haven_Agent.bat first.
    pause
)
