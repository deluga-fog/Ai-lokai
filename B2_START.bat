@echo off
setlocal
set "PYTHON_EXE=%~dp0python\python.exe"
if not exist "%PYTHON_EXE%" set "PYTHON_EXE=D:\AI\python\python.exe"
if not exist "%PYTHON_EXE%" (
  echo [ERROR] Python not found next to this copy or at D:\AI\python\python.exe.
  pause
  exit /b 1
)
"%PYTHON_EXE%" -I -u "%~dp0b2_launch.py"
if errorlevel 1 pause
endlocal
