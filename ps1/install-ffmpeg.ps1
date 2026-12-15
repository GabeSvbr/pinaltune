# Installs ffmpeg for the YouTube downloader (needed to merge video+audio and to make MP3).
# Called by build_exe.bat. Safe to run again: does nothing when ffmpeg is already there.
# Same folder ani-cli uses (%LOCALAPPDATA%\ffmpeg_custom), which Pinaltune already searches.
$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$ffmpegDir = Join-Path $env:LOCALAPPDATA 'ffmpeg_custom'

function Test-Ffmpeg {
    if (Get-Command ffmpeg -ErrorAction SilentlyContinue) { return $true }
    if (Test-Path $ffmpegDir) {
        return [bool](Get-ChildItem -Path $ffmpegDir -Filter 'ffmpeg.exe' -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1)
    }
    return $false
}

if (Test-Ffmpeg) { Write-Host '[ok] ffmpeg is already installed.'; exit 0 }

# 1) official BtbN build from GitHub (no admin needed)
try {
    $url = 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip'
    $zip = Join-Path $env:TEMP 'pinaltune-ffmpeg-win64-gpl.zip'
    Write-Host 'Downloading ffmpeg (about 150 MB)...'
    $ProgressPreference = 'SilentlyContinue'
    Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
    if (Test-Path $ffmpegDir) { Remove-Item $ffmpegDir -Recurse -Force }
    Expand-Archive -Path $zip -DestinationPath $ffmpegDir -Force
    Remove-Item $zip -Force -ErrorAction SilentlyContinue
    if (Test-Ffmpeg) { Write-Host "[ok] ffmpeg installed in $ffmpegDir"; exit 0 }
} catch {
    Write-Host "[warning] GitHub download failed: $($_.Exception.Message)"
}

# 2) winget as a fallback
if (Get-Command winget -ErrorAction SilentlyContinue) {
    Write-Host 'Trying winget (Gyan.FFmpeg)...'
    winget install -e --id Gyan.FFmpeg --silent --accept-source-agreements --accept-package-agreements
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = "$machine;$user"
    if (Test-Ffmpeg) { Write-Host '[ok] ffmpeg installed with winget.'; exit 0 }
}

Write-Host '[error] could not install ffmpeg. Use Setup Options > Install/Manage ani-cli (it installs ffmpeg).'
exit 1
