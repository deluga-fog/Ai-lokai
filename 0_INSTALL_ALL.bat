@echo off
setlocal
cd /d "%~dp0"
title Local AI Automatic Installer

echo ============================================================
echo   Local AI - AUTOMATIC INSTALLER (GitHub edition)
echo   Downloads: KoboldCpp engine, model ~2.5 GB, vision ~0.45 GB,
echo   portable Python and the program files from GitHub. Internet is required.
echo   Free space needed: at least 5 GB.
echo   DO NOT close this window until it says DONE.
echo   NOTE: agent.py, web_app.py, *.bat and docs in this folder are REPLACED
echo         by the current GitHub version. Your chats and models are kept.
echo ============================================================
echo.
echo Choose your CPU:
echo   1 = OLD AMD A6-3500 ^(no AVX^)
echo   2 = Intel i7-4790 or any AVX2 CPU
echo.
choice /C 12 /N /M "Press 1 or 2 on the keyboard: "
if errorlevel 2 goto CPU_I7
if errorlevel 1 goto CPU_A6
goto FAILED

:CPU_A6
set "EXE=koboldcpp-oldpc.exe"
set "BACKEND=--usevulkan --failsafe"
set "THREADS=2"
goto SETUP

:CPU_I7
set "EXE=koboldcpp.exe"
set "BACKEND=--usecuda"
set "THREADS=4"
goto SETUP

:SETUP
set "KURL=https://github.com/LostRuins/koboldcpp/releases/latest/download/%EXE%"
set "MODELFILE=Qwen3VL-4B-Instruct-Q4_K_M.gguf"
set "MMFILE=mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf"
set "HF=https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF/resolve/1cd86afb9a95c410a6038ab3b40d8b578c892266"
set "MODELURL=%HF%/%MODELFILE%"
set "MMURL=%HF%/%MMFILE%"
set "PYURL=https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
set "VCURL=https://aka.ms/vs/17/release/vc_redist.x64.exe"
set "PROGURL=https://codeload.github.com/deluga-fog/Ai-lokai/zip/refs/heads/main"
set "USECURL=1"
where curl >nul 2>&1
if errorlevel 1 set "USECURL=0"
if "%USECURL%"=="0" echo curl.exe not found - using PowerShell for downloads, it can be slower.
if not exist models mkdir models

echo.
echo [1/7] AI engine: %EXE%
call :DL "%KURL%" "%EXE%"
if errorlevel 1 goto FAILED

echo.
echo [2/7] Model file, 2.5 GB - the longest step, please wait...
call :DL "%MODELURL%" "models\%MODELFILE%"
if errorlevel 1 goto FAILED
for %%F in ("models\%MODELFILE%") do set "MSIZE=%%~zF"
if not "%MSIZE%"=="2497281664" goto BADSIZE

echo.
echo [3/7] Vision file for images, 0.45 GB...
call :DL "%MMURL%" "models\%MMFILE%"
if errorlevel 1 goto FAILED
for %%F in ("models\%MMFILE%") do set "MSIZE=%%~zF"
if not "%MSIZE%"=="453974304" goto BADSIZE

echo.
echo [4/7] Portable Python, 11 MB...
if exist python\python.exe goto PY_HAVE
call :DL "%PYURL%" "python-embed.zip"
if errorlevel 1 goto FAILED
if not exist python mkdir python
where tar >nul 2>&1
if errorlevel 1 goto UNZIP_PS
tar -xf "python-embed.zip" -C python
goto PY_UNZIP_DONE
:UNZIP_PS
powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -Force -Path 'python-embed.zip' -DestinationPath 'python'"
:PY_UNZIP_DONE
if not exist python\python.exe goto FAILED
:PY_HAVE

if exist "%WINDIR%\System32\vcruntime140.dll" goto VC_OK
echo VC++ runtime not found - downloading it...
call :DL "%VCURL%" "vc_redist.x64.exe"
if errorlevel 1 goto FAILED
echo Installing VC++ runtime... if Windows asks for permission, press YES.
start /wait "" "%CD%\vc_redist.x64.exe" /install /quiet /norestart
:VC_OK
python\python.exe --version
if errorlevel 1 goto PYFAIL

echo.
echo [5/7] Downloading program files from GitHub...
if not exist src mkdir src
if exist "src\Ai-lokai.zip" del "src\Ai-lokai.zip" 2>nul
if exist src\unpack.py del src\unpack.py 2>nul
>src\unpack.py echo import os, shutil, zipfile
>>src\unpack.py echo z = zipfile.ZipFile(os.path.join('src', 'Ai-lokai.zip'))
>>src\unpack.py echo z.extractall('src')
>>src\unpack.py echo root = [os.path.join('src', n) for n in os.listdir('src') if os.path.isdir(os.path.join('src', n))][0]
>>src\unpack.py echo skip_root = {'0_INSTALL_ALL.bat', 'agent_context.bat'}
>>src\unpack.py echo skip_names = {'MY_NOTES.md'}
>>src\unpack.py echo skip_dirs = {'src', 'models', 'python', '.git'}
>>src\unpack.py echo for cur, dirs, files in os.walk(root):
>>src\unpack.py echo     dirs[:] = [d for d in dirs if d not in skip_dirs]
>>src\unpack.py echo     rel = os.path.relpath(cur, root)
>>src\unpack.py echo     dest = '.' if rel == '.' else rel
>>src\unpack.py echo     os.makedirs(dest, exist_ok=True)
>>src\unpack.py echo     for f in files:
>>src\unpack.py echo         if f in skip_names:
>>src\unpack.py echo             continue
>>src\unpack.py echo         if rel == '.' and f in skip_root:
>>src\unpack.py echo             continue
>>src\unpack.py echo         shutil.copy2(os.path.join(cur, f), os.path.join(dest, f))
>>src\unpack.py echo print('UNPACK_OK')
call :DL_PROG
if errorlevel 1 goto AGENTFAIL
python\python.exe src\unpack.py
if errorlevel 1 goto AGENTFAIL
if not exist agent.py goto AGENTFAIL
if not exist web_app.py goto AGENTFAIL
if not exist web_ui.html goto AGENTFAIL
if not exist pick_model.py goto AGENTFAIL
if not exist one_click.py goto AGENTFAIL
if not exist workspace_ops.py goto AGENTFAIL
if not exist 3_ONE_CLICK_ALL.bat goto AGENTFAIL
if not exist START_AI.bat goto AGENTFAIL
if not exist 2_START_AGENT.bat goto AGENTFAIL
python\python.exe -m py_compile agent.py
if errorlevel 1 goto AGENTFAIL
python\python.exe -m py_compile web_app.py
if errorlevel 1 goto AGENTFAIL
python\python.exe -m py_compile pick_model.py
if errorlevel 1 goto AGENTFAIL
python\python.exe -m py_compile one_click.py
if errorlevel 1 goto AGENTFAIL
echo Program files are in: %CD%
echo   agent.py - terminal chat; web_app.py + web_ui.html - browser chat

echo.
echo [6/7] Checking NVIDIA driver - CHECK ONLY. This installer will NOT install or update any driver.
where nvidia-smi >nul 2>&1
if errorlevel 1 goto NODRV
nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv
echo Driver found and shown above. It will NOT be changed.
goto DONE
:NODRV
echo WARNING: nvidia-smi not found - the driver may be missing, or nvidia-smi is not in PATH.
echo This installer will NOT touch the driver. If the video card works in games, just ignore this warning.

:DONE
echo.
echo [7/7] Cleaning temporary files...
rd /s /q src 2>nul
del vc_redist.x64.exe 2>nul
del python-embed.zip 2>nul
echo.
echo ============================================================
echo   DONE! Installation finished.
echo.
echo   HOW TO USE: double-click  3_ONE_CLICK_ALL.bat
echo   First choose a model in the "Local AI Server" window.
echo   Then the browser chat opens (terminal chat is not started).
echo   Terminal chat (optional): 2_START_AGENT.bat
echo ============================================================
pause
exit /b 0

:FAILED
echo.
echo [FAILED] A download or install step failed.
echo Check your internet and just run this installer AGAIN - downloads resume.
echo If it always fails at the same file, delete the file with .part at the end and retry.
pause
exit /b 1

:BADSIZE
echo.
echo [FAILED] A model file has the wrong size - the download is damaged.
echo Delete the .gguf files inside the models folder and run the installer again.
pause
exit /b 1

:PYFAIL
echo.
echo [FAILED] Portable Python did not start.
echo Delete the python folder and python-embed.zip and run the installer again.
pause
exit /b 1

:AGENTFAIL
echo.
echo [FAILED] Could not download or unpack the program files from GitHub.
echo Check your internet and run this installer AGAIN. If it repeats, send a screenshot of this window.
pause
exit /b 1

:DL
if exist "%~2" echo Already downloaded, skipping: %~2
if exist "%~2" exit /b 0
echo Downloading: %~2
echo Source: %~1
echo If it stops, run this installer again - the download will resume.
if "%USECURL%"=="0" goto DLPS
curl -L --fail -C - --retry 10 --retry-delay 5 -o "%~2.part" "%~1"
if errorlevel 1 exit /b 1
move /y "%~2.part" "%~2" >nul
if errorlevel 1 exit /b 1
exit /b 0
:DLPS
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri '%~1' -OutFile '%~2.part'"
if errorlevel 1 exit /b 1
move /y "%~2.part" "%~2" >nul
if errorlevel 1 exit /b 1
exit /b 0

:DL_PROG
echo Downloading: src\Ai-lokai.zip
echo Source: %PROGURL%
if "%USECURL%"=="0" goto DL_PROG_PS
curl -L --fail --retry 10 --retry-delay 5 -o "src\Ai-lokai.zip" "%PROGURL%"
if errorlevel 1 exit /b 1
exit /b 0
:DL_PROG_PS
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri '%PROGURL%' -OutFile 'src\Ai-lokai.zip'"
if errorlevel 1 exit /b 1
exit /b 0
