@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
title Local AI Automatic Installer

echo ============================================================
echo   Local AI - AUTOMATIC INSTALLER (GitHub edition)
echo   Downloads: KoboldCpp engine, model ~2.5 GB, vision ~0.45 GB,
echo   portable Python and the program files from GitHub. Internet is required.
echo   Free space needed: at least 5 GB.
echo   DO NOT close this window until it says DONE.
echo   NOTE: agent.py, web_app.py, *.bat and docs in the chosen folder are REPLACED
echo         by the current GitHub version. Your chats and models are kept.
echo ============================================================
echo.
echo Enter the full installation folder path without quotes.
echo Press Enter to use D:\AI_B2. A missing folder will be created.
echo The chosen folder will contain the program, models and Python.
echo When using another folder, new chat workspaces will be inside it.
echo Existing chats and models are not moved or deleted.
set "INSTALL_DIR="
set /p "INSTALL_DIR=Installation folder [D:\AI_B2]: "
if not defined INSTALL_DIR set "INSTALL_DIR=D:\AI_B2"
for %%I in ("%INSTALL_DIR%") do set "INSTALL_DIR_ABS=%%~fI"
if /I "%INSTALL_DIR_ABS%"=="D:\AI" goto UNSUPPORTEDDIR
if /I "%INSTALL_DIR_ABS:~0,6%"=="D:\AI\" goto UNSUPPORTEDDIR
if not exist "%INSTALL_DIR%\." mkdir "%INSTALL_DIR%" 2>nul
cd /d "%INSTALL_DIR%" 2>nul
if errorlevel 1 goto BADDIR
if /I "%CD%"=="D:\AI" goto UNSUPPORTEDDIR
if /I "%CD:~0,6%"=="D:\AI\" goto UNSUPPORTEDDIR
echo.
echo Installation folder: "%CD%"
echo Program files in this folder may be replaced. Continue?
choice /C YN /N /M "Y = continue, N = cancel: "
if errorlevel 2 goto CANCELLED
if errorlevel 1 goto CHOOSE_CPU
goto CANCELLED

:CHOOSE_CPU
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
goto SETUP

:CPU_I7
set "EXE=koboldcpp.exe"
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
rem Use a private temporary folder; never delete an existing user's src folder.
:NEW_TEMP_DIR
set "AI_INSTALL_TMP=ai_install_%RANDOM%_%RANDOM%"
if exist "%AI_INSTALL_TMP%" goto NEW_TEMP_DIR
mkdir "%AI_INSTALL_TMP%" 2>nul
if errorlevel 1 goto AGENTFAIL
>"%AI_INSTALL_TMP%\unpack.py" echo import os, shutil, zipfile
>>"%AI_INSTALL_TMP%\unpack.py" echo tmp = os.environ['AI_INSTALL_TMP']
>>"%AI_INSTALL_TMP%\unpack.py" echo z = zipfile.ZipFile(os.path.join(tmp, 'Ai-lokai.zip'))
>>"%AI_INSTALL_TMP%\unpack.py" echo z.extractall(tmp)
>>"%AI_INSTALL_TMP%\unpack.py" echo root = [os.path.join(tmp, n) for n in os.listdir(tmp) if os.path.isdir(os.path.join(tmp, n))][0]
>>"%AI_INSTALL_TMP%\unpack.py" echo skip_root = {'0_INSTALL_ALL.bat', 'agent_context.bat', 'blender_path.txt', '.workspace_in_install_dir'}
>>"%AI_INSTALL_TMP%\unpack.py" echo skip_names = {'MY_NOTES.md'}
>>"%AI_INSTALL_TMP%\unpack.py" echo skip_dirs = {'src', 'models', 'python', '.git'}
>>"%AI_INSTALL_TMP%\unpack.py" echo for cur, dirs, files in os.walk(root):
>>"%AI_INSTALL_TMP%\unpack.py" echo     dirs[:] = [d for d in dirs if d not in skip_dirs]
>>"%AI_INSTALL_TMP%\unpack.py" echo     rel = os.path.relpath(cur, root)
>>"%AI_INSTALL_TMP%\unpack.py" echo     dest = '.' if rel == '.' else rel
>>"%AI_INSTALL_TMP%\unpack.py" echo     os.makedirs(dest, exist_ok=True)
>>"%AI_INSTALL_TMP%\unpack.py" echo     for f in files:
>>"%AI_INSTALL_TMP%\unpack.py" echo         if f in skip_names:
>>"%AI_INSTALL_TMP%\unpack.py" echo             continue
>>"%AI_INSTALL_TMP%\unpack.py" echo         if rel == '.' and f in skip_root:
>>"%AI_INSTALL_TMP%\unpack.py" echo             continue
>>"%AI_INSTALL_TMP%\unpack.py" echo         shutil.copy2(os.path.join(cur, f), os.path.join(dest, f))
>>"%AI_INSTALL_TMP%\unpack.py" echo print('UNPACK_OK')
call :DL_PROG
if errorlevel 1 goto AGENTFAIL
python\python.exe "%AI_INSTALL_TMP%\unpack.py"
if errorlevel 1 goto AGENTFAIL
if not exist agent.py goto AGENTFAIL
if not exist prompts\small.md goto AGENTFAIL
if not exist prompts\medium.md goto AGENTFAIL
if not exist prompts\api.md goto AGENTFAIL
if not exist agent_modules\__init__.py goto AGENTFAIL
if not exist agent_modules\loader.py goto AGENTFAIL
if not exist agent_modules\terminal_ui.py goto AGENTFAIL
if not exist agent_modules\permissions.py goto AGENTFAIL
if not exist agent_modules\command_execution.py goto AGENTFAIL
if not exist agent_modules\tools.py goto AGENTFAIL
if not exist agent_modules\web_tools.py goto AGENTFAIL
if not exist agent_modules\model_client.py goto AGENTFAIL
if not exist agent_modules\prompts.py goto AGENTFAIL
if not exist agent_modules\agent_loop.py goto AGENTFAIL
if not exist agent_modules\tool_calls.py goto AGENTFAIL
if not exist agent_modules\tools_registry.py goto AGENTFAIL
if not exist web_app.py goto AGENTFAIL
if not exist b2_launch.py goto AGENTFAIL
if not exist B2_START.bat goto AGENTFAIL
if not exist pick_model.py goto AGENTFAIL
if not exist workspace_ops.py goto AGENTFAIL
if not exist workspace_metrics.py goto AGENTFAIL
if not exist runtime_paths.py goto AGENTFAIL
if not exist project_policy.py goto AGENTFAIL
if not exist windows_app\backend\__init__.py goto AGENTFAIL
if not exist windows_app\backend\adapter.py goto AGENTFAIL
if not exist windows_app\frontend\index.html goto AGENTFAIL
if not exist windows_app\frontend\app.js goto AGENTFAIL
if not exist windows_app\frontend\components\layout.js goto AGENTFAIL
if not exist windows_app\frontend\components\ui.js goto AGENTFAIL
if not exist windows_app\frontend\components\wizard.js goto AGENTFAIL
if not exist windows_app\frontend\components\work-panel.js goto AGENTFAIL
if not exist windows_app\frontend\pages\chat.js goto AGENTFAIL
if not exist windows_app\frontend\pages\sections.js goto AGENTFAIL
if not exist windows_app\frontend\services\demo-data.js goto AGENTFAIL
if not exist windows_app\frontend\services\modules-demo.js goto AGENTFAIL
if not exist windows_app\frontend\services\desktop-live.js goto AGENTFAIL
if not exist windows_app\frontend\state\store.js goto AGENTFAIL
if not exist windows_app\frontend\styles\base.css goto AGENTFAIL
if not exist windows_app\frontend\styles\desktop.css goto AGENTFAIL
if not exist windows_app\frontend\styles\main-live.css goto AGENTFAIL
if not exist windows_app\frontend\vendor\markdown.js goto AGENTFAIL
if not exist arena_security.py goto AGENTFAIL
if not exist desktop_modules.py goto AGENTFAIL
if not exist arena_ledger.py goto AGENTFAIL
if not exist windows_app\backend\model_lifecycle.py goto AGENTFAIL
if not exist windows_app\backend\blender_lifecycle.py goto AGENTFAIL
if not exist windows_app\backend\arena_provider.py goto AGENTFAIL
if not exist windows_app\backend\credential_store.py goto AGENTFAIL
if not exist windows_app\backend\optional_dictionary.py goto AGENTFAIL
python\python.exe -m py_compile agent.py
if errorlevel 1 goto AGENTFAIL
python\python.exe -m py_compile web_app.py
if errorlevel 1 goto AGENTFAIL
python\python.exe -m py_compile b2_launch.py
if errorlevel 1 goto AGENTFAIL
python\python.exe -m py_compile pick_model.py
if errorlevel 1 goto AGENTFAIL
rem Compilation does not test imports; portable Python may run in isolated mode.
echo Checking program imports with portable Python...
python\python.exe -I -c "import runpy; [runpy.run_path(p, run_name='installer_import_check') for p in ('b2_launch.py', 'pick_model.py', 'web_app.py', 'agent.py')]"
if errorlevel 1 goto AGENTFAIL
>".workspace_in_install_dir" echo Chat workspaces are stored next to agent.py.
if errorlevel 1 goto AGENTFAIL
if not exist "0_INSTALL_ALL.bat" copy /y "%~f0" "0_INSTALL_ALL.bat" >nul
echo New chat workspace root is selected by the installed agent.
echo Program files are in: "%CD%"
echo   web_app.py - shared Desktop HTTP backend; B2_START.bat opens the Desktop preview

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
rd /s /q "%AI_INSTALL_TMP%" 2>nul
del vc_redist.x64.exe 2>nul
del python-embed.zip 2>nul
echo.
echo ============================================================
echo   DONE! Installation finished.
echo   Installed in: "%CD%"
echo.
echo   HOW TO USE: double-click  B2_START.bat
echo   The Desktop preview opens in your browser. Select local models in its model settings.
echo   Or connect an already running local KoboldCpp server on 127.0.0.1:5001.
echo ============================================================
pause
exit /b 0

:BADDIR
echo.
echo [FAILED] Cannot create or open the selected folder. Check the path and permissions.
pause
exit /b 1

:UNSUPPORTEDDIR
echo.
echo [FAILED] Install outside D:\AI and its subfolders. B2_START.bat refuses to run there
echo to protect existing AI data. Choose D:\AI_B2 or another separate folder.
pause
exit /b 1

:CANCELLED
echo Installation cancelled. No downloads were started.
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
echo Downloading: program archive
echo Source: %PROGURL%
if "%USECURL%"=="0" goto DL_PROG_PS
curl -L --fail --retry 10 --retry-delay 5 -o "%AI_INSTALL_TMP%\Ai-lokai.zip" "%PROGURL%"
if errorlevel 1 exit /b 1
exit /b 0
:DL_PROG_PS
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri '%PROGURL%' -OutFile ($env:AI_INSTALL_TMP + '\Ai-lokai.zip')"
if errorlevel 1 exit /b 1
exit /b 0
