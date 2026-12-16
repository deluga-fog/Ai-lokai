@echo off
setlocal
cd /d "%~dp0"
set "AI_IMAGE_HOME=%~dp0image"
if exist "agent_context.bat" call "agent_context.bat"
title Local AI agent
if not exist "agent.py" goto NOAGENT
set PYTHONUTF8=1
if exist "python\python.exe" goto RUNPORTABLE
python --version >nul 2>&1
if not errorlevel 1 goto RUNPY
py -3 --version >nul 2>&1
if not errorlevel 1 goto RUNLAUNCHER
echo [ERROR] Python was not found. Install Python 3.10+ from python.org
echo and tick the box Add python.exe to PATH during install.
pause
exit /b 1

:RUNPORTABLE
echo Make sure the server window (step 1) is running first!
python\python.exe agent.py
pause
exit /b 0

:RUNPY
echo Make sure the server window (step 1) is running first!
python agent.py
pause
exit /b 0

:RUNLAUNCHER
echo Make sure the server window (step 1) is running first!
py -3 agent.py
pause
exit /b 0

:NOAGENT
echo [ERROR] agent.py was not found in this folder:
echo %CD%
dir /b
pause
exit /b 1
