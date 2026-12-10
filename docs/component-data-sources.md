# 阶段 2：器件资料查询源核验

核验日期：2026-12-10。以下是 **Codex 开发期间的只读探查**，尚未接入独立 Agent；状态表示本机本次实际结果，不代表长期服务保证。不能以 HTTP 200 或网页标题代替器件规格。

| 数据源 | 本次输入与实际结果 | 可用于什么 | 现阶段状态 |
|---|---|---|---|
| WCH 官网搜索 | `https://api1.wch.cn/api/official/website/common/search?searchStr=CH340C` 返回 HTTP 200、JSON `code=0`，含产品与文件分类；CH343C 查询也成功 | 发现候选和资料入口 | **只读可访问**；官网前端调用的接口，未发现公开稳定 API 文档，暂不依赖其长期格式 |
| WCH 手册元数据 | `https://api1.wch.cn/api/official/website/common/relationFiles?fileName=CH340DS1_PDF.html` 返回 CH340DS1.PDF v3.4、2025-03-03、适用 CH340C；CH343DS1 对应接口返回 v2.1、2025-11-28、适用 CH343C | 确认手册名称、版本和适用系列 | **只读可访问**；不能证明电压、引脚等正文规格 |
| WCH 手册正文 | 官网页面、`/download/CH340DS1.PDF` 和 `/downloads/file/79.html` 返回 HTML；官网前端使用的 `common/downloadFile?fileName=CH340DS1.PDF` 返回 JSON `code=1`，提示刷新页面 | 原厂电气规格 | **本机未取到 PDF**；需再验证正规下载路径或由用户提供原厂文件 |
| Silicon Labs CP2102N 手册 | `https://www.silabs.com/documents/public/data-sheets/cp2102n-datasheet.pdf` 返回 HTTP 403 | 原厂电气规格 | **本机不可直接读取**；不能把链接存在当作内容已核对 |
| 嘉立创开放平台 | `https://open.jlc.com/develop-guide` 的正文由 `/md/rule.md`、`create.md`、`config.md`、`signature.md`、`sdk.md` 加载；详见下节 | 若确有相关业务接口，可供 SKU、价格与库存核验 | **接入规则已查明，器件查询能力尚未证实**；首页出现“元器件&MRO”不等于开放了相关 API |
| 立创商城页面 | `https://www.szlcsc.com/so/products?keywords=CH340C` 返回 HTTP 405；`https://www.lcsc.com/search?q=CH340C` 返回 HTTP 200，但与 CP2102N 查询的页面长度相同、正文均无查询型号 | 供货、封装、价格 | **本次未获得可核查商品数据**；HTTP 200 页面壳不能用于实时库存 |
| 本机嘉立创 EDA CLI | `doctor` 返回 `connected:false`，`session list` 和 `doc api --search LIB_` 本次无可用结果；过去已验证读取用户打开工程中的器件 | EDA 符号、封装、引脚映射 | **库搜索尚未验证**；读取现有工程器件不能证明可检索器件库。需要编辑器桥接连接后查看正式 `LIB_` API 和真实结果 |

## 接入决定

### 嘉立创开放平台：API 与 SDK 的关系

2026-12-10 阅读官网开发指南的正文，而非只看菜单：

- [`rule.md`](https://open.jlc.com/md/rule.md) 规定开放平台 API 使用 HTTPS、POST、JSON/UTF-8，并要求同时检查 HTTP 状态与业务结果码。
- [`create.md`](https://open.jlc.com/md/create.md) 写明开发者登录控制台须先通过入驻审批，再创建应用并开通服务。
- [`config.md`](https://open.jlc.com/md/config.md) 写明调用前须为应用配置 API 密钥，含 `accessKey` 与 `secretKey`。它们与本项目的模型 API 密钥是两套独立凭据。
- [`signature.md`](https://open.jlc.com/md/signature.md) 给出直接 HTTP 调用的 HMAC-SHA256、Base64 签名及 `Authorization: JOP ...` 格式，需 appid、accesskey、secretkey、时间戳和 nonce。
- [`sdk.md`](https://open.jlc.com/md/sdk.md) 称 SDK 封装请求与签名；**目前仅提供 Java SDK**，使用 Java 1.8+。因此本项目的 Python Agent 如接入已授权的开放平台业务 API，可以按官方签名规则直接发 HTTPS 请求，**无需同时安装 Java SDK**。是否有符合本项目需求的元器件查询业务 API、能否获准开通，仍未证实。

1. 可先给独立 Agent 接入**受限的 WCH 发现与手册元数据只读工具**，返回原始字段、来源和查询时间，并标注“仅元数据”。这是官网网页使用的接口，尚非经公开稳定文档承诺的产品 API，因此要隔离适配器、设超时与格式校验，失败时不推断规格。
2. **电气选型不能只靠当前可用源完成。** 必须取得至少两种候选的手册正文或等效可核查的原厂规格来源，并引用具体页码/字段；下载失败时给出待补资料，不宣称选型通过。
3. 供货和 EDA 库作为独立验证项。开放平台或 CLI 的器件查询接口经文档与真实调用证明可用后再接入；否则明确保留“未验证”，允许 Agent 输出带限制的候选比较，但不能报实时价格、库存或已验证封装。
4. 用户若提供原厂 PDF，程序可在本机校验文件、提取正文并由 Agent 使用；这属于**用户辅助取得资料、Agent 自己核对和比较**，报告必须写明资料取得方式。不能把这一路径说成 Agent 自动联网下载成功。

下一次核验优先检查 WCH 手册可合法取得的下载地址、嘉立创开放平台是否公开器件 API 文档、编辑器连接后的 `LIB_` 方法及立创商城正式供应数据来源。任何来源的访问条件与许可均需在接入前核对。
