# “明确需求”阶段规格与实现边界

本文保留 2026-12-12 的 v0.3 目标契约。术语 `MUST` 为必须满足，`SHOULD` 为默认采用且偏离须记录理由。工程指 `project_id` 所指的单个设计任务。同一工程在本阶段最多有一个当前设计目标。所有时间用 UTC ISO 8601 保存，显示时可转本地时区。所有 ID 在工程内稳定且不复用。

当前已交付的流程以 [实现状态](clarification-implementation-status.md) 和 [场景验收矩阵](h-coverage-audit.md) 为准。运行、问题回答、预览与确认的实际入口见 [操作指南](requirements-guide.md)。

可信确认与审核目前使用 Windows 本机 CLI。规格中的远程认证入口、选择题回答动作和独立的 `REVISION_REQUIRED` 状态属于目标契约，尚未交付。修订变更仍会使旧的版本确认失效。

## A. 范围与边界

本规格面向不同硬件目标的通用“明确需求”流程：先保存原话，再建立草案、追溯条件、澄清问题、检查已知矛盾、制定验收方法，并由用户确认指定版本的记录。模糊表述可建立草案，不自动生成确认。USB-UART 只作为 K 节第一个领域规则包及 H 节测试样例；通用数据模型、状态机和完成条件均不得要求 UART 字段。

本阶段不执行系统拆分、联网资料检索、器件选型、原理图、PCB 或仿真。需求数量级预检不证明硬件可行。领域规则包是本机已定义的条件、缺项模板和预检规则，不是本阶段的元器件检索服务。

- **进入条件：**合法 project_id，可信 CLI/API 接收输入；模型分析前先持久化用户原文。普通聊天不自动建立设计目标，未知需求类型保留 unknown，禁止回退为 USB-UART。
- **记录确认结果：**用户主动确认了当前版本所记录的条件、假设和未知项，且提交后回读一致。此时 record_confirmed=true，只陈述用户确认事实，不能据此声称完整性通过。
- **进入方案设计条件：**另行计算 design_ready；必须满足用户确认当前版、通用质量门禁及足够的领域完整性证据。没有适用规则时默认 completeness_status=unverified、design_ready=false，按 E.3 继续澄清或人工审核。即使 design_ready=true，本步也不执行后续方案设计。
- **并发约束：**同一工程事务提交，expected_revision 乐观锁，同一事件重试只产生一次效果。确认、完整性审核与模型运行是三个独立事件类型。

本版本明确区分“用户同意当前记录”与“这些记录足够支持方案设计”。0.2 的单一 readiness.ready 废止；0.3 不使用同一布尔值表达两种结论。

## B. 通用状态机与独立的设计准入判断

WorkflowState.stage_status 描述需求记录的工作过程；运行状态 RunStatus、用户确认事实 record_confirmed 与 design_ready 分别保存/派生。CONFIRMED 不再表示所有领域的需求完整性已核验。状态转换由程序计算，模型不能指定。状态名不携带具体硬件类型。

| 状态 | 进入条件 | 允许动作 | 禁止动作 | 退出条件 |
|---|---|---|---|---|
| EMPTY | 没有真实设计目标且没有待处理输入 | 接收原话、普通聊天、建立草案目标 | 确认空记录、默认建立 UART 目标 | 新输入先进入 ANALYZING；识别目标后建立 DRAFT |
| DRAFT | 有目标但当前记录尚不足以请求确认；无更高优先级状态 | 补充条目、验证来源、提问、查看未知项 | 把目标标题当完整需求 | 补充输入或满足记录确认门禁后重算 |
| ANALYZING | 存在已落库但未分类/合并的输入 | 分类、提出分析、程序校验提交、恢复 | 漏过输入直接确认或进入设计 | 输入处理完后按下列优先级重算；失败进 ERROR_RECOVERABLE |
| NEEDS_CLARIFICATION | 有尚未解决的已知硬冲突或阻断记录确认的必要问题 | 集中提问、保存回答、对照冲突来源 | 用推荐值替用户回答、确认自相矛盾的记录 | 回答先入库并进入 ANALYZING；解除后重算 |
| READY_FOR_CONFIRMATION | record_confirmation_eligible=true，当前版尚无有效用户确认 | 展示当前记录及完整性状态、用户主动确认、继续补充 | 声称已足够设计、模型代确认 | 确认并回读后进 CONFIRMED；新输入进 ANALYZING |
| CONFIRMED | 当前版存在有效用户确认且无更高优先级状态 | 回读、继续澄清、申请领域/人工完整性审核、追加输入 | 用此状态自动跳入方案设计 | 实质修订使旧确认失效；非实质聊天处理后可返回本状态 |
| REVISION_REQUIRED | 曾确认的内容已发生实质修改，旧确认不适用于当前版；新记录尚未达到更高优先级状态 | 查看差异、修订、澄清、重新请求确认 | 沿用旧版确认 | 有新输入、阻断问题或可请求新版确认时重算 |
| ERROR_RECOVERABLE | 分析、提交或回读失败，原输入和最近成功版本仍存在 | 查看错误、按相同事件 ID 安全重试 | 丢输入、假报提交成功、继续设计 | 恢复成功后重算；不可恢复存储损坏另行报错停机 |

**状态优先级：**不可恢复存储错误停机；可恢复错误 → ERROR_RECOVERABLE；未处理输入 → ANALYZING；已知硬冲突/阻断记录确认的问题 → NEEDS_CLARIFICATION；当前版有效确认 → CONFIRMED；record_confirmation_eligible → READY_FOR_CONFIRMATION；曾有失效确认 → REVISION_REQUIRED；有目标 → DRAFT；否则 EMPTY。

规则包无匹配、适用范围不覆盖或缺少人工完整性审核属于 completeness_status，不自动伪装成一个 UART 缺项问题，也不单独制造状态。CONFIRMED + unverified 是合法组合，界面必须同时显示“当前记录已确认；需求完整性尚未核验；暂不可进入方案设计”。已知供电、接口、核心性能问题仍可阻断记录确认；不能通过宣布“没有规则包”来绕过已发现问题。

## C. 数据契约

字段类型采用 `string/int/bool/enum/list/UTC datetime`；`?` 表示可空，`[]` 表示数组。所有记录都含 `project_id:string`、`created_at:UTC datetime`，除非表中另述。数据库生成 ID 和时间，模型不得指定。`SourceRef` 必须采用 C.1 的带类型联合结构；不同来源不能混填，程序规则与计算结果无须也不得伪造 `input_id`。

| 对象 | 必填字段及类型 | 可选字段 | 不可变、关联和校验 |
|---|---|---|---|
| `RequirementInput` | `input_id:string`, `project_id`, `task_id:string`, `client_message_id:string`, `raw_text:string`, `received_at:UTC datetime`, `actor:enum(user)` | `content_hash:string` | 原文、归属、收件时间与 ID 只追加不可改删。分析状态和 `processed_revision` 存**独立处理记录**，不能回写原文记录。`(project_id,client_message_id)` 唯一；相同文本的新消息仍有新 ID。凭据误发按专门安全事件处理，原始输入存储政策见未决决策。 |
| `RequirementItem` | `item_id:string`, `revision_id:string`, `content:string`, `category:enum(interface,power,performance,environment,mechanical,verification,other)`, `priority:enum(must,should,optional)`, `status:enum(user_stated,proposed,assumed,needs_clarification,conflicted,withdrawn)`, `sources:SourceRef[]`, `verification_method:string` | `package_id:string?`, `requirement_key:string?`, `impact_scope:string[]`, `unit:string?`, `value:(JSON scalar or scalar[])?`, `acceptance_criterion_ids:string[]` | `item_id` 跨版本稳定；每版内容快照不可原地覆盖。领域规则字段须有 package_id 与该包定义的 requirement_key；同版有效 (package_id,requirement_key) 唯一；未分类需求可直接用通用条目记录，无须 UART key。`user_stated` 必须有用户原话来源；假设与推算不可冒充用户陈述。`status` 不含“confirmed”，确认属于整版。每个 must 项在 design_ready 前须有可判定验收标准；尚未明确时可保存记录并标为不可验收，不据此放行设计。 |
| `RequirementDraft` / `RequirementRevision` | `revision_id:string`, `revision_no:int>=1`, `project_id`, `goal_text:string`, `goal_source:SourceRef[]`, `parent_revision_id:string?`, `domain_context:DomainContext`, `applied_rule_packages:RulePackageBinding[]`, `digest_algorithm:string`, `content_digest:string`, `created_by:enum(program)`, `created_at`，以及 `items/questions/answers/assumptions/conflicts/acceptance_criteria/noncritical_unknowns/risk_notes` 八个类型化数组 | `change_reason:string?`, `changed_item_ids:string[]` | 草案/修订为同一不可变快照类型；数组类型按本表及 C.4。修订号单调加一，除首版外父版本必须存在；摘要按 C.4 生成。展示/确认读取已保存快照，不随实时查询改写。目标模糊可先建草案，但 goal_source 非空。 |
| `ClarificationQuestion` | `question_id:string`, `revision_id`, `reason:string`, `affected_item_ids:string[]`, `prompt:string`, `blocking:bool`, `answer_mode:enum(choice,free_form)`, `options:Option[]`, `recommended_option_id:string?`, `status:enum(open,answered,cancelled)` | `requirement_key:string?`, `other_answer_allowed:bool=true`, `impact:string[]`, `expected_value_type:string?`, `expected_unit:string?`, `allow_recommendation_adoption:bool=false`, `recommendation_assumption_id:string?`, `sources:SourceRef[]` | choice 模式要求 2～3 个真实不同选项；free_form 模式要求 `options=[]`、推荐选项为空，可填写实物数值、单位或描述。具体约束见 C.3；程序计算阻断级别。问题内容变化产生新版，状态变化留事件。 |
| `ClarificationAnswer` | `answer_id:string`, `question_id:string`, `input_id:string`, `source:UserTextSource`, `answer_kind:enum(option,free_text,adopt_recommendation)`, `answered_at:UTC datetime`, `actor:enum(user)` | `selected_option_id:string?`, `free_text:string?`, `adopted_assumption_id:string?` | 三类答案对应字段互斥；必须关联保存的用户原文和精确片段。选择项必须属于问题。按推荐仅在 C.3 条件成立时允许；新答案不覆盖旧答案。原型答案入口仍保存原话；正式确认使用独立的操作事件。 |
| `Assumption` | `assumption_id:string`, `revision_id`, `statement:string`, `sources:SourceRef[]`, `impact:string[]`, `risk:string`, `requires_acknowledgement:bool`, `status:enum(active,superseded,rejected)` | `acknowledgement_answer_id:string?`, `acknowledgement_source:UserTextSource?`, `acknowledged_statement_digest:string?` | 默认值一律为假设；程序补充值须有规则来源，模型推算须有计算记录。采纳推荐仍保留假设身份；用户回答绑定假设内容摘要，内容或适用范围变化后需重新知情接受。 |
| `Conflict` | `conflict_id:string`, `revision_id`, `kind:string`, `affected_item_ids:string[]`, `rule_id:string`, `rule_version:string`, `blocking:bool`, `evidence:SourceRef[]`, `status:enum(open,resolved)` | `resolution_sources:SourceRef[]`, `details:string?` | 程序规则产出阻断判定，模型可提出候选冲突。解决须有用户原话、规则或计算依据；程序解除冲突不需要制造聊天输入。 |
| `AcceptanceCriterion` | `criterion_id:string`, `revision_id`, `item_ids:string[]`, `method:string`, `pass_condition:string`, `evidence_expected:string`, `status:enum(defined,unverifiable)` | `risk_note:string?` | 每个有效 `must` 项至少关联一条可判定标准；此处定义未来如何验收，不执行硬件验证。标准的修改属于实质修订。 |
| `Confirmation` | `confirmation_id:string`, `project_id:string`, `action_id:string`, `actor_type:enum(user)`, `actor_id:string`, `identity_source:enum(local_os,authenticated_api)`, `channel:enum(cli,api)`, `preview_id:string`, `revision_id:string`, `revision_no:int`, `digest_algorithm:string`, `content_digest:string`, `confirmed_at:UTC datetime`, `scope:enum(recorded_requirements)` | `related_input_id:string?` | 可信入口的专用用户操作；身份由 OS/鉴权上下文注入，不能信任请求自报。展示记录、确认者、工程、版本号及摘要必须一致。`related_input_id` 仅供可选关联，不作为确认前置。scope 固定 recorded_requirements；有效性由可信事件、当前版本和回读结果派生，不取决于是否已核验领域完整性。见 C.2。 |
| `WorkflowState` | `project_id`, `stage_status:上述状态之一`, `current_revision_id:string?`, `last_confirmed_revision_id:string?`, `unprocessed_input_ids:string[]`, `open_question_ids:string[]`, `readiness:RequirementReadiness`, `allowed_actions:string[]`, `computed_at` | `prior_confirmation_invalidated:bool`, `recoverable_error_id:string?` | 只读派生视图，可缓存但回读时重算；不接受模型指定状态。RunStatus.COMPLETED 不代表 CONFIRMED，CONFIRMED 不代表 design_ready。 |
| `AgentRun` | `run_id:string`, `project_id`, `trigger_input_id:string?`, `started_at`, `status:enum(running,suspended,completed,failed)`, `base_revision_id:string?`, `model_id:string?`, `event_ids:string[]` | `ended_at`, `error_code:string?`, `idempotency_key:string?` | 记录分析执行，与需求状态独立；运行完成只说明本次分析结束。失败/重启后按原输入和预期版本重试，不重复写需求。 |

**引用关系：**输入 → 分析处理记录 → 修订项/答案；修订 → 条目/假设/冲突/验收标准；确认 → 可信用户操作、展示记录和特定修订；运行 → 触发输入及事件。`SourceRef` 引用本工程不可变输入、可解析的版本化规则或不可变计算记录。修订快照与审计事件同事务提交，再回读校验；不能只相信一次成功响应。`RequirementRevision` 的 `items/assumptions/questions/answers/conflicts/acceptance_criteria/noncritical_unknowns/risk_notes` 均作为显式数组保存，缺项表示空数组；不依赖可被后来事件改变的实时查询拼装历史版本。

### C.0 领域上下文、规则包与人工完整性审核

- **DomainContext：**`{resolution:unknown|identified|ambiguous|mixed, domains:[{domain_key,label,scope_item_ids,sources}], notes}`。domain_key 是有原话证据的功能类别，不是芯片或方案。未知保留 unknown；多个候选不强行选第一个。工程含混合目标时保留各目标范围，不按一个包宣称覆盖全工程。
- **DomainRulePackage：**`{package_id,version,package_digest,applicability_rules,required_information_rules,conditional_rules,question_templates,validation_rules,coverage_limits,field_normalizers}`，由程序注册的版本化配置定义。模型只提议类别/包及引用，程序按适用条件和登记表核对。用户可澄清类型，不能靠选择某个包绕过适用条件。通用层只执行这些接口，不导入任何固定 UART 字段。
- **RulePackageBinding：**`{package_id,version,package_digest,covered_domain_keys,scope_item_ids,applicability_sources}`。修订中保存绑定列表，允许为空。只有已登记且适用的包可以绑定；明确请求某个不存在的包返回 package_unavailable，不替换为默认包。包不适用、加载失败、版本不符分别记录原因；无匹配是正常的覆盖不足，不是伪造字段或非法数据。
- **CompletenessAssessment：**独立审核结果/派生视图，包含 `{assessment_id,revision_id,content_digest,coverage_status:none|partial|full,applied_package_results,uncovered_domains,open_findings,completeness_status,assessment_method,checked_at}`；规则结果逐条附 rule_id/version、通过/缺失/失败和来源。没有规则结果不能用空数组推断通过。运行时重算，历史评估保留；评估不是用户确认。
- **ManualCompletenessReview：**`{review_id,project_id,revision_id,content_digest,reviewer_id,identity_source,reviewed_domains,checklist:[{topic,applicability,findings,evidence}],unresolved_findings,decision:approved|needs_clarification|rejected,scope_limits,rationale,reviewed_at}`。只由可信人工审核操作创建；复核清单至少逐项检查目标/使用场景、输入输出与外部对象、供电/负载、核心性能、环境/安全、验收方法、未知项。每项写适用或有理由的不适用；这是一张通用检查清单，不要求任何具体 UART 参数。approved 须覆盖全部目标和剩余未知的影响，且没有阻断性发现。用户可同时是本机审核者，但必须单独主动提交审核记录及理由，普通“确认需求”不能生成它。

完整性评估与人工审核绑定当前版本及摘要，作为旁路证据追加，不放入该版本的内容摘要，避免循环。审核发现要修改需求、问题、风险或规则绑定时必须提交新修订，原确认和原审核不能套用到新版。相同内容重新审核本身不制造需求版本。

### C.1 来源是三种互斥的结构

`SourceRef` 使用 `kind` 判别，禁止携带另一分支的字段；三种合法类型如下。引用集合必须非空，且程序须实际解引用校验，不以 ID 格式正确代替来源存在。

| 类型 | 必填字段 | 校验规则 |
|---|---|---|
| `UserTextSource` | `kind="user_text"`, `input_id:string`, `start:int`, `end:int`, `quote:string` | `input_id` 指向本工程已保存的原文；`0 <= start < end <= len(raw_text)`，索引按 Unicode 码点计算，使用半开区间 `[start,end)`；必须满足 `raw_text[start:end] == quote`。原文和 quote 不做空白裁剪、Unicode 或换行规范化。孤立代理码点拒绝入库。 |
| `RuleSource` | `kind="rule"`, `rule_id:string`, `rule_version:string`, `clause:string` | 必须能在程序的版本化规则表中定位条款；条款内容对应不可变的 `rule_digest`。用于缺项判定、问题模板和显式默认假设；**不填 input_id**。 |
| `CalculationSource` | `kind="calculation"`, `calculation_id:string` | 引用本工程已保存的计算记录；记录含 `rule_id/rule_version`、带单位的输入、各输入来源、结果和结果单位。校验计算输入与当前条目仍一致，否则视为过期并重新计算；**不填 input_id**。 |

程序记录 `CalculationRecord={calculation_id,project_id,rule_id,rule_version,operands:[{key,value,unit,sources}],result,result_unit,created_at}`，`value/result` 按 C.4 的数值表示，记录不可修改。规则引用在提交时解析为 `{rule_id,rule_version,clause,rule_digest}` 后进入版本摘要；计算引用解析为 `{calculation_id,record_digest}`，`record_digest` 对上述记录除 ID、工程与时间之外的内容按 C.4 规则计算。引用形成有向无环图：只引用已保存的输入/规则/更早计算，不允许循环或计算引用自己。

用户陈述必须至少有一个 `UserTextSource`；系统默认值必须有 `RuleSource`，以及已有的用户授权来源（如果已授权）。模型给出的工程猜测在程序规则未收录前只保留在分析运行记录，不提升为可满足必需字段的已采纳假设。验收方法或问题模板来自程序规则时可以只有 `RuleSource`；计算结论必须有 `CalculationSource`，无需虚构用户原话。历史原始输入不可因展示时的文本规范化被改写。

### C.2 可信用户操作只确认当前记录

确认的权威来源是 CLI/API 专用用户操作，scope 固定为 recorded_requirements。它表达“用户同意这个版本怎样记载自己的要求、假设和已知未知项”，不表示领域信息已齐全。Confirmation.related_input_id 可以为空，不要求新增普通聊天消息，不进入待分析队列。

1. preview_revision 读取完整修订并展示条目、来源、假设、问题、风险、验收矩阵、版本号和摘要，同时展示 record_confirmation_eligible、completeness_status、design_ready 及理由。未核验完整性时必须直接展示“完整性尚未核验”，禁止使用“需求已完整/可以开始设计”按钮文案。
2. 可信入口保存不可变展示凭证 `RevisionPreview={preview_id,project_id,actor_id,identity_source,channel,revision_id,revision_no,digest_algorithm,content_digest,scope:recorded_requirements,displayed_completeness_status,displayed_limitations,presented_at}`。凭证记录显示内容，不证明用户阅读理解。模型读取内容不产生用户已看过的凭证。
3. 本机 actor_id 从 OS 身份取（Windows 使用 SID）；API 从鉴权上下文取，不能信任请求或模型自报。用户主动提交 action_id、preview_id、版本号和摘要，程序校验同工程、同身份、同范围和当前版本，事务内重算 **record_confirmation_eligible**。即使没有适用规则，只要已知记录门禁通过并显式展示局限，也可以确认当前记录；不由此增加设计许可。
4. 提交后重读修订与确认并重算内容摘要；一致才返回 record_confirmed=true。回读失败返回可恢复错误，重试先核验已有操作。有效记录确认要求身份合法、scope 正确、版本/摘要匹配和回读已核验；不要求完整性已核验。新输入尚未处理时禁止新确认及设计；历史匹配确认仍保留，是否需要失效在分析后按内容变更判断。
5. `(project_id,actor_id,action_id)` 幂等；同键同负载返回原结果，同键异负载返回 idempotency_conflict。模型不得调用 confirm_revision。审核与用户确认是不同操作；设计准入由 E 节计算，确认操作不能接受 model_ready 或 design_ready 覆盖值。

### C.3 问题形式与回答

- `choice`：仅在有 2～3 个实质不同且可解释的选择时使用，要求选项 ID 唯一；如果有可靠推荐，填本问题的 `recommended_option_id`，否则为 null，不捏造推荐。自由补充仍可使用。
- `free_form`：用于目标板最大电流、外部供电电压、设备接口描述等需要实物信息的参数，`options=[]`、`recommended_option_id=null`。数值问题必须指定 `expected_value_type` 和 `expected_unit`；不适用单位时填 null。例如“目标板峰值电流是多少 mA？”不强迫用户从预设电流档中猜选。
- “不确定，按推荐”只在 `allow_recommendation_adoption=true` 且存在已展示的具体 `recommendation_assumption_id` 时有效。该假设必须有程序规则来源、适用范围、影响与风险；对物理实测值可以建议**设计上限**，但必须得到用户接受，且不得记为已知实测值。没有可靠推荐时，允许回答“不确定”，保存原话并保持该阻断问题开放。
- 明确的用户回答以原文和片段追溯，数值经程序校验单位、类型及有效范围。问题内容或推荐假设内容发生变化，旧回答不得自动用于新问题。已关闭问题的相同内容重送按幂等规则处理；用户主动更改原答案则保存新回答，并以新修订替代旧答案的效力。
- 普通聊天、模型结论和版本确认事件都不能被当作实物参数回答；确认当前记录前仍须先处理已知关键假设的知情接受，防止用记录确认绕过已知问题；未核验的领域完整性则单独展示。

### C.4 稳定版本摘要及实质修改

摘要算法名固定为 `req-content-v2:sha256`。0.3 将领域绑定改为通用内容，因此采用新算法标识；旧 req-content-v1:sha256 摘要只用于旧记录，不能静默重算或迁移为新版确认。

**内容投影范围：**摘要针对以下完整内容投影 `P`。不使用对象的任意全量序列化；新增持久化字段须明确是否属于投影。下列字段为空时保持指定类型：可空标量为 null，数组为 `[]`，不混用缺省与空字符串。

| P 的组成 | 纳入摘要的字段 |
|---|---|
| 根对象 | `digest_schema="requirements-content-v2"`，`goal={goal_text,goal_source}`，`domain_context`，`applied_rule_packages`，以及以下八个数组；未分类时 domain_context.resolution=unknown 且绑定列表为空，不能自动填 USB-UART |
| `items` | 每项的 `item_id,package_id,requirement_key,content,category,priority,status,sources,verification_method,impact_scope,unit,value,acceptance_criterion_ids` |
| `questions` | 每项的 `question_id,requirement_key,reason,affected_item_ids,prompt,blocking,answer_mode,options,recommended_option_id,status,other_answer_allowed,impact,expected_value_type,expected_unit,allow_recommendation_adoption,recommendation_assumption_id,sources`；选项包含 `option_id,label,consequence` |
| `answers` | 每项的 `answer_id,question_id,input_id,source,answer_kind,selected_option_id,free_text,adopted_assumption_id` |
| `assumptions` | 每项的 `assumption_id,statement,sources,impact,risk,requires_acknowledgement,status,acknowledgement_answer_id,acknowledgement_source,acknowledged_statement_digest` |
| `conflicts` | 每项的 `conflict_id,kind,affected_item_ids,rule_id,rule_version,blocking,evidence,status,resolution_sources,details` |
| `acceptance_criteria` | 每项的 `criterion_id,item_ids,method,pass_condition,evidence_expected,status,risk_note` |
| `noncritical_unknowns` | 每项的 `key,impact,risk,follow_up_condition`，均为非空文本；此处替代 0.1 中只有字符串的未知项列表 |
| `risk_notes` | 规范化后的风险文本数组；风险含义改变属于内容改变 |

此外，将投影中所有来源引用解析为 C.1 的规范对象：用户来源加入 `input_digest=SHA256(raw_text 原样 UTF-8 字节)`；规则来源加入已校验的 `rule_digest`；计算来源加入 `record_digest`。原始输入正文不整段复制进入 P；新收到的闲聊输入若未产生需求内容，不改变 P。domain_context 按 C.0 的全部业务字段纳入投影；applied_rule_packages 包含 C.0 规定的绑定字段，按 package_id/version 排序。修订另存 digest_algorithm，绝不以当前规则登记表覆盖历史版本；新增/删除绑定或包版本改变属于实质修订。

**规范化与序列化的强制顺序：**

1. 检查投影的字段类型、来源及关联完整性，拒绝重复逻辑 ID、重复有效 `requirement_key`、重复 JSON 键和非有限数。所有字段名为本规格指定的 ASCII 名；模型提供的额外键拒绝，不能悄悄纳入摘要。
2. 普通内容文本统一 `CRLF/CR → LF` 后做 Unicode NFC；不 trim、不折叠内部空白、不改大小写或标点。`RequirementInput.raw_text`、`UserTextSource.quote` 及其码点位置为例外，保留原样以便逐字核对。Markdown 展示样式不进入内容字段。
3. 测量量按已绑定领域包的单位规范化器，或有明确版本和来源的通用单位转换规则换算；没有适用换算规则时保留用户明确给出的单位和精确数值，不做猜测。数值用十进制**字符串**保存：无指数、无前导加号/多余零、去小数尾零，负零写 `"0"`（例如 `"3.30" → "3.3"`）。使用十进制精确转换，禁止二进制 float 舍入；整数计数和 JSON bool 保持整数/布尔类型。数值源自换算时保留原话，转换过程有规则或计算来源。
4. domain_context.domains 按 domain_key 排序且同 key 合并功能范围；绑定同一 package_id/version 只保留一个并合并 scope，同包不同版本不能同时绑定。covered_domain_keys/scope_item_ids 为集合，notes 为字符串。顶层实体数组分别按稳定的 `item_id/question_id/answer_id/assumption_id/conflict_id/criterion_id/key` 升序排序；字符串按 Unicode 码点字典序排序，区分大小写。选项按 `option_id` 排序；计算记录的 operands 按唯一 key 排序，重复操作数 key 拒绝。ID 引用数组、来源数组、`impact_scope/impact`、`risk_notes` 及领域包显式声明为集合的值数组视为集合，按各元素规范 JSON 的 UTF-8 字节升序排序；重复相同集合元素只保留一份。实体 ID 重复属于错误，不能通过去重掩盖。对象内任何新增数组须先声明是否有序，未定义时拒绝。
5. 所有对象键按 Unicode 码点升序递归排序。输出标准 JSON：双引号，UTF-8 无 BOM，非 ASCII 字符直接编码，除 JSON 必需的引号、反斜杠和控制字符转义外不转义；无额外空格、无缩进、无末尾换行。对应 JSON 参数为 `ensure_ascii=false,sort_keys=true,separators=(',',':'),allow_nan=false`；数值已在第 3 步转为十进制字符串或整数。
6. 对这些确定的字节计算 SHA-256 小写 64 位十六进制，得到 `content_digest`。保存投影与算法 ID；回读时重新生成 P、序列化及计算，不仅比较数据库里两个摘要字符串。

**排除字段：**`revision_id/revision_no/parent_revision_id`、工程/任务 ID、创建时间和执行者、运行 ID、重试次数、模型用量、输入处理状态、展示凭证、确认与失效事件、完整性评估/人工审核、派生 WorkflowState/RequirementReadiness 和界面排序。它们仍须审计保存。条目、问题等的稳定逻辑 ID 及投影内的来源关联属于内容，不得为重新排序而重新生成 ID。

**版本和失效规则：**对通过校验的候选投影与当前投影作规范比较；P 改变即属于实质修订，产生 `revision_no+1`，记录差异及原因，旧版确认对新版自动失效。包括目标、值/单位的实际含义、优先级、需求状态、来源关联、验收标准、假设与知情接受、冲突处置、问题/答案内容、风险及未知项处置的变化。门禁通过时转 `READY_FOR_CONFIRMATION`，有阻断项按 B 节优先级计算；无论状态名称如何，旧确认不可沿用。

P 不变时不产生新版本，旧确认保留：对象键顺序、数组展示顺序、同义的已规范化单位与十进制表示、普通文本的 NFC/换行差异、界面样式、时间戳、运行重试、闲聊、“继续”和纯确认事件。文本改写即使模型称“意思一样”，只要超出上述程序可判等规则，也保守产生新版；用户变更了事实来源，同值也属可审计的实质修改。`acknowledged_statement_digest` 对 `{statement,sources,impact,risk,requires_acknowledgement}` 用同一规范规则计算，不包含自身或后续确认事件，避免循环摘要。

## D. 通用状态转换表

拒绝业务写入不删除已经收到的用户原话。每个操作均返回记录确认与设计准入两项结果，不让前端从状态名自行推断完整性。

| 当前状态 | 触发事件 | 前置条件 | 下一状态 | 数据变化 | 拒绝条件 |
|---|---|---|---|---|---|
| 任意 | 新用户输入 | 合法工程和新消息 ID | ANALYZING | 原文先落库，待处理记录追加，保留旧版 | 同 ID 异内容返回冲突 |
| 任意 | 重送同消息 ID | 工程、ID、原文一致 | 原状态 | 返回原输入 ID，不重复写条目/答案/版本 | 不能只以文本相同判定相同事件 |
| EMPTY/ANALYZING | 模糊目标 | 有真实目标原话 | DRAFT 或 NEEDS_CLARIFICATION | 建草案，未知类型保留 unknown | 不凭空补目标，不默认 UART |
| ANALYZING | 普通聊天/“继续” | 无新条件或回答 | 按 B 重算 | 仅追加分类处理记录，不改需求版本 | 禁止当作改需求、接受假设或用户确认 |
| ANALYZING | 明确新条件或答案 | 来源、类型、预期版本合法 | 按 B 重算 | 规范投影变化时建立新版本和差异 | 非法来源、强行改旧版、版本冲突拒绝 |
| ANALYZING | 提议领域类别/绑定 | 有来源且程序登记包适用 | 按 B 重算，另算完整性 | 保存 DomainContext 和适用绑定；按包生成问题 | 无匹配保留未核验，不回退 UART；非法绑定拒绝 |
| DRAFT/ANALYZING | 无适用领域规则 | 有合法当前记录 | 按记录门禁重算；可以 READY_FOR_CONFIRMATION | 覆盖缺口进入完整性评估；继续基于原话建议问题 | 禁止把“无规则结果”视为“检查通过” |
| NEEDS_CLARIFICATION/ANALYZING | 回答关键问题 | 原话落库，问题匹配且值合法 | ANALYZING 后重算 | 保存答案与来源，产生修订或无变化处理 | 矛盾/未知不能悄悄关闭问题 |
| ANALYZING | 非法模型输出或分析失败 | 原文已保存 | ERROR_RECOVERABLE | 旧版保留，输入未处理，追加错误 | 禁止部分写入非法提案 |
| ERROR_RECOVERABLE | 按事件重试 | 重新读状态和基准版 | 按 B 重算 | 幂等提交，追加恢复事件，原错误保留 | 预期版本冲突须重新分析 |
| READY_FOR_CONFIRMATION | 用户确认当前记录 | C.2 校验和 record_confirmation_eligible 通过 | CONFIRMED | 追加确认并回读；design_ready 单独计算 | 无身份/凭证、旧版、已知冲突、未处理输入拒绝 |
| CONFIRMED/READY_FOR_CONFIRMATION | 人工完整性审核 | 审核者可信且绑定当前摘要、覆盖清单有效 | 记录状态不变 | 独立追加审核；通过 E.2 后可 design_ready=true | 模型代审核、旧版审核或仍有阻断发现拒绝准入 |
| CONFIRMED | 实质修改提交 | 投影变化且预期版本匹配 | 按 B 重算，prior_confirmation_invalidated=true | 新版、差异、确认失效；旧审核也不适用于新版 | 禁止挪用旧确认或旧审核 |
| CONFIRMED | 格式/排序/闲聊变化 | 规范投影不变 | 完成处理后可返回 CONFIRMED | 仅审计或展示变化 | 禁止为了重新排序换稳定 ID |

## E. 两种判断与领域完整性

### E.1 通用记录确认门禁

`RequirementReadiness={record_confirmation_eligible,record_confirmed,design_ready,completeness_status,coverage_status,confirmation_blockers,design_blockers,blocking_conflicts,blocking_questions,unprocessed_inputs,unverifiable_must_requirements,assumptions_requiring_acknowledgement,missing_required_fields,nonblocking_unknowns,validation_errors,uncovered_domains,assessment_refs,reasons}`。所有布尔值与集合由程序根据同一版本与已保存证据计算；模型不提供最终值。旧 readiness.ready 不作为兼容准入开关。

```text
record_confirmation_eligible = has_real_goal
    AND active_requirement_items > 0
    AND sources_and_links_valid
    AND validation_errors is empty
    AND unprocessed_inputs is empty
    AND blocking_conflicts is empty
    AND blocking_questions is empty
    AND assumptions_requiring_acknowledgement is empty
    AND no_recoverable_error

record_confirmed = exists_trusted_confirmation(scope=recorded_requirements)
    AND confirmation.revision_id == current_revision_id
    AND confirmation.content_digest == recomputed_current_digest
    AND confirmation_readback_verified
```

没有条目、只重复目标标题的记录不能以“用户确认”替代需求内容；非实质聊天不算条目。条目可以描述功能、场景、边界或约束，无须存在任何特定硬件字段。只有一条已知要求的合法部分记录也可以被用户确认，但不能因此获得完整性结论。

- blocking_conflicts 为已经有规则或人工证据支持的硬矛盾；模型候选冲突待核查，不由模型自行清除。
- blocking_questions 为已经确定影响供电、外部接口、核心性能或安全边界且尚未回答的必要问题。适用规则包的必需缺项必生成这些问题。尚不能确定必要性的领域探索问题可以标记为非阻断记录确认，但会保留在完整性缺口中；模型不能以降低级别获得设计准入。
- unprocessed_inputs 包括未分类、未合并和失败输入；假设的知情接受及来源规则沿用 C 节。
- unverifiable_must_requirements 是 must 项无可判定验证方法/通过条件；它阻止 design_ready，不妨碍用户仅确认“记录表达了我的想法”。界面必须展示“该要求尚不能验收”，不能声称已解决。
- missing_required_fields **只来自已适用的领域规则或已经记录的用户关键条件**，每项包含 package_id（通用规则可空）、rule_id/version、key、scope、reason。未知领域不能预填 UART key；没有适用包时该列表可以为空，但完整性状态仍为 unverified。
- nonblocking_unknowns 须标影响、风险和后续检查点。尺寸/预算等并非永远非关键：用户明确硬约束或环境风险使它们影响设计时，必须进入必要问题/设计阻断，不能挪到风险清单逃避检查。

### E.2 足够进入方案设计的独立判定

```text
generic_design_checks_pass = has_real_goal AND active_requirement_items > 0
    AND validation_errors is empty AND unprocessed_inputs is empty
    AND blocking_conflicts is empty AND blocking_questions is empty
    AND unverifiable_must_requirements is empty
    AND assumptions_requiring_acknowledgement is empty
    AND no_recoverable_error

rules_completeness_pass = applicable_packages_cover_all_domains_and_scopes
    AND at_least_one_applicable_package
    AND every_required_rule_evaluated
    AND missing_required_fields is empty
    AND no_failed_or_unchecked_required_rule
    AND no_unresolved_completeness_findings

human_completeness_pass = trusted_manual_review_for_current_revision_and_digest
    AND review.decision == approved
    AND review_covers_all_domains_and_required_topics
    AND no_unresolved_blocking_findings
    AND no_known_failed_rule_or_missing_required_information

design_ready = record_confirmed AND generic_design_checks_pass
    AND (rules_completeness_pass OR human_completeness_pass)
```

人工审核不能否认已知规则失败、绕过未答关键问题或豁免用户硬要求；若审核提出补充条件，应新建修订、重新请求用户确认，再审核新版。规则包全部通过也只说明需求信息在覆盖范围内足够支持下一步，不证明后续方案能满足指标。涉及混合目标时，一个包通过不能代表整个工程通过；人工审核可覆盖全工程或自动规则未覆盖的部分，但必须显式检查整个版本的整合边界。

completeness_status 为以下互斥结果，由程序按顺序选择：

| 值 | 条件 | 对 design_ready 的影响 |
|---|---|---|
| not_assessed | 尚无真实目标/非空合法记录，或初始尚未形成评估 | false |
| incomplete | 已发现必需缺项、未答关键问题、硬冲突、不可验收 must 或审核未解决的阻断发现 | false |
| verified_by_rules | 通用设计检查与 rules_completeness_pass 都通过 | 还需当前记录获用户确认 |
| verified_by_human | 通用设计检查与 human_completeness_pass 都通过，且未满足前一行 | 还需当前记录获用户确认 |
| unverified | 已有合法记录，但规则覆盖不足、类别不明、规则未能评估或缺少有效人工审核 | false；如实显示“完整性尚未核验” |

completeness_status 可以在用户确认之前得到 verified_*，但 design_ready 仍为 false。record_confirmed 可以在 unverified 时为 true，仍然不能进入方案设计。新待分析输入、错误或过期证据都会在 design_blockers 中阻断准入，不从一个 verified_* 标签单独推断准入。

### E.3 规则适用、动态提问与无匹配时的路径

1. 保存原话并识别用户实际功能目标；只有目标来源支持的类别才进入 DomainContext。程序只查本机规则登记表，唯一适用匹配才绑定；类别未知/歧义时先问“它要完成什么任务、与什么外部对象交互、在哪种场景使用？”，不加载 UART 模板。登记表为空或无匹配是允许的数据状态。
2. 领域包只提供其范围内的 required keys、条件 keys、问题及预检；程序据当前版本实例化问题并按 `(project_id,package_id,rule_id,requirement_key,scope)` 去重。包不适用的字段与结论不得迁移到其他硬件；切换类型时保留原版本和原始来源，对不再适用条目显式撤销/说明，而非硬性删除历史。
3. 没有完整覆盖时，先展示 coverage_status=none/partial 和 uncovered_domains/reasons。模型仍可结合用户原话提出针对性的**候选问题**，例如记录温度的范围、精度、记录间隔，或驱动电机的类型、电压、堵转电流；原文明确缺失的关键约束按通用规则升级为必要问题。能问对问题不代表已经有该领域完整规则；程序不能因模型输出“已完整”改变 completeness_status。
4. 用户可继续回答、补充使用边界或澄清类别，程序据新增来源重算。另一条路径是有能力的人工审核者按 C.0 提交当前版的完整性审核：不完整就给出遗漏问题，完整且范围明确时给出 approved 及证据。仅口头说“我确认”或模型声称“人工已审核”均无效；没有有效审核前维持 unverified/design_ready=false。当前记录符合 E.1 时可以先保存用户确认事实，并继续在下一修订补充。
5. 无适用规则不创建假的 rule_id。模型候选问题以用户原话与通用提问规则追溯，来源标记为分析建议；不冒充厂商事实或确定性领域校验。新增/替换规则包属于后续显式版本化工作，不由本阶段模型临时生成代码或规则来给自己放行。

## F. 模型、程序与用户权限

| 主体 | 允许 | 禁止 |
|---|---|---|
| 模型 | 解释输入性质、提出目标/条目/问题/冲突/假设候选，指出原文片段，建议分类与验证方式 | 直接写数据库、指定状态或版本号、声称用户已确认、自动选择问题答案、绕过门禁 |
| 程序 | 保存原文和审计；校验 Pydantic/枚举/单位/来源；按规则判冲突与阻断；生成版本、ID、摘要；事务提交与回读 | 根据模型自报跳过校验；覆盖或删除原输入；把缺失参数当零；将运行结束视为需求完成 |
| 用户 | 提供条件、回答问题、采纳推荐假设、查看差异、对展示的特定版本主动确认 | 通过一句未绑定版本的普通聊天被系统误判为正式确认 |

敏感凭据不得发送给模型；当前 ProjectStore 会遮盖配置中的密钥，未来“原始输入不可改”与密钥误发处置需采用独立受控存储和审计策略，不能在同一字段上既要求逐字永久保留又要求不可恢复地擦除。确认事件必须来自可信入口，不开放给模型工具调用。

## G. 最小工具契约

复用 AgentRuntime、ToolRegistry、RequirementsService 和 ProjectStore 的骨架；USB-UART 字段模型仅用于首个领域包。原始输入、用户确认和人工完整性审核属于可信入口，不向模型开放相应写操作。

| 操作及权限 | 输入 | 输出 | 错误 | 幂等/权限规则 |
|---|---|---|---|---|
| ingest_input，仅可信 CLI/API | project_id,task_id,client_message_id,raw_text | input_id、接收时间、待处理状态 | 工程非法、空输入、同 ID 异内容 | 同工程/消息 ID 返回原记录，先落库再分析 |
| read_requirement_state，程序每轮先读、模型可读 | project_id | 当前版本、通用状态、两种判断、完整性/覆盖状态、未处理输入/问题和允许动作 | 存储错误 | 无副作用，不以 UART 字段补状态 |
| propose_requirement_analysis，模型建议、程序校验提交 | input_id,expected_revision,goal?,item_patches[],domain_suggestions[],question_suggestions[],assumption_suggestions[]，均带来源 | 接受/拒绝、修订差异、记录确认门禁、覆盖缺口和问题 | 非法来源/类型、版本冲突、伪造规则 | 同输入/提议摘要幂等；包适用性由程序核对，拒绝模型指定状态/design_ready |
| record_clarification_answer，仅可信用户入口 | question_id,client_message_id,raw_text,answer_kind 及答案 | answer_id、来源、处理结果与两种判断 | 问题过期、单位非法、无推荐、冲突答案 | 先存原话，同事件只处理一次；模型不能代答 |
| precheck_requirements，程序确定性工具 | revision_id | 通用检查、适用包逐规则结果、计算记录、缺项、未覆盖领域和完整性评估 | 单位非法、版本/规则加载错误 | 同版/规则/输入幂等；无包返回未核验，不返回通过；不执行外部检索 |
| preview_revision，模型可读内容，用户展示由可信入口执行 | revision_id 及可信身份/渠道 | 完整记录、差异、C.4 摘要、两种判断与局限；用户展示后另有 preview_id | 版本不存在、显示失败、身份缺失 | 不改修订；追加展示凭证，模型读取不伪造用户展示 |
| confirm_revision，仅可信用户操作 | scope=recorded_requirements,action_id,preview_id,revision_id,revision_no,digest_algorithm,content_digest | record_confirmed、confirmation_id、回读结果、独立完整性/设计准入判断 | unauthenticated、forbidden、stale_revision、not_eligible_for_record_confirmation、preview_mismatch、readback_mismatch | C.2 幂等；无须聊天 input_id；不自动生成审核或设计许可 |
| submit_manual_completeness_review，仅可信人工审核操作 | action_id、当前版/摘要、C.0 范围/清单/发现/证据/结论；身份由程序注入 | review_id、审核记录、重算的 completeness_status/design_ready | 身份缺失、旧版、清单/证据缺失、范围不足、阻断未解决 | 同工程/审核者/action_id 幂等；用户确认和审核须为独立事件，模型不可调用 |

程序在保存领域绑定时核对登记表，不提供让模型任意安装规则给自己放行的工具。旧 confirm-requirement --field 不能迁移为本规格的版本记录确认或人工审核。

## H. Given / When / Then 验收场景

本节定义验收场景，对应结果见 [场景验收矩阵](h-coverage-audit.md)。除特别说明，登记表只含 K 节 USB-UART 包。H.4、H.15、H.18、H.20 和 H.31 的电压、UART 或外供电条件属于该领域样例。场景分别检查记录确认和设计准入。

1. **通用记录。** Given 任意硬件目标及非空、可追溯的要求，When 已知记录门禁通过，Then READY_FOR_CONFIRMATION；未收到可信用户操作时 record_confirmed=false，design_ready 还须检查独立完整性证据。
2. **模糊需求。** Given 空工程，When 用户说“做个串口板”，Then 可以有 `DRAFT` 目标，关键缺项形成阻断问题，不生成已确认项。
3. **多轮补充。** Given 已有草案，When 用户分三轮补充电压、供电对象和速率，Then 每轮有独立输入 ID，版本按实质变更递增，需求项可追到各自原文。
4. **冲突回答。** Given 已记“3.3 V UART”，When 用户回答“目标接口只能接 5 V 且不要电平转换”，Then 程序产生硬冲突，保留两条来源并拒绝确认。
5. **同消息重复回答。** Given 一条已处理的问题回答，When 入口重送同 `client_message_id` 和同原文，Then 返回原输入/答案 ID，无新版本。
6. **新消息重复回答文本。** Given 同一问题已经回答，When 用户以新消息 ID 再说同样内容，Then 原文新增，但内容无变更时不新建答案或修订。
7. **普通聊天。** Given `DRAFT`，When 用户问“现在到哪一步”，Then 保存原文并分类非需求，需求版本不变。
8. **用户说继续。** Given 有未答问题，When 用户说“继续”，Then 保存并分类为继续请求，回显待答问题；不得替用户选择推荐项或提交确认。
9. **模型输出非法。** Given 新输入已落库，When 模型提议无来源或非法值，Then 拒绝写账本，输入保持未处理，进入 `ERROR_RECOVERABLE` 且可重试。
10. **中途重启。** Given 原文已入库但分析未提交，When 进程退出并重启，Then 同输入 ID 恢复分析，原文、上版修订及审计无丢失，无重复项。
11. **用户确认记录。** Given record_confirmation_eligible=true 且可信入口展示当前版本及完整性局限，When 用户独立确认，Then 回读一致后 record_confirmed=true；不要求聊天输入，也不强制 design_ready=true。
12. **确认旧版被拒。** Given 当前版本已变化，When 用户提交旧版本号或旧摘要，Then 拒绝确认并展示最新差异，旧确认不得迁移。
13. **确认后实质修改。** Given 版本 3 已确认，When 用户把 UART 电平改为 5 V 且新版提交，Then 产生版本 4，旧确认失效；有未答冲突时为 NEEDS_CLARIFICATION，若新版本已完整则 READY_FOR_CONFIRMATION，只有尚需编辑且无优先状态时为 REVISION_REQUIRED。
14. **非关键未知。** Given 供电、接口、性能均明确，When 板尺寸和预算未知，Then 它们出现在风险清单并注明影响；没有被用户设为 `must` 时不阻止 `READY_FOR_CONFIRMATION`。
15. **系统默认值。** Given 用户未说 VCC 电流，When 模型建议 100 mA，Then记录为假设及风险，不能标为用户陈述；若影响供电安全则要求用户知情或回答。
16. **回读不一致。** Given 确认事务写入后数据库回读摘要不符，When 处理确认结果，Then 对外报失败并停留可恢复状态，不能声称需求已确认。

17. **空记录不能通过。** Given 只有任意目标标题、有效要求为空且阻断列表为空，When 计算两种判断，Then record_confirmation_eligible=false、design_ready=false；按目标问用途/边界，不填默认 UART 字段。
18. **实物数值自由填写。** Given 需要外供电且最大负载电流未知，When 生成该问题，Then answer_mode=free_form、options=[]、expected_unit=mA；用户填写“峰值 180 mA”后保存原文、片段与数值，不能强制从 100/200/500 mA 中挑选。
19. **未知且无可靠推荐。** Given free_form 的实物参数问题未提供规则支持的推荐假设，When 用户答“不确定，按推荐”，Then 原话保存但问题继续阻断，返回 recommendation_unavailable；不能偷偷选择任意电流值。用户主动采用明确设计上限时，另记有来源的假设及未核实实物风险。
20. **USB-UART 正例。** Given 明确转换目标且 K 包适用，When 用户输入“做 USB 转 TTL UART 板，Type-C，接口板从 USB 标称 5 V 供电，总可用电流预算按 500 mA 作为设计边界；板端和目标端 UART 都为 3.3 V，1 路，默认和最高都是 115200 bps，8N1，只需 TX/RX，不给目标供电；主机 Windows 10，室内台架调试允许共地，无隔离要求；板尺寸与预算暂不限定”，Then 填满 K 节领域基础 key、条件供电 key 不适用；每个 must 有验收标准、规则评估全通过后 completeness_status=verified_by_rules，用户未确认时 design_ready=false，确认后无其他阻断时才为 true。已给的 500 mA 是本次用户指定设计边界，不验证真实 USB 口能力。
21. **没有聊天输入也能确认。** Given H.20 生成的版本已通过门禁且对本机 SID 对应用户展示，When 用户用 action_id 和 preview_id 执行确认，且 related_input_id=null，Then 成功保存独立 Confirmation 及身份/版本/摘要，unprocessed_inputs 不增加。
22. **模型或其他用户不能冒认。** Given 用户 A 的展示凭证，When 模型提出确认或用户 B/API 未认证主体带同一摘要请求确认，Then 分别拒绝为 forbidden / preview_mismatch / unauthenticated，不新增有效确认。
23. **确认重试幂等。** Given 同一用户 action_id 已成功确认，When 原请求重送，Then 返回原 confirmation_id；同 action_id 改摘要或凭证则 idempotency_conflict，不生成第二记录。
24. **用户片段不可伪造。** Given 已保存原文，When UserTextSource 缺 input_id/start/end/quote，或 quote 不等于原文相应码点片段，Then 来源校验失败，拒绝提议并保留待处理输入；纯文本摘要不能代替原文来源。
25. **规则不冒充原话。** Given 已注册的缺项规则及版本/条款，When 规则来源用于生成阻断问题且没有 input_id，Then 合法；若规则来源又夹带假 input_id，Then 类型联合校验拒绝。
26. **计算有独立记录。** Given 已存 calculation_id 与当前版输入一致，When 将其用于预检结论且不带 input_id，Then 合法并保留规则/操作数来源；输入改动后复用旧计算则标过期，不能据此解除冲突。
27. **排序及规范化不产生新版。** Given 当前版本内容投影，When 调换对象键、条目和选项的展示顺序，或将普通文本 CRLF 改为 LF、Unicode 等价组合变为 NFC，Then 规范 JSON 字节和 SHA-256 相同，无新需求版本，旧确认不失效；原文及 quote 原样保留。
28. **等价单位和数字表示。** Given 已明确单位 V 的值“3.30”，When 另次分析把同一值写成“3.3 V”，且来源与其他内容不变，Then 数值规范化结果相同，不产生新版本；从 3.3 V 改为 5 V 则必须产生新版。
29. **验收标准、来源或风险变化。** Given 已确认版本，When 改通过阈值、must 优先级、已采纳假设内容、来源关联或风险处置，Then 内容摘要改变、新建修订、旧确认失效；不能以“电压值没变”为由跳过版本更新。
30. **记录同意不代表可验收。** Given 用户的 must“性能好”有原话来源但无通过条件，其他记录门禁通过，When 用户确认当前表述，Then 可记录用户同意，但 unverifiable_must_requirements 非空、design_ready=false，继续澄清验收指标。
31. **条件供电字段不能漏。** Given H.20 的非外供电版本，When 用户增加“要给目标板供电”且未给电压、最大负载和其他电源情况，Then 三个条件 key 进入 missing_required_fields 并生成问题；若之后明确外供 3.3 V/1000 mA、总输入仅 5 V/300 mA，则无需假造效率也能判 Pout>Pin，产生 blocking_conflict。
32. **审计和运行信息不改摘要。** Given 已确认版本，When 追加模型用量、运行时间、重试、普通聊天处理记录或新的预览/确认事件，Then P 与 content_digest 保持不变；原始输入仍逐条留存。
33. **展示后版本过期。** Given 用户看到版本 2，When 另一个输入已提交版本 3，而用户确认仍指版本 2 的 preview_id，Then stale_revision，不按“最新”自动替换请求；若仅有新未处理输入且版本暂未变，也因 not_eligible_for_record_confirmation 拒绝。

34. **USB-UART 的领域提问。** Given 登记表有 K 包，用户说“USB 转 TTL UART，Type-C，USB 供电，其他待定”，When 分析目标并匹配包，Then 询问 UART 电平、通道、默认/最高速率、帧格式和目标供电等；问题源于该包，不问温度采样精度或电机堵转电流。条件不足时 design_ready=false。
35. **温度记录器的领域提问。** Given 登记表只有 K 包，用户说“做电池供电温度记录器，连续记录一个月”，When 处理目标，Then 识别记录温度的用途但没有适用正式包，提出温度范围/精度、采样及记录间隔、通道数、数据保留/导出、续航条件等候选问题，不要求 UART 帧格式/Type-C。completeness_status 保持 unverified 或已有关键缺项时为 incomplete；模型问完不能自行宣布完整。
36. **电机驱动器的领域提问。** Given 登记表只有 K 包，用户说“24 V 电机驱动器，要正反转和堵转保护”，When 分析目标，Then 问电机类型、额定/启动或堵转电流、控制输入、调速、保护边界和环境；不把 24 V 当 UART 电平、不套 USB 500 mA 预算、不推断串口波特率。无正式包/人工审核时完整性未核验，不能设计。
37. **未知类别不回退。** Given 用户只说“设备接到电脑”，When 没有足够来源确定目标，Then domain_context.resolution=unknown、applied_rule_packages=[]，追问用途及外部对象，completeness_status=unverified、design_ready=false；不加载 K 包。
38. **已确认但完整性未核验。** Given 温度记录器已记录非空要求，已知关键问题已答、记录门禁通过，但无适用包或人工审核，When 用户确认展示版，Then stage_status=CONFIRMED、record_confirmed=true、completeness_status=unverified、design_ready=false，界面同时解释。
39. **混合目标部分覆盖。** Given 用户明确温度记录和 USB-UART 转换两个功能，When K 包仅覆盖转换部分且全部通过，Then coverage_status=partial，保留未覆盖范围，不能据此宣称整个工程需求完整。
40. **人工审核未通过。** Given 无包且当前记录已确认，When 人工审核发现负载、保护或保存周期尚不明确，Then 保存 needs_clarification 和发现；内容变化须新版，design_ready=false，普通确认不能覆盖发现。
41. **人工审核通过。** Given 无适用包但当前版通用设计检查全部通过、用户已确认，When 可信人工操作提交覆盖全目标及清单、无阻断发现的 approved 审核与理由，Then completeness_status=verified_by_human、design_ready=true；不假称规则包校验通过，也不执行方案设计。
42. **确认不能冒充审核。** Given 无适用包，When 用户只 confirm_revision，Then 不产生 ManualCompletenessReview；模型声称“完整审核完成”同样不能生成有效审核。
43. **规则通过尚无确认。** Given 适用包覆盖全部范围且规则通过，When 当前版尚未由用户确认，Then completeness_status=verified_by_rules、record_confirmed=false、design_ready=false。
44. **需求类别改正。** Given 原先按串口板记录，When 用户明确“实际只做温度记录，不需要串口转换”，Then 新修订移除不适用绑定并撤销/说明旧条目，旧确认失效；问题转向记录任务，历史 UART 信息仍可追溯而非要求继续填写。

## I. 制定 v0.3 时的代码差距（历史）

| 分类 | 当前模块 | 结论 |
|---|---|---|
| 可直接复用 | `src/comm_board_agent/cli.py` 的 `run/chat/requirements/history` 入口；`runtime/agent_loop.py` 的模型工具循环；`providers/openai_responses.py`；`tools/registry.py` 的参数校验 | 保留执行骨架，需求模式仅暴露适当的读取/提议工具；模型运行完成不等于需求状态完成 |
| 可直接复用 | `state/store.py` 的 SQLite 连接、项目快照和事件模式；`reporting/history.py`；`tests/test_agent_loop.py` 的中断恢复用例 | 复用机制，不把现有事件表误当作满足不可变输入契约 |
| 需要扩展 | `requirements/models.py` 当前 `UsbUartPatch` 和 `RequirementEntry` 只有字段值、`proposed/confirmed` 与粗粒度来源；`revision:int` 只是计数 | 扩展为通用需求对象与版本记录确认；现有 USB-UART 字段留在首个领域包，另加独立完整性/设计准入 |
| 需要扩展 | `requirements/service.py` 的 `propose/confirm/show` 和 `summarize_requirements`；`models.py` 的 `ProjectState.phase/pending_questions` | 提案可保留为基础；记录门禁、状态派生、版本确认、领域覆盖和设计准入需新增；RunStatus 不承担需求状态 |
| 需要扩展 | `state/store.py` 的 `events.user_prompt` 及 `requirements` 快照 | 新增不可变输入、输入处理、修订、答案、确认记录与事务/幂等/回读；当前 `save_requirements` 覆盖快照，不满足版本历史 |
| 需要扩展 | `tests/test_requirements.py` 当前覆盖字段提案、冲突、重启和变更标记；`tests/test_history.py` 覆盖历史展示 | 在下一实现步骤按 H 节补充契约测试，尤其输入先落库、版本确认、回读和重复消息 |
| 需要新增 | RequirementInput 接入、WorkflowState/RequirementReadiness、领域包绑定、版本记录确认、人工完整性审核和验收矩阵 | 只在现有 requirements/state/CLI 模块旁增量增加；本步不提出全项目重构 |

这段记录 v0.3 制定时的实现边界。早期字段级确认保留在历史记录中。继续使用其中的条件时，需要通过通用流程重新预览和确认当前版本。

## J. 0.3 修订与剩余决策

| 修订 | 条款 | 验收 |
|---|---|---|
| 通用流程与领域规则分离 | A/B/E 无硬件字段依赖；C.0 版本化规则接口；K 只定义第一个 USB-UART 包 | H.34～H.37、H.44 |
| 记录确认与设计准入分离 | C.2 的 recorded_requirements 确认；E.1/E.2 两个独立判断；CONFIRMED 可与 unverified 共存 | H.11、H.30、H.38、H.43 |
| 无适用规则不冒充完整 | E.3 无匹配/部分覆盖状态及动态问题，C.0 人工审核契约 | H.35～H.42 |
| 摘要保持通用且可追溯 | C.4 根投影去固定 UART profile，加入领域上下文和规则绑定；算法升为 req-content-v2:sha256，旧确认不自动迁移 | H.13、H.27～H.29、H.32 |

仍待决定的产品事项：跨终端消息 ID 的找回交互、误发敏感原文的留存/清除政策、后续新增哪些领域规则包及验证范围、远程 API 认证，以及实际使用时由谁承担人工完整性审核。它们不改变本规格的事实语义：没有规则或有效人工审核时完整性未核验；用户确认只能确认当前记录。原型可先用本机身份和测试审核者定义契约，不暗示已经具备全行业自动完整性判断。

已足以开始通用输入/版本/确认、规则选择与无匹配、双判断、人工审核边界的契约测试；USB-UART 是首个规则包案例，温度记录器和电机驱动器用于验证提问随目标变化及诚实报告覆盖缺口。本步只修订规格，不写代码或测试。

## K. 第一个领域规则包：USB-UART（样例与规则定义）

以下要求只在 usb-uart-minimum@1 明确适用并绑定到相应功能范围后生效；通用流程、其他硬件和未知类别不得加载此字段表。它是可开始验证的首个规则包设计，不说明运行程序已经实现该包。电机控制或温度采集仅偶然提到“UART”不构成整机适用证据；应先澄清该词是否表示独立的 USB 转 TTL UART 功能。

### K.1 包内最小信息配置

本包 ID/版本固定为 `usb-uart-minimum@1`，覆盖 USB 转 TTL UART 的普通室内台架、无隔离场景。程序按 `requirement_key` 检查以下必需信息，不能因为账本有一条文本或所有列表恰好为空就认为需求完整。配置中的字段存在、类型正确、有合法来源且处于 `user_stated` 或已明确知情接受的 `assumed` 状态，才计为满足；`proposed/needs_clarification/conflicted/withdrawn`、null、空字符串和“未知”均不满足。关键假设采纳的是设计边界，不证明实物一定符合；这张表只影响本包范围的完整性和已知必要问题。

| 必需 key | 类型/规范单位 | 满足条件与缺失时的程序问题 |
|---|---|---|
| `design_function` | string，固定 `usb_to_ttl_uart` | 目标明确为 USB 转 TTL UART；“做个板”不满足。问题：“需要实现什么接口之间的转换？” |
| `usb_connector` | enum(type_c,micro_b,type_a,other) | 明确接口类别；other 须有可追溯描述。允许 type_c 为已接受的偏好，无须选具体器件。问题：“USB 接口形式有要求吗？” |
| `board_power_source`、`input_voltage_v`、`input_current_budget_ma` | 来源 enum(usb,external)，电压/电流为正十进制字符串，V/mA | 电源来源、标称电压、可用于接口板和外供负载的总预算均明确；USB 连接不自动等于可取 500 mA。允许用户明确采用设计预算并保留实物待核查风险。问题分别问来源、电压和预算；external 不引申为 USB 取电。 |
| `uart_logic_voltage_v`、`target_io_voltage_v` | 正十进制字符串，V | 板端 UART 与目标端 IO 约束明确；电压不一致按程序规则形成需澄清条件，不能自行决定增加转换电路。问题：“两端接口分别使用什么逻辑电平？” |
| `channel_count` | int，>=1 | 通道数量明确。问题：“需要几路独立 UART？” |
| `default_baud_rate`、`max_baud_rate` | int，>=1，bps | 默认和最高需求速率分别给出且默认 <= 最高。仅给“115200”不能自动填两者。问题：“默认及最高速率各是多少？” |
| `uart_framing`、`uart_signals` | framing 为 string（例如 8N1）；signals 为非空 string[]，排序集合 | 帧格式和必需信号明确（TX/RX、是否需流控等）。模板建议必须按假设接受后使用；不能自动设成 8N1 或无流控。 |
| `target_power_enabled` | bool | VCC 是否向目标供电明确；未说明不能默认关闭。问题：“只连信号，还是还要给目标板供电？” |
| `target_power_voltage_v`、`target_power_current_ma`、`target_other_power`（条件必需） | 正十进制字符串 V/mA；enum(present,absent) | 仅 `target_power_enabled=true` 时要求输出电压、设计最大负载电流，以及目标是否可能同时由其他电源供电。三项缺失均阻断；只说“STM32 最小系统板”不能推导电流。存在其他电源只记为接口约束，后续保护方案不在本阶段决定。 |
| `host_os_families` | 非空 string[] 或显式 `no_constraint` | 主机驱动兼容范围明确；允许用户显式表示不限系统，不能把没说当成不限。问题：“需要支持哪些主机系统？” |
| `usage_environment`、`isolation_requirement` | enum(indoor_bench,other)；enum(required,not_required) | 至少说明使用边界及是否要求电气隔离；other 要有原文描述。本包自动核验范围是 indoor_bench 且 not_required；other 或 required 表示超出本包覆盖边界。未知的环境/隔离指标产生必要追问，指标已明确后仍不得冒称本包已核验，应转入其他适用包或 E.3 人工完整性审核。问题：“在哪里使用，两端是否允许共地？” |

各字段对应的有效 RequirementItem 必须设置上述 key；批量信息可以共用一段来源，但每个 key 仍单独校验。标量值保持 C.4 的类型；`uart_signals/host_os_families` 允许 string[]。`uart_framing` 固定采用 `{数据位}{校验}{停止位}` 字符串，数据位为 5～9、校验为 N/E/O、停止位为 1/1.5/2，例如 8N1；含义不明时生成追问，不只检查非空。环境附加规则只在触发条件成立时要求相应数值，例如用户提出明确温度指标，则上下限和单位成为新增 must 字段；本包只声明普通室内台架、无隔离配置的覆盖边界；其他包的覆盖范围不受此限制。

`target_power_enabled=false` 时，三个目标供电字段标记条件不适用，缺失不阻断；若仍同时要求给目标供电，则产生冲突。目标同时由其他电源供电不等于可以自动互连；需把“允许同时供电及避免反灌”纳入可验证的需求标准。`input_current_budget_ma` 与目标负载的数量级比较只能用已记录条件；缺少转换效率或板内耗电边界时返回“无法完成精确功率预检”，记录假设/风险，不伪造电路计算；已能确定的必然超预算仍产生硬冲突。

**程序生成缺项问题：**计算 `required_keys = base_keys + 已满足适用条件的 conditional_keys + 用户新增的关键 must keys`。每个未满足 key 产生 带本包 ID、规则 ID 和功能范围的 missing_required_fields 条目，并按规则模板生成 `blocking=true` 的问题（数值问题采用 free_form）。以 `(project_id,package_id,rule_id,requirement_key,scope)` 复用同一未解决问题，不随每次模型回复重复建问；问题快照随修订保留。即使问题表暂时为空，`missing_required_fields` 也独立阻断。草案提交事务须生成相应问题；读取时发现字段缺失但无问题时返回缺项及建议问题，不声称已完整，也不在只读操作里静默写库。

**可保留的非关键未知：**确切板长宽、预算、颜色、标签、具体连接器间距、非关键外观、具体目标板型号，以及普通室内使用时没有用户指标的温度数值，可记录 `{key,impact,risk,follow_up_condition}`。前提是不会改变已明确的电源、接口电平/信号、核心性能或安全边界；例如安装孔空间已被声明为硬约束，尺寸就不能再列为非关键。目标板型号未知可留风险，但目标 IO 与外供负载边界不得因此留空。每个有效 must 仍须有可判定验收标准；不能把硬要求挪进风险列表规避门禁。

### K.2 包完整性与通用状态的关系

包内字段齐全、条件规则通过、must 验收标准可判定，才可给出本包范围的完整性通过结果；仍须 E.2 检查是否覆盖整工程及当前用户确认。若没有匹配包，不允许从此表复制默认值。温度记录器和电机驱动器当前只提供 H.35/H.36 的提问验收样例，未在本规格中伪造其完整领域规则。
