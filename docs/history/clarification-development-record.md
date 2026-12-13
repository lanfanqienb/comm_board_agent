# 通用需求澄清历史验收记录

这里保存各次开发和验收当时的记录。当前交付见 [通用需求澄清实现状态](../clarification-implementation-status.md)。

依据：requirement-clarification-spec.md 0.3。此文件只记录开发与验证状态，不代表用户确认了任何真实需求，也不构成人工完整性审核。

约束：仅本地需求澄清能力；不选型、不绘图，不提交或推送 Git，不操作真实项目数据或密钥。

## 已独立验收

- 原始输入、来源片段、不可变修订与幂等提交基础。
- 无当前修订时的纯问候处理；不伪造目标或修订。
- invalid_source 的独立失败审计与原子恢复；其他错误类型尚未全覆盖。
- 条目 update：稳定 item_id，更新后新版保留原条目身份，历史快照不变；原 add 提案摘要与重放兼容。
  - 主代理独立测试：update/analysis/recovery 合计 118 passed；随后全量 165 passed in 13.80s。
  - git diff --check：通过，仅既有换行转换提示。

- 提案输入门禁：已知纯问候不能通过 content_change 伪造硬件目标；工具 JSON 所有层级重复键、非有限数及溢出浮点拒绝。
  - 主代理独立完整测试：223 passed in 17.26s。

## 开发与离线验收过程

候选问题已通过独立验收：253 passed in 25.93s；审计发现的回读重提前缀重复建题问题已修复并增加回归。

可信用户回答入口已独立验收：完整 286 passed in 16.10s；回答绑定版本和问题摘要，原话先保存，未知保持问题开放，两种重复回答语义分开处理。回答仅记录答案，不自动覆盖相关需求；数值为派生校验结果，尚未自动合并进条目。

已有需求的验收标准在上次聊天中已记录为独立验收通过：完整 322 passed。保存和修订可判定通过条件，逐项检查 must 条目，需求改动后不沿用过期标准。

本地规则来源与精确测量值基础已通过本轮主代理独立验收；以下不表示整个阶段完成：

- 支持互斥的 user_text/rule 来源；只接受本机不可变版本规则表中存在的 ID、版本和条款，规则条款摘要进入来源投影及验收标准审计。模型建议仍必须引用本次用户原话，规则不能代替用户输入或代表用户确认。
- 已登记 generic-clarification@1 的 candidate-question 和 generic-unit-normalization@1 的 explicit-electrical-units。后者仅将明确的 mV/V 规范为 V、A/mA 规范为 mA；未知单位原样保留，其他换算不推测。原话不修改。本段验收时 CalculationSource、领域规则包和完整性判定尚未实现；后文按实际进展另行记录。
- value 支持 JSON 标量和一维标量数组；数组按有序序列保留，不去重或排序。小数用精确十进制字符串，直接调整十进制指数，不经 float 或 Decimal 默认精度舍入。无单位的整数计数和 bool 保留原类型；float、非有限数、对象、嵌套数组和孤立代理码点拒绝。
- 十进制输入及展开结果各限 10000 字符，超限或无法表示的指数明确拒绝，不尝试分配无限输出。对已有 value/unit 的条目做完整替换时必须同时显式提供 value 和 unit；null/null 表示主动清空，省略则拒绝，避免无意丢失量值。
- value/unit 纳入条目业务判等，单独改值产生修订并使旧验收条件失效；同源等价单位重放保持幂等；旧版无 value/unit 提案摘要和纯用户来源审计格式保持兼容。
- 开发自测：修复前本步测试 11 failed、15 passed；本步、独立审核新增用例和验收标准定向合计 76 passed；完整回归 362 passed in 37.20s（`.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider`）。
- 主代理独立验收：定向 76 passed in 9.08s；完整 362 passed in 35.74s；`git diff --check` 退出码 0，仅既有 LF/CRLF 转换提示。独立新增的集成测试覆盖单独改值、标准失效、历史快照、数组顺序与等价单位重放、极端指数拒绝和原子保存。

假设的来源、风险与用户针对具体内容的知情接受已通过本轮主代理独立验收；仍不启用版本确认或设计准入。

- `assumption_suggestions` 已改为类型化 `add/update/reject/supersede`。update 保持 assumption_id；supersede 将旧记录标为 superseded 并新建 active 假设；reject 保留 rejected 记录；所有历史版本和已保存答案保留。
- 本步只接收用户明确提出的设计边界，不提供任何工程默认值模板。statement 经通用文本规范化后必须等于本次用户来源片段，并有肯定假设/设计边界标记（如“假设/设计边界/设计上限/暂按/暂定/先按”或 assume/assumption/design limit/design boundary）；还核对原始上下文，拒绝疑问、否定及裁剪掉上下文的来源。其他自然语言形式保持待处理，不声称理解任意自然语言。程序附 `generic-user-assumption@1:user-proposed-design-boundary`，这条规则不把任意模型猜测合法化。原话与引用片段不修改。
- statement/sources/impact/risk/requires_acknowledgement 的内容摘要绑定具体假设；requires_acknowledgement 固定为 true，由程序所有。模型不能提交已接受状态、answer_id 或 acknowledgement 字段。程序专用问题完整展示 statement、影响和风险；相同内容复用问题，内容、来源、影响或风险改变后取消旧问题并新建问题，旧答案不继续生效。
- `answer-question --answer-kind adopt_recommendation --expected-assumption-digest <摘要>` 为可信本机接受入口，同时仍须 `--expected-revision` 和 `--expected-question-digest`。只接受明确短语（例如“按推荐”“接受该假设”）；普通 free_text、“确认”及否定句不会接受。先持久化原话，再在单一事务内记录答案、更新假设关联及修订，并独立回读。接受后假设仍是假设，不是实测事实，也不代表整版确认。
- 拒绝操作对本次完整原话采用保守短语白名单（例如“拒绝该假设”或 reject this assumption），不能用“不要拒绝”或裁剪其来源代替明确拒绝。未接受假设列入 readiness 的待接受清单、两类 blockers 与 blocking_questions，完整性状态为 incomplete；全部接受后仍不会自动获得领域完整性或设计准入。
- 旧无假设提案摘要及普通 free_text 回答摘要键集保持兼容。旧非法未类型化假设提案现在返回 invalid_arguments；保留了其输入待处理、不产生修订的测试保护。
- 开发验证：初始本步 8 failed；独立审核补出的否定拒绝缺陷已修复；裁剪否定/疑问/事实误识别的 4 项测试先失败后修复。本步与主代理新增 reviewer 定向 26 passed；完整回归 388 passed in 54.28s（`.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider`）；`git diff --check` 退出码 0，仅既有 LF/CRLF 转换提示；已检查 `answer-question --help` 正确显示专用接受参数。本段仅开发自测，不是独立验收声明。
- 主代理独立验收：本步、reviewer 与旧可信回答定向 59 passed in 12.28s；完整 388 passed in 46.92s；`git diff --check` 退出码 0。独立审查补出的否定拒绝及裁剪来源问题共四个参数组合已通过；接受/风险修改/过期摘要/重复消息/故障回滚均通过真实临时 SQLite 验证。

本地领域规则包的适用性、缺项问题与覆盖边界已完成开发自测和主代理独立验收：

- 登记不可变的 `usb-uart-minimum@1` 本地规则包；通用需求流程按适用证据绑定规则包，不以偶然出现的 UART、电机或温度词汇推断整机目标。未知、混合及超出普通室内台架且无隔离边界的目标保留覆盖缺口。
- 按包定义及条件生成必要字段、阻断性缺项问题和真实 RuleSource；缺项问题按包、规则、字段及范围复用，条件改变时取消旧问题。可信 `answer-question` 仅将程序问题的对应字段合并到当前修订；普通候选问题的回答不自动改写需求。撤回条目、变更范围和必要条件会同步当前问题及验收标准关联，历史快照保留。
- 有效字段要求类型、单位、状态、范围及用户原话证据一致；仅有用户来源类型不构成数值证据。拒绝将 USB 连接推成 500 mA、将单个波特率同时当默认值与上限、将目标负载电流当输入预算。等价显式单位可以规范化，只有与程序问题和字段精确绑定的可信回答享有回答上下文。
- 保留非关键未知与风险注释的类型化编辑及审计；已成为关键 must 的未知项必须同次移出非关键清单。包内验证规则目前仅登记，运行状态明确为 `unchecked`；不产生 `verified_by_rules`、当前版确认或 `design_ready`。
- 开发自测：完整离线回归 `430 passed in 55.75s`（`.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider`），`git diff --check` 退出码 0，仅既有 LF/CRLF 转换提示。测试用模拟模型响应或本地传输，无真实大模型调用。本段是开发自测记录，不是独立验收结论。
- 主代理独立验收：完整离线回归 `430 passed in 32.37s`，`git diff --check` 退出码 0；未调用真实大模型。此结论只覆盖本地规则包适用性、缺项、覆盖边界及既有回归，不表示确定性预检、记录确认、完整性审核或真实模型端到端验收完成。

确定性冲突、不可变计算记录及证据过期处理已完成开发自测和主代理独立验收：

- 对已绑定包的 `baud_order`、逻辑电平一致性、目标供电功率预算及同时供电保护条件执行程序预检。各规则单独报告 `passed/failed/cannot_evaluate/not_applicable`；原包和通用规则内容未改动。默认波特率超过上限、已知目标输出功率超过理想输入上限，以及有明确拒绝电平转换证据的电平不一致产生程序硬冲突。仅电平不一致先生成阻断性、可回答的澄清问题；否定转述和疑问不当成拒绝转换。保护标准缺失、缺操作数、未知效率或板内耗电保留 `cannot_evaluate`，不伪装成规则通过或硬件可行。
- 功率比较写入 append-only `requirement_calculations`，记录版本化规则、唯一键操作数、精确十进制数值和单位、各输入来源与结果；计算摘要排除 ID、工程和时间。计算来源只用 calculation_id，不伪造 input_id。计算、当前冲突及修订快照在单一写事务提交并回读；历史计算可按工程隔离查询，旧冲突在新修订中保留 resolved 历史。当前计算的操作数、来源、结果和规则状态在回读时重新核对；旧计算不能作为当前开放冲突证据，模型提案也不能直接将计算来源提升为新需求事实。
- `precheck_requirements(revision_id)` 和 `read_requirement_state` 纯读；前者在一个读取事务中取得当前修订与计算记录，旧版请求返回 stale_revision。当前版冲突进入内容摘要、readiness 阻断及完整性评估；当前规则通过仍不自动得到 `verified_by_rules`、记录确认或 `design_ready`。
- 开发自测：新增独立 reviewer 用例及回归合计 `436 passed in 32.92s`（`.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider`）；`git diff --check` 退出码 0，仅既有 LF/CRLF 转换提示。测试全部离线，未调用真实大模型或中转站。本段不是主代理独立验收结论。
- 主代理独立验收：完整离线回归 `436 passed in 47.87s`，`git diff --check` 退出码 0；未调用真实大模型。验收范围限于当前预检、冲突和计算证据及既有回归，不构成记录确认、完整性审核或设计准入验收。

可信本机预览、指定版本记录确认与双门禁已完成开发自测和主代理独立验收：

- 新增 `preview-revision`/`confirm-revision` CLI 专用操作。`local_os_identity` 从当前 Windows 登录令牌读取 SID；服务不接受调用者自报 actor。模型白名单工具不包含确认或创建预览凭证。预览返回当前修订的目标、条目及来源、问题、假设、冲突、风险、未知项、验收矩阵、版本摘要与两种门禁，并在 append-only `requirement_previews` 保存同工程、身份、版本、摘要、范围及已展示局限的凭证。
- 确认固定 scope=`recorded_requirements`，检查同一 OS 身份、当前修订、版本号、算法、摘要和预览凭证；事务内重算 `record_confirmation_eligible`，提交 append-only `requirement_confirmations` 并回读确认。`(project_id,actor_id,action_id)` 同载荷重放返回原确认 ID，异载荷返回 idempotency_conflict；旧版预览、他人凭证和未处理输入均不能新确认。实质修订后旧确认留历史而不再确认新版。
- 记录确认与设计准入分别计算。无适用领域包但具有真实目标、合法条目且无已知确认阻断的部分记录可以被确认，同时完整性仍为 `unverified`、`design_ready=false`。未知转换效率或板内耗电不会单独阻断记录确认；确定性硬冲突、必要未答问题、无效字段和未处理输入仍阻断。没有人工完整性审核与全部规则覆盖时不放行设计。
- 开发自测：完整离线回归 `442 passed in 49.62s`（`.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider`），`git diff --check` 退出码 0，仅既有 LF/CRLF 转换提示；Windows 本机 SID 读取仅断言格式，未打印 SID；确认 CLI 帮助显示指定版本与摘要参数。测试未调用真实大模型或中转站。本段不是主代理独立验收结论。仅有待处理原文而尚无修订时完整性为 not_assessed；目标可能同时由其他电源供电但缺可验证保护标准时生成阻断性澄清问题。
- 主代理独立验收：完整离线回归 `442 passed in 43.98s`，`git diff --check` 退出码 0；未调用真实大模型。确认事实与设计准入保持分离。此验收不覆盖尚未实现的人工审核或真实模型闭环。

独立可信人工完整性审核与设计准入已完成开发自测和主代理独立验收：

- 新增 `review-completeness` CLI 和 `submit_manual_completeness_review` 本机可信入口；审核者 SID 由 OS 注入，不接受模型或请求自报身份。7 个通用清单主题逐项要求适用性、发现/不适用理由及可解引用的本工程证据；审核必须声明覆盖全工程与当前全部领域，保留结论、未解决发现和理由。`requirement_manual_reviews` append-only，按工程/审核者/action_id 幂等；回读核对行身份与证据摘要。审核不修改需求版本或内容摘要。
- `approved` 不允许缩小当前目标范围、保留阻断发现、遗漏已记录非关键未知，或绕过已知必需缺项、失败规则、硬冲突、待答必要问题和不可验收 must；`needs_clarification/rejected` 可保存，但同版后来的否定审核会撤销旧批准的完整性效力，保留既有记录确认事实。实质修订后旧审核不能沿用。
- 分开计算 `verified_by_rules`、`verified_by_human` 与 `record_confirmed`；只有当前版用户记录确认、通用检查和完整规则或可信人工完整性证据同时成立才给出 `design_ready=true`。完整性通过只表示需求信息足以进入下一步，不执行方案设计，也不证明硬件可行。
- 开发自测：完整离线回归 `447 passed in 49.99s`（`.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider`）；`git diff --check` 退出码 0，仅既有 LF/CRLF 转换提示；CLI review 帮助可见独立审核参数。测试未调用真实大模型或中转站。本段不是主代理独立验收结论。
- 主代理独立验收：完整离线回归 `447 passed in 49.81s`，`git diff --check` 退出码 0；未调用真实大模型。该结论覆盖本地可信审核、规则/人工完整性和设计准入门禁，不代表真实模型交互已验收。

CLI/运行循环接入、错误恢复及 H.1—H.44 离线覆盖审计已完成开发自测和主代理独立验收：

- `run/chat --mode requirements` 使用通用需求状态和当前版开放问题驱动 `ProjectState`，模型 `final_text` 不改变确认或设计门禁；重启后重读当前需求状态。该模式只暴露 `read_requirement_state`、`propose_requirement_analysis`、`precheck_requirements` 三个模型工具，不暴露 UART 专用计算、旧 USB-UART 写工具、EDA/LCSC 或可信本机确认/审核。新增只读 `requirement-state --project`；`status` 在需求模式下即时刷新已存状态。旧 `requirements` 与 general 模式保留兼容。
- H.7 精确进度问句按有审计的普通聊天处理，混合改动不能被吞。H.17 目标标题但零有效项时阻断双门禁，并在无其他开放问题时询问用途、外部对象和边界。H.44 仅完整明确更正原话可撤销旧 USB-UART 包条目，且本次提案须有来源的新温度目标和领域；旧修订、旧确认留历史但当前失效。
- 可归因到本工程当前待处理输入的 schema/业务校验失败记 append-only 安全审计和 `ERROR_RECOVERABLE`；schema 失败工具响应不回显非法参数值，审计只存摘要、代码和固定原因。旧 `invalid_source` 限制表原子迁移到通用错误码表并保留历史行。确认旧版时返回当前版及最近 20 版的字段级前后摘要，原文和自由文本只显示哈希/长度，过长差异标省略数量。内容投影对普通文本 CRLF/NFC 和条目排序保持摘要稳定；用量事件、普通聊天和预览不改需求内容摘要。
- 本切片先验收程序契约。H.2/H.8/H.20/H.35/H.36/H.37 的语言理解或问句由后文的真实模型样本验证，H.15 模型候选结构化记录另见下文。
- 开发自测：完整离线回归 `459 passed in 57.86s`（`.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider`）；`git diff --check` 退出码 0，仅既有 LF/CRLF 转换提示。此为开发自测，不是主代理独立验收结论。
- 主代理独立验收：完整离线回归 `459 passed in 57.80s`，`git diff --check` 退出码 0；未调用真实大模型。离线程序门禁及场景覆盖成立，真实语言理解、提问质量与 H.15 模型候选结构化留痕仍待后续。

主代理独立验收：CLI/loop/H 矩阵切片完整离线回归 `459 passed in 57.80s`，`git diff --check` 退出码 0；未调用真实大模型或中转站。

H.15 模型候选假设 sidecar 已完成开发自测和主代理独立验收：

- `candidate_assumptions` 只接受随实质需求提案提交的未采纳模型候选。statement、精确十进制 value/unit、impact、risk、当前用户原话上下文 source 均有类型/长度/来源校验；陈述中的数值和单位须与结构化字段一致。原话仅证明讨论上下文，不证明用户提出了该候选值。
- 候选独立存于 append-only `requirement_candidate_assumptions`，按 input_id、proposal_digest、base_revision_id、accepted_revision_id 绑定；与修订和输入处理在同一事务写入、回读，重试幂等。读回验证候选摘要、已处理输入与修订父链。旧提案无候选时摘要保持兼容。
- `read_requirement_state` 可读历史候选与当前版标记，可信预览仅展示当前版候选并明确“未采纳的模型候选及风险”。候选不进入修订内容摘要、不能填补必需字段、不能改变记录确认或设计准入。用户主动采用仍需要新可信原话和既有假设/回答流程。
- 开发自测：完整离线回归 `463 passed in 60.28s`（`.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider`）；`git diff --check` 退出码 0，仅既有 LF/CRLF 转换提示。未调用真实大模型/API 或中转站。本段不是主代理独立验收结论。
- 主代理独立验收：完整离线回归 `463 passed in 62.75s`，`git diff --check` 退出码 0；未调用真实模型或中转站。模型候选在离线契约中保持未采纳身份，真实模型是否正确提出和解释候选仍待在线验收。

## 真实模型交互验收

2026-12-13 在用户恢复中转站额度后，通过 `gpt-5.6-sol` 验收 H.2、H.8、H.20、H.35、H.36 和 H.37。验收使用规格样例和临时 SQLite 项目，逐项核对真实模型回复、工具调用与保存结果。场景证据见 [H.1—H.44 验收矩阵](../h-coverage-audit.md)。

- 需求模式接入专用系统提示并限定 90 秒单次等待。短句实测暴露了必须项待解和空条目两条路径的阻断缺口。最终程序重放两份实际模型提案，均会保存阻断问题并关闭确认和设计准入。
- USB-UART 正例提取全部 16 个基础字段。新修订使用版本化证据语义识别明确的双端共用电平，旧修订仍可按原语义回读。复验中模型更新了 16 条可判定验收标准，同时把暂不限的尺寸和采购成本作为非关键未知项保存。
- 本机确认前 USB-UART 修订处于 `READY_FOR_CONFIRMATION`，规则完整性为 `verified_by_rules`，设计准入关闭。经 Windows 本机身份预览并确认指定修订后，重新从 SQLite 回读得 `CONFIRMED` 和 `design_ready=true`。
- 最终主代理独立回归 `471 passed in 59.27s`，`git diff --check` 退出码 0。真实响应日志共返回 1,364,787 Token，另有一次超时没有返回用量。

明确需求阶段已按离线契约与本轮真实样本完成验收。设计准入的实测结论适用于上述临时 USB-UART 项目。

## 通用入口与旧记录兼容

- 新项目的 `run` 和 `chat` 默认进入需求模式。后续运行沿用项目已保存的模式。只有需求对话进入需求待处理队列。工具模式保留查询和计算的运行历史。新项目和未选定模式的旧项目均由 SQLite 首次写入确定模式。
- 已有 USB-UART 字段快照可通过 `requirements` 只读查看。旧字段确认命令和模型调用入口已停用。沿用历史条件时，可在新需求项目中重新记录，并按版本预览和确认。
- 规则完整性已通过时，仍可提交人工审核。程序重新读取审核记录，保留规则与人工两类依据，并按规则优先显示完整性结论。
- 本轮主代理独立离线回归为 `477 passed in 61.69s`，并用临时数据库复核了并发首写、旧工具调用拒绝、历史只读和规则与人工审核并存。正式使用方法见 [需求操作指南](../requirements-guide.md)。
