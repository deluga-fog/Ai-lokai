@echo off
setlocal
cd /d "%~dp0..\.."
title Download Mistral Small 3.2 24B
if not exist models mkdir models
set "FILE=models\Mistral-Small-3.2-24B-Instruct-2506-Q4_K_M.gguf"
set "URL=https://huggingface.co/unsloth/Mistral-Small-3.2-24B-Instruct-2506-GGUF/resolve/main/Mistral-Small-3.2-24B-Instruct-2506-Q4_K_M.gguf"
where curl >nul 2>&1
if errorlevel 1 (
  echo [ERROR] curl.exe not found. It is included in Windows 10 and 11.
  pause
  exit /b 1
)
echo Downloading Mistral Small 3.2 24B Q4_K_M, about 14.3 GB.
echo Safe to re-run: it resumes. If it says the file is already complete, that is fine.
curl -L -C - --retry 5 --retry-all-errors -o "%FILE%" "%URL%"
if errorlevel 1 (
  echo [ERROR] Download failed. Run this file again, it resumes.
  pause
  exit /b 1
)
echo [OK] Ready: %FILE%
for %%A in ("%FILE%") do echo Size: %%~zA bytes
pause
endlocal
