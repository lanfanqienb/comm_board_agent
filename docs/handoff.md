# 开发交接 · 原理图生成与回读

**更新于 2026-12-17**　[启动与配置](../README.md) · [使用指南](workbench.md) · [验收记录](acceptance.md) · [下一阶段](development-plan.md)

## 项目现在能做什么

本项目面向多种硬件任务。需求、系统方案、器件候选和绘图草案分别记录版本和依据。电赛小车、USB 串口板、温度采集板和 LED 指示灯用于验证不同场景。不要把任何一个样例的器件或接法设为所有项目的默认值。

当前工作台已支持从需求讨论到嘉立创专业版原理图回读。用户可以修改或确认方案、比较器件、复核网络、生成独立本地工程。复杂设计仍受器件库、已实现的模板、供电参数和引脚映射覆盖范围限制。PCB 只有独立 LED 样例的可行性验证，工作台尚无通用 PCB 生成入口。

## 按任务找代码

下表的 Python 路径均相对 `src/comm_board_agent/`。前端入口在 `web/src/`。

| 任务 | 后端 | 界面 |
| --- | --- | --- |
| 启动、请求和存储 | `cli.py`、`web.py`、`state/store.py` | `main.tsx`、`api.ts`、`Workbench.tsx` |
| 模型选择、问答和恢复 | `providers/`、`requirements/`、`runtime/` | `Services.tsx`、`Guided.tsx`、`questionFlow.ts` |
| 方案、模块和版本 | `state/architecture.py`、`state/preliminary.py` | `SystemPanel.tsx`、`Versions.tsx` |
| 查料与参数依据 | `integrations/catalog.py`、`integrations/part_evidence.py`、`state/selection.py` | `PartsDesk.tsx`、`Selection.tsx` |
| 整板复核与绘图准备 | `state/board.py`、`state/design.py`、`requirements/pinplan.py` | `BoardReview.tsx`、`Design.tsx` |
| 草案、试算和图页 | `state/schematic.py`、`state/circuit.py`、`state/layout.py`、`state/draft_review.py` | `Schematic.tsx`、`DesignLab.tsx` |
| 真实工程和验证 | `eda/cli_adapter.py`、`eda/writer.py`、`integrations/library.py` | `Schematic.tsx` 的进度和回执 |

## 从一次生成读懂数据流

1. `state/design.py` 区分绘图来源 `mode` 和绘图方式 `drawMode`。`sheet` 读取当前状态，`compile` 在查库后编译草案。读取、浏览和切换绘图方式都不应新建工程。
2. `state/schematic.py` 依据方案、已确认状态、器件、引脚和绘图来源计算版本依据。`restore` 使用记录过的几何与选项重建草案并复查摘要。上游发生变化后，应重新编译，不能套用旧回执。
3. `create_local` 要求明确同意新建、项目版本和草案摘要匹配。写入前在项目锁内再次检查。已有完好且通过比对的同版工程会阻止重复生成。
4. `eda/writer.py` 创建随机命名的独立目录，通过 CLI 指定会话和图页。按批放置器件、检查引脚坐标、连接网络、添加说明并等待保存。用户输入经参数传入，避免拼接到执行代码里。
5. 后台模式重开已保存的工程。可见模式保留可编辑窗口，在单独的隐藏会话里重开原理图副本，回读前后校验文件摘要。读回位号、料号、型号、封装和逐脚网络，同时检查图元重叠及常规 DRC。
6. 本机 SQLite 保存设计事件和回执。原生工程另存为目录。工程入口或原理图文件发生变化后，重新载入或点击「检查文件变动」会使旧回执失效。手工修改不会自动回写草案，也不会被下一次生成覆盖。

## 接手后的第一次检查

在仓库根目录运行 `git status --short --branch` 和 `git log -1 --oneline`，确认正在处理的版本和本地改动。首次环境安装见 [快速开始](../README.md#快速开始)。改动原理图时可先跑下面的专项测试。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_schematic.py tests/test_draft_pages.py
npm.cmd --prefix web test
npm.cmd --prefix web run build
```

提交前再运行完整的 `python -m pytest -q`。离线测试用临时项目和模拟服务。客户端实测另行记录软件版本、会话类型、文件回读、页面显示和失败场景。不要把自动化测试通过写成实物验收。更新前端后重新构建，重启本地服务以加载后端改动。

## 下一次从哪里开始

先解决可见绘制能否稳定观察的问题。已确认 CLI 创建了可见会话，LED 保存和独立回读通过。可见窗口的画布接口曾连续返回黑帧，现有七帧证据来自隐藏渲染。下一次分别核对实时绘制与分步演示。确认工程已保存、画布确实更新和用户实际看到变化是三项不同的检查。不要用自动切换桌面焦点来掩盖这个问题。

随后再把 LED 原理图到 PCB 的验证步骤整理成可重复运行的测试。先保留新建独立工程、显式确认、精确会话定位、回读核对和失败保留，再扩大到多页复杂设计。具体通过条件见 [开发计划](development-plan.md)。

## 数据边界

仓库只包含源代码、测试、精选示例图和说明。请勿提交真实项目、数据库、登录状态、密钥、模型原始记录或带本机访问令牌的链接。运行 `doctor` 后共享输出前要检查其中的路径和服务地址。启用联网模型、商城、原厂资料或真实 EDA 测试时先确认所需数据范围和费用。默认优先使用隔离数据与后台测试。
