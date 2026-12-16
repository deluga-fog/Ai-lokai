@echo off
setlocal EnableExtensions EnableDelayedExpansion
chcp 65001 >nul
title Animagine XL - interactive

REM ==== Settings ====
set "SD_CLI=D:\AI\image\stable-diffusion.cpp\build\bin\sd-cli.exe"
set "MODEL_DIR=D:\AI\models"
set "PREFERRED_MODEL=animagine-xl-4.0-opt.safetensors"
set "LAST_MODEL_FILE=%~dp0gen_anime_last_model.txt"
set "LAST_SEED_FILE=%~dp0gen_anime_last_seed.txt"
set "LAST_SEED=42"
if exist "%LAST_SEED_FILE%" set /p "LAST_SEED="<"%LAST_SEED_FILE%"
set "OUT=D:\AI\out"
set "NEG=тебе это не надо"
set "W=1024"
set "H=1024"
set "STEPS=24"
set "CFG=6.0"
set "SAMPLER=euler_a"
REM ====================

if not exist "%SD_CLI%" (
    echo [ERROR] sd-cli not found: %SD_CLI%
    pause
    exit /b 1
)
if not exist "%MODEL_DIR%\" (
    echo [ERROR] Model folder not found: %MODEL_DIR%
    pause
    exit /b 1
)

set "MODEL_COUNT=0"
set "DEFAULT_INDEX=1"
set "LAST_MODEL="
if exist "%LAST_MODEL_FILE%" set /p "LAST_MODEL="<"%LAST_MODEL_FILE%"
if "%~1"=="" (
    echo ================================================
    echo   Image checkpoints (.safetensors)
    echo   Folder: %MODEL_DIR%
    echo   GGUF chat models are not image checkpoints and are not listed here.
    echo ================================================
)
for %%F in ("%MODEL_DIR%\*.safetensors") do if exist "%%~fF" (
    set /a MODEL_COUNT+=1
    set "MODEL_!MODEL_COUNT!=%%~fF"
    set "MODEL_DESC=SDXL image checkpoint for image generation."
        if /i "%%~nxF"=="animagine-xl-4.0-opt.safetensors" set "MODEL_DESC=SDXL anime; strongest for SFW. Try tags: 1girl, safe, masterpiece, high score, great score, absurdres. Weaker NSFW anatomy than WAI."
    if /i "%%~nxF"=="waillustriousSDXL_v170.safetensors" set "MODEL_DESC=WAI-NSFW Illustrious SDXL v1.7; built-in VAE, suited to NSFW/tag prompts. Try: general, sensitive, nsfw, explicit."
    if /i "%%~nxF"=="wailllustriousSDXL_v170.safetensors" set "MODEL_DESC=WAI-NSFW Illustrious SDXL v1.7; built-in VAE, suited to NSFW/tag prompts. Try: general, sensitive, nsfw, explicit."
    if "%~1"=="" echo   !MODEL_COUNT!. %%~nxF
    if "%~1"=="" echo       !MODEL_DESC!
    if /i "%%~nxF"=="%PREFERRED_MODEL%" set "DEFAULT_INDEX=!MODEL_COUNT!"
    if /i "%%~nxF"=="!LAST_MODEL!" set "DEFAULT_INDEX=!MODEL_COUNT!"
)
if "%~1"=="" echo   Press Enter to choose the default/last-used model: !DEFAULT_INDEX!
if "%~1"=="" echo   Current preset: Euler a, 24 steps, CFG 6; WAI guide: 15-30 steps, CFG 5-7.
if "%MODEL_COUNT%"=="0" (
    echo [ERROR] No .safetensors models found in %MODEL_DIR%
    pause
    exit /b 1
)

REM Legacy mode: prompt passed as arguments -- use the last/preferred model and exit.
if not "%~1"=="" (
    set "MODEL=!MODEL_%DEFAULT_INDEX%!"
    goto CHECK_MODEL
)

:SELECT_MODEL
set "MODEL_CHOICE="
echo.
set /p "MODEL_CHOICE=Choose model [!DEFAULT_INDEX!]: "
if not defined MODEL_CHOICE set "MODEL_CHOICE=!DEFAULT_INDEX!"
echo(!MODEL_CHOICE!| findstr /r "^[0-9][0-9]*$" >nul
if errorlevel 1 (
    echo Please enter a number from the list.
    goto SELECT_MODEL
)
set /a MODEL_CHOICE_NUM=MODEL_CHOICE
if !MODEL_CHOICE_NUM! LSS 1 (
    echo Please enter a number from the list.
    goto SELECT_MODEL
)
if !MODEL_CHOICE_NUM! GTR !MODEL_COUNT! (
    echo Please enter a number from the list.
    goto SELECT_MODEL
)
set "MODEL=!MODEL_%MODEL_CHOICE_NUM%!"

:CHECK_MODEL
if not exist "%MODEL%" (
    echo [ERROR] Selected model not found: %MODEL%
    pause
    exit /b 1
)
for %%M in ("%MODEL%") do >"%LAST_MODEL_FILE%" echo %%~nxM

REM Disable delayed expansion before reading/passing prompt text so exclamation marks survive.
setlocal DisableDelayedExpansion
if not "%~1"=="" set "PROMPT=%*"
if not "%~1"=="" goto GEN

:LOOP
cls
echo ================================================
echo   Animagine XL   ^|  %STEPS% steps  ^|  %W%x%H%
echo   Model: %MODEL%
echo.
echo   Type your prompt in ENGLISH, tags separated by commas.
echo   Example: masterpiece, best quality, 1girl, long hair, sunset city
echo   Empty + Enter = quit.
echo ================================================
echo.
set "PROMPT="
set /p "PROMPT=Prompt: "
if not defined PROMPT goto END
goto GEN

:GEN
call :CHOOSE_SEED
if errorlevel 1 goto END
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set "TS=%%i"
if not exist "%OUT%" mkdir "%OUT%"
echo.
echo Generating, this takes a few minutes. Do not close the window...
"%SD_CLI%" -m "%MODEL%" -p "%PROMPT%" -n "%NEG%" --seed %SEED% --steps %STEPS% --cfg-scale %CFG% --sampling-method %SAMPLER% --clip-on-cpu --vae-on-cpu -W %W% -H %H% -o "%OUT%\anime_%TS%.png"
echo.
echo Saved: %OUT%\anime_%TS%.png
echo (file is in %OUT% - open it manually)
if not "%~1"=="" goto END
set /p "MORE=Generate another one? [Y/n]: "
if /i "%MORE%"=="n" goto END
if /i "%MORE%"=="no" goto END
goto LOOP

:END
endlocal
endlocal
exit /b 0

:CHOOSE_SEED
set "SEED_INPUT="
set "SEED="
set /p "SEED_INPUT=Seed [Enter = previous %LAST_SEED%, 0 = random]: "
if not defined SEED_INPUT set "SEED_INPUT=%LAST_SEED%"
for /f %%S in ('powershell -NoProfile -Command "$s=$env:SEED_INPUT; if ($s -ceq [string][char]48) { [Console]::Write((Get-Random -Minimum 1 -Maximum 2147483647)); exit 0 }; [long]$n=0; if ([long]::TryParse($s,[Globalization.NumberStyles]::None,[Globalization.CultureInfo]::InvariantCulture,[ref]$n) -and $n -ge 1 -and $n -le 2147483646) { [Console]::Write($n); exit 0 }; exit 1"') do set "SEED=%%S"
if not defined SEED (
    echo [ERROR] Enter a seed from 1 to 2147483646, or 0 for random.
    goto CHOOSE_SEED
)
set "LAST_SEED=%SEED%"
>"%LAST_SEED_FILE%" echo %SEED%
echo Using seed: %SEED%
exit /b 0
