@echo off
setlocal DisableDelayedExpansion
set "CHAIN_SELF=%~f0"
set "CHAIN_INPUT=%~1"
powershell.exe -NoProfile -Command "$s=[IO.File]::ReadAllText($env:CHAIN_SELF); & ([scriptblock]::Create(($s -split '(?m)^###POWERSHELL###\r?$',2)[1]))"
set "rc=%errorlevel%"
pause
exit /b %rc%
###POWERSHELL###
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $env:CHAIN_SELF
$cli="$root\image\stable-diffusion.cpp\build\bin\sd-cli.exe"
$dir=Split-Path $env:CHAIN_SELF
$utf=New-Object System.Text.UTF8Encoding($true)
function ask($name,$default){$v=Read-Host "$name [$default]";if(!$v){return $default};return $v.Trim()}
function checkStrength([string]$v){if($v -notmatch '^(0(\.\d+)?|1(\.0+)?)$'){throw "Invalid strength: $v. Use 0.35 etc."}}
function newSeed {Get-Random -Minimum 1 -Maximum 2147483647}
if(!(Test-Path -LiteralPath $cli)){throw "Missing $cli"}
$models=@(Get-ChildItem -LiteralPath "$root\models" -Filter '*.safetensors' -File | Sort-Object Name)
if(!$models.Count){throw 'No models found'}
$pref='wailllustriousSDXL_v170.safetensors';$last="$dir\chain_model.txt"
if(Test-Path -LiteralPath $last){$pref=[IO.File]::ReadAllText($last).Trim()}
$def=1
for($i=0;$i -lt $models.Count;$i++){Write-Host ($i+1) $models[$i].Name;if($models[$i].Name -eq $pref){$def=$i+1}}
[int]$pick=ask 'SDXL checkpoint number' $def
if($pick -lt 1 -or $pick -gt $models.Count){throw 'Invalid model'}
$model=$models[$pick-1];[IO.File]::WriteAllText($last,$model.Name,$utf)
$mode=ask '1 previous frame | 2 same original | 3 independent text-to-image' '1'
if($mode -notin '1','2','3'){throw 'Invalid mode'}
$w=1024;$h=1024;$src='';$strength='0.35'
if($mode -ne '3'){
 $src=$env:CHAIN_INPUT
 if(!$src){$src=(Read-Host 'Source PNG/JPG full path').Trim().Trim('"')}
 $src=(Get-Item -LiteralPath $src).FullName
 Add-Type -AssemblyName System.Drawing
 $im=[Drawing.Image]::FromFile($src)
 try{$k=[math]::Min(1.0,1024.0/[math]::Max($im.Width,$im.Height));$w=[math]::Max(8.0,8*[math]::Floor($im.Width*$k/8));$h=[math]::Max(8.0,8*[math]::Floor($im.Height*$k/8))}finally{$im.Dispose()}
 $strength=ask 'Default strength' '0.35';checkStrength $strength
}
$seed=ask 'Fixed seed, 0 random once, R random each frame' '42'
if($seed -eq '0'){$seed=newSeed}
if($seed -ne 'R' -and ($seed -notmatch '^\d{1,10}$' -or [long]$seed -gt 2147483646)){throw 'Invalid seed'}
$out=Join-Path "$root\out" ('chain_'+(Get-Date -Format yyyyMMdd_HHmmss_fff))
[void][IO.Directory]::CreateDirectory($out)
$negFile=Join-Path $dir 'chain_negative.txt'
if(!(Test-Path -LiteralPath $negFile)){[IO.File]::WriteAllText($negFile,'lowres, worst quality, bad anatomy, bad hands, text, watermark',$utf)}
$file=Join-Path $out 'prompts.txt'
[IO.File]::WriteAllText($file,@'
# UTF-8. One prompt per line. Lines starting with # are ignored.
# Optional common prompt: BASE: fixed camera, same background
# Optional per-frame settings: strength | seed | prompt
# 0.30 | 42 | eyes open
# 0.35 | R | slight smile
# Use - for default: - | - | looking up
# For a first test, enter just 2 lines below.

'@,$utf)
Write-Host "Output: $out`nOptional negative prompt file: $negFile"
Start-Process notepad.exe -ArgumentList ('"'+$file+'"')
[void](Read-Host 'Save prompts.txt, then press Enter here')
$neg=[IO.File]::ReadAllText($negFile).Trim() -replace '[\r\n]+',' '
$base='';$jobs=@()
foreach($line in [IO.File]::ReadAllLines($file)){
 $p=$line.Trim();if(!$p -or $p.StartsWith('#')){continue}
 if($p.StartsWith('BASE:')){$base=$p.Substring(5).Trim();continue}
 $s=$strength;$n=$seed
 if($p.Contains('|')){
  $a=$p.Split('|');if($a.Count -ne 3){throw "Expected strength | seed | prompt: $p"}
  if($a[0].Trim() -ne '-'){$s=$a[0].Trim()};if($a[1].Trim() -ne '-'){$n=$a[1].Trim()};$p=$a[2].Trim()
 }
 checkStrength $s
 if($n -eq 'R' -or $n -eq '0'){$n=newSeed}
 if($n -notmatch '^\d{1,10}$' -or [long]$n -gt 2147483646 -or !$p){throw "Bad line: $line"}
 if($base){$p="$base, $p"}
 if($p.Contains('"') -or $neg.Contains('"')){throw 'Remove double quotes from prompts (Windows PowerShell limitation)'}
 $jobs+=[pscustomobject]@{Frame=$jobs.Count+1;Seed=$n;Strength=$s;Prompt=$p}
}
if(!$jobs.Count){throw 'Empty prompt list'}
$jobs | Export-Csv "$out\frames.csv" -Encoding UTF8 -NoTypeInformation
[IO.File]::WriteAllText("$out\settings.txt","Model=$($model.Name)`r`nMode=$mode`r`nSource=$src`r`nCanvas=${w}x${h}`r`nSteps=24 CFG=6 Euler_a`r`nNegative=$neg",$utf)
Write-Host "Queued: $($jobs.Count) frames, ${w}x${h}"
$prev=$src
foreach($j in $jobs){
 $dest=Join-Path $out ('frame_{0:D6}.png' -f $j.Frame)
 $params=@('-m',$model.FullName,'-p',$j.Prompt,'--seed',([string]$j.Seed),'--steps','24','--cfg-scale','6.0','--sampling-method','euler_a','--clip-on-cpu','--vae-on-cpu','-W',"$w",'-H',"$h",'-o',$dest)
 if($neg){$params+=@('-n',$neg)}
 if($mode -ne '3'){$params+=@('--init-img',$prev,'--strength',$j.Strength)}
 Write-Host "Frame $($j.Frame)/$($jobs.Count), seed $($j.Seed)"
 & $cli @params
 if($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $dest) -or (Get-Item -LiteralPath $dest).Length -eq 0){throw "Stopped at frame $($j.Frame). Earlier frames saved: $out"}
 if($mode -eq '1'){$prev=$dest}
}
Write-Host "Done: $out"
