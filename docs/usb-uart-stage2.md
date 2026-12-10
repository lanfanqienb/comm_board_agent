# USB 转 TTL UART：阶段 2 工作记录

更新日期：2026-12-10。项目状态示例：`usb-uart-stage2-demo`，保存在本机被忽略的 `.agent-data/projects/agent.sqlite3`。

按用户后续决定，当前程序默认不设置步骤、整次运行时长或 token 阈值。示例真实调用的 29,648 tokens 属于历史用量，项目仍会记录它。

## 当前确认结果

此前真实模型提出 Type-C 与 USB 给接口板供电。2026-12-10 用户确认了更多参数，已写入本机项目状态：

| 参数 | 当前值 | 状态 |
|---|---|---|
| USB 接口 | 优先 Type-C | 用户偏好，已按 Type-C 路线记录 |
| 接口板自身供电 | USB 直接供电 | 用户确认 |
| UART 逻辑电平 | 3.3 V | 用户确认；实际目标设备规格仍需核对 |
| 通信参数 | 默认 115200 bps，1 路 UART | 用户确认；默认值不等于最高支持值 |
| VCC 引脚 | 预留供电输出 | 用户确认意向；输出电压与最大电流未知 |
| 最高支持波特率 | 未知 | 待确认；至少应覆盖 115200 bps |
| 目标设备连接器、板尺寸、驱动与预算 | 未知 | 后续细化 |

“USB 给接口板供电”和“VCC 引脚向外供电”是两个电源需求。已记录 VCC 输出意向，不能仅凭 3.3 V UART 电平推定 VCC 输出电压，也不能在电流未知时确定 USB 电源预算。模型不得修改用户已确认的值；用户改动时，选型、原理图、PCB 和测试证据被标为需要复查。当前 `ready_for_design=false`，缺最高支持波特率、VCC 输出电压与最大电流。

## 候选方案的当前状态

先比较两条设计方向。用户当前需要 3.3 V UART，因此优先研究固定 3.3 V 方向；两者均未完成器件核验：

| 方向 | 待确认条件 | 需要核对的资料 |
|---|---|---|
| 固定 3.3 V UART 输出 | 目标设备是否接受 3.3 V；是否需目标供电 | USB-UART 芯片电源/IO 规格、Type-C 接口接法、保护与驱动 |
| 可选 3.3 V / 5 V UART 输出 | 是否确实需要兼容两类目标设备；如何避免误拨与过压 | 芯片 IO 容限、电平转换器资料、接口标识与防错设计 |

器件候选先记录为 **待核验**：WCH CH340 系列与 Silicon Labs CP2102N。WCH 官方下载入口 `https://www.wch.cn/downloads/CH340DS1_PDF.html` 本机可访问，但返回动态网页外壳，尚未取得数据手册正文；Silicon Labs 官方数据手册入口 `https://www.silabs.com/documents/public/data-sheets/cp2102n-datasheet.pdf` 在本机返回 HTTP 403。此时不能声称已核实引脚、供电、最高速率、封装、驱动或现货价格，也不能据此选定芯片。下一步需要取得可核查的数据手册、核对嘉立创 EDA 器件库与供应信息，再填写有依据的方案比较。

## 如何运行与验收当前软件成果

```powershell
.\.venv\Scripts\python.exe -m comm_board_agent run --mode requirements --project usb-uart-stage2-demo --prompt '我要一个 Type-C 接口、USB 给接口板自身供电的 USB 转 TTL UART 模块'
.\.venv\Scripts\python.exe -m comm_board_agent requirements --project usb-uart-stage2-demo
.\.venv\Scripts\python.exe -m comm_board_agent confirm-requirement --project usb-uart-stage2-demo --field usb_connector
```

`--mode requirements` 仅向模型开放需求提案/读取与 UART 计算工具，不提供 EDA 工具。再次启动 `requirements` 应保留提案和确认。`confirm-requirement --value 3.3` 可由用户直接确认电平；当前示例尚未做此确认。运行记录中的 `completed` 表示本次模型回答结束，**不是硬件需求验收通过**；需求是否可进入设计以 `ready_for_design` 和未决/冲突列表为准。

## 阶段 2 尚待完成

1. 用户确认 VCC 输出电压与最大电流、最高支持波特率。3.3 V UART、默认 115200 bps、1 路、优先 Type-C、USB 给接口板供电已记录。
2. 取得两种候选器件的可核查数据手册与实际供货信息，记录型号、资料版本、关键引脚、IO 电平、USB 接口要求、驱动及封装；区分事实、计算和假设。
3. 运行参数缺失、冲突、用户改需求和重启恢复案例；给用户一份带来源的最终候选方案及未决事项表。

完成以上任务后才把阶段 2 标为通过，再进入真实原理图与 PCB 工程。
