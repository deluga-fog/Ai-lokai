@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONUTF8=1
if not exist "arena_launch.py" goto MISSING
if exist "python\python.exe" goto PORTABLE
python --version >nul 2>&1
if not errorlevel 1 goto SYSTEMPY
py -3 --version >nul 2>&1
if not errorlevel 1 goto LAUNCHER
echo [ERROR] Python 3 not found.
goto ERROR
:PORTABLE
"python\python.exe" "arena_launch.py"
goto FINISH
:SYSTEMPY
python "arena_launch.py"
goto FINISH
:LAUNCHER
py -3 "arena_launch.py"
goto FINISH
:MISSING
echo [ERROR] arena_launch.py not found.
:ERROR
pause
exit /b 1
:FINISH
set "RESULT=%ERRORLEVEL%"
pause
exit /b %RESULT%
