# Stop FinAlly (Windows PowerShell). Safe to run repeatedly. The data volume is kept.

# See start_windows.ps1 for why this is not "Stop".
$ErrorActionPreference = "Continue"

$ContainerName = if ($env:FINALLY_CONTAINER) { $env:FINALLY_CONTAINER } else { "finally" }

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host "Docker is not available. Install Docker, then try again."
    exit 1
}
docker info 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Docker is not running. Start Docker, then try again."
    exit 1
}

docker container inspect $ContainerName 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "FinAlly is not running."
    exit 0
}

docker stop $ContainerName | Out-Null
if ($LASTEXITCODE -eq 0) { docker rm $ContainerName | Out-Null }
if ($LASTEXITCODE -ne 0) {
    Write-Host "ERROR: could not stop FinAlly (docker exit code $LASTEXITCODE)."
    exit 1
}
Write-Host "FinAlly stopped. Your data is kept in the Docker volume."
exit 0
