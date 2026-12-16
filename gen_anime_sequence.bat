@echo off
setlocal EnableExtensions EnableDelayedExpansion
chcp 65001 >nul
title Anime image sequence generator

REM ==== Settings copied from gen_anime.bat ====
set "SD_CLI=%~dp0image\stable-diffusion.cpp\build\bin\sd-cli.exe"
set "MODEL_DIR=%~dp0models"
set "PREFERRED_MODEL=animagine-xl-4.0-opt.safetensors"
set "LAST_MODEL_FILE=%~dp0gen_anime_last_model.txt"
set "LAST_SEED_FILE=%~dp0gen_anime_last_seed.txt"
set "LAST_SEED=42"
if exist "%LAST_SEED_FILE%" set /p "LAST_SEED="<"%LAST_SEED_FILE%"
set "OUT=%~dp0out"
set "NEG=lowres, worst quality, bad anatomy, bad hands, text, watermark"
set "W=1024"
set "H=1024"
set "STEPS=24"
set "CFG=6.0"
set "SAMPLER=euler_a"
REM ============================================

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

echo ================================================
echo   Generate a sequence of separate PNG images
echo   Models folder: %MODEL_DIR%
echo ================================================
for %%F in ("%MODEL_DIR%\*.safetensors") do if exist "%%~fF" (
    set /a MODEL_COUNT+=1
    set "MODEL_!MODEL_COUNT!=%%~fF"
    echo   !MODEL_COUNT!. %%~nxF
    if /i "%%~nxF"=="%PREFERRED_MODEL%" set "DEFAULT_INDEX=!MODEL_COUNT!"
    if /i "%%~nxF"=="!LAST_MODEL!" set "DEFAULT_INDEX=!MODEL_COUNT!"
)
if "%MODEL_COUNT%"=="0" (
    echo [ERROR] No .safetensors models found in %MODEL_DIR%
    pause
    exit /b 1
)
echo.
echo   Press Enter to use the default/last model: !DEFAULT_INDEX!
set "MODEL_CHOICE="
set /p "MODEL_CHOICE=Choose model [!DEFAULT_INDEX!]: "
if not defined MODEL_CHOICE set "MODEL_CHOICE=!DEFAULT_INDEX!"
echo(!MODEL_CHOICE!| findstr /r "^[0-9][0-9]*$" >nul
if errorlevel 1 goto INVALID_MODEL_CHOICE
set /a MODEL_CHOICE_NUM=MODEL_CHOICE
if !MODEL_CHOICE_NUM! LSS 1 goto INVALID_MODEL_CHOICE
if !MODEL_CHOICE_NUM! GTR !MODEL_COUNT! goto INVALID_MODEL_CHOICE
set "MODEL=!MODEL_%MODEL_CHOICE_NUM%!"
if not exist "!MODEL!" (
    echo [ERROR] Selected model not found: !MODEL!
    pause
    exit /b 1
)
for %%M in ("!MODEL!") do >"%LAST_MODEL_FILE%" echo %%~nxM

echo.
echo   Negative prompt: %NEG%
echo   Settings: %W%x%H%, %STEPS% steps, CFG %CFG%, %SAMPLER%
echo.
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss_fff"') do set "TS=%%i"
if not defined TS (
    echo [ERROR] Could not make a timestamp for the output folder.
    pause
    exit /b 1
)
if not exist "%OUT%\" mkdir "%OUT%" >nul 2>&1
if not exist "%OUT%\" (
    echo [ERROR] Could not create output folder: %OUT%
    pause
    exit /b 1
)
set "SEQ_OUT=%OUT%\sequence_%TS%"
md "%SEQ_OUT%" >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Could not create sequence folder: %SEQ_OUT%
    pause
    exit /b 1
)
set "PROMPT_FILE=%SEQ_OUT%\prompts.txt"
type nul >"%PROMPT_FILE%"
if not exist "%PROMPT_FILE%" (
    echo [ERROR] Could not create prompt list: %PROMPT_FILE%
    pause
    exit /b 1
)

echo Output folder: %SEQ_OUT%
echo.
echo Enter ALL prompts in the Notepad file that opens now.
echo Use one prompt per line; blank lines are ignored. Save and close Notepad,
echo then return to this window and press any key to start generating.
echo.
start "" notepad.exe "%PROMPT_FILE%"
pause >nul

set "PROMPT_COUNT=0"
for /f "usebackq delims= eol=|" %%P in ("%PROMPT_FILE%") do set /a PROMPT_COUNT+=1
if "%PROMPT_COUNT%"=="0" goto NO_PROMPTS

echo.
echo Queued prompts: %PROMPT_COUNT%
echo Starting sequential PNG generation...
echo.

REM Disable delayed expansion so exclamation marks in prompts are preserved.
setlocal DisableDelayedExpansion
set "FRAME=1"
set "GENERATED_COUNT=0"
set "FAILED_COUNT=0"
for /f "usebackq delims= eol=|" %%P in ("%PROMPT_FILE%") do (
    set "PROMPT=%%P"
    call :GENERATE_FRAME
)
echo.
echo Finished. Created PNGs: %GENERATED_COUNT%; failed frames: %FAILED_COUNT%.
echo Prompt list and images are in:
echo %SEQ_OUT%
endlocal
endlocal
pause
exit /b 0

:GENERATE_FRAME
set "FRAME_PAD=000000%FRAME%"
set "FRAME_PAD=%FRAME_PAD:~-6%"
set "IMAGE=%SEQ_OUT%\frame_%FRAME_PAD%.png"
call :CHOOSE_SEED
if errorlevel 1 exit /b 1
echo Frame %FRAME%: generating with seed %SEED%...
"%SD_CLI%" -m "%MODEL%" -p "%PROMPT%" -n "%NEG%" --seed %SEED% --steps %STEPS% --cfg-scale %CFG% --sampling-method %SAMPLER% --clip-on-cpu --vae-on-cpu -W %W% -H %H% -o "%IMAGE%"
if exist "%IMAGE%" echo Saved: %IMAGE%
if exist "%IMAGE%" set /a GENERATED_COUNT+=1
if not exist "%IMAGE%" echo [ERROR] Frame %FRAME% was not created; see the sd-cli output above.
if not exist "%IMAGE%" set /a FAILED_COUNT+=1
set /a FRAME+=1
exit /b 0

:INVALID_MODEL_CHOICE
echo [ERROR] Enter a valid number from the model list.
pause
exit /b 1

:NO_PROMPTS
echo [ERROR] prompts.txt is empty. Add one prompt per line and run the batch again.
echo File: %PROMPT_FILE%
pause
endlocal
exit /b 1

:CHOOSE_SEED
set "SEED_INPUT="
set "SEED="
set /p "SEED_INPUT=Seed for frame %FRAME% [Enter = previous %LAST_SEED%, 0 = random]: "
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
