# 通用硬件 Agent

从一句需求开始，在本机整理设计条件、比较器件，生成可在嘉立创 EDA 专业版继续编辑的原理图。工作台会记录每次确认所用的版本，并在保存工程后逐脚核对网络。

[快速开始](#快速开始) · [工作台使用指南](docs/workbench.md) · [验证结果](docs/acceptance.md) · [开发交接](docs/handoff.md) · [路线图](docs/development-plan.md)

![工作台中的四页小车主控草案，可以从一个网络定位到跨页器件和引脚](docs/images/workbench.png)

上图是电赛小车样例的第 4 页。选中 `I2C1_SCL`，可以查看主控引脚、扩展口和上拉电阻的连接。底部的回读结果覆盖整个工程。电气条件和实物表现仍需单独验证。

## 快速开始

以下命令适用于 Windows PowerShell。需要 Python 3.13 或 3.14、带 npm 的 Node.js。项目在 Python 3.13 和 Node.js 22.19 上测试，建议使用 Node.js 22.19 或更新的 22.x。

```powershell
git clone https://github.com/lanfanqienb/comm_board_agent.git
cd comm_board_agent
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
npm.cmd --prefix web ci
npm.cmd --prefix web run build
.\.venv\Scripts\python.exe -m comm_board_agent web
```

浏览器会打开本机工作台。以后可以双击 [硬件工作台.cmd](硬件工作台.cmd) 启动。服务在本机端口运行，请保留终端窗口，不要转发带访问令牌的启动链接。在终端按 Ctrl+C 结束服务。

### 按需配置

在根目录创建 `.env` 时可参照 [配置样例](config/.env.example)。只填写需要的选项，修改后重启服务。启动界面和离线测试无需模型密钥。

| 想完成的任务 | 所需配置 |
| --- | --- |
| 用自然语言分析需求、讨论方案 | 在工作台选择已登录的本机 Codex CLI，或配置支持 Responses API 工具调用的服务。两种方式各自使用相应的额度。 |
| 使用 API 模型 | 设置 `OPENAI_API_KEY` 和 `OPENAI_MODEL`。兼容服务可另设 `OPENAI_BASE_URL`。 |
| 查询立创商城候选、库存与阶梯价 | 设置 `LCSC_AGENT_API_KEY`。价格取决于采购量和查询时间。 |
| 查器件库、生成原生工程 | 安装带 CLI 的嘉立创 EDA 专业版，设置 `JLCEDA_CLI` 为可执行文件的完整路径。用下方命令检查配置。 |

```powershell
.\.venv\Scripts\python.exe -m comm_board_agent doctor
```

### 试一个小项目

> 我想做一块电赛小车主控板，用 STM32F103 控制两台带编码器的直流电机，接五路循迹传感器，由两节串联锂电池供电，预留 OLED 接口。

1. **需求分析**　说明手头的电机型号、传感器输出形式等已知条件。不确定的项目可以留待核对。
2. **系统方案**　查看系统框图、供电和模块接口，检查假设后确认需要保留的版本。
3. **元器件选型**　按模块比较候选，核对封装、参数依据和采购量。报价缺失、资料待查和已知冲突会分别显示。
4. **原理图**　查库后检查图页、网络、物料和待复核项。选择「生成嘉立创工程」，确认后由 CLI 新建独立工程。可选实时绘制、分步演示或后台绘制。

工作台支持特定模板和手填连接表。生成结果用于工程评审。**当前没有通用的自动 PCB 布局布线或可直接投产的交付流程。**

## 数据与工程

- 工作台用 `.agent-data/projects/agent.sqlite3` 保存设计记录。确认生成后，原生工程默认保存在 `.agent-data/projects/schematics/`。
- 用嘉立创打开 `.eprj3`。备份时保留整个工程文件夹。手动保存的修改留在原生工程里，工作台可检查文件变动，暂不自动反向同步。
- 模型调用会发送与当前任务有关的输入和上下文，查料和查库会请求对应服务。请核对资料的共享范围。开发时不要提交 `.env`、运行数据库或私人报告。

## 开发与测试

```powershell
.\.venv\Scripts\python.exe -m pytest -q
npm.cmd --prefix web test
npm.cmd --prefix web run build
```

- [需求命令与版本管理](docs/requirements-guide.md) · [器件资料来源](docs/component-data-sources.md) · [嘉立创工程说明](docs/eda-capabilities.md)
- [开发交接与代码入口](docs/handoff.md) · [测试范围和限制](docs/acceptance.md) · [后续开发计划](docs/development-plan.md)

项目采用 [Apache License 2.0](LICENSE)。仓库收录的第三方材料见 [第三方声明](THIRD_PARTY_NOTICES.md)。
