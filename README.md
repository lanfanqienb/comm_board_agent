# 通信接口板设计验证与改版 Agent

这是一个可独立启动的 Python Agent。程序直接使用 OpenAI Responses API，也能配置兼容该接口的中转站地址；它自行执行白名单工具、回传真实结果，并在本地 SQLite 中保存状态和事件。Codex 只辅助开发，不是运行依赖。

当前是**最小软件闭环**：UART 帧时长计算和嘉立创 EDA 环境只读查询。尚未生成 USB 转 TTL UART 原理图或 PCB，也没有运行 ERC/DRC、实物点板或通信测试。

模型→工具→结果回传已通过真实中转站验证；已从打开的 EDA 工程读取 `U23` 器件信息和 PCB 网络摘要。阶段 1 的当前最小范围已验收，后续安排见 [分阶段开发计划](docs/development-plan.md)。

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

直连 OpenAI 时，需要你自己的 OpenAI API 密钥。使用中转站时，`OPENAI_API_KEY` 填该中转站提供的 API 密钥，`OPENAI_BASE_URL` 填其 API 根地址，`OPENAI_MODEL` 填该站支持的模型 ID。以下示例只展示配置位置，示例地址的真实接口能力尚未验证。只在本机终端设置密钥，不要发到聊天中：

```powershell
$env:OPENAI_BASE_URL = 'https://www.micuapi.ai/v1'
$env:OPENAI_API_KEY = '<你在本机填写的中转站 API 密钥>'
$env:OPENAI_MODEL = '<中转站支持的模型 ID>'
.\.venv\Scripts\python.exe -m comm_board_agent doctor
.\.venv\Scripts\python.exe -m comm_board_agent run --project usb-ttl-demo --prompt '读取 EDA 状态，并计算 9600 baud、8N1 的一帧时长'
```

直连 OpenAI 时不设置 `OPENAI_BASE_URL` 即可；`OPENAI_MODEL` 可按账户可用模型更改。当前默认模型 `gpt-4.1-mini` 尚未通过本账户实测。运行程序所需的 API 密钥和 Codex 登录或中转站配置是两回事，程序不会自动读取 Codex 的凭据。中转站必须兼容 **Responses API** 的 `/v1/responses`、函数工具调用与结果回传；仅兼容 `/v1/chat/completions` 的站点目前不能直接运行这个适配器。模型 ID、计费与接口支持情况以中转站文档和实际测试为准。

恢复已有任务时省略 `--prompt`；增加新要求时再次提供 `--prompt`。`status --project usb-ttl-demo` 查看保存的状态。状态位于 `.agent-data/projects/agent.sqlite3`，该目录被 `.gitignore` 排除。

无密钥时 `run` 会在调用模型前退出，已有本地测试不需要密钥。每次运行的模型步骤上限默认为 8，另设 90 秒运行时间和 20,000 token 上限；如要继续达到步骤上限的任务，可以提高 `--max-steps`。项目总用量仍累计记录。这是 token 上限，不是精确费用上限。

## 当前边界

- 只注册 `calculate_uart_frame`、`read_eda_environment`、`read_eda_project_component` 和 `read_eda_connectivity`；未知工具和额外参数会被拒绝。模型无法调用任意 Shell。
- EDA 工具能读取运行环境、指定原理图器件以及 PCB 器件数和网络名称。原理图网表此次返回空值；焊盘连接、走线和设计规则检查尚未接入。
- 保存模型响应后才执行工具；中断恢复可补做未记录结果的调用。目前工具无写入副作用，后续加入 EDA 写操作前必须实现额外的幂等与备份保护。
- 脚本化测试验证了执行与恢复路径；本机中转站已成功完成两次真实 Responses 工具调用案例，其中 `eda-project-read-20261208` 读取了用户打开工程中的器件。其他服务和模型仍需分别验证。

开发阶段与验收证据见 [开发计划](docs/development-plan.md)、[验收表](docs/acceptance.md)、[开发记录](docs/development-log.md)。官方 `easyeda-cli-skill` 的固定版本仅在 `vendor/` 作为参考资料，非成品运行依赖。
