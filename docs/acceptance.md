# 当前阶段验收表

结论（2026-12-08）：交接计划的**阶段 1 最小执行循环已验收**：真实模型调用工具并接收结果，读取真实 EDA 工程器件；错误路径与真实子进程中断恢复有证据。原理图网表读取失败、PCB 连接细节与 ERC/DRC 仍属后续能力验证。后续步骤见 [分阶段开发计划](development-plan.md)。

| 验收项 | 当前状态 | 验收证据 |
|---|---|---|
| Python 3.13 可用 | 已完成 | `py -3.13` 指向 `D:/python313/python.exe` |
| 项目虚拟环境 | 已完成 | `.venv`，Python 3.13.17 |
| 官方 EDA Skill 固定版本 | 已完成 | `vendor/easyeda-cli-skill` 与来源说明 |
| EDA CLI 只读连接 | 已完成 | doctor/mode/session/invoke 实测 |
| Python 包骨架 | 已完成 | `src/comm_board_agent` |
| 骨架可安装、可导入 | 已完成 | editable install；16 项 pytest 通过；doctor 正常 |
| OpenAI API 适配代码 | 已通过中转站实测 | Responses API 返回模型响应、函数调用、用量与最终文本；未验证 OpenAI 官方直连接口 |
| 工具执行循环 | 已通过中转站实测 | `api-check-20261208` 中模型请求两个工具，程序执行并回传后模型给出最终回答 |
| 状态保存和恢复 | 只读工具场景验证通过 | SQLite 快照与事件；模拟中断后补做调用 |
| UART 帧计算工具 | 已验证 | 9600 baud、8N1 单帧约 1.0417 ms |
| EDA CLI 只读封装 | 已实测 | `doctor`、`mode query`、`session list` 返回有效 JSON |
| 真实模型调用 | 已通过中转站实测 | 2 次模型响应，最终 `completed`；中转站报告模型 `gpt-5.6-sol`、总计 15,796 tokens |
| 自定义模型 API 地址 | 已通过中转站实测 | `OPENAI_BASE_URL=https://www.micuapi.ai/v1` 的 Responses API 调用成功 |
| 中转站真实兼容性 | 当前最小场景已验证 | 两个函数调用与结果回传成功；其他模型和接口能力未验证 |
| 真实工程读取 | 已实测指定器件 | 用户打开的云端工程 `STM32F427_3.7_2`，`Schematic1/P1` 的 `U23`：`STM32F427VGT6TR`、100 引脚；CLI 与真实 Agent 调用均成功 |
| 工具失败处理 | 已验证 | 脚本化模型返回未知工具、非法参数、执行异常并全部回传；真实 EDA 查询 `U99999` 返回 `PRIMITIVE_NOT_FOUND`，程序报告 `ok:false` |
| 进程中断恢复 | 已验证只读场景 | 测试真实终止正在等待工具结果的 Python 子进程；SQLite 保留模型响应，重启后补做一次未记录的只读调用并完成 |
| PCB 与网络摘要 | 已实测 | 87 个 PCB 器件图元 ID、85 个网络名称；真实 Agent 工具调用回传摘要 |
| 原理图网表 | 本次读取失败 | `SCH_Netlist.getNetlist('JLCEDA')` 返回空字符串，未标记连接已验证 |
| 阶段 1 整体验收 | 已完成当前最小范围 | 独立启动、真实模型工具循环、真实工程读取、错误处理、只读工具中断恢复 |

