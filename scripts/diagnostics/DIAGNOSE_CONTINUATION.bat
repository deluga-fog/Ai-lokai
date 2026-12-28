@echo off
setlocal
cd /d "%~dp0..\.."
chcp 65001 >nul
set "PYTHONUTF8=1"
echo Synthetic KoboldCpp continuation diagnostic. Start your local model first.
echo No chat files are read, Blender is not started, generated code is not executed.
echo This sends several requests of up to 32 tokens and can take several minutes.
echo Reports are saved in the diagnostics folder. Press Ctrl+C to cancel.
echo.
if not exist "tests\diagnose_continuation.py" goto MISSING
if exist "python\python.exe" goto PORTABLE
python --version >nul 2>&1
if not errorlevel 1 goto SYSTEMPY
py -3 --version >nul 2>&1
if not errorlevel 1 goto LAUNCHER
echo [ERROR] Python 3 not found.
goto ERROR
:PORTABLE
"python\python.exe" "tests\diagnose_continuation.py"
goto FINISH
:SYSTEMPY
python "tests\diagnose_continuation.py"
goto FINISH
:LAUNCHER
py -3 "tests\diagnose_continuation.py"
goto FINISH
:MISSING
echo [ERROR] tests\diagnose_continuation.py not found.
:ERROR
pause
exit /b 1
:FINISH
set "RESULT=%ERRORLEVEL%"
echo.
pause
exit /b %RESULT%
