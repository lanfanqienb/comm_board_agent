# 阶段 2：独立对话与运行记录

更新：2026-12-10。当前阶段 2 仍在进行中，USB 转 TTL UART 电路方案尚未锁定。

## 本次新增

- `chat`：启动 Python 独立 Agent，连续输入问题，每行发送一次；输入 `/exit` 退出。每轮仍通过已有 Responses API 工具循环执行，并保存 SQLite 状态。
- `history`：按时间显示用户输入、模型可见文字、工具名称、真实工具结果及模型报告的 token 用量；`--json` 输出经过同样过滤的结构化记录。模型的加密 reasoning 内容不会展示。
- 旧的 `run --prompt` 仍可使用，`status` 查看当前项目状态。记录保存在本机 `.agent-data/projects/agent.sqlite3`，该目录被 Git 忽略。

## 自己试用

在项目目录的 PowerShell 中运行：

```powershell
.\.venv\Scripts\python.exe -m comm_board_agent chat --mode requirements --project usb-uart-stage2-demo
.\.venv\Scripts\python.exe -m comm_board_agent history --project usb-uart-stage2-demo
.\.venv\Scripts\python.exe -m comm_board_agent history --project usb-uart-stage2-demo --json
```

`chat` 会发出真实模型 API 请求，可能产生费用。`--mode requirements` 只开放需求与 UART 计算工具；要读取 EDA 环境时用 `--mode general`。不要在聊天中输入 API 密钥。`history` 不调用模型 API。

## 阶段 2 仍需完成

用户已确认 3.3 V UART、1 路、默认及最高 115200 bps、优先 Type-C、USB 给接口板供电及 3.3 V VCC 给 STM32 最小系统板供电。100 mA 最大输出电流只是工程提案；具体板卡耗电量尚未核对。器件数据手册正文、具体型号与供货资料尚未核实，不能选定芯片或生成定稿原理图。候选方向见 `usb-uart-stage2.md`。
