@echo off
setlocal
cd /d "%~dp0"
title Local AI - browser chat
chcp 65001 >nul
echo After model setup, the browser site will open. Terminal chat is not started.
set PYTHONUTF8=1
if not exist "one_click.py" goto NOHELPER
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
python\python.exe one_click.py
goto END
:RUNPY
python one_click.py
goto END
:RUNLAUNCHER
py -3 one_click.py
goto END
:NOHELPER
echo [ERROR] one_click.py was not found in this folder:
echo %CD%
pause
exit /b 1
:END
if errorlevel 1 pause
exit /b
