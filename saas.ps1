#requires -Version 7.2
[CmdletBinding()]
param([ValidateSet('start','stop','status','backup','restore-test')][string]$Action='start',
      [ValidateRange(1024,65535)][int]$Port=8090,[switch]$Offline)
$ErrorActionPreference='Stop'
Push-Location -LiteralPath $PSScriptRoot
$saved=@($env:EP_DB_PASSWORD,$env:EP_PLATFORM_PASSWORD,$env:EP_PORT,$env:EP_MODEL_MASTER_KEY)
function Invoke-EstateCompose {
    docker compose -f compose.saas.yaml @args
    if ($LASTEXITCODE) { throw "企业环境命令失败，退出码 $LASTEXITCODE" }
}
try {
    $folder=Join-Path $PSScriptRoot '.local'
    $file=Join-Path $folder 'saas.env'
    if (!(Test-Path -LiteralPath $file)) {
        if ($Action -ne 'start') { throw '当前目录下尚未初始化企业版。' }
        New-Item -ItemType Directory -Path $folder -Force | Out-Null
        $pass=[Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(24))
        $admin=[Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(18))
        "EP_DB_PASSWORD=$pass`nEP_PLATFORM_PASSWORD=$admin" | Set-Content -LiteralPath $file -Encoding ascii -NoNewline
    }
    $config=ConvertFrom-StringData (Get-Content -LiteralPath $file -Raw)
    $vault=Join-Path $folder 'model-master.key'
    if ($Action -eq 'start' -and !(Test-Path -LiteralPath $vault)) {
        $secret=[Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
        $secret | Out-File -LiteralPath $vault -Encoding ascii -NoNewline -NoClobber
    }
    if (Test-Path -LiteralPath $vault) {
        $env:EP_MODEL_MASTER_KEY=(Get-Content -LiteralPath $vault -Raw).Trim()
    }
    $env:EP_DB_PASSWORD=$config.EP_DB_PASSWORD
    $env:EP_PLATFORM_PASSWORD=$config.EP_PLATFORM_PASSWORD
    $env:EP_PORT="$Port"
    switch ($Action) {
        'start' {
            if ($Offline) { Invoke-EstateCompose up -d --no-build --pull never --wait }
            else { Invoke-EstateCompose up -d --build --wait }
            $url="http://127.0.0.1:$Port"
            if ((Invoke-RestMethod "$url/api/v1/health").env -ne 'saas') {throw '企业版未就绪。'}
            Write-Host "EstatePilot 企业试点 · $url · 管理员 operator · 初始口令保存在 .local/saas.env"
        }
        'stop' { Invoke-EstateCompose stop }
        'status' { Invoke-EstateCompose ps }
        { $_ -in 'backup','restore-test' } {
            $stamp=Get-Date -Format 'yyyyMMdd-HHmmss-fff'
            $path=".local/saas-$stamp.dump"
            Invoke-EstateCompose exec -T db pg_dump -U estatepilot -Fc -f "/tmp/$stamp.dump" estatepilot_saas
            Invoke-EstateCompose cp "db:/tmp/$stamp.dump" $path
            Write-Host "已保存受限副本 $path"
            if ($Action -eq 'restore-test') {
                $testDb='ep_restore_'+[Guid]::NewGuid().ToString('N')
                Invoke-EstateCompose exec -T db createdb -U estatepilot $testDb
                try {
                    Invoke-EstateCompose exec -T db pg_restore --exit-on-error --no-owner -U estatepilot -d $testDb "/tmp/$stamp.dump"
                    Invoke-EstateCompose exec -T db psql -v ON_ERROR_STOP=1 -U estatepilot -d $testDb -c 'SELECT count(*) AS restored_workspaces FROM public.ep_workspaces; SELECT count(*) AS sample_listings FROM public.listings;'
                } finally { Invoke-EstateCompose exec -T db dropdb -U estatepilot $testDb }
            }
        }
    }
} finally {
    $env:EP_DB_PASSWORD,$env:EP_PLATFORM_PASSWORD,$env:EP_PORT,$env:EP_MODEL_MASTER_KEY=$saved
    Pop-Location
}
