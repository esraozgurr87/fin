# Start FinAlly in Docker (Windows PowerShell). Safe to run repeatedly: an
# existing container is replaced, and data is kept in the volume.
# Usage: scripts\start_windows.ps1 [-Build]   (--build also works)
param([switch]$Build)

# Not "Stop": Windows PowerShell 5.1 would then treat redirected stderr from docker
# as a fatal error. Exit codes from docker are checked explicitly instead.
$ErrorActionPreference = "Continue"

function Get-Setting($Name, $Default) {
    $value = [Environment]::GetEnvironmentVariable($Name)
    if ($value) { $value } else { $Default }
}

function Assert-Docker($Action) {
    if ($LASTEXITCODE -ne 0) {
        Write-Host "ERROR: $Action failed (docker exit code $LASTEXITCODE)."
        exit 1
    }
}

$ContainerName = Get-Setting "FINALLY_CONTAINER" "finally"
$ImageName = Get-Setting "FINALLY_IMAGE" "finally"
$VolumeName = Get-Setting "FINALLY_VOLUME" "finally-data"
$Port = Get-Setting "FINALLY_PORT" "8000"
$HealthTimeout = 60
$Url = "http://localhost:$Port"

foreach ($arg in $args) {
    if ($arg -eq "--build") {
        $Build = $true
    } else {
        Write-Host "Unknown option: $arg (usage: start_windows.ps1 [-Build])"
        exit 2
    }
}

$Root = Split-Path -Parent $PSScriptRoot
$EnvFile = Join-Path $Root ".env"

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host "Docker is not available. Install Docker, then try again."
    exit 1
}
docker info 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Docker is not running. Start Docker, then try again."
    exit 1
}

if (-not (Test-Path $EnvFile)) {
    Copy-Item (Join-Path $Root ".env.example") $EnvFile -ErrorAction Stop
    Write-Host "NOTICE: no .env file found, so one was created from .env.example."
    Write-Host "        Set OPENROUTER_API_KEY in .env and run this script again to use the AI chat."
}

# Build if image doesn't exist or -Build flag passed
if (-not $Build) {
    docker image inspect $ImageName 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) { $Build = $true }
}
if ($Build) {
    Write-Host "Building image..."
    docker build -t $ImageName $Root
    Assert-Docker "Building the image"
}

# Replace any existing container
docker container inspect $ContainerName 2>$null | Out-Null
if ($LASTEXITCODE -eq 0) {
    docker stop $ContainerName | Out-Null
    Assert-Docker "Stopping the existing container"
    docker rm $ContainerName | Out-Null
    Assert-Docker "Removing the existing container"
}

docker run -d `
    --name $ContainerName `
    -p "${Port}:8000" `
    -v "${VolumeName}:/app/db" `
    --env-file $EnvFile `
    $ImageName | Out-Null
Assert-Docker "Starting the container"

# Wait for the image's HEALTHCHECK to pass
Write-Host "Waiting for FinAlly to be ready..."
$deadline = (Get-Date).AddSeconds($HealthTimeout)
while ($true) {
    $state = docker container inspect --format '{{.State.Status}}/{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' $ContainerName
    Assert-Docker "Inspecting the container"
    if ($state -eq "running/healthy") { break }
    if ($state -eq "running/none") {
        Write-Host "This image has no health check. Run again with -Build to update it."
        exit 1
    }
    if ($state -ne "running/starting" -or (Get-Date) -ge $deadline) {
        Write-Host "FinAlly did not become ready (state: $state). Recent logs:"
        docker logs --tail 30 $ContainerName
        exit 1
    }
    Start-Sleep -Seconds 1
}

Write-Host "FinAlly running at $Url"

# Failing to open a browser is not an error
try { Start-Process $Url -ErrorAction Stop } catch { Write-Host "Open $Url in your browser." }
exit 0
