param(
    [string]$Camera = "",
    [int]$RtspPort = 8554,
    [string]$StreamPath = "live",
    [string]$Resolution = "1280x720",
    [int]$Fps = 25
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot

# 1. Locate ffmpeg (prefer PATH, fall back to .venv imageio-ffmpeg binary)
$ffmpeg = $null
$cmd = Get-Command ffmpeg -ErrorAction SilentlyContinue
if ($cmd) {
    $ffmpeg = $cmd.Source
} else {
    $venvPy = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    if (Test-Path $venvPy) {
        $ffmpeg = & $venvPy -c "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())" 2>$null
    }
}

if (-not $ffmpeg -or -not (Test-Path $ffmpeg)) {
    Write-Error "Could not find ffmpeg. Install ffmpeg or activate .venv with imageio-ffmpeg."
    exit 1
}

# 2. Auto-detect first DirectShow video device if -Camera was not provided
if (-not $Camera) {
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $probe = & $ffmpeg -list_devices true -f dshow -i dummy 2>&1 | Out-String
    $ErrorActionPreference = $prevEap
    $match = [regex]::Match($probe, '"([^"]+)"\s*\(video\)')
    if (-not $match.Success) {
        Write-Error "No DirectShow video camera found. Pass -Camera `"Your Camera Name`" explicitly."
        exit 1
    }
    $Camera = $match.Groups[1].Value
}

# 3. Ensure MediaMTX RTSP server is running (reuse Terraform container if present)
$containerName = "sentinelloop-mediamtx"
$running = docker ps --filter "name=^/${containerName}$" --format "{{.Names}}" 2>$null
$startedTemp = $false
if (-not $running) {
    Write-Host "Starting temporary MediaMTX RTSP server on port $RtspPort..." -ForegroundColor Cyan
    docker run -d --rm --name $containerName -p "${RtspPort}:8554" bluenviron/mediamtx:latest | Out-Null
    $startedTemp = $true
    Start-Sleep -Seconds 2
}

$targetUrl = "rtsp://127.0.0.1:${RtspPort}/${StreamPath}"
Write-Host ""
Write-Host "Streaming Windows camera '$Camera' -> $targetUrl" -ForegroundColor Green
Write-Host "In the Dockerized UI (RTSP tab), use:" -ForegroundColor Yellow
Write-Host "  rtsp://host.docker.internal:${RtspPort}/${StreamPath}" -ForegroundColor White
Write-Host "Press Ctrl+C to stop." -ForegroundColor DarkGray
Write-Host ""

try {
    $ErrorActionPreference = "Continue"
    & $ffmpeg -hide_banner -loglevel warning `
        -f dshow -rtbufsize 100M -i "video=$Camera" `
        -c:v libx264 -preset ultrafast -tune zerolatency -g 15 -bf 0 -pix_fmt yuv420p `
        -fflags nobuffer -flags low_delay `
        -f rtsp -rtsp_transport tcp $targetUrl
} finally {
    if ($startedTemp) {
        Write-Host "Stopping temporary MediaMTX container..." -ForegroundColor DarkGray
        docker stop $containerName 2>$null | Out-Null
    }
}
