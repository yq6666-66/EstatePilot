#requires -Version 7.2
[CmdletBinding()]
param([switch]$Offline,[ValidateRange(1024,65535)][int]$Port=8080,[ValidatePattern('^[a-z][a-z0-9-]{0,24}$')][string]$Instance='demo')
$ErrorActionPreference='Stop'
Push-Location -LiteralPath $PSScriptRoot
$oldPassword=$env:EP_DB_PASSWORD
$oldPort=$env:EP_PORT
$oldName=$env:EP_INSTANCE
try {
    $Instance=$Instance.ToLowerInvariant()
    $env:EP_INSTANCE=$Instance
    $env:EP_PORT="$Port"
    & .\check.ps1 -Offline:$Offline
    $env:EP_DB_PASSWORD='port-check-only'
    $existing=docker compose -p "estatepilot-$Instance" ps -q web
    $running=$existing -and ((docker compose -p "estatepilot-$Instance" port web 8080) -eq "127.0.0.1:$Port")
    if (!$running -and (Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)) {throw "端口 $Port 已占用，请使用 -Port 指定其他端口。"}
    $dir=Join-Path $PSScriptRoot '.local'
    [void][IO.Directory]::CreateDirectory($dir)
    $file=Join-Path $dir "$Instance.password"
    if (!(Test-Path -LiteralPath $file)) {
        $buf=New-Object byte[] 32
        [Security.Cryptography.RandomNumberGenerator]::Fill($buf)
        [IO.File]::WriteAllText($file,[Convert]::ToHexString($buf))
    }
    $env:EP_DB_PASSWORD=[IO.File]::ReadAllText($file).Trim()
    if ($env:EP_DB_PASSWORD -notmatch '^[0-9A-F]{64}$'){throw '本机演示库凭据格式错误。'}
    if ($Offline){docker compose -p "estatepilot-$Instance" up --detach --wait --wait-timeout 160 --no-build --pull never}
    else {docker compose -p "estatepilot-$Instance" up --detach --wait --wait-timeout 160 --build}
    if ($LASTEXITCODE){throw '容器启动失败，请核对上方阶段。保留数据库与 .local 以便排查。'}
    $url="http://127.0.0.1:$Port"
    $h=Invoke-RestMethod -Uri "$url/api/v1/health" -TimeoutSec 10
    if ($h.instance -ne $Instance -or $h.env -ne 'demo' -or $h.database -ne 'postgresql' -or $h.listings -lt 300){throw '演示库未就绪。'}
    if ((Invoke-WebRequest -Uri $url -TimeoutSec 10).StatusCode -ne 200){throw '前端未就绪。'}
    Write-Host "EstatePilot · $Instance · 样例回放 · $($h.listings) 套模拟房源 · $url"
} finally { $env:EP_DB_PASSWORD=$oldPassword; $env:EP_PORT=$oldPort; $env:EP_INSTANCE=$oldName; Pop-Location }
