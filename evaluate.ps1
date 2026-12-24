$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    Write-Host '仅运行本地规则、开发题及判分检查，不访问外部模型。'
    uv run --project api --frozen python evaluation/check.py
    if ($LASTEXITCODE) { throw "离线检查失败，退出码 $LASTEXITCODE" }
    foreach ($script in @('ui50/live/verify.py', 'journey/verify.py', 'regression/verify.py')) {
        uv run --project api --frozen python "evaluation/$script"
        if ($LASTEXITCODE) { throw "复核失败 $script" }
    }
    uv run --project api --frozen python evaluation/paired/summarize.py --verify evaluation/paired
    if ($LASTEXITCODE) { throw "配对实验汇总与明细不一致" }
} finally { Pop-Location }
