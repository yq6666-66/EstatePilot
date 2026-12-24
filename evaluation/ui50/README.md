# 50 个模拟业务任务的配对回归

脚本对两个本地版本逐一执行相同的 A01 至 E10。每组各用一个临时数据库，组内每题使用独立的浏览器上下文和新的游客空间。只允许访问正在受测的回环端口，拦截模型运行与连接测试。真实模型的准确率、价格和真人耗时不在此处测量。

## 复现

使用 PowerShell 7、Docker、Git、uv、Node 24 和已安装的 Microsoft Edge。使用本项目的锁文件。以下命令从仓库根目录运行，旧版放在新目录，保留当前工作区。两轮各占用 18921 至 18925，依次运行。建议至少预留 2 GB 空间。

```powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$p = '.local/ui50-' + (Get-Date -Format yyyyMMdd-HHmmss)
New-Item -ItemType Directory -Path $p | Out-Null
git archive --format=zip --output="$p/source.zip" afb581f250fac93b9dc3d16e476e3fa18f6968d2 api web
Expand-Archive -LiteralPath "$p/source.zip" -DestinationPath "$p/old"
uv sync --project api --frozen
docker pull postgres:17-alpine
foreach ($dir in @("$p/old/web",'web')) {
  Push-Location $dir
  try {
    npm ci --no-fund --no-audit
    npm run build
  } finally { Pop-Location }
}
$python = 'api/.venv/Scripts/python.exe'
& $python -X utf8 evaluation/ui50/serve.py "$p/before" --source "$p/old"
& $python -X utf8 evaluation/ui50/serve.py "$p/after"
& $python -X utf8 evaluation/ui50/compare.py "$p/before" "$p/after" "$p/results"
```

两版的后端依赖和示例数据相同。复现本次结果时使用含有本报告的提交，避免把后续新改动混入。PostgreSQL 镜像标签可变，原环境摘要见[结果报告](../../07-质量与风险/50样本同条件回归.md)。每轮结束后清理本轮创建的临时容器，保留浏览器记录。公开结果不包含游客会话、访问令牌或可复用的登录材料。

## 如何核对

1. `serve.py` 在每组运行结束后核验试用空间数、去重空间数和真实模型尝试数。单组应为 10、10、0。服务不连接本地长期业务数据库。
2. `run.cjs` 从 A 至 E 启动各组操作。每个样本输出 `events.jsonl` 和全页截图。两版用相同的按钮定位、等待时间与成功判据。中文户型未生效时才按原路径补填数字，同一时刻交接跳到另一条时先记录问题再重新选中。
3. `compare.py` 拒绝缺失、重试、多余样本、脚本摘要不一致、浏览器或视口差异、请求错误、确认次数不符和业务结论不一致。两版各有 50 个样本，每版预期成功确认 53 次。比较失败时查看原始记录，不挑选成功的尝试。
4. `paired.csv` 分开列出原六项问题和全部观察。`paired.json` 另存原始字段值、标签裁切宽度、证据编号、交接检查、构建入口与脚本摘要。若修复后仍有观察项，程序会先保留输出再以非零状态退出。公共仓库保留[逐样本结果](paired.csv)，大体积截图和日志保存在本机。

## 用例边界

| 组别 | 检查内容 |
| --- | --- |
| A | 固定多轮样例，明确采纳或不采纳预算例外。检查 4 个字段的原文位置、4 套关键房源和详情、对比或试算。 |
| B | 手工录入 3 至 4 个字段，核对预览和定稿。B01 与 B02 首次用中文输入户型，其余使用数字。 |
| C | 先测四个标签的边界，再切换登记沟通和提醒。核对取消重审、带看历史、重进日程和唯一新增项。C01 另查客户动态和工作台。 |
| D | 同一组种子任务按经纪人和统计时点核对。另查待测、未知成本、指标口径和预约发送指标。 |
| E | 切换两个经纪人，核对交接前后责任、原任务、退回说明、回执和权限。E07 与 E08 再次发起，E10 保留待接收。 |

单次样本成功表示完成既定业务断言，过程中仍可能需要补救。步骤日志包含固定等待、截图和并行调度，不能用来估计真人节时率。
