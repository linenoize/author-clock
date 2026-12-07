<#
.SYNOPSIS
    Copies the author clock onto a freshly flashed Raspberry Pi OS SD card.

.DESCRIPTION
    Run this after Raspberry Pi Imager has written the card. Imager ejects the
    card when it finishes, so pull it out and push it back in first; Windows
    then shows its small FAT partition as a drive labelled "bootfs".

    The files land in <bootfs>\author-clock, which the Pi sees as
    /boot/firmware/author-clock. Nothing else on the card is changed.

.PARAMETER Drive
    Drive letter of the bootfs partition (e.g. E). Found automatically if omitted.
#>
param([string]$Drive)

$ErrorActionPreference = 'Stop'
$source = $PSScriptRoot

if ($Drive) {
    $root = "$($Drive.TrimEnd(':', '\')):\"
} else {
    $volumes = @(Get-Volume | Where-Object { $_.FileSystemLabel -eq 'bootfs' -and $_.DriveLetter })
    if ($volumes.Count -eq 0) {
        throw "No drive labelled 'bootfs' found. Re-insert the SD card, or pass -Drive E (its drive letter)."
    }
    if ($volumes.Count -gt 1) {
        throw "More than one 'bootfs' drive found ($($volumes.DriveLetter -join ', ')). Pass -Drive with the right letter."
    }
    $root = "$($volumes[0].DriveLetter):\"
}

if (-not (Test-Path (Join-Path $root 'config.txt'))) {
    throw "$root does not look like a Raspberry Pi boot partition (no config.txt)."
}

$dest = Join-Path $root 'author-clock'
Write-Host "Copying author clock to $dest"
if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }
New-Item -ItemType Directory -Path $dest | Out-Null
Copy-Item -Recurse (Join-Path $source 'authorclock') $dest
Copy-Item -Recurse (Join-Path $source 'deploy') $dest
Copy-Item (Join-Path $source 'config.toml') $dest
Get-ChildItem -Path $dest -Recurse -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force

Write-Host ''
Write-Host 'Done. Next:'
Write-Host '  1. Eject the card, put it in the Pi (HAT attached, switches: Display Config B, Interface Config 0), power on.'
Write-Host '  2. Give the first boot a few minutes, then:  ssh <user>@authorclock.local'
Write-Host '  3. On the Pi:  sudo bash /boot/firmware/author-clock/deploy/install.sh'
