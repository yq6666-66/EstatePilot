# EstatePilot 离线检查与判分

运行 `.\evaluate.ps1` 可离线核对[本轮实测](../07-质量与风险/模型回归与独立验证.md)中的公开计数、配对数据和全链回执。比较规则只读取已保存的匿名输出，公开材料不含独立题面或评分底稿。

在仓库根目录执行以下命令。第一条检查开发资料、内置样例、规则边界与判分公式。第二条调用单元测试，外部服务全部以本地模拟响应替代。两者不需要启动数据库、配置模型密钥或登录演示站点。

```powershell
uv run --project api python evaluation/check.py
uv run --project api python -m pytest api/tests/test_domain_matching.py api/tests/test_domain_provider.py -q
```

已准备好虚拟环境时，可直接用 `api\.venv\Scripts\python.exe evaluation\check.py`。校验失败会返回非零退出码。运行时不请求模型，结果只统计本次检查。

## 复算 2026 年 12 月 24 日的公开题实测

打开[实测报告](../07-质量与风险/Skydive走查与公开题实测.md)查看样本、费用及失败原因。下列命令只汇总已发布的[逐题结果](development/run-20261224.jsonl)，不会发起模型调用。

```powershell
$rows = Get-Content evaluation/development/run-20261224.jsonl -Encoding utf8 | ForEach-Object { ConvertFrom-Json $_ }
$rows | Group-Object scope,outcome | Select-Object Name,Count
$rows | Group-Object status | Select-Object Name,Count
($rows | Where-Object gate_blocked).Count
($rows | ForEach-Object { [decimal]$_.cny } | Measure-Object -Sum).Sum
foreach ($field in 'model_ms','http_ms') {
  $ms = $rows.$field | Sort-Object
  [pscustomobject]@{ field=$field; median=($ms[49]+$ms[50])/2; p95=$ms[94]; maximum=$ms[99] }
}
```

若拥有本机受控回执，可运行 `uv run --project api --offline --frozen python evaluation/grade_focus.py .local/sky-d100/results.jsonl --details` 重新核对每道题的候选和引文。输入逐行包含 `id`、`status`、`candidate`，只读已通过业务核验的候选或空结果。公开文件不含候选正文，支持计数与费用复算。更新证据规则后，需回到基线提交对应的规则再验证当时的拦截原因。

## 这次检查覆盖了什么

| 检查对象 | 可复现的结果 | 证据边界 |
| --- | --- | --- |
| 房源快照 | 300 个不同编号，检查去掉编号后是否仍有完全相同的记录 | 全部为虚构房源，另 296 套中两居的起租价为 3550 元，便于复现指定的 4 套决策样例 |
| 需求回放 | 初次咨询、补充预算例外、确认交通三次合并后，与完整回放生成相同档案 | 回放只接受内置原文，不能据此计算模型准确率 |
| 同一批房源 | 三项偏好下澜庭里 92.67，栖桐苑 91.11，松石公寓待核实，云杉里排除。两项偏好下前两套为 89.00 和 86.67 | 高分仅对符合组生效，模拟路线只支持到云港中心的地铁与步行 |
| 规则边界 | 3200、3201、3500、3501 元分别组合步行未知、15、16 分钟，三种养猫政策与两种户型，共 72 种情况。另验确实无解 | 在规则计算时临时改变模拟输入，库存数量不增加 |
| 开发题 | 100 条不同题面、100 个单项建议考点。五类各 20 条 | 只查编号、文本去重、类型和原文引用。未完成人工双审、情节去重或模型作答 |
| 指标复算 | 第 07 项的六题算例核对首次可用、最终可用、漏提、无依据填值、人工修改与空分母处理 | 仅校验公式。模型调用、独立评估、真人参与均为 0，效果待测 |

## 开发题怎样使用

[题面](development/turns.jsonl) 和 [建议考点](development/focus.jsonl) 以编号关联。每条题面从空档案开始，所有轮次均为客户发言，按数组顺序生效。开发题统一以 2026 年 12 月 23 日上午 9 时（东八区）解释相对日期。片段编号由题号加从 1 开始的轮次生成，例如 D13 的最终依据是 D13.3。所有题目仅供拟稿与人工复核，均不允许预约、写档或发送。

考点中的 `field` 为核对字段，`status` 区分明确事实、偏好、必须满足、条件例外、未提及、否定、待定、不限与冲突。`quote` 原样引用最后一轮，未提及的字段留空。测量地铁距离、禁止区域、撤销原条件等题目也用于暴露首版表单的表达限制。单个建议考点不能代表完整答案，不能把开发题加工后填入独立评估分母。独立题的来源隔离和冻结流程见[判分方案](../07-质量与风险/指标口径与判分示例.md)。

## 如何复算字段指标

`score.py` 读取已脱敏、已经人工判定语义的 JSONL。每行只代表一题的一次主评分结果。脚本不连接模型，也不自动认定一份输入具有独立性。先按批次与题面版本核对来源，随后在仓库根目录执行 `uv run --project api python evaluation/score.py .private/records.jsonl`。输出只含总体和五个题型的统计。

```json
{"id":"example","group":"模糊偏好","state":"first","paths":["target","max_rent"],"expected":{"target":{"status":"preference","value":3000}},"draft":{"target":{"status":"preference","value":3000},"max_rent":{"status":"required","value":3200}},"review":"compared","final":{"target":{"status":"preference","value":3000}}}
```

1. 在 `paths` 中登记该题需要核对的字段，含预期为空的字段。核心字段沿用 `score.py` 中的 `CORE`，另支持猫数量、可追问时间及四项条件预算。预算例外须按目的地、交通、分钟数和上限拆开登记。
2. `expected`、`draft`、`final` 分别放规范答案、可用首稿与同输入下的人工定稿。未提及的空字段一律省略。明确待定或不限的字段保留语义和空值。核对前统一同义词、时间和列表顺序，移除展示文案与引用片段。字段对象整体比较，类型、强度、值或条件发生变化均计一次差异。
3. `state` 取 `excluded`、`not_started`、`first`、`repaired`、`timeout`、`failed` 或 `pending`。只有首次可用与修复可用两种情况填写首稿。已启动后失败的应提字段全部计漏提。重复编号或存在待核任务时拒绝输出最终成绩。
4. 可用首稿的 `review` 填 `compared`、`rejected`、`no_final` 或 `changed_input`，仅首项同时提交可比较的定稿。两稿字段并集为空的任务另列。无分母时比率为 `null`，展示时标记待测。

示例中目标价提取正确，无依据增加一项最高租金，人工去除该项，三项结果分别为 1/1、1/1、1/2。这是判分示例。正式报告还需逐项核对题面泄漏、证据质量、真人配对用时、实际执行的预约与消息。

## 独立需求提取评测

### 1. 本机预检

在仓库根目录执行。第一条只读候选集的 `cases.jsonl`，第二条仅运行进程内模拟测试。两者均不读底稿、密钥或平台库，也不请求模型。

```powershell
uv run --project api --offline --frozen python evaluation/batch.py preflight .private/holdout-v1
uv run --project api --offline --frozen python -m pytest api/tests/test_evaluation_runner.py -q
```

[预检器](../api/app/ai/evaluation_inputs.py)只接受仓库 `.private` 下的独立批次目录。每行一题，顶层为 `id、base_date、timezone、existing_profile、turns`。每轮有连续编号 `turn`、有序日期 `date`、说话人 `speaker` 和 `fragments`。每段仅含题内唯一的 `id` 与原话 `text`。按原顺序拼接同轮片段，客户各轮之间换行。仅客户原话进入业务提取请求。题号、日期标签、经纪人发言、原档案、分组与答案均不发送。

预检只显示计数、摘要、版本与价卡上界。核对重复题号、去空白和标点后的重复文本、缺项、时间顺序、敏感信息和请求长度。缺失或不合格、重复、空集均返回非零退出码。**结构通过不能证明题目独立或已经双审。** 有上下文依赖的题需人工复查投影能否独立成立，尤其注意经纪人提问、已有档案和相对日期。仅凭投影不能判断的题不得纳入本协议。原始来源、相似情节和泄漏排查按[判分方案](../07-质量与风险/指标口径与判分示例.md)另行核实。

### 2. 双审、冻结与授权

保留初标原件。在新的本机私有批次目录内放置复核后锁定的 `cases.jsonl`。评分人单独保管 `rubric.jsonl`，每题只含 `id、group、paths、expected`，按上文统一语义值和所有计分路径。保留独立复核、争议裁决、原始来源分组与排除依据。生成进程不读评分文件，只核对预先登记的摘要。

由负责人据实填写 `manifest.json`，不自动生成批准标记。缺少任一项、版本不符或清单多出字段时禁止执行。

| 清单字段 | 核验方式 |
| --- | --- |
| `batch、annotator、reviewer` | 唯一批次代号和两名不同评审的匿名代号。限 1 至 64 个英文字母、数字、下划线或连字符 |
| `planned、cases_sha256、projection_sha256、contract` | 取该目录预检输出的同名项，保留完整对象。冻结题面字节、客户投影、业务请求模板、模型版本与价卡 |
| `max_cost_fen` | 可选。人民币分的正整数，最多 600。按该额度与整批理论上界的较小者控制同一批次的已用、待核与下一次预留。当前两批分别设为 42 分 |
| `group_counts` | 对象，键为上文五类中文全名，每类至少 20 个独立来源，合计等于计划题数。评分时核实分布 |
| `rubric_sha256` | 评分人提供冻结评分文件原始字节的 SHA-256 小写十六进制摘要，换行和编码变化也会使摘要失效 |
| `synthetic、independently_reviewed、adjudicated、leakage_checked、projection_approved、pricing_verified、frozen` | 分别确认合成来源、独立复核、分歧裁决、泄漏排查、实际客户文本投影、计费上界与最终冻结。各项须有真实依据才能填布尔值 `true` |

以下示例中的 `batch-name` 表示已冻结的私有目录。该检查仍离线，只比对题面与清单，输出 `manifest_sha256` 供负责人核准。

```powershell
uv run --project api --offline --frozen python evaluation/batch.py preflight .private/batch-name --frozen
```

### 3. 收费生成

受控服务端使用 `evaluation/batch.py run .private/batch-name`。不得在演示站点或测试任务内启动。按[合规与安全方案](../06-合规与安全/README.md)事先取得费用、留存与外发授权，核实官方服务版本及价格、供应商预算和数据库权限。服务端环境需同时具备 `APP_ENV=evaluation`、`AI_MODE=live`、单独核准的 `EP_APPROVED_EVALUATION_SHA256`、指向平台同一 PostgreSQL 计费库的 `EP_EVALUATION_LEDGER_URL` 和平台密钥存储所用的 `EP_MODEL_MASTER_KEY`。不要将凭据放入命令行、文件或日志。账本连接只需读取模型和连接、读取及写入评测回执，不运行初始化和迁移。

[执行器](../api/app/ai/evaluation_runner.py)仅认平台已验证的 `https://api.deepseek.com`、`deepseek-flash` 及登记版本 `DeepSeek-V4.1-Flash-1214`，使用业务侧 `compatible.prepare` 和 `center.validate_candidate`。登记版本和模型别名无法证明供应商内部权重未变。项目已登记价卡为每百万输入 2 元、输出 8 元，单次最高预留 0.024576 元。100 题逐题一次上界为 2.4576 元。以上属于项目冻结配置，执行前仍要复核适用价格。共享账本同时控制 10 元总额和 6 元评测分池，含其他批次已花费及待核金额。

每题只启动一次。预留提交后才发请求。已启动但格式无效的回复计失败，按实际用量结算。超时、连接失效、用量不明或模型变更时停止后续调用，保留待核预留并标明剩余未启动题。输出 `results.jsonl` 逐行落盘，含清单摘要、题号、状态、回执和可用候选。候选可能含原话引用，仅供本机授权人员核对。命令只显示计数及费用汇总，未结算金额不能当成实付。中断、残缺或重复启动时核对平台原回执，不覆盖文件、不自动补发。旧版 [ApprovedBatch](../api/app/ai/provider.py) 的独立端点白名单仍为空，旧提示词和新业务结果不可混算。

### 4. 生成后单独判分

若出现一次超时导致批次停止，保留原始 `results.jsonl`。核实服务状态、已发回执、剩余额度和原批准范围后，可在同一冻结目录用 `run` 另加 `--resume-sha256` 及原快照摘要显式继续。执行器核对全部已有回执、题序、批次及配置，只启动末尾连续的未发题，另写 `continued.jsonl`。一旦快照或账本不一致即拒绝。不能重发已启动题或取消待核预留。

本轮只做合成数值诊断，未把机器评审登记为人工定稿。受控端运行 `evaluation/regression/numeric.py` 需使用评分副本，含冻结清单、题面、核过的整批回执和独立保存的答案。`--diagnostic` 保留未结算超时和失败分母，不能用来出具正式结论。`--reference` 使用同份已核验回复经过旧规则的输出，不另调用模型。首批与第二批使用相同提示，题型分布相同，每题的应提字段数不同。追溯时以[本轮报告](../07-质量与风险/模型回归与独立验证.md)及代码提交为准。

确认批次关闭并核对回执后，将冻结的 `rubric.jsonl` 放入隔离的评分副本。评分人逐题核对可用候选的 `evidence`、`profile` 和 `unverified`，只用有依据的候选项登记首稿。空档案默认值不能当作提取结果。每份可用首稿须在 `reviews.jsonl` 有一条人工语义记录，包含 `id、receipt_id、draft`。仅在有可比人工定稿时加上 `"review":"compared"` 和真实 `final`。未提供定稿默认 `no_final`，可另按事实填写 `rejected` 或 `changed_input`。不得拿标准答案替代人工定稿。

```powershell
uv run --project api --offline --frozen python evaluation/adjudicate.py .private/batch-name
uv run --project api --offline --frozen python evaluation/score.py .private/batch-name/records.jsonl
```

第一条先核对生成记录，再加载冻结评分口径与人工判定，校验后新建 `records.jsonl` 并输出汇总。第二条可独立复算。评分副本需保留原题面、清单和完整回执。人工判定不齐、回执重复、状态待核、冻结摘要或分组不符均停止。无可比定稿时修改率为 `null`。只覆盖部分样本时披露已启动数与缺口，不能宣称达到独立评估目标。

## 复算真人配对结果

将已经同意、核分和脱敏的记录放在受控目录。运行 `uv run --project api --frozen python evaluation/pairs.py .private/pairs.jsonl`。每行是一轮，必须恰有以下八个字段。

| 字段 | 填法 |
| --- | --- |
| `batch`、`code` | 统一批次和匿名人员代号。同一人同一方式限一轮，不填写联系方式 |
| `arm`、`mode` | `manual/manual` 为手工。辅助组 `assisted` 下，真实调用填 `live`，真实尝试后转手工填 `fallback`，被拦截填 `blocked` 并排除。样例回放不能填报 |
| `state`、`ms` | `saved`、`failed`、`pending` 或 `excluded`，实际全程耗时用正整数毫秒表示 |
| `errors`、`critical` | 成功定稿后填写 11 个核心字段中的错误数和严重错误布尔值。其他状态两项均为 `null` |

只用同一人两轮均有定稿的配对计算平均节时率。节时率等于手工总用时减辅助总用时，再除以手工总用时。少于 5 对或仍有待核轮次时不出达标结论。参与人身份、授权、任务等价性和是否真实调用由试验负责人另外核对。
