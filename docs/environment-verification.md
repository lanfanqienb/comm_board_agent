# 本地环境核验

核验日期：2026-12-07（Asia/Shanghai）

| 项目 | 结果 |
|---|---|
| Python | 3.13.17，64 位，`D:/python313/python.exe` |
| Python Launcher | `C:/Windows/py.exe`，可用 |
| pip | 26.2.2，可用 |
| 项目虚拟环境 | `.venv`，已创建并使用 Python 3.13.17 |
| OpenAI Python SDK | 2.54.0，安装在项目虚拟环境 |
| Pydantic | 2.14.4，安装在项目虚拟环境 |
| pyserial | 3.5，安装在项目虚拟环境 |
| python-dotenv | 1.2.4，安装在项目虚拟环境 |
| pytest | 9.2.0，安装在项目虚拟环境 |
| Anaconda | 系统登记有 Anaconda3 2024.10-1；本项目不使用，避免环境混用 |
| Node.js | 22.19.0，可用，但重启后的项目主体改为 Python |
| npm | 10.9.3 |
| Git | 2.42.0.windows.1 |
| 根 Git 仓库 | 尚未初始化 |
| OpenAI API 凭据 | 未配置；只检查是否存在，没有读取值 |
| DeepSeek API 凭据 | 未配置；只检查是否存在，没有读取值 |
| 嘉立创 EDA | 专业版 4.1.126，国内版 |

系统的 `python` 命令仍经过 WindowsApps 别名；开发与复现统一使用 `py -3.13` 或 `.venv/Scripts/python.exe`，避免选错解释器。

2026-12-08 复查：Python 3.13.17、项目虚拟环境与 EDA CLI 路径可用；`OPENAI_API_KEY` 仍未配置。独立 Agent 本地软件测试 8 项通过。根目录仍未初始化 Git。

2026-12-08 后续复查：项目本地配置已提供 API 凭据，`doctor` 仅确认存在，没有输出密钥。中转站 Responses API 的最小工具调用场景实测成功。上述“未配置”是较早时点的历史记录。

