# 需求对话、确认与运行记录

在项目目录的 PowerShell 中运行以下命令。新项目默认进入需求模式，按 `/exit` 退出聊天。

```powershell
$agentPython = '.\.venv\Scripts\python.exe'
$agentProject = 'temperature-demo'
& $agentPython -m comm_board_agent chat --project $agentProject
```

先用自己的话说清楚目标。例如「做一个电池供电的温度记录器，连续记录一个月」。也可以用 `run --project ID --prompt '需求原话'` 提交一轮。两种方式都会调用模型，产生的用量可以在运行历史中查看。已有运行可用 `run --project ID` 恢复，省略模式会沿用该项目的模式。

早期版本未保存运行模式时，程序根据已有需求或工具记录判断。尚未留下模式证据的中断会话，可以在恢复时通过 `--mode` 明确选择。已确定模式的项目若要换用途，请使用新的项目 ID。

## 查看需求和回答问题

```powershell
$agentRequirements = & $agentPython -m comm_board_agent requirement-state --project $agentProject |
    Out-String | ConvertFrom-Json
$agentRequirements.readiness
$agentRequirements.current_revision.questions | Format-Table question_id, status, prompt -Wrap
```

从开放问题中选出要答的那一项，用它的 ID、当前修订和问题摘要提交原话。以下示例中的问题 ID 和答案需替换为实际内容。回答带单位的数值时按问题注明单位。

```powershell
$agentQuestionId = '<要回答的问题 ID>'
$agentQuestionDigest = $agentRequirements.question_digests.PSObject.Properties[$agentQuestionId].Value
& $agentPython -m comm_board_agent answer-question --project $agentProject `
    --question-id $agentQuestionId --message-id ([guid]::NewGuid().ToString()) `
    --expected-revision $agentRequirements.current_revision_id `
    --expected-question-digest $agentQuestionDigest --text '<我的回答>'
```

提交后重新读取当前状态。程序规则所提的字段问题可写回对应条件，其他问题的回答会保留在版本中供继续澄清。

## 预览并确认指定版本

完成需要回答的问题后，查看当前版本的条目、来源、未知项和验收标准。

```powershell
$agentPreview = & $agentPython -m comm_board_agent preview-revision --project $agentProject |
    Out-String | ConvertFrom-Json
$agentPreview | ConvertTo-Json -Depth 20
```

核对预览后，由同一 Windows 用户执行确认。重试同一次操作时复用原先的操作 ID。

```powershell
$agentConfirmAction = [guid]::NewGuid().ToString()
& $agentPython -m comm_board_agent confirm-revision --project $agentProject `
    --action-id $agentConfirmAction --preview-id $agentPreview.preview_id `
    --revision-id $agentPreview.revision_id --revision-no $agentPreview.revision_no `
    --digest-algorithm $agentPreview.digest_algorithm --content-digest $agentPreview.content_digest
```

`record_confirmed` 表示已确认当前版记录。`design_ready` 还依赖完整性和其他检查。缺少完整规则覆盖时，可以通过 `review-completeness` 单独提交人工审核。

## 工具对话和历史

```powershell
& $agentPython -m comm_board_agent run --mode general --project eda-tool-demo --prompt '查看 EDA 只读状态'
& $agentPython -m comm_board_agent status --project $agentProject
& $agentPython -m comm_board_agent history --project $agentProject --json
```

`general` 用于工具查询与计算，对话保存在运行历史。历史可查看用户输入、模型可见回复、工具结果和模型报告的用量。早期 USB-UART 记录通过 `requirements --project ID` 只读查看。 [历史样例说明](history/usb-uart-stage2.md)
