# Developer build only. No model installation or KoboldCpp modification.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
Set-Location $root
$runId = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
$dist = Join-Path (Join-Path $root 'b21-build-output') $runId
$work = Join-Path (Join-Path $root '.b21-build-work') $runId
New-Item -ItemType Directory -Path $work -Force | Out-Null
$venv = Join-Path (Join-Path $root '.b21-build-env') $runId
New-Item -ItemType Directory -Path (Split-Path $venv -Parent) -Force | Out-Null
if (-not (Test-Path (Join-Path $venv 'Scripts\python.exe'))) {
    $hasPython = $false
    if (Get-Command py -ErrorAction SilentlyContinue) {
        try {
            & py -3.11 -c "import venv" 2>$null
            $hasPython = ($LASTEXITCODE -eq 0)
        } catch { $hasPython = $false }
    }
    if ($hasPython) {
        & py -3.11 -m venv $venv
    } else {
        # Bootstrap a private builder only; never modify D:\AI or global Python.
        $bootstrap = Join-Path (Join-Path $root '.b21-bootstrap') $runId
        New-Item -ItemType Directory -Path $bootstrap -Force | Out-Null
        $zip = Join-Path $bootstrap 'uv.zip'
        $uv = Join-Path $bootstrap 'uv.exe'
        $uvNested = Join-Path $bootstrap 'uv-x86_64-pc-windows-msvc\uv.exe'
        $expected = '36F0B1614657755DB8782842A627BC56F293A6275CFC5D14FA2D62B215646A55'
        if (-not (Test-Path $zip)) {
            Invoke-WebRequest -Uri 'https://github.com/astral-sh/uv/releases/download/0.13.17/uv-x86_64-pc-windows-msvc.zip' -OutFile $zip
        }
        if ((Get-FileHash -Algorithm SHA256 $zip).Hash -ne $expected) { throw 'Bootstrap checksum mismatch; inspect .b21-bootstrap manually.' }
        if (-not (Test-Path $uv) -and -not (Test-Path $uvNested)) { Expand-Archive -Path $zip -DestinationPath $bootstrap }
        if (-not (Test-Path $uv) -and (Test-Path $uvNested)) { $uv = $uvNested }
        if (-not (Test-Path $uv)) { throw 'Private build bootstrap not found after extraction.' }
        $env:UV_PYTHON_INSTALL_DIR = Join-Path $bootstrap 'python'
        $env:UV_CACHE_DIR = Join-Path $bootstrap 'cache'
        $env:UV_NO_CONFIG = '1'
        $env:UV_PYTHON_PREFERENCE = 'only-managed'
        & $uv venv --seed --python 3.11 $venv
    }
    if ($LASTEXITCODE -ne 0) { throw 'Private Python 3.11 environment creation failed.' }
}
$python = Join-Path $venv 'Scripts\python.exe'
& $python -m pip install --disable-pip-version-check -r (Join-Path $PSScriptRoot 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Build dependency installation failed.' }
& $python -m PyInstaller --noconfirm --onedir --windowed --name Ai-lokai `
  --icon (Join-Path $PSScriptRoot 'ai-lokai.ico') `
  --distpath $dist --workpath $work --specpath $work `
  --collect-all webview --collect-all pythonnet --collect-all clr_loader `
  --hidden-import windows_app.backend.adapter --hidden-import windows_app.backend.model_lifecycle `
  --hidden-import windows_app.backend.blender_lifecycle `
  --hidden-import windows_app.backend.optional_dictionary `
  --hidden-import windows_app.backend.arena_provider --hidden-import windows_app.backend.credential_store `
  --hidden-import desktop_modules --hidden-import arena_ledger `
  --hidden-import agent_modules.loader `
  --hidden-import pick_model --hidden-import runtime_paths `
  --hidden-import desktop_telemetry --hidden-import windows_gpu_counters `
  --hidden-import psutil --hidden-import pynvml `
  --add-data "$(Join-Path $root 'windows_app/frontend');windows_app/frontend" `
  --add-data "$(Join-Path $root 'windows_app/backend');windows_app/backend" `
  --add-data "$(Join-Path $root 'agent_modules');agent_modules" `
  --add-data "$(Join-Path $root 'prompts');prompts" `
  --add-data "$(Join-Path $root 'tools');tools" `
  --add-data "$(Join-Path $root 'blender_tools.py');." `
  --add-data "$(Join-Path $root 'blender_render.py');." `
  --add-data "$(Join-Path $root 'blender_inspect.py');." `
  --add-data "$(Join-Path $root 'windows_app/vendor-licenses');windows_app/vendor-licenses" (Join-Path $root 'desktop_exe.py')
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }
Write-Host "Build prepared: $dist\Ai-lokai\Ai-lokai.exe"
Write-Host 'This configuration is not evidence of a successful real Windows/WebView2 test.'
