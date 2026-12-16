@echo off
setlocal
cd /d "%~dp0"
title Local AI - choose model
chcp 65001 >nul
set PYTHONUTF8=1
if exist "python\python.exe" goto RUNPORTABLE
python --version >nul 2>&1
if not errorlevel 1 goto RUNPY
py -3 --version >nul 2>&1
if not errorlevel 1 goto RUNLAUNCHER
echo [ERROR] Python 3 was not found. Install Python 3.10+ from python.org
echo and tick the box Add python.exe to PATH during install.
pause
exit /b 1
:RUNPORTABLE
python\python.exe pick_model.py
goto END
:RUNPY
python pick_model.py
goto END
:RUNLAUNCHER
py -3 pick_model.py
goto END
:END
if errorlevel 1 pause
exit /b
