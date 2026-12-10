# 通信接口板设计验证与改版 Agent

这是一个可独立启动的 Python Agent。程序直接使用 OpenAI Responses API，也能配置兼容该接口的中转站地址；它自行执行白名单工具、回传真实结果，并在本地 SQLite 中保存状态和事件。Codex 只辅助开发，不是运行依赖。

当前是**最小软件闭环**：UART 帧时长计算和嘉立创 EDA 环境只读查询。尚未生成 USB 转 TTL UART 原理图或 PCB，也没有运行 ERC/DRC、实物点板或通信测试。

模型→工具→结果回传已通过真实中转站验证；已从打开的 EDA 工程读取 `U23` 器件信息和 PCB 网络摘要。阶段 1 的当前最小范围已验收，后续安排见 [分阶段开发计划](docs/development-plan.md)。

阶段 2 的 USB-UART 需求模型、提案、确认和冲突检查已开始开发；已增加连续对话 `chat` 与运行记录 `history`。用户确认的第一组参数、当前进展与未决条件见 [阶段 2 工作记录](docs/usb-uart-stage2.md) 和 [对话与记录说明](docs/stage2-chat-and-history.md)。

## 安装与本地检查

在项目目录的 PowerShell 中运行：

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev,hardware]"
.\.venv\Scripts\python.exe -m comm_board_agent doctor
.\.venv\Scripts\python.exe -m comm_board_agent eda-read
.\.venv\Scripts\python.exe -m comm_board_agent eda-project-read --designator U23
.\.venv\Scripts\python.exe -m comm_board_agent eda-connectivity-read
.\.venv\Scripts\python.exe -m pytest -q
```

`eda-read` 只调用官方 CLI 的 `doctor`、`mode query`、`session list`，不会创建、修改或关闭 EDA 工程。若 EDA 安装在其他路径，在本机设置 `JLCEDA_CLI` 环境变量。

## 使用真实模型或中转站

直连 OpenAI 时，需要你自己的 OpenAI API 密钥。使用中转站时，`OPENAI_API_KEY` 填该中转站提供的 API 密钥，`OPENAI_BASE_URL` 填其 API 根地址，`OPENAI_MODEL` 填该站支持的模型 ID。本项目已在 MicuAPI 上实测 Responses API 工具调用。只在本机配置密钥，不要发到聊天中：

```powershell
$env:OPENAI_BASE_URL = 'https://www.micuapi.ai/v1'
$env:OPENAI_API_KEY = '<你在本机填写的中转站 API 密钥>'
$env:OPENAI_MODEL = '<中转站支持的模型 ID>'
.\.venv\Scripts\python.exe -m comm_board_agent doctor
.\.venv\Scripts\python.exe -m comm_board_agent run --project usb-ttl-demo --prompt '读取 EDA 状态，并计算 9600 baud、8N1 的一帧时长'
```

直连 OpenAI 时不设置 `OPENAI_BASE_URL` 即可；`OPENAI_MODEL` 可按账户可用模型更改。程序不会自动读取 Codex 的凭据。中转站必须兼容 **Responses API** 的 `/v1/responses`、函数工具调用与结果回传；仅兼容 `/v1/chat/completions` 的站点目前不能直接运行这个适配器。其他站点和模型仍需分别验证。

恢复已有任务时省略 `--prompt`；增加新要求时再次提供 `--prompt`。`status --project usb-ttl-demo` 查看保存的状态。状态位于 `.agent-data/projects/agent.sqlite3`，该目录被 `.gitignore` 排除。

无密钥时 `run` 会在调用模型前退出，已有本地测试不需要密钥。默认不设置模型请求轮数、整次运行时长或 token 用量上限；模型给出最终回答或请求失败时才结束/暂停。若以后需要，可显式传入 `--max-steps`、`--max-seconds` 或 `--max-tokens`。其中 token 上限只在响应返回后检查，是软上限。项目状态仍累计记录模型报告的用量。模型服务自身的上下文窗口、网络超时和账户计费仍然适用。

## 当前边界

- 只注册 `calculate_uart_frame`、`read_eda_environment`、`read_eda_project_component` 和 `read_eda_connectivity`；未知工具和额外参数会被拒绝。模型无法调用任意 Shell。
- EDA 工具能读取运行环境、指定原理图器件以及 PCB 器件数和网络名称。原理图网表此次返回空值；焊盘连接、走线和设计规则检查尚未接入。
- 保存模型响应后才执行工具；中断恢复可补做未记录结果的调用。目前工具无写入副作用，后续加入 EDA 写操作前必须实现额外的幂等与备份保护。
- 脚本化测试验证了执行与恢复路径；本机中转站已成功完成两次真实 Responses 工具调用案例，其中 `eda-project-read-20261208` 读取了用户打开工程中的器件。其他服务和模型仍需分别验证。

开发阶段与验收证据见 [开发计划](docs/development-plan.md)、[验收表](docs/acceptance.md)、[开发记录](docs/development-log.md)。官方 `easyeda-cli-skill` 的固定版本仅在 `vendor/` 作为参考资料，非成品运行依赖。
