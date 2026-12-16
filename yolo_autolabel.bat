@echo off
chcp 65001 >nul
title YOLO auto-label with Qwen
cd /d "%~dp0"

where py >nul 2>&1
if not errorlevel 1 (
    py -3 "%~dp0yolo_autolabel.py"
) else (
    python "%~dp0yolo_autolabel.py"
)

if errorlevel 1 echo [ERROR] The annotator exited with an error.
pause
