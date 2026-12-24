[CmdletBinding()]
param([ValidatePattern('^[a-z][a-z0-9-]{0,24}$')][string]$Instance='demo')
$ErrorActionPreference='Stop'
Push-Location -LiteralPath $PSScriptRoot
$old=$env:EP_DB_PASSWORD
try {
    $env:EP_DB_PASSWORD='stop-only'
    docker compose -p "estatepilot-$($Instance.ToLowerInvariant())" stop
    if ($LASTEXITCODE) {throw '停止失败。'}
} finally {$env:EP_DB_PASSWORD=$old; Pop-Location}
