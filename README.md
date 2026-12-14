# 通用硬件 Agent

这是一个可独立启动的 Python Agent。程序直接使用 OpenAI Responses API，也能配置兼容该接口的中转站地址；它自行执行白名单工具、回传真实结果，并在本地 SQLite 中保存状态和事件。Codex 只辅助开发，不是运行依赖。

**通用需求澄清已验收。** Agent 保存用户原话、提取条件、提出澄清问题并保留修订版本。用户可以确认指定版本，程序另外判断需求是否足够进入设计。USB-UART 是验收样例，也是首个可选的本地规则包。温度记录器、电机驱动器及用途未知的项目同样使用这套流程。

UART 帧时长计算、嘉立创 EDA 只读查询和立创商城商品查询可单独使用。自主选型、原理图与 PCB 写入、ERC/DRC 和实物验证属于后续阶段。 [交接与实施计划](通用硬件Agent_交接与实施计划.md) · [验收记录](docs/acceptance.md)

## 使用图形工作台

在 Windows 上双击根目录的 [硬件工作台.cmd](硬件工作台.cmd)，默认浏览器会打开本机界面。保留启动窗口，结束时在该窗口按 Ctrl+C。服务只监听本机地址，每次启动会生成新的访问链接。请勿分享启动链接。浏览器标签页关闭后，可重新运行启动脚本。

1. 在首页直接输入需求，或点击「新建项目」填写中文名称。左侧可以搜索、重命名、归档、恢复或删除项目。名称与终端使用的固定项目 ID 分开保存，项目 ID 可在工作台设置中查看。
2. 每批展示最多三个问题。点击选项就会提交该答案，点击「填写回答」可手动填写。也可以在对话中同时说明多个条件。回形针支持把 60 KB 以内的 TXT、Markdown、CSV 或 JSON 放入输入框，发送前请核对内容。
3. 右侧核对需求、待答问题和验收标准。点击某条需求可将修改请求放进输入框。窄屏下用右上角的工作台图标展开。通过「预览与确认需求」核对并确认当前版，或把报告导出到 `reports/private/`。
4. 点击运行中的暂停按钮，会在当前模型请求和已返回的工具操作结束后、下一次调用前暂停。已发出的请求仍可能计费。出现异常可查看提示并继续运行。

工作台和终端共用 `.agent-data/projects/agent.sqlite3`。查看项目、保存字段回答、预览和导出在本地完成，发送需求和恢复运行可能调用 `.env` 配置的模型。旧工具对话在工作台内只读。密钥由 Python 后端读取。

新环境请先按下文安装 Python 环境，并安装带 npm 的 Node.js 22.12 或以上的 22.x 版本。首次启动脚本在缺少前端产物时自动安装依赖并构建。前端源码更新后，在项目根目录重新构建。

```powershell
npm.cmd --prefix web ci
npm.cmd --prefix web run build
.\.venv\Scripts\python.exe -m comm_board_agent web
```

## 查看和删除本地项目

Windows 下双击根目录的 [项目管理.cmd](项目管理.cmd)。窗口按最近活动排序，支持搜索项目名。选中项目后，可以查看项目概况、对话记录和验收标准。在其他终端更新了需求后，点击「刷新」即可查看最新记录。项目管理在本机运行，无需模型密钥。

删除时，选中项目，点击「删除此项目」，再输入完整项目名。确认后会永久删除该项目在本机数据库中的所有版本、输入、对话、工具记录、确认和审核。若项目正在运行或在确认期间有变化，请等待本轮结束并刷新后再操作。

也可以在项目目录使用 PowerShell。下面的 `temperature-demo` 替换为列表中的项目名。

```powershell
.\.venv\Scripts\python.exe -m comm_board_agent projects
.\.venv\Scripts\python.exe -m comm_board_agent projects --gui
.\.venv\Scripts\python.exe -m comm_board_agent projects --view temperature-demo
.\.venv\Scripts\python.exe -m comm_board_agent projects --delete temperature-demo
```

## 开始澄清需求

在根目录 `.env` 配好模型后，从一个新项目开始：

```powershell
.\.venv\Scripts\python.exe -m comm_board_agent chat --project temperature-demo
.\.venv\Scripts\python.exe -m comm_board_agent requirement-state --project temperature-demo
.\.venv\Scripts\python.exe -m comm_board_agent requirement-report --project temperature-demo
.\.venv\Scripts\python.exe -m comm_board_agent preview-revision --project temperature-demo
```

在 `chat` 中可以先说「我想做一个电池供电的温度记录器，连续记录一个月」，再直接补充「采样间隔为 10 秒」。输入「现在到哪一步了？」可在本地查看进度。`requirement-state` 显示完整记录，`answer-question` 可指定要回答的问题。正式确认仍需 `preview-revision` 和 `confirm-revision`。[完整命令示例](docs/requirements-guide.md)

一次最多显示 3 个追问。输入 `/next` 换一批，`/recommend` 看建议，`/retry` 恢复中断的运行，`/report` 导出当前版需求报告。报告保存在 `reports/private/`，也可以在项目管理窗口选择项目后点击「导出需求报告」。

## 立创商城商品查询

商品数据统一来自立创商城官方 Agent MCP。Codex 已安装官方 `lcsc-agent` Skill；独立 Python Agent 直接连接同一 MCP 服务，不依赖 Codex 宿主。独立 Agent 读取当前进程的 `LCSC_AGENT_API_KEY` 环境变量，也可从 Git 忽略的根目录 `.env` 读取。不要把密钥提交到仓库。

```powershell
.\.venv\Scripts\python.exe -m comm_board_agent lcsc-search --keyword STM32F407VGT6 --spot-only
.\.venv\Scripts\python.exe -m comm_board_agent lcsc-detail --product-code C12345
.\.venv\Scripts\python.exe -m comm_board_agent lcsc-datasheet --product-code C12345
```

`lcsc-search` 已真实取得精确型号 `STM32F407VGT6/C12345` 的商品数据。结果可能混入相近型号，须核对精确型号。只按接口实际返回的库存字段和价格档作答，不把起售价当成少量购买的成交价。详情和规格书入口仍需按 C 编号查询；规格书文件信息不等于已核对 PDF 正文。详见 [数据源核验](docs/component-data-sources.md)。

## 安装与本地检查

在项目目录的 PowerShell 中运行：

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m comm_board_agent doctor
.\.venv\Scripts\python.exe -m comm_board_agent eda-read
.\.venv\Scripts\python.exe -m comm_board_agent eda-project-read --designator U23
.\.venv\Scripts\python.exe -m comm_board_agent eda-connectivity-read
.\.venv\Scripts\python.exe -m pytest -q
```

只有进行实物串口测试时，才额外安装可选的 `pyserial` 依赖：

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[hardware]"
```

`eda-read` 只调用官方 CLI 的 `doctor`、`mode query`、`session list`，不会创建、修改或关闭 EDA 工程。若 EDA 安装在其他路径，在本机设置 `JLCEDA_CLI` 环境变量。

## 使用真实模型或中转站

直连 OpenAI 时，需要你自己的 OpenAI API 密钥。使用中转站时，`OPENAI_API_KEY` 填该中转站提供的 API 密钥，`OPENAI_BASE_URL` 填其 API 根地址，`OPENAI_MODEL` 填该站支持的模型 ID。本项目已在 MicuAPI 上实测 Responses API 工具调用。只在本机配置密钥，不要发到聊天中：

```powershell
$env:OPENAI_BASE_URL = 'https://www.micuapi.ai/v1'
$env:OPENAI_API_KEY = '<你在本机填写的中转站 API 密钥>'
$env:OPENAI_MODEL = '<中转站支持的模型 ID>'
.\.venv\Scripts\python.exe -m comm_board_agent doctor
.\.venv\Scripts\python.exe -m comm_board_agent run --mode general --project eda-tool-demo --prompt '读取 EDA 状态，并计算 9600 baud、8N1 的一帧时长'
```

直连 OpenAI 时不设置 `OPENAI_BASE_URL` 即可；`OPENAI_MODEL` 可按账户可用模型更改。程序不会自动读取 Codex 的凭据。中转站必须兼容 **Responses API** 的 `/v1/responses`、函数工具调用与结果回传；仅兼容 `/v1/chat/completions` 的站点目前不能直接运行这个适配器。其他站点和模型仍需分别验证。

新项目默认走需求模式。`--mode general` 专用于 EDA、商城与计算等工具对话。恢复已有运行时省略 `--prompt` 和 `--mode`，程序沿用项目的运行模式。已选定模式的项目要换用途时，请新建一个项目 ID。`status` 查看运行状态，`requirement-state` 查看通用需求记录。状态位于 Git 忽略的 `.agent-data/projects/agent.sqlite3`。

无密钥时 `run` 会在调用模型前退出，已有本地测试不需要密钥。默认不设置模型请求轮数、整次运行时长或 token 用量上限；模型给出最终回答或请求失败时才结束/暂停。若以后需要，可显式传入 `--max-steps`、`--max-seconds` 或 `--max-tokens`。其中 token 上限只在响应返回后检查，是软上限。项目状态仍累计记录模型报告的用量。模型服务自身的上下文窗口、网络超时和账户计费仍然适用。

## 当前边界

- 需求模式提供需求读取、提案和确定性预检。提案经程序校验后写入本地需求记录。确认和人工审核均由用户在本机单独提交。
- 工具模式提供 UART 计算、EDA 只读查询和立创商城商品查询。商城工具需要本机配置 MCP 凭据。工具对话保存在运行历史。未知工具和额外参数由程序拒绝。
- EDA 工具能读取运行环境、指定原理图器件以及 PCB 器件数和网络名称。原理图网表此次返回空值；焊盘连接、走线和设计规则检查尚未接入。
- 程序先保存模型响应，再执行工具。中断恢复沿用项目模式，并按已记录的调用和结果继续运行。
- `requirements --project ID` 用于查看早期 USB-UART 快照。继续使用其中的条件时，请在通用需求流程中重新提交和确认。 [历史工作记录](docs/history/usb-uart-stage2.md)

开发和验收见 [分阶段开发计划](docs/development-plan.md)、[需求验收矩阵](docs/h-coverage-audit.md)和[验收表](docs/acceptance.md)。早期文档见 [历史资料](docs/history)，早期补丁和测试输出见 [历史产物索引](artifacts/README.md)。`vendor/` 保存供开发参考的官方 `easyeda-cli-skill` 固定版本。
