@echo off
setlocal EnableExtensions EnableDelayedExpansion
chcp 65001 >nul
title Animagine XL - image-to-image

REM Image-to-image helper for the same stable-diffusion.cpp setup as gen_anime.bat.
REM Usage: drag an image onto this BAT, or run it and enter the input path.
set "SD_CLI=D:\AI\image\stable-diffusion.cpp\build\bin\sd-cli.exe"
set "MODEL_DIR=D:\AI\models"
set "PREFERRED_MODEL=animagine-xl-4.0-opt.safetensors"
set "LAST_MODEL_FILE=%~dp0gen_anime_img2img_last_model.txt"
set "LAST_SEED_FILE=%~dp0gen_anime_img2img_last_seed.txt"
set "LAST_SEED=42"
if exist "%LAST_SEED_FILE%" set /p "LAST_SEED="<"%LAST_SEED_FILE%"
set "OUT=D:\AI\out"
set "NEG=тебе это не надо"
set "STEPS=24"
set "CFG=6.0"
set "SAMPLER=euler_a"
set "MAX_SIDE=1024"

if not exist "%SD_CLI%" (
    echo [ERROR] sd-cli not found: %SD_CLI%
    echo Install/build stable-diffusion.cpp or update SD_CLI in this BAT.
    pause
    endlocal
    exit /b 1
)
if not exist "%MODEL_DIR%\" (
    echo [ERROR] Model folder not found: %MODEL_DIR%
    pause
    endlocal
    exit /b 1
)

REM Fail early with a readable message if this sd-cli build does not expose img2img flags.
set "HELP_FILE=%TEMP%\sd_img2img_help_%RANDOM%_%RANDOM%.txt"
"%SD_CLI%" --help >"%HELP_FILE%" 2>&1
findstr /i /c:"--init-img" "%HELP_FILE%" >nul
if errorlevel 1 (
    echo [ERROR] This sd-cli help does not list --init-img, so this BAT will not guess an incompatible flag.
    echo Check the installed version with: "%SD_CLI%" --help
    del "%HELP_FILE%" >nul 2>&1
    pause
    endlocal
    exit /b 1
)
findstr /i /c:"--strength" "%HELP_FILE%" >nul
if errorlevel 1 (
    echo [ERROR] This sd-cli help does not list --strength; update stable-diffusion.cpp before using img2img.
    del "%HELP_FILE%" >nul 2>&1
    pause
    endlocal
    exit /b 1
)
del "%HELP_FILE%" >nul 2>&1

set "MODEL_COUNT=0"
set "DEFAULT_INDEX=1"
set "LAST_MODEL="
if exist "%LAST_MODEL_FILE%" set /p "LAST_MODEL="<"%LAST_MODEL_FILE%"

echo ================================================
echo   Image-to-image: transform an existing image
echo   Checkpoints: %MODEL_DIR%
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
    endlocal
    exit /b 1
)
echo.
echo   Enter a model number, or press Enter for the default/last-used model: !DEFAULT_INDEX!
set "MODEL_CHOICE="
set /p "MODEL_CHOICE=Model [!DEFAULT_INDEX!]: "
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
    endlocal
    exit /b 1
)
for %%M in ("!MODEL!") do >"%LAST_MODEL_FILE%" echo %%~nxM

REM Disable delayed expansion so exclamation marks in prompts and image paths survive.
setlocal DisableDelayedExpansion
set "INIT_FLAG=--init-img"
set "INPUT_IMAGE="
if not "%~1"=="" set "INPUT_IMAGE=%~1"
if not defined INPUT_IMAGE (
    echo.
    echo Tip: drag an image file into this window, or paste its full path.
    set /p "INPUT_IMAGE=Source image: "
)
if not defined INPUT_IMAGE goto INPUT_ERROR
set "INPUT_IMAGE=%INPUT_IMAGE:"=%"
for %%I in ("%INPUT_IMAGE%") do set "INPUT_IMAGE=%%~fI"
if not exist "%INPUT_IMAGE%" goto INPUT_ERROR

REM Read source dimensions and scale down (never up) to a maximum side of 1024.
REM Round to multiples of 8 while preserving the original aspect ratio as closely as possible.
set "DIM_FILE=%TEMP%\sd_img2img_dims_%RANDOM%_%RANDOM%.bat"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference = [System.Management.Automation.ActionPreference]::Stop; Add-Type -AssemblyName System.Drawing; $im = [System.Drawing.Image]::FromFile($env:INPUT_IMAGE); try { $scale = [Math]::Min(1.0, %MAX_SIDE%.0 / [Math]::Max($im.Width,$im.Height)); $w = [Math]::Max(8,[int]([Math]::Floor(($im.Width*$scale)/8.0)*8)); $h = [Math]::Max(8,[int]([Math]::Floor(($im.Height*$scale)/8.0)*8)); Write-Output ('set W=' + $w); Write-Output ('set H=' + $h) } finally { $im.Dispose() }" >"%DIM_FILE%"
if errorlevel 1 goto SIZE_ERROR
if not exist "%DIM_FILE%" goto SIZE_ERROR
call "%DIM_FILE%"
del "%DIM_FILE%" >nul 2>&1
if not defined W goto SIZE_ERROR
if not defined H goto SIZE_ERROR

echo.
echo Input:  "%INPUT_IMAGE%"
echo Canvas: %W%x%H% (source aspect ratio preserved; max side %MAX_SIDE%)
echo Strength controls how much the source changes: low keeps more of it, high changes more.
echo.
set "PROMPT="
set /p "PROMPT=Describe the desired result (English prompt): "
if not defined PROMPT goto INPUT_ERROR

:ASK_STRENGTH
set "STRENGTH="
set /p "STRENGTH=Strength 0.0-1.0 [Enter = 0.45]: "
if not defined STRENGTH set "STRENGTH=0.45"
powershell -NoProfile -Command "$v=0.0; if ([double]::TryParse($env:STRENGTH,[Globalization.NumberStyles]::AllowDecimalPoint,[Globalization.CultureInfo]::InvariantCulture,[ref]$v) -and $v -ge 0.0 -and $v -le 1.0) { exit 0 }; exit 1"
if errorlevel 1 (
    echo [ERROR] Enter a number from 0.0 to 1.0, using a decimal point, for example 0.45.
    goto ASK_STRENGTH
)

call :CHOOSE_SEED
if errorlevel 1 goto INPUT_ERROR
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss_fff"') do set "TS=%%i"
if not defined TS goto OUTPUT_ERROR
if not exist "%OUT%\" mkdir "%OUT%" >nul 2>&1
if not exist "%OUT%\" goto OUTPUT_ERROR
set "OUTPUT=%OUT%\img2img_%TS%_%RANDOM%.png"

echo.
echo Generating with %STEPS% steps, CFG %CFG%, strength %STRENGTH%, seed %SEED%...
echo The source file will not be overwritten.
echo.
"%SD_CLI%" -m "%MODEL%" -p "%PROMPT%" -n "%NEG%" --seed %SEED% --steps %STEPS% --cfg-scale %CFG% --sampling-method %SAMPLER% --clip-on-cpu --vae-on-cpu -W %W% -H %H% %INIT_FLAG% "%INPUT_IMAGE%" --strength %STRENGTH% -o "%OUTPUT%"
if exist "%OUTPUT%" (
    echo.
    echo [OK] Saved edited image: %OUTPUT%
    echo Adjust strength and run again if the result changed too little or too much.
    pause
    endlocal
    endlocal
    exit /b 0
)
echo.
echo [ERROR] Output was not created. Check the sd-cli message above and confirm the selected checkpoint supports img2img.
pause
endlocal
endlocal
exit /b 1

:INVALID_MODEL_CHOICE
echo [ERROR] Enter a model number from the list.
pause
endlocal
exit /b 1

:INPUT_ERROR
echo.
echo [ERROR] The input image or prompt is missing, the image path is invalid, or seed selection failed.
pause
endlocal
endlocal
exit /b 1

:SIZE_ERROR
echo.
echo [ERROR] Could not read the source image dimensions with Windows PowerShell/System.Drawing.
echo Try a PNG or JPEG image, then run the BAT again.
if exist "%DIM_FILE%" del "%DIM_FILE%" >nul 2>&1
pause
endlocal
endlocal
exit /b 1

:OUTPUT_ERROR
echo.
echo [ERROR] Could not create an output filename or the folder %OUT%.
pause
endlocal
endlocal
exit /b 1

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
