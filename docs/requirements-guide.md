# 需求对话、确认与运行记录

在项目目录的 PowerShell 中运行以下命令。新项目默认进入需求模式，按 `/exit` 退出聊天。

```powershell
$agentPython = '.\.venv\Scripts\python.exe'
$agentProject = 'temperature-demo'
& $agentPython -m comm_board_agent chat --project $agentProject
```

先用自己的话说清楚目标。例如「做一个电池供电的温度记录器，连续记录一个月」。也可以用 `run --project ID --prompt '需求原话'` 提交一轮。已有运行可用 `run --project ID` 恢复，省略模式会沿用该项目的模式。

需求模式支持直接在对话里补充条件。说「采样间隔为 10 秒」比单独说「10」更明确。可以一次补充多个参数，尽量把每个数值对应的对象和单位说清楚。对于已保存的字段问题，能唯一匹配的部分短答（如「Type-C」「不向目标板供电」）由程序直接处理。其他条件交给模型整理，再由程序核对来源。程序会撤销已解决的规则问题和能明确识别的重复建议。多项混合问题、表达有歧义的条件仍可能需要追问。

输入「现在到哪一步了？」会在本地查询进度。只说「我确认当前版本，可以开始设计了」会提示正式确认步骤。两种消息都记入历史，不会产生新需求版本或调用模型。新消息到来时，程序也会尝试处理以前遗留的纯状态询问，保留原文和错误恢复记录。一般工程问答模式仍按原流程运行。

本地保存完整对话和工具记录。需求模式发送给模型的内容以当前轮、上一轮对话节选和最新需求状态为主，旧的工具结果不会逐轮累加。需要引用较早且未写入需求的条件时，建议把条件再说一遍。运行记录中的 Token 数是模型报告的项目累计用量。

早期版本未保存运行模式时，程序根据已有需求或工具记录判断。尚未留下模式证据的中断会话，可以在恢复时通过 `--mode` 明确选择。已确定模式的项目若要换用途，请使用新的项目 ID。

## 在图形工作台集中回答

模型优先提出会改变方案的少数问题，程序检查已知条件、重复项、冲突和规则约束。已有实物与不能改变的限制由用户提供，选型取舍可显示推荐、理由与其他选项。整板功耗等工程估算一般留到有候选后核对。明确限流、电机或外接负载仍需关注供电条件。

- 「全部按推荐继续」保留手填和已选内容，只采用本轮可见的推荐项，并按按钮旁的数量提示委托可交给 AI 的其他选择。已有实物、硬约束、正式假设和规则绑定字段不自动填入。可单独填写这些信息。假设仍须单独采纳。
- 「保存选择并继续」提交本轮已填项。程序先核对整组问题与版本，再保存原话和可直接写入的字段。开放回答交由当前模型一起整理，只有引用原话并通过校验的内容才能写入。依据不完整时仍需核实。
- 「仅保存草稿」只做本地保存。未整理的原话可稍后用「整理回答并继续」处理。若希望只了解选项差异，使用「只咨询」。
- 「交给 AI 推荐」保留委托范围，在方案中提出候选。「暂时待定」保留未知项。两者都可恢复填写，都不会代替用户提供事实。

## 在终端分批回答

终端每批最多展示 3 个问题，切换批次不会关闭问题。

| 在聊天提示符后输入 | 用途 |
| --- | --- |
| `/questions` | 查看本批问题和本批编号 |
| `/next` 或「下一批」 | 切到下一批，最后一批之后回到第一批 |
| `/recommend` 或「推荐一下」 | 结合已记录的条件、冲突和本批问题查看建议和风险 |
| `/answer 1 5 V` | 如果本批第 1 项正是输入电压，明确回答该问题。数值的单位要与问题一致 |
| `/use 2` 或「采用推荐2」 | 仅当本批第 2 项显示可选答案时，明确采用所展示的回答 |
| `/status` | 查看进度、阻塞项和首批问题 |
| `/help` | 查看命令提示 |

建议默认未采纳。当前实现用本地规则生成提示，也可展示当前版本已保存的模型候选及风险。仅查看建议不会调用模型。程序只允许通过编号直接选择明确展示的答案。更换版本后旧编号失效，必须先看新一批。普通问题的回答会保留原话，专用规则字段可直接更新。确认设计假设仍须使用单独的采纳操作，确认版本仍须预览当前版。

## 运行暂停后恢复

先看提示。达到运行上限可以继续，网络超时或服务繁忙可以稍后重试，权限、额度、接口或请求参数问题需要先核对相应配置。若修改了环境变量或 `.env`，请先重启程序。聊天里输入 `/retry`，或在项目目录执行下面这一条命令。

```powershell
& $agentPython -m comm_board_agent run --project $agentProject
```

恢复时不要重发原话。程序从已保存的进度继续，保留已完成的工具结果，模型调用可能产生费用。对超时的请求，服务端可能已经处理或计费。若模型完成了回答但有输入没有通过校验，先用 `/status` 查看待处理情况。可以重试分析或补充更明确的条件。

## 导出需求报告

在聊天中输入 `/report`，或在项目管理窗口选择项目后点击「导出需求报告」。浏览器打开 HTML 即可阅读和打印。输入 `/report md` 可以导出 Markdown，输入 `/report pdf` 可调用本机 Edge 或 Chrome 导出 PDF。也可以不用模型密钥，在 PowerShell 单独导出。

```powershell
& $agentPython -m comm_board_agent requirement-report --project $agentProject
& $agentPython -m comm_board_agent requirement-report --project $agentProject --format md
& $agentPython -m comm_board_agent requirement-report --project $agentProject --format pdf
```

文件保存到当前目录下的 `reports/private/`，文件名包含项目名、版本和导出时间。每次导出生成新文件。尚未确认的需求也能导出，报告会标明当前版状态、待答问题、未核实的条件、冲突、预检结果、计算、假设、风险和验收标准。它不替代版本确认、完整性核查或硬件实测。报告可能包含用户项目资料，删除数据库中的项目不会删除已导出的文件。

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

## 通用工程检查

项目即使没有专用规则包，也可以检查同一电路中明确记录的输入输出功率、两端逻辑电平、工作温度上下限。例如「输入电压 5 V，输入电流预算 300 mA，输出电压 3.3 V，最大输出电流 1 A」。程序根据有原文依据、单位明确的数值项做计算。电路范围不同、参数缺失、同一参数有多个候选值时，不会强行配对。未能识别的表达可能没有触发检查。

输出超过理想输入功率会产生阻塞冲突。输出低于理想输入功率时，仍需考虑电路自身功耗和转换效率。逻辑电平不同时，程序会追问能否转换。明确禁止转换且电平不同时会报冲突。通用检查不会自动赋予项目完整的领域覆盖或设计批准。旧版本保留原有校验结果，新的需求分析版本使用更新后的规则。

## 初步方案讨论

通过 `requirement-state` 或 `status` 查看 `planning`。其中 `ready` 表示可以讨论初步方案，`reasons` 说明当前阻碍，`open` 列出待讨论项和候选，`checks` 列出后续核对事项。该判断只供讨论，不修改需求修订或正式设计权限。图形工作台的普通消息在形成新需求版本、没有待答项且条件允许时自动生成初步方案。点击「全部按推荐继续」或「保存选择并继续」后，允许带着不影响当前讨论的未决条件生成。也可点「生成初步方案」。存在冲突、关键条件不清或回答未完成核实时，先处理提示的事项。

初步方案使用当前服务单独生成，会消耗订阅额度或 API 费用。仅发送当前目标、有效需求、候选和待核对的背景，不把旧方案当作用户原话。结果按需求版本与委托范围保存，同一版本和相同选择重复生成会复用已有结果。通过「只咨询」可以针对本版方案讨论取舍。用「输入修改要求」提交变更后，旧方案可能过期。中断后可用「继续运行」恢复未完成的整理，或用「重新生成初步方案」重试方案。初步方案不代表已确认需求、核验器件或完成实物测试。

目标和关键条件已记录时，可以在未确认的草稿上讨论不同做法。尚未处理的输入、关键条件不清、来源校验错误或阻塞冲突要先处理。正式设计仍按原有 `record_confirmed`、`completeness_status` 和 `design_ready` 判断。查看讨论结果、命名保存点和预览均不会确认需求。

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
