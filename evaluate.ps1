$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    Write-Host '仅运行本地规则、开发题及判分检查，不访问外部模型。'
    uv run --project api --frozen python evaluation/check.py
    if ($LASTEXITCODE) { throw "离线检查失败，退出码 $LASTEXITCODE" }
} finally { Pop-Location }
