[CmdletBinding()]
param([switch]$Offline)
$ErrorActionPreference='Stop'
Push-Location -LiteralPath $PSScriptRoot
$oldPassword=$env:EP_DB_PASSWORD
try {
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {throw '请安装 Docker Desktop 与 Compose。'}
docker version --format 'Docker engine {{.Server.Version}}'
if ($LASTEXITCODE) {throw '请启动 Docker Desktop 的 Linux 引擎后重试。'}
docker compose version
if ($LASTEXITCODE) {throw 'Docker Compose 不可用。'}
if ($Offline) {
    foreach ($image in @('postgres:17-alpine','estatepilot-api:0.1.0','estatepilot-web:0.1.0')) {
        docker image inspect --format '{{.Id}}' $image
        if ($LASTEXITCODE) {throw "缺少离线镜像 $image"}
    }
}
$env:EP_DB_PASSWORD='config-check-only'
docker compose config --quiet
if ($LASTEXITCODE) {throw '配置检查未通过。'}
Write-Host '环境预检通过。'
} finally { $env:EP_DB_PASSWORD=$oldPassword; Pop-Location }
