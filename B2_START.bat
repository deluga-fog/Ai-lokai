@echo off
setlocal
"D:\AI\python\python.exe" -I -u "%~dp0b2_launch.py"
if errorlevel 1 pause
endlocal
