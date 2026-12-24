#requires -Version 7.2
[CmdletBinding()]
param([switch]$SkipPostgres, [switch]$InstallWeb)
$ErrorActionPreference = 'Stop'
$oldTest = $env:EP_TEST_POSTGRES_URL
$oldSaas = $env:EP_TEST_SAAS_URL
$oldSharing = $env:EP_TEST_SHARING_URL
$oldCenter = $env:EP_TEST_CENTER_URL
$oldPortal = $env:EP_TEST_PORTAL_URL
$oldConnections = $env:EP_TEST_CONNECTIONS_URL
$oldBase = $env:EP_BASE_URL
$oldPass = $env:POSTGRES_PASSWORD
$container = $null
$stage = '准备环境'
function Assert-StagePassed {
    if ($LASTEXITCODE -ne 0) { throw "$stage 失败，退出码 $LASTEXITCODE" }
}
Push-Location -LiteralPath $PSScriptRoot
try {
    $env:EP_BASE_URL = $null
    $env:EP_TEST_POSTGRES_URL = $null
    $env:EP_TEST_CONNECTIONS_URL = $null
    $env:EP_TEST_SAAS_URL = $env:EP_TEST_SHARING_URL = $env:EP_TEST_CENTER_URL = $null
    $stage = '后端依赖与静态检查'
    uv sync --project api --frozen
    Assert-StagePassed
    uv run --project api --frozen ruff check api/app api/tests api/migrations evaluation
    Assert-StagePassed
    if (!$SkipPostgres) {
        $stage = 'PostgreSQL 隔离测试'
        $env:POSTGRES_PASSWORD = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
        $container = docker run --rm -d -e POSTGRES_PASSWORD -e POSTGRES_DB=estatepilot_test -p 127.0.0.1::5432 postgres:17-alpine
        Assert-StagePassed
        $port = (docker port $container 5432/tcp).Split(':')[-1]
        Assert-StagePassed
        for ($n=0; $n -lt 45; $n++) {
            docker exec $container pg_isready -q -h 127.0.0.1 -U postgres -d estatepilot_test
            if (!$LASTEXITCODE) { break }
            Start-Sleep -Seconds 1
        }
        Assert-StagePassed
        $env:EP_TEST_POSTGRES_URL = "postgresql+psycopg://postgres:$($env:POSTGRES_PASSWORD)@127.0.0.1:$port/estatepilot_test"
        foreach ($suite in @('saas','sharing','center','connections','portal')) {
            $testDb = "ep_${suite}_test"
            docker exec $container createdb -U postgres $testDb
            Assert-StagePassed
            Set-Item -LiteralPath "Env:EP_TEST_$($suite.ToUpperInvariant())_URL" -Value $env:EP_TEST_POSTGRES_URL.Replace("estatepilot_test",$testDb)
        }
    }
    $stage = '后端业务测试'
    uv run --project api --frozen python -m pytest api/tests -q
    Assert-StagePassed
    $stage = '固定样例与评分复算'
    & .\evaluate.ps1
    $stage = '前端依赖'
    Set-Location -LiteralPath (Join-Path $PSScriptRoot 'web')
    if ($InstallWeb -or !(Test-Path 'node_modules/.package-lock.json')) {
        npm ci --no-audit --no-fund
        Assert-StagePassed
    }
    foreach ($name in @('lint','test','build','e2e')) {
        $stage = "前端 $name"
        npm run $name
        Assert-StagePassed
    }
    if ($SkipPostgres) { Write-Warning '本次按参数跳过 PostgreSQL 及企业浏览器测试。' }
    else {
        $stage = '隔离企业空间浏览器测试'
        Set-Location -LiteralPath $PSScriptRoot
        uv run --project api --frozen python evaluation/portal_browser.py
        Assert-StagePassed
    }
    Write-Host '所选检查全部完成。'
} finally {
    if ($container -match '^[0-9a-f]{64}$') { docker stop $container | Out-Null }
    $env:EP_TEST_POSTGRES_URL = $oldTest
    $env:EP_TEST_SAAS_URL = $oldSaas
    $env:EP_TEST_SHARING_URL = $oldSharing
    $env:EP_TEST_CENTER_URL = $oldCenter
    $env:EP_TEST_PORTAL_URL = $oldPortal
    $env:EP_TEST_CONNECTIONS_URL = $oldConnections
    $env:EP_BASE_URL = $oldBase
    $env:POSTGRES_PASSWORD = $oldPass
    Pop-Location
}
