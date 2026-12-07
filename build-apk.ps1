<#
.SYNOPSIS
  Builds the Android version of the clock (for a Nook): android\build\author-clock.apk

.DESCRIPTION
  Packs the quotes, downloaded covers, fonts and the settings from config.toml
  into the app, then compiles it inside a Docker container, so nothing Android
  needs installing on this PC. Docker Desktop must be running.

  The first run downloads the build tools (about 1 GB) and takes a few minutes.

.EXAMPLE
  .\build-apk.ps1
  .\build-apk.ps1 -Install     # also install it on the Nook plugged in over USB
#>
param([switch]$Install)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { $python = 'python' }

& $python (Join-Path $root 'android\prepare_assets.py')
if ($LASTEXITCODE) { throw 'Packing the assets failed.' }

docker build -q -t author-clock-android (Join-Path $root 'android') | Out-Null
if ($LASTEXITCODE) { throw 'Building the Docker image failed. Is Docker Desktop running?' }
docker run --rm -v "${root}:/work" author-clock-android bash build.sh
if ($LASTEXITCODE) { throw 'Building the APK failed.' }

$apk = Join-Path $root 'android\build\author-clock.apk'
if ($Install) {
    adb install -r $apk
    if ($LASTEXITCODE) { throw 'adb install failed. Is USB debugging on and the Nook plugged in?' }
    adb shell am start -n org.authorclock/.ClockActivity
}
Write-Host "APK: $apk"
