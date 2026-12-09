# 嘉立创 EDA 只读能力核验

核验日期：2026-12-07。所有结论仅对应本机嘉立创 EDA 专业版 4.1.126。

| 能力 | 状态 | 证据或限制 |
|---|---|---|
| CLI 检测 | 已验证支持 | 官方检测脚本找到国内版 4.1.126.e878aa07 |
| 桥接连接 | 已验证支持 | `doctor`: connected=true、versionMatch=true |
| 运行模式 | 已验证支持 | ONLINE |
| 会话读取 | 已验证支持 | 一个 `origin=user` 会话，未关闭、未修改 |
| 运行环境读取 | 已验证支持 | invoke 返回 4.1.126、客户端、国内版、在线模式 |
| 当前工程读取 | 已执行但无工程 | 当前会话 `path:null`，`getCurrentProjectInfo()` 没有工程结果 |
| 原理图 Source 器件接口 | 已验证公开方法存在 | add/update/replace/remove/get 等；尚未实际写工程 |
| 原理图 Source 导线接口 | 已验证公开方法存在 | add/remove/removePinWires；尚未实际写工程 |
| PCB Source 接口 | 尚未验证/实验性 | 运行时对象存在，但 doc 表明为 alpha，无公开方法签名 |
| 原理图/PCB DRC | 已验证文档入口存在 | 尚未对真实工程执行 |
| 真实器件、网络、PCB 读取 | 尚未验证 | 当前没有打开可测试工程 |
| 工程写入、导出、自动布线 | 尚未验证 | 本轮明确没有执行 |

本轮没有创建工程、切换模式、关闭会话或修改任何 EDA 数据。

## 2026-12-08 增量核验

Python `EdaCliAdapter` 用固定的三个只读命令再次调用本机 CLI，并检查进程退出码、JSON 解析和 envelope 的 `ok`。本次 `doctor` 返回 `connected:true`、`versionMatch:true`、桥接版本 `4.1.126.e878aa07`；`mode query` 返回 `ONLINE`；`session list` 返回空数组。调用期间曾有一次 `doctor` 结果为 `connected:false`，稍后重试为已连接，表明连接状态会变化。当前没有工程会话，不能据此声称器件、网络或规则检查能力已实际验证。

## 2026-12-08：真实工程器件读取

用户打开已有云端工程 `STM32F427_3.7_2` 后，CLI `session list` 找到唯一 `alive` 的用户会话。经官方 `DMT_Project.getCurrentProjectInfo()`、`DMT_Schematic.getAllSchematicsInfo()` 和 `SCH_SourcePrimitiveComponent.get()` 只读调用，读取 `Schematic1 / P1` 上的 `U23`：制造商型号 `STM32F427VGT6TR`，供应商封装 `LQFP-100(14x14)`，100 个引脚。CLI 外层及 Source 方法返回值均为成功。随后独立 Agent 的真实模型调用了封装后的只读工具，结果回传并形成最终回答。

此项将“真实工程信息读取”标为已验证支持，范围为工程元数据、图页和指定器件属性/引脚。网络、其他图页、PCB 数据、ERC/DRC 仍尚未验证。本次没有创建、保存、修改或关闭用户工程与会话。

## 2026-12-08：PCB 网络摘要与失败路径

对同一个打开的工程调用本机官方 `PCB_PrimitiveComponent.getAllPrimitiveId()` 与 `PCB_Net.getAllNetsName()`，实际返回 **87 个 PCB 器件图元 ID**、**85 个网络名称**，前五个网络名为 `GND`、`+5V`、`3V3`、`$1N10891`、`VIN`。独立 Agent 的 `read_eda_connectivity` 也读取并回传了这一摘要。此证据只说明可以读取器件数量和网络名称；未核对 PCB 器件具体属性、焊盘连接、走线或设计正确性。

同一只读调用中，`SCH_Netlist.getNetlist('JLCEDA')` 返回空字符串，原理图网表标为**本次读取失败**，不可据此推断网络连接。用不存在的位号 `U99999` 验证器件查询失败，实际返回 `PRIMITIVE_NOT_FOUND`；适配器将其映射为 `ok:false`。本轮没有修改或关闭用户工程。

