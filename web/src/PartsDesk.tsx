import { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Box,
  Check,
  ChevronDown,
  Download,
  ExternalLink,
  FileText,
  Layers3,
  MessageCircleQuestion,
  RefreshCw,
  Search,
  ShoppingBag,
  Star,
} from "lucide-react";
import { api, type Detail } from "./api";
import type { Snapshot, Block } from "./system";
import {
  citationStatus,
  type Citation,
  priceBreak,
  compareCost,
  comparison,
  expired,
  money,
  pricing,
  quote,
  supplySummary,
  targetMatches,
  tierRange,
  type Entry,
  type Item,
  type Result,
  type Sheet,
} from "./parts";
import "./parts.css";
import { Selection, outdated, useExpiry, type Screening } from "./Selection";

const labels = { preferred: "已选用", candidate: "待比较", excluded: "已排除" };
const where = { onboard: "板载器件", external: "板外模块" };
const disclaimer =
  "本内容由 AI 依据立创商城商品详情数据整理，仅供参考。商品价格、库存、参数与规格书内容以立创商城页面及原厂文档为准。";
const time = (iso: string) =>
  new Date(iso).toLocaleString("zh-CN", { hour12: false });
function Source({ item: p }: { item: Item }) {
  return (
    <div className="sourceRow">
      {p.url ? (
        <a href={p.url} target="_blank" rel="noopener noreferrer">
          立创 {p.code}
          <ExternalLink />
        </a>
      ) : (
        <span>立创 {p.code}</span>
      )}
      {p.eda && (
        <a href={p.eda} target="_blank" rel="noopener noreferrer">
          EDA 资源
          <ExternalLink />
        </a>
      )}
      <small>
        {time(p.time)}
        {expired(p.time) ? " · 旧快照" : ""}
      </small>
    </div>
  );
}
function Availability({ p, qty }: { p: Item; qty: number }) {
  const unit = quote(p, qty);
  const available = ["有货", "充足", "现货"].includes(p.stock);
  return (
    <div className="availability">
      <strong className={available && !expired(p.time) ? "ok" : "caution"}>
        {p.stock || "库存未知"}
      </strong>
      <span>
        {p.moq ? p.moq + " " + (p.unit || "件") + "起订" : "起订量未知"}{p.step&&p.step>1?" · "+p.step+" 的倍数":""}
      </span>
      <b>{pricing(p, qty)}</b>
      {unit !== null && (
        <span>
          {qty} {p.unit || "件"}约 {money(unit * qty)}
        </span>
      )}
    </div>
  );
}
function download(d: Detail, plan: Snapshot) {
  const blob = new Blob(
    [
      JSON.stringify(
        {
          goal: d.goal,
          revision: d.revisionId,
          version: plan.version,
          source: "立创商城 · 按各条查询时间记录",
          notice: disclaimer,
          modules: plan.handoff!.modules.map((m) => ({
            ...m,
            screenings: (d.selections || [])
              .filter((r) => r.module === m.id)
              .map((r) =>
                outdated(r)
                  ? {
                      ...r,
                      outdated: true,
                      recommendation: null,
                      explanation: "历史记录，需重新筛选。",
                    }
                  : r,
              ),
            records: (d.parts || []).filter((x) => x.module === m.id),
          })),
        },
        null,
        2,
      ),
    ],
    { type: "application/json" },
  );
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "器件候选与查证-V" + plan.version + ".json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 2000);
}
type Context = { d: Detail; plan: Snapshot };
export function PartsOverview({
  d,
  plan,
  open,
}: Context & { open: (s: string) => void }) {
  useExpiry(d.selections);
  const rows = d.parts || [];
  const { preferred, unknown, missing, excluded } = supplySummary(rows);
  const active = rows.filter((r) => r.state !== "excluded");
  const selected = new Set(preferred.map((e) => e.module));
  const [filter, setFilter] = useState(false);
  return (
    <>
      <div className="sysIntro">
        <h3>按模块准备选型</h3>
        <p>
          选择模块后可让 Agent
          自动找料，或按型号、立创编号查货。可保存多颗配套器件，选用结果只记在当前方案
          V{plan.version}。
        </p>
      </div>
      <section className="sysStats">
        {[
          [selected.size + "/" + plan.architecture.modules.length, "已选模块"],
          [active.length, "比较中的器件"],
          [missing, "选用件缺价"],
          [unknown, "库存待刷新"],
        ].map(([v, k]) => (
          <div key={k}>
            <b>{v}</b>
            <small>{k}</small>
          </div>
        ))}
      </section>
      <section className="sysSheet partsOverview">
        <header>
          <ShoppingBag />
          <b>供货与候选</b>
          <button
            className="link"
            onClick={() => download(d, plan)}
            disabled={!rows.length && !d.selections?.length}
          >
            <Download />
            导出记录
          </button>
        </header>
        {active.length > 0 && (
          <div className="partToolbar">
            <span>
              已选用 {preferred.length} · 已排除 {excluded}
            </span>
            <button
              className="link"
              aria-pressed={filter}
              onClick={() => setFilter(!filter)}
            >
              {filter ? "显示全部" : "只看已选用"}
            </button>
          </div>
        )}
        {plan.architecture.modules.map((m) => {
          const records = (filter ? preferred : active).filter(
            (r) => r.module === m.id,
          );
          if (filter && !records.length) return null;
          return (
            <button
              key={m.id}
              className="overviewLine"
              onClick={() => open(m.id)}
            >
              <b>{m.name}</b>
              <div>
                {d.selections
                  ?.filter((r) => r.module === m.id)
                  .map((r) => (
                    <small key={r.location}>
                      {where[r.location]} ·{" "}
                      {outdated(r)
                        ? "预选需更新"
                        : r.recommendation
                          ? "优先核对 " +
                            r.candidates.find(
                              (c) => c.item.code === r.recommendation,
                            )?.item.model
                          : "预选 " + r.candidates.length + " 款 · 待核对"}
                    </small>
                  ))}
                {records.length ? (
                  records.map((r) => (
                    <div key={r.code}>
                      <span>
                        {where[r.location]} · {r.item.model} · {labels[r.state]}
                      </span>
                      <small>
                        {r.item.stock || "库存未知"} · {r.quantity}{" "}
                        {r.item.unit || "件"} · {pricing(r.item, r.quantity)} ·{" "}
                        {time(r.item.time)}
                        {expired(r.item.time) ? "（需刷新）" : ""}
                      </small>
                    </div>
                  ))
                ) : (
                  <span>尚未加入候选</span>
                )}
              </div>
              <ArrowRight />
            </button>
          );
        })}
        {filter && !preferred.length && <p>还没有已选用的器件。</p>}
        <p>
          库存按商城返回的状态显示，无法保证足量。下列任务保留原始约束和待查项，选用不会自动生成正式
          BOM 或下单。
        </p>
      </section>
      {(!!rows.length || !!d.selections?.length) && (
        <small className="shopNotice">{disclaimer}</small>
      )}
    </>
  );
}

type Saved = { stamp: string; rows: Entry[]; reports: Screening[] };
type Props = Context & {
  block: Block;
  saved: (stamp: string, rows: Entry[], reports: Screening[]) => void;
  ask: (s: string) => void;
  back: () => void;
  disabled: boolean;
};
export function PartsDesk({
  d,
  plan,
  block,
  saved,
  ask,
  back,
  disabled,
}: Props) {
  useExpiry(d.selections);
  const previous = (where: Entry["location"]) =>
    d.selections?.find((r) => r.module === block.id && r.location === where);
  const first = previous("onboard") || previous("external");
  const [input, setInput] = useState(first?.inputs.keyword || ""),
    [query, setQuery] = useState("");
  const [qty, setQty] = useState(String(first?.inputs.quantity || 1)),
    [location, setLocation] = useState<Entry["location"]>(
      first?.location || "onboard",
    );
  const [result, setResult] = useState<Result | null>(null),
    [kind, setKind] = useState<"search" | "alternatives">("search");
  const [selected, setSelected] = useState<{ p: Item; token: string } | null>(
    null,
  );
  const [note, setNote] = useState(""),
    [busy, setBusy] = useState(""),
    [problem, setProblem] = useState(""),
    [notice, setNotice] = useState("");
  const [onlyDiff, setDiff] = useState(false),
    [page, setPage] = useState("1"),
    [sheet, setSheet] = useState<Sheet | null>(null);
  const [quoteText, setQuote] = useState(""),
    [remove, setRemove] = useState<string[]>([]);
  const [parameter, setParameter] = useState(""),
    [judgment, setJudgment] = useState<Citation["judgment"]>("pending");
  const preview = useRef<HTMLDivElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  const n = Number(qty),
    valid = Number.isInteger(n) && n >= 1 && n <= 1000000;
  const rows = (d.parts || []).filter((r) => r.module === block.id),
    visible = rows.filter(
      (r) => r.location === location && r.state !== "excluded",
    );
  const p = selected?.p;
  const prior = rows.find((r) => r.code === p?.code);
  const citations = prior?.citations || [];
  const kept = citations.filter((c) => !remove.includes(c.id));
  const active = visible.map((r) => r.item);
  const comparing =
    p && !active.some((i) => i.code === p.code)
      ? [p, ...active]
      : active.map((i) => (i.code === p?.code ? p : i));
  const table = comparison(comparing, n, onlyDiff);
  const better = p && priceBreak(p, n);
  const low = compareCost(comparing, n);
  const request = <T,>(action: string, q: string, extra: object = {}) =>
    api<T>("/" + d.id + "/parts", {
      action,
      query: q,
      module: block.id,
      version: plan.version,
      ...extra,
    });
  const wait = !!busy || disabled;
  async function run(label: string, fn: () => Promise<void>) {
    if (wait) return;
    setBusy(label);
    setProblem("");
    setNotice("");
    try {
      await fn();
    } catch (e) {
      setProblem(e instanceof Error ? e.message : "未完成，请重试。");
    } finally {
      setBusy("");
    }
  }
  function reset() {
    setSelected(null);
    setSheet(null);
    setQuote("");
    setRemove([]);
    setParameter("");
    setJudgment("pending");
    setNote("");
    setPage("1");
  }
  function show(i: Item, token = "", keep = false) {
    const old = rows.find((r) => r.code === i.code);
    if (!keep) {
      reset();
      setNote(old?.note || "");
      if (old) {
        setLocation(old.location);
        setQty(String(old.quantity));
      }
    }
    setSelected({ p: i, token });
    if (!keep)
      setTimeout(() => preview.current?.scrollIntoView({ block: "start" }), 30);
  }
  function detail(code: string, force = false) {
    return run("核对商品详情", async () => {
      const r = await request<Result>("detail", code, { refresh: force });
      show(r.items[0], r.snapshot, p?.code === code);
      setNotice(
        r.stale
          ? "刷新失败，显示上次成功查询的记录。"
          : r.cached
            ? "使用 15 分钟内的查询缓存。"
            : "已取得商城详情。",
      );
    });
  }
  function find(
    q: string,
    action: "search" | "alternatives" = "search",
    force = false,
  ) {
    if (!q.trim()) return;
    if (action === "search" && /^C\d+$/i.test(q.trim())) {
      setResult(null);
      return detail(q.trim().toUpperCase(), force);
    }
    return run(
      action === "search" ? "查询立创商城" : "查询替代料",
      async () => {
        const r = await request<Result>(action, q.trim(), { refresh: force });
        reset();
        setQuery(q.trim());
        setKind(action);
        setResult(r);
        if (r.stale) setNotice("刷新失败，显示旧快照。");
        setTimeout(
          () => panel.current?.scrollIntoView({ block: "nearest" }),
          30,
        );
      },
    );
  }
  async function read() {
    if (!p || !Number.isInteger(+page) || +page < 1 || +page > 9999)
      return setProblem("请输入有效的页码。");
    await run("读取规格书", async () => {
      const pdf = await request<Sheet>("sheet", p.code, { page: +page });
      setSheet(pdf);
      setQuote("");
      setJudgment("pending");
      if (pdf.stale) setNotice("资料刷新失败，展示旧摘录。");
    });
  }
  function save(state: Entry["state"] | "removed") {
    if (!selected || !valid) return;
    const cite = !!quoteText.trim() && !!sheet && state !== "removed";
    return run("保存记录", async () => {
      const r = await request<Saved>("save", selected.p.code, {
        state,
        stamp: d.stamp,
        quantity: n,
        location,
        note,
        snapshot: selected.token,
        removeCitations: remove,
        ...(cite
          ? {
              parameter,
              judgment,
              citation: sheet.snapshot,
              quote: quoteText.trim(),
              page: sheet.pages[0].page,
            }
          : {}),
      });
      saved(r.stamp, r.rows, r.reports);
      if (alive.current) {
        reset();
        setNotice(
          state === "removed"
            ? "已移除记录。"
            : "已保存 " + selected.p.model + " · " + labels[state],
        );
      }
    });
  }
  const codeFromSource = Array.from(
    new Set(
      block.refs.flatMap(
        (i) =>
          plan.sources[i - 1]?.text.match(
            /\b(?=[A-Za-z0-9.-]*\d)[a-zA-Z][a-zA-Z0-9.-]{4,}\b/g,
          ) || [],
      ),
    ),
  ).slice(0, 4);
  const askPart = (i?: Item) =>
    ask(
      "关于「" +
        block.name +
        "」" +
        (i ? "的 " + i.model + "（" + i.brand + "，" + i.package + "）" : "") +
        "，请结合本版资源和接口约束说明适用条件、主要风险和需要查证的参数。未核实的数据请标明。",
    );
  return (
    <div className="partsDesk">
      <div className="partToolbar">
        <button className="link" onClick={back}>
          <ArrowLeft />
          全部任务
        </button>
        <button className="link" onClick={() => askPart()}>
          <MessageCircleQuestion />
          提问
        </button>
      </div>
      <div className="sysIntro">
        <h3>{block.name}</h3>
        <p>{block.role}</p>
      </div>
      <div className="partTags">
        {block.resources.map((s, i) => (
          <span key={i}>{s}</span>
        ))}
      </div>
      <section className="sysSheet lookup">
        <div className="partToolbar">
          <div className="seg">
            {(["onboard", "external"] as const).map((k) => (
              <button
                key={k}
                disabled={wait}
                aria-pressed={location === k}
                onClick={() => {
                  setLocation(k);
                  setInput(previous(k)?.inputs.keyword || "");
                  setQty(String(previous(k)?.inputs.quantity || 1));
                  reset();
                  setResult(null);
                  setNotice("");
                  setProblem("");
                }}
              >
                {where[k]}{" "}
                {
                  rows.filter((r) => r.location === k && r.state !== "excluded")
                    .length
                }
              </button>
            ))}
          </div>
          <label>
            采购量{" "}
            <input
              disabled={wait}
              aria-label="采购量"
              type="number"
              min="1"
              max="1000000"
              value={qty}
              onChange={(e) => setQty(e.target.value)}
            />
          </label>
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            find(input);
          }}
        >
          <input
            value={input}
            maxLength={90}
            disabled={wait}
            aria-label="型号或立创编号"
            placeholder="输入型号、立创 C 编号或关键词"
            onChange={(e) => setInput(e.target.value)}
          />
          <button className="primary" disabled={wait || !input.trim()}>
            <Search />
            查商城
          </button>
        </form>
        {!!codeFromSource.length && (
          <div className="partActions">
            <small>需求中提到</small>
            {codeFromSource.map((s) => (
              <button key={s} className="link" onClick={() => setInput(s)}>
                {s}
              </button>
            ))}
          </div>
        )}
        <small>
          {location === "onboard"
            ? "焊接在板上的器件"
            : "独立购买并连接到主板的模块"}{" "}
          · 只发送查询词或编号，无需模型额度。组合料号请分开查。
        </small>
        {!valid && (
          <small className="caution">采购量应为 1 到 1,000,000 的整数。</small>
        )}
      </section>
      <div
        className={"partMessages" + (busy || problem ? " working" : "")}
        aria-live="polite"
      >
        {busy === "自动预选" ? null : busy ? (
          <span>
            <RefreshCw className="spin" />
            {busy}…
          </span>
        ) : problem ? (
          <strong role="alert">{problem}</strong>
        ) : notice ? (
          <span>{notice}</span>
        ) : null}
      </div>
      <Selection
        key={location}
        project={d.id}
        qty={n}
        keyword={input}
        report={previous(location)}
        motor={/电机驱动|直流驱动|H桥/i.test(block.name)}
        disabled={wait || !valid}
        run={(body) =>
          run("自动预选", async () => {
            const result = await api<Pick<Saved, "stamp" | "reports">>(
              "/" + d.id + "/selection",
              {
                ...body,
                stamp: d.stamp,
                version: plan.version,
                module: block.id,
                location,
              },
            );
            saved(result.stamp, d.parts || [], result.reports);
            setResult(null);
          })
        }
        open={detail}
      />
      {result && (
        <details className="sysSheet results" open={!p}>
          <summary>
            <Search />
            <b>
              {kind === "search" ? "商城结果" : "替代线索"} · {query}
            </b>
            {result.items.length} 项<ChevronDown />
          </summary>
          <div className="partToolbar" ref={panel}>
            <small>
              {time(result.time)}
              {result.stale ? " · 旧快照" : result.cached ? " · 缓存" : ""}
            </small>
            <button
              className="link"
              disabled={wait}
              onClick={() => find(query, kind, true)}
            >
              <RefreshCw />
              刷新结果
            </button>
          </div>
          {kind === "alternatives" ? (
            <p>商城相似料仅供筛选。逐项核对功能、极性、封装和引脚后再决定。</p>
          ) : (
            !result.items.some((i) => targetMatches(i, query)) && (
              <p>本次返回中没有完全同型号的商品。请核对后缀或用 C 编号查询。</p>
            )
          )}
          {result.items.slice(0, 16).map((i) => (
            <button
              className="resultLine"
              key={i.code}
              disabled={wait}
              onClick={() => detail(i.code)}
            >
              <div>
                <b>{i.model}</b>
                <span className="partFlag">
                  {kind === "alternatives"
                    ? "待核对"
                    : targetMatches(i, query)
                      ? "精确匹配"
                      : "相关型号"}
                </span>
                <small>
                  {[i.code, i.brand, i.package].filter(Boolean).join(" · ")}
                </small>
              </div>
              <Availability p={i} qty={n} />
              <ArrowRight />
            </button>
          ))}
        </details>
      )}
      {p && (
        <section ref={preview} className="sysSheet partDetail">
          <header>
            <Box />
            <b>{p.model}</b>
            <button
              disabled={wait}
              className="link"
              onClick={() => detail(p.code, true)}
            >
              <RefreshCw />
              刷新供货
            </button>
          </header>
          <div className="partBody">
            {prior && (
              <small>
                {labels[prior.state]} · 数量和供货快照在保存后更新。
              </small>
            )}
            <small>
              {[p.brand, p.package, p.category].filter(Boolean).join(" · ")}
            </small>
            <Availability p={p} qty={n} />
            <Source item={p} />
            {expired(p.time) && (
              <small className="caution">
                快照已超过 15 分钟，请刷新后再核对供货。
              </small>
            )}
            <div className="partTiers">
              {p.tiers.length
                ? p.tiers.map((t, i) => (
                    <span key={i}>
                      {tierRange(t)} {p.unit || "件"}　{money(t.price)} /{" "}
                      {p.unit || "件"}
                    </span>
                  ))
                : "未返回价格档"}
            </div>
            {better && (
              <small>
                下一档 {better.qty} {p.unit || "件"}起，单价{" "}
                {money(better.unit)}。与当前数量相比，总价
                {better.delta > 0 ? "多" : "少"} {money(Math.abs(better.delta))}
                。
              </small>
            )}
            <small>
              按输入数量匹配报价，不跨档推算。库存状态不代表可供数量。
            </small>
            <div className="partMeta">
              <span>
                包装　
                {p.packQty && p.packUnit
                  ? p.packQty + (p.unit || "件") + " / " + p.packUnit
                  : "未知"}
              </span>
              <span>交期　{p.days ? p.days + " 天" : "待确认"}</span>
              <span>贴片库　{p.smt || "待查"}</span>
              <span>生命周期标记　{p.lifecycle || "未提供"}</span>
            </div>
            <small>
              {p.eda
                ? "商城提供 EDA 资源，符号、封装和引脚尚未复核。"
                : "未返回 EDA 链接，请另行核对符号和封装。"}
            </small>
            <details open className="params">
              <summary>
                商城参数 · {Object.keys(p.params).length}{" "}
                <small>原厂依据待核对</small>
              </summary>
              {Object.entries(p.params).map(([k, v]) => (
                <div key={k}>
                  <span>{k}</span>
                  <b>
                    {v}
                    {kept
                      .filter((c) => c.parameter === k)
                      .map((c) => (
                        <small
                          className={
                            c.judgment === "conflict" || v !== c.value
                              ? "caution"
                              : ""
                          }
                          key={c.id}
                        >
                          {citationStatus(c, p)} · 第 {c.page} 页
                        </small>
                      ))}
                  </b>
                </div>
              ))}
            </details>
            <div className="partActions">
              <button
                className="link"
                disabled={wait}
                onClick={() => find(p.code, "alternatives")}
              >
                <Layers3 />
                查替代料
              </button>
              <button className="link" onClick={() => askPart(p)}>
                <MessageCircleQuestion />
                问这个型号
              </button>
            </div>
            <details
              className="sheetEvidence"
              open={!!prior?.evidence || !!sheet}
            >
              <summary>
                <FileText />
                规格书查证 {prior?.evidence ? "· 已存摘录" : ""}
              </summary>
              {kept.map((c) => (
                <blockquote key={c.id}>
                  <b>
                    {c.parameter || "通用资料"} · {citationStatus(c, p)}
                  </b>
                  <div>{c.quote}</div>
                  <small>
                    {c.file} · 第 {c.page} 页{" "}
                    {c.value && " · 摘录时商城值 " + c.value}
                  </small>
                  <button
                    className="link"
                    onClick={() => setRemove((old) => [...old, c.id])}
                  >
                    移除摘录
                  </button>
                </blockquote>
              ))}
              {!!remove.length && (
                <button className="link" onClick={() => setRemove([])}>
                  撤销移除 {remove.length} 条摘录
                </button>
              )}
              <div className="partActions">
                <label>
                  页码{" "}
                  <input
                    type="number"
                    aria-label="规格书页码"
                    min="1"
                    value={page}
                    onChange={(e) => setPage(e.target.value)}
                  />
                </label>
                <button className="outline" disabled={wait} onClick={read}>
                  读取本页
                </button>
              </div>
              {sheet && (
                <>
                  <small>
                    {sheet.file} · 第 {sheet.pages[0].page} / {sheet.total} 页 ·{" "}
                    {time(sheet.time)}
                  </small>
                  <textarea
                    readOnly
                    aria-label="规格书正文"
                    value={
                      sheet.pages[0].text || "此页未提取到文本，请查看原文件。"
                    }
                    onSelect={(e) => {
                      const el = e.currentTarget;
                      const t = el.value.slice(
                        el.selectionStart,
                        el.selectionEnd,
                      );
                      if (t) {
                        setQuote(t.slice(0, 400));
                      }
                    }}
                  />
                  <small>
                    {sheet.pages[0].truncated ? "本页已截断。" : ""}
                    选中连续原文作为摘录，保存时校对原文。请另核对型号、表头、单位和测试条件。
                  </small>
                  <textarea
                    aria-label="规格书摘录"
                    maxLength={400}
                    value={quoteText}
                    onChange={(e) => setQuote(e.target.value)}
                    placeholder="选取 3–400 个字符，保存后可继续添加其他页的摘录。"
                  />
                  <div className="partActions">
                    <select
                      aria-label="关联商城参数"
                      value={parameter}
                      onChange={(e) => {
                        setParameter(e.target.value);
                        setJudgment("pending");
                      }}
                    >
                      <option value="">通用资料 · 不关联参数</option>
                      {Object.keys(p.params).map((k) => (
                        <option key={k} value={k}>
                          {k} · {p.params[k]}
                        </option>
                      ))}
                    </select>
                    {parameter && (
                      <select
                        aria-label="个人核对结果"
                        value={judgment}
                        onChange={(e) =>
                          setJudgment(e.target.value as Citation["judgment"])
                        }
                      >
                        <option value="pending">待核对</option>
                        <option value="consistent">我核对过，相符</option>
                        <option value="conflict">发现差异</option>
                      </select>
                    )}
                  </div>
                </>
              )}
            </details>
            <textarea
              aria-label="选型备注"
              maxLength={500}
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="记录推荐或排除理由、推算依据、参数冲突与待查项…"
            />
            <div className="partActions">
              <button
                className="primary"
                disabled={wait || !valid}
                onClick={() => save("preferred")}
              >
                <Star />
                {prior?.state === "preferred" ? "更新选用" : "选用"}
              </button>
              <button
                className="outline"
                disabled={wait || !valid}
                onClick={() => save("candidate")}
              >
                {prior?.state === "candidate" ? "保存候选" : "加入比较"}
              </button>
              <button
                className="link"
                disabled={wait || !valid}
                onClick={() => save("excluded")}
              >
                排除
              </button>
              {prior && (
                <button
                  className="link"
                  disabled={wait || !valid}
                  onClick={() => save("removed")}
                >
                  移出记录
                </button>
              )}
              <button className="link" disabled={wait} onClick={reset}>
                取消
              </button>
            </div>
            <small>
              保存到{where[location]} · {n} {p.unit || "件"}
              。选用仅代表你的偏好，未校验电气兼容性。
            </small>
          </div>
        </section>
      )}
      {comparing.length > 1 && (
        <section className="sysSheet">
          <header>
            <Layers3 />
            <b>横向比较 · {comparing.length}</b>
            <label>
              <input
                type="checkbox"
                checked={onlyDiff}
                onChange={(e) => setDiff(e.target.checked)}
              />{" "}
              只看差异
            </label>
          </header>
          {low && (
            <p className="bestPrice">
              按 {qty} {low.item.unit} 计算，{low.item.model} 报价合计{" "}
              {money(low.total)}，比最高项少 {money(low.delta)}
              。仅比物料价，功能与兼容性另行核对。
            </p>
          )}
          <div className="comparison">
            <table>
              <thead>
                <tr>
                  <th>商城数据</th>
                  {comparing.map((i) => (
                    <th key={i.code}>
                      {i.model}
                      <small>{i.code}</small>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {table.map((r, i) => (
                  <tr key={i}>
                    <th>{r.label}</th>
                    {r.values.map((v, j) => (
                      <td key={j}>{v}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p>
            {!table.length ? "当前可比较的字段一致。" : ""}统一按 {qty}{" "}
            件比较。缺失值以 — 表示，参数按商城原始单位展示。
          </p>
        </section>
      )}
      <div className="partToolbar">
        <b>
          {where[location]} · {visible.length}
        </b>
        <small>打开器件可更新供货与备注</small>
      </div>
      {visible.length ? (
        <div className="partGrid">
          {visible.map((r) => (
            <article key={r.code} className={"sysSheet " + r.state}>
              <div className="partToolbar">
                <b>{r.item.model}</b>
                <span className="partFlag">
                  {r.state === "preferred" && <Check />}
                  {labels[r.state]}
                </span>
              </div>
              <small>
                {r.item.brand} · {r.item.package}
              </small>
              <Availability p={r.item} qty={r.quantity} />
              <Source item={r.item} />
              {Object.entries(r.item.params)
                .slice(0, 4)
                .map(([k, v]) => (
                  <div key={k} className="spec">
                    <span>{k}</span>
                    <b>{v}</b>
                  </div>
                ))}
              {r.note && <p>个人备注 · {r.note}</p>}
              {r.evidence && (
                <blockquote>
                  {r.evidence.quote}
                  <small>
                    规格书摘录 · 第 {r.evidence.page} 页 · 共{" "}
                    {r.citations?.length || 1} 条
                  </small>
                </blockquote>
              )}
              {(r.citations || []).some(
                (c) =>
                  c.judgment === "conflict" ||
                  (c.parameter && c.value !== r.item.params[c.parameter]),
              ) && (
                <small className="caution">有参数差异，请在详情中核对。</small>
              )}
              <button
                className="outline"
                disabled={wait}
                onClick={() => show(r.item)}
              >
                查看与调整
              </button>
            </article>
          ))}
        </div>
      ) : (
        <div className="noParts">
          还没有{where[location]}。查询后打开商品详情，可加入比较或选用。
        </div>
      )}
      {rows.some((r) => r.state === "excluded") && (
        <details className="sysSheet">
          <summary>
            已排除 · 可重新加入
            <ChevronDown />
          </summary>
          {rows
            .filter((r) => r.state === "excluded")
            .map((r) => (
              <button
                key={r.code}
                className="overviewLine"
                disabled={wait}
                onClick={() => show(r.item)}
              >
                <b>{r.item.model}</b>
                <span>{r.note || "未备注原因"}</span>
                <ArrowRight />
              </button>
            ))}
        </details>
      )}
      <small className="shopNotice">{disclaimer}</small>
    </div>
  );
}
