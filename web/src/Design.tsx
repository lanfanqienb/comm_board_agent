import { useState, useEffect, useRef } from "react";
import {
  ArrowRight,
  ChevronDown,
  Cpu,
  Activity,
  BookOpenCheck,
  Download,
  Pause,
  Play,
  Network,
  Layers3,
  Search,
  Sparkles,
} from "lucide-react";
import { api, type Detail, type Catalog } from "./api";
import { type Item, type Result, pricing, expired } from "./parts";
import { Strategy, type Screening, outdated } from "./Selection";
import "./design.css";

type MapOf<T> = Record<string, T>;
type State = "pass" | "pending" | "fail";
type Part = {
  module: string;
  role: string;
  purpose: string;
  query: string;
  qty: number;
  link?: { item: Item; count: number };
};
type Source = {
  application?: boolean;
  heading?: string;
  code: string;
  file: string;
  source: string;
  url?: string;
  page: number;
  quote: string;
};
type Port = { protocol: string; selector: string; bus: string; note: string };
type Wire = {
  key: string;
  source: string;
  target: string;
  label: string;
  state: State;
  missing: string[];
  errors: string[];
  provenance: string[];
  kind: string;
  values: MapOf<number>;
};
type Settings = {
  cases: MapOf<MapOf<MapOf<number>>>;
  ports: MapOf<Port>;
  nets: MapOf<string>;
  notes: MapOf<string>;
};
type ModulePlan = {
  terms: string[];
  location: "onboard" | "external";
  reason: string;
  unknown: string;
  reference: string;
};
type Model<T> = {
  modules?: MapOf<T>;
  strategy?: string;
  quantity?: number;
  time?: string;
  usage?: { input_tokens: number; output_tokens: number };
};
type Review = {
  code: string;
  risk: string;
  reason: string;
  alternative: string;
  next: string;
  outdated: boolean;
};
type Device = {
  module: string;
  location: string;
  key: string;
  name: string;
  source: string;
  code: string;
  model: string;
  ref: string;
  count: number;
  package: string;
  geometry: {
    issues: string[];
    state: State;
    pads: { number: string }[];
    device?: string;
    symbol?: string;
    footprint?: string;
    package?: string;
  };
  pins: {
    ref: string;
    key: string;
    number: string;
    name: string;
    net: string;
    suggested: string;
  }[];
};
type Rail = {
  key: string;
  state: State;
  current: number | null;
  peak: number | null;
  currentFree?: number;
  loss?: number;
  junction?: number;
  hours?: number;
  errors: string[];
  missing: string[];
  values: MapOf<number>;
};
type Report = {
  stamp: string;
  notice: string;
  digest: string;
  plan: Model<ModulePlan>;
  review: Model<Review>;
  settings: Settings;
  reset: boolean;
  confirmed: boolean;
  scope: string;
  names: MapOf<string>;
  parts: MapOf<Part>;
  cases: {
    id: string;
    title: string;
    state: State;
    assumptions: string[];
    failed: string[];
    pending: string[];
    rails: Rail[];
  }[];
  wires: Wire[];
  ports: (Port & {
    key: string;
    label: string;
    hint: string;
    field: string;
    state: State;
    issues: string[];
  })[];
  pins: {
    module: string;
    state: State;
    chip: string;
    reason?: string;
    assignments: unknown[];
    notes: string[];
  };
  devices: Device[];
  nets: MapOf<{ ref: string; number: string; pin: string }[]>;
  edaTime?: string;
  references: MapOf<Source[]>;
  costs: {
    lots: number;
    known: number;
    missing: number;
    lines: {
      model: string;
      code: string;
      per: number;
      buy: number;
      stock: string;
      flags: string[];
      subtotal: number | null;
    }[];
  };
  draft?: {
    digest: string;
    pages: number;
    hints: Record<string, string>;
    resolved: { text: string; module: string; target: string }[];
  };
  blockers: { module: string; text: string; target: string; tab: string }[];
};
export type DesignProps = Pick<Catalog, "provider" | "selection"> & {
  d: Detail;
  version: number;
  refresh: () => Promise<void>;
  disabled: boolean;
  busy: (x: boolean) => void;
  open: (id: string) => void;
  active: boolean;
  board: () => void;
  onUpdate: (a: string, b: string, s: Screening[]) => void;
};
const tabs = [
  ["plan", "联合选型", Layers3],
  ["check", "工况与接口", Activity],
  ["eda", "绘图准备", Network],
] as const;
const fmt = (v?: number | null, u = "") =>
  v == null ? "—" : Number(v.toFixed(4)) + " " + u;
const err = (e: unknown) => (e instanceof Error ? e.message : "请稍后重试");
function Badge({ state, ok = "通过" }: { state: State; ok?: string }) {
  return (
    <span className="drBadge" data-state={state}>
      {state === "pass" ? ok : state === "fail" ? "有冲突" : "待核对"}
    </span>
  );
}
function tokens(m: Model<unknown>) {
  return (m.usage?.input_tokens || 0) + (m.usage?.output_tokens || 0);
}
function saveFile(data: Report) {
  const { stamp, ...draft } = data;
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob([JSON.stringify(draft, null, 2)], { type: "application/json" }),
  );
  a.download =
    (data.confirmed ? "已复核" : "风险草案") +
    "-绘图准备-" +
    data.digest.slice(0, 8) +
    ".json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1500);
}

function Accessory({
  part,
  url,
  version,
  lock,
  link,
  lots,
}: {
  part: Part;
  url: string;
  version: number;
  lock: boolean;
  link: (code: string, n: number) => void;
  lots: number;
}) {
  const [query, setQuery] = useState(part.query),
    [count, setCount] = useState(part.link?.count || part.qty);
  const [items, setItems] = useState<Item[]>([]),
    [msg, setMsg] = useState("");
  async function search() {
    setMsg("正在查询…");
    setItems([]);
    try {
      const x = await api<Result>(url + "/parts", {
        version,
        module: part.module,
        action: "search",
        query,
      });
      setItems(x.items.slice(0, 6));
      setMsg(
        x.stale
          ? "仅有历史记录，请核实供货"
          : x.items.length
            ? ""
            : "未找到匹配项，请精简检索词",
      );
    } catch (e) {
      setMsg(err(e));
    }
  }
  return (
    <details className="drPart">
      <summary>
        <b>{part.role}</b>
        <span>{part.link?.item.model || part.query || "需指定型号"}</span>
        <small>× {part.link?.count || part.qty}</small>
        <ChevronDown />
      </summary>
      <p>{part.purpose}</p>
      {part.link && (
        <div className="boardFlex">
          <b>
            {part.link.item.code} · {part.link.item.package}
          </b>
          {part.link.item.stock}{" "}
          <button className="link" disabled={lock} onClick={() => link("", 1)}>
            移除试选
          </button>
        </div>
      )}
      <div className="boardFlex">
        <input
          aria-label="配套检索词"
          value={query}
          maxLength={40}
          onChange={(e) => setQuery(e.target.value)}
        />
        <label>
          每板
          <input
            type="number"
            min="1"
            max="1000"
            value={count || ""}
            onChange={(e) => setCount(+e.target.value)}
          />
        </label>
        <button
          className="outline"
          disabled={!query || msg === "正在查询…"}
          onClick={search}
        >
          <Search />
          查商城
        </button>
        {msg}
      </div>
      {items.map((x) => (
        <div className="drHit" key={x.code}>
          <div>
            <b>{x.model}</b> · {x.code}
            <small>
              {x.category} {x.package} · {x.stock || "供货未知"} ·{" "}
              {expired(x.time) ? "报价需刷新" : pricing(x, count * lots)}
            </small>
          </div>
          <button
            className="outline"
            disabled={
              lock || !Number.isInteger(count) || count < 1 || count > 1000
            }
            onClick={() => link(x.code, count)}
          >
            试选
          </button>
        </div>
      ))}
    </details>
  );
}

export function Design({
  d,
  version,
  active,
  busy,
  disabled,
  refresh,
  provider,
  selection,
  board,
  open,
  onUpdate,
}: DesignProps) {
  const [r, setR] = useState<Report>(),
    [form, setForm] = useState<Settings>(),
    [dirty, setDirty] = useState(false);
  const [tab, setTab] = useState("plan"),
    [caseId, setCase] = useState("run"),
    [expert, setExpert] = useState(false);
  const [msg, setMsg] = useState(""),
    [step, setStep] = useState(""),
    [error, setError] = useState(""),
    [running, setRunning] = useState(false);
  const [quantity, setQty] = useState(
      d.selections?.at(-1)?.inputs.quantity || 5,
    ),
    [strategy, setStrategy] = useState(
      d.selections?.at(-1)?.inputs.strategy || "balanced",
    );
  const [queued, setQueued] = useState(false);
  const [focus, setFocus] = useState(""),
    [status, setStatus] = useState<MapOf<string>>({});
  const stop = useRef(false),
    alive = useRef(true);
  const url = "/" + d.id;
  const lock = running || disabled,
    valid = Number.isInteger(quantity) && quantity > 0 && quantity <= 100000;
  const base = { version, provider, selection };
  function accept(x: Report) {
    setR(x);
    setForm(x.settings);
    setDirty(false);
  }
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      stop.current = true;
    };
  }, []);
  useEffect(() => {
    if (!active || running || dirty || r?.stamp === d.stamp) return;
    let current = true;
    api<Report>(url + "/design", { ...base, action: "inspect", stamp: d.stamp })
      .then((x) => {
        if (current) accept(x);
      })
      .catch((e) => {
        if (current) setError(err(e));
      });
    return () => {
      current = false;
    };
  }, [active, d.stamp, running, dirty]);
  useEffect(() => {
    if (!running) return;
    const t = setInterval(
      () =>
        void api<{ progress: string }>(url + "/selection")
          .then((x) => setStep(x.progress))
          .catch(() => {}),
      1300,
    );
    return () => clearInterval(t);
  }, [running]);
  async function run(action: string, extra: Record<string, unknown> = {}) {
    if (lock) return;
    setQueued(["joint", "resume"].includes(action));
    setRunning(true);
    busy(true);
    stop.current = false;
    setStep("");
    setError("");
    setMsg("核对当前版本");
    let stamp = d.stamp;
    async function execute(act: string, fields = {}) {
      const data = await api<Report>(url + "/design", {
        ...base,
        action: act,
        stamp,
        quantity: valid ? quantity : 5,
        strategy,
        ...fields,
      });
      stamp = data.stamp;
      return data;
    }
    try {
      if (["joint", "plan", "resume", "one", "review"].includes(action)) {
        let plan = r?.plan;
        if (action === "joint" || action === "plan") {
          setMsg("规划选型与配套件");
          plan = (await execute("plan")).plan;
        }
        if (["joint", "resume", "one"].includes(action)) {
          const list = Object.entries(plan?.modules || {}).filter(
            ([id]) => action !== "one" || id === extra.module,
          );
          setStatus({});
          let n = 0;
          for (const [id, m] of list) {
            if (stop.current) break;
            setMsg("查料 " + ++n + " / " + list.length + " · " + r?.names[id]);
            const prior = d.selections?.find(
              (a) => a.module === id && a.location === m.location,
            );
            const word = String(extra.keyword ?? prior?.inputs.keyword ?? "");
            let verdict = "";
            if (
              action !== "one" &&
              prior &&
              !outdated(prior) &&
              !prior.candidates.some((c) => c.stale) &&
              (prior.candidates.length ||
                prior.warnings.some((w) => w.includes("不能代替"))) &&
              prior.inputs.quantity === quantity &&
              prior.inputs.strategy === strategy &&
              JSON.stringify(prior.inputs.terms) === JSON.stringify(m.terms)
            ) {
              verdict = "沿用本轮有效结果";
            } else
              try {
                const x = await api<{ stamp: string; reports: Screening[] }>(
                  url + "/selection",
                  {
                    ...prior?.inputs,
                    version,
                    module: id,
                    location: m.location,
                    terms: m.terms,
                    keyword: word,
                    quantity,
                    strategy,
                    stamp,
                    refresh: action === "one",
                  },
                );
                if (!alive.current) return;
                onUpdate(stamp, x.stamp, x.reports);
                stamp = x.stamp;
                const s = x.reports.find(
                  (a) => a.module === id && a.location === m.location,
                );
                verdict = s?.recommendation
                  ? "已预选 " + s.recommendation
                  : s?.candidates.length
                    ? "需核对候选"
                    : "没有合适结果";
              } catch (e) {
                verdict = err(e);
                if (/变化|更新|未配置/.test(verdict)) throw e;
              }
            setStatus((old) => ({ ...old, [id]: verdict }));
          }
        }
        if (!stop.current && ["joint", "review", "resume"].includes(action)) {
          setQueued(false);
          setMsg("复核手册和供货条件");
          await execute("review");
        }
        if (!alive.current) return;
        accept(await execute("inspect"));
      } else {
        setMsg(action === "eda" ? "核对嘉立创 EDA 库" : "更新复核记录");
        accept(await execute(action, extra));
      }
      setMsg(stop.current ? "已暂停，已完成的模块保留。" : "");
    } catch (e) {
      setError(err(e));
      setMsg("");
    } finally {
      if (alive.current) {
        try {
          await refresh();
        } catch (e) {
          setError(err(e));
        }
        setRunning(false);
        busy(false);
        setStep("");
      }
    }
  }
  if (!active)
    return running ? (
      <div className="boardJump" role="status">
        {msg} · {step}
      </div>
    ) : null;
  if (!r || !form)
    return (
      <div className="boardUI boardCard">
        {error || "正在载入本版复核记录…"}
        {error && (
          <button className="outline" onClick={() => run("inspect")}>
            重新载入
          </button>
        )}
      </div>
    );
  function patch<K extends keyof Settings>(key: K, v: Settings[K]) {
    setForm((prev) => prev && { ...prev, [key]: v });
    setDirty(true);
  }
  const plan = r.plan.modules || {},
    reviews = r.review.modules || {};
  const names = Object.keys(r.names),
    scenario = r.cases.find((c) => c.id === caseId)!;
  const wire = (k: string) => r.wires.find((w) => w.key === k)!;
  const stale = r.stamp !== d.stamp && !running;
  const blocked = lock || dirty || stale;
  const caption = provider === "codex" ? "Codex 订阅" : "付费 API";
  const mapped = r.devices.filter((x) => x.geometry.state === "pass").length;
  const sources = Object.values(r.references).flat();
  return (
    <div className="boardUI boardPage drView">
      <section className="drHero boardCard">
        <div className="boardFlex">
          <h3>
            设计复核 <small>方案 V{version}</small>
          </h3>
          <button
            className="link"
            aria-pressed={expert}
            onClick={() => setExpert(!expert)}
          >
            {expert ? "收起技术细节" : "查看技术细节"}
          </button>
          <button
            className="outline"
            onClick={() => saveFile(r)}
            disabled={dirty || stale || running}
          >
            <Download />
            {r.confirmed ? "导出复核记录" : "导出风险草案"}
          </button>
        </div>
        <div className="drStats">
          {[
            [Object.keys(plan).length + " / " + names.length, "已规划模块"],
            [sources.length, "手册依据与线索"],
            [
              mapped +
                " / " +
                r.devices.filter((x) => x.location === "onboard").length,
              "库映射匹配",
            ],
            [r.blockers.length, "待处理项"],
          ].map(([n, t]) => (
            <div key={t}>
              <strong>{n}</strong>
              <small>{t}</small>
            </div>
          ))}
        </div>
      </section>
      <div className="drTabs">
        {tabs.map(([key, label, Icon]) => (
          <button
            key={key}
            onClick={() => setTab(key)}
            aria-pressed={tab === key}
          >
            <Icon />
            {label}
          </button>
        ))}
      </div>
      {dirty && (
        <div className="drSave boardFlex">
          <b>有未保存的调整，结果仍按上次记录显示</b>
          <button className="link" disabled={lock} onClick={() => accept(r)}>
            撤销调整
          </button>
          <button
            className="primary"
            disabled={lock || stale}
            onClick={() => run("save", { settings: form, digest: r.digest })}
          >
            保存并复算
          </button>
        </div>
      )}
      {(error || stale) && (
        <div className="drWarn" role="alert">
          {error || "项目已更新，请重新载入后编辑。"}{" "}
          <button
            className="link"
            disabled={lock}
            onClick={() => run("inspect")}
          >
            重新载入已存结果
          </button>
        </div>
      )}
      {r.reset && (
        <div className="drWarn">
          器件、工况基准或库映射已变化。受影响的旧引脚和复核条件已隔离，请核对后保存。
        </div>
      )}
      {msg && (
        <div role="status" className="drNotice boardFlex">
          <b>{msg}</b>
          {running && step}
          {running && queued && (
            <button
              className="link"
              onClick={() => {
                stop.current = true;
                setMsg("完成当前请求后暂停");
              }}
            >
              <Pause />
              暂停队列
            </button>
          )}
        </div>
      )}

      {tab === "plan" && (
        <>
          <section className="boardCard">
            <div className="boardFlex">
              <b>
                <Sparkles />
                按模块规划与查料
              </b>
              <label>
                每款查询量
                <input
                  aria-label="联合查询量"
                  disabled={lock}
                  type="number"
                  min="1"
                  max="100000"
                  value={quantity || ""}
                  onChange={(e) => setQty(+e.target.value)}
                />
              </label>
              <Strategy
                value={strategy}
                onChange={setStrategy}
                disabled={lock}
              />
              <button
                className="primary"
                disabled={!valid || blocked}
                onClick={() => run("joint")}
              >
                <Play />
                联合选型
              </button>
            </div>
            <small>
              联合选型调用 {caption}{" "}
              规划一次、复核一次。将发送本版模块约束、候选及资料节选，用检索词查立创商城。只生成建议，保留你的选用记录。
            </small>
            <div className="boardFlex">
              <button
                className="link"
                disabled={blocked || !valid}
                onClick={() => run("plan")}
              >
                只规划 · 1 次
              </button>
              <button
                className="link"
                disabled={blocked || !valid || !r.plan.modules}
                onClick={() => run("resume")}
              >
                沿用规划继续 · 1 次复核
              </button>
              <button
                className="link"
                disabled={blocked || !valid || !d.selections?.length}
                onClick={() => run("review")}
              >
                只复核 · 1 次
              </button>
              {r.plan.time && (
                <small>
                  上次规划 {tokens(r.plan).toLocaleString()} · 复核{" "}
                  {tokens(r.review).toLocaleString()} Token
                </small>
              )}
            </div>
          </section>
          <div className="boardFlex">
            <b>功能模块</b>
            <select
              aria-label="筛选模块"
              value={focus}
              onChange={(e) => setFocus(e.target.value)}
            >
              <option value="">查看全部</option>
              {names.map((mid) => (
                <option key={mid} value={mid}>
                  {r.names[mid]}
                </option>
              ))}
            </select>
          </div>
          {names
            .filter((id) => !focus || focus === id)
            .map((mid) => {
              const m = plan[mid],
                v = reviews[mid];
              const s = d.selections?.find(
                (x) => x.module === mid && (!m || m.location === x.location),
              );
              const parts = Object.entries(r.parts).filter(
                ([, a]) => a.module === mid,
              );
              const old = s && outdated(s);
              return (
                <section className="boardCard" key={mid}>
                  <div className="boardFlex">
                    <b>
                      {r.names[mid]}{" "}
                      <small>
                        {m?.location === "external"
                          ? "板外模块"
                          : m
                            ? "板上器件"
                            : ""}
                      </small>
                    </b>
                    {status[mid] && <small>{status[mid]}</small>}
                    <button className="link" onClick={() => open(mid)}>
                      比较与选用
                      <ArrowRight />
                    </button>
                  </div>
                  {m && (
                    <>
                      <div className="drTerms">
                        {m.terms.map((t) => (
                          <span key={t}>{t}</span>
                        ))}
                      </div>
                      <p>{m.reason}</p>
                    </>
                  )}
                  {s && (
                    <div className="drList">
                      {s.candidates.map((c) => (
                        <div className="drHit" key={c.item.code}>
                          <div>
                            <b>{c.item.model}</b> · {c.item.code}
                            <small>
                              {c.item.category} · {c.item.package} ·{" "}
                              {c.item.stock || "供货待核实"}
                              {old
                                ? " · 需刷新"
                                : " · " + pricing(c.item, s.inputs.quantity)}
                            </small>
                          </div>
                          <Badge
                            state={
                              c.status === "rejected"
                                ? "fail"
                                : c.status === "shortlist" && !old
                                  ? "pass"
                                  : "pending"
                            }
                            ok="可比较"
                          />
                        </div>
                      ))}
                      {!s.candidates.length && (
                        <small>没有可比较的商品。</small>
                      )}
                      {!!s.warnings.length && (
                        <details>
                          <summary>
                            查料说明 · {s.warnings.length}
                            <ChevronDown />
                          </summary>
                          {s.warnings.map((a, i) => (
                            <p key={i}>{a}</p>
                          ))}
                        </details>
                      )}
                    </div>
                  )}
                  {expert && s && (
                    <details className="boardFold">
                      <summary>
                        <b>检索记录与核查依据 · {s.trace.length} 步</b>
                        <ChevronDown />
                      </summary>
                      <p>
                        本轮关键词 {s.words.join("、")} · 考察 {s.considered}{" "}
                        种器件
                      </p>
                      <p>{s.explanation}</p>
                      {s.trace.map((t, i) => (
                        <small key={i} className="drSource">
                          {t.query} ·{" "}
                          {(
                            {
                              search: "商城检索",
                              alternatives: "替代料",
                              detail: "商品详情",
                              sheet: "规格书",
                            } as MapOf<string>
                          )[t.action] || t.action}{" "}
                          ·{" "}
                          {t.failed
                            ? "未完成"
                            : t.stale
                              ? "历史结果"
                              : t.cached
                                ? "复用缓存"
                                : "查询完成"}
                        </small>
                      ))}
                    </details>
                  )}
                  {v?.outdated && (
                    <details className="boardFold">
                      <summary>
                        上次复核 · 候选已变化
                        <ChevronDown />
                      </summary>
                      <p>{v.reason}</p>
                      <p>{v.risk}</p>
                    </details>
                  )}
                  {v && !v.outdated ? (
                    <div className="drNotice">
                      <b>复核建议 {old ? "· 历史结果" : v.code}</b>
                      <p>{v.reason}</p>
                      <p>{v.risk}</p>
                      <p>{v.next}</p>
                    </div>
                  ) : (
                    <small>
                      {v
                        ? "建议仅供历史对照。"
                        : m?.unknown || "可先生成规划，也可直接进入模块检索。"}
                    </small>
                  )}
                  {m && (
                    <div className="boardFlex">
                      <button
                        className="link"
                        disabled={blocked || !valid}
                        onClick={() => run("one", { module: mid })}
                      >
                        仅重查此模块
                      </button>
                      {v?.alternative && !v.outdated && (
                        <button
                          className="link"
                          disabled={blocked || !valid}
                          onClick={() =>
                            run("one", { module: mid, keyword: v.alternative })
                          }
                        >
                          改查 {v.alternative}
                        </button>
                      )}
                      <small>单独查料不调用模型</small>
                    </div>
                  )}
                  {!!parts.length && (
                    <details className="boardFold">
                      <summary>
                        <b>配套器件 · {parts.length} 种</b> 试选{" "}
                        {parts.filter(([, p]) => p.link).length} 种
                        <ChevronDown />
                      </summary>
                      <small>
                        数量为规划建议，按板计。试选后计入本页的合并估算并可查库。重新规划时只保留规格及用途一致的行。
                      </small>
                      {parts.map(([k, p]) => (
                        <Accessory
                          key={k}
                          part={p}
                          url={url}
                          version={version}
                          lock={blocked}
                          lots={r.costs.lots}
                          link={(code, count) =>
                            run("link", { part: k, code, count })
                          }
                        />
                      ))}
                    </details>
                  )}
                </section>
              );
            })}
          <section className="boardCard">
            <div className="boardFlex">
              <b>合并估算 · {r.costs.lots} 板</b>
              {r.costs.lines.length
                ? "已知 ¥" + r.costs.known.toFixed(2)
                : "暂无报价"}
            </div>
            <small>
              使用整板检查的生产数量。仅统计已有选用、有效预选和配套试选。留意手填费用与配套试选重复计入。
            </small>
            {r.costs.lines.map((x) => (
              <div className="drHit" key={x.code}>
                <div>
                  {x.model} · {x.code}
                  <small>
                    每板 {x.per} · 需购 {x.buy} · {x.stock} {x.flags.join("、")}
                  </small>
                </div>
                {x.subtotal == null ? "待报价" : "¥" + x.subtotal.toFixed(2)}
              </div>
            ))}
          </section>
          <i>{r.notice}</i>
        </>
      )}
      {tab === "check" && (
        <>
          <section className="boardCard">
            <div className="boardFlex">
              <b>
                <Activity />
                供电工况
              </b>
              <button className="link" onClick={board}>
                编辑整板基准
                <ArrowRight />
              </button>
            </div>
            <small>
              每种工况独立沿用整板基准。展开供电路径可覆盖该工况的本级负载、电压和环境温度。未提供的参数按未知处理。
            </small>
            <div className="drCases" tabIndex={-1} id={"issue-case-" + caseId}>
              {r.cases.map((a) => (
                <button
                  key={a.id}
                  aria-pressed={a.id === caseId}
                  onClick={() => setCase(a.id)}
                >
                  <b>{a.title}</b>
                  <Badge state={a.state} />
                </button>
              ))}
            </div>
            {scenario.assumptions.map((a) => (
              <div className="drWarn" key={a}>
                {a}
              </div>
            ))}
            {!scenario.rails.length && <p>本版没有供电路径。</p>}
            {scenario.rails.map((rail) => {
              const w = wire(rail.key),
                override = form.cases[caseId]?.[rail.key] || {};
              return (
                <details key={rail.key} className="boardFold">
                  <summary>
                    <b>{w.label}</b>
                    <Badge state={rail.state} />
                    <small>
                      {fmt(rail.values.voltage, "V")} · 持续{" "}
                      {fmt(rail.current, "mA")} · 峰值 {fmt(rail.peak, "mA")}
                    </small>
                    <ChevronDown />
                  </summary>
                  <small>
                    {r.names[w.source]} → {r.names[w.target]} · 持续余量{" "}
                    {fmt(rail.currentFree, "mA")} · 损耗 {fmt(rail.loss, "W")} ·
                    结温 {fmt(rail.junction, "°C")} · 续航{" "}
                    {fmt(rail.hours, "h")}
                  </small>
                  <div className="boardFlex">
                    {[
                      ["voltage", "电压 V"],
                      ["current", "持续 mA"],
                      ["peak", "峰值 mA"],
                      ["ambient", "环境 °C"],
                    ].map(([field, t]) => (
                      <label key={field}>
                        {t}
                        <input
                          aria-label={w.label + t}
                          type="number"
                          step="any"
                          disabled={lock}
                          placeholder={fmt(w.values[field])}
                          value={override[field] ?? ""}
                          onChange={(e) => {
                            const n = { ...override };
                            if (e.target.value) n[field] = +e.target.value;
                            else delete n[field];
                            patch("cases", {
                              ...form.cases,
                              [caseId]: {
                                ...form.cases[caseId],
                                [rail.key]: n,
                              },
                            });
                          }}
                        />
                      </label>
                    ))}
                  </div>
                  {rail.errors.map((x) => (
                    <p className="drWarn" key={x}>
                      {x}
                    </p>
                  ))}
                  {!!rail.missing.length && (
                    <p>还需补充 {rail.missing.join("、")}</p>
                  )}
                  {w.provenance.map((p, i) => (
                    <small className="drSource" key={i}>
                      {p}
                    </small>
                  ))}
                  <button className="link" onClick={() => open(w.target)}>
                    核对负载器件
                    <ArrowRight />
                  </button>
                </details>
              );
            })}
          </section>
          <section className="boardCard">
            <div className="boardFlex">
              <b>
                <Network />
                接口与资源
              </b>
              <button className="link" onClick={board}>
                电平与引脚试排
                <ArrowRight />
              </button>
            </div>
            {r.pins.module && (
              <div className="drNotice">
                {r.pins.chip || "主控型号待定"} · 已分配{" "}
                {r.pins.assignments.length} 个信号{" "}
                <Badge state={r.pins.state} />
                <p>
                  {r.pins.reason} {r.pins.notes.join(" ")}
                </p>
              </div>
            )}
            <small>
              按填写的总线实例核对地址或资源重复。方向、电平和外围由整板检查及人工复核分别记录。
            </small>
            {r.ports.map((p) => {
              const w = wire(p.key),
                v = form.ports[p.key] || {
                  protocol: p.protocol,
                  bus: p.bus,
                  selector: p.selector,
                  note: p.note,
                };
              const edit = (k: string, x: string) =>
                patch("ports", { ...form.ports, [p.key]: { ...v, [k]: x } });
              return (
                <details
                  className="boardFold"
                  key={p.key}
                  tabIndex={-1}
                  id={"issue-port-" + p.key}
                >
                  <summary>
                    <b>{p.label}</b>
                    {p.protocol}
                    <Badge state={p.state} ok="资源已登记" />
                    <ChevronDown />
                  </summary>
                  <div>
                    {r.names[w.source]} → {r.names[w.target]} · {p.hint}
                  </div>
                  {r.wires
                    .filter((a) => a.key === p.key || a.key === p.key + "r")
                    .map((a) => (
                      <small className="drSource" key={a.key}>
                        {a.key === p.key ? "正向" : "反向"}电平 ·{" "}
                        {[...a.errors, ...a.missing].join("、") || "通过"}
                      </small>
                    ))}
                  <div className="boardFlex">
                    <select
                      disabled={lock}
                      value={v.protocol}
                      aria-label="信号类型"
                      onChange={(e) => edit("protocol", e.target.value)}
                    >
                      {[
                        "",
                        "GPIO",
                        "ADC",
                        "PWM",
                        "I²C",
                        "SPI",
                        "UART",
                        "USB",
                        "CAN",
                        "RS-485",
                      ].map((x) => (
                        <option key={x} value={x}>
                          {x || "自动判断"}
                        </option>
                      ))}
                    </select>
                    <label>
                      总线或外设
                      <input
                        disabled={lock}
                        value={v.bus}
                        maxLength={36}
                        onChange={(e) => edit("bus", e.target.value)}
                      />
                    </label>
                    <label>
                      {p.field}
                      <input
                        disabled={lock}
                        value={v.selector}
                        maxLength={36}
                        onChange={(e) => edit("selector", e.target.value)}
                      />
                    </label>
                  </div>
                  <input
                    disabled={lock}
                    className="drWide"
                    placeholder="填写复核条件与结论"
                    value={v.note}
                    maxLength={320}
                    onChange={(e) => edit("note", e.target.value)}
                  />
                  {p.issues.map((x) => (
                    <p className="drWarn" key={x}>
                      {x}
                    </p>
                  ))}
                </details>
              );
            })}
          </section>
        </>
      )}

      {tab === "eda" && (
        <>
          <section className="boardCard">
            <div className="boardFlex">
              <b>
                <Cpu />
                符号与封装
              </b>
              <button
                className="outline"
                disabled={
                  blocked || !r.devices.some((x) => x.location === "onboard")
                }
                onClick={() => run("eda")}
              >
                只读查库
              </button>
            </div>
            <small>
              在独立的无界面会话中按 C 编号读取嘉立创 EDA
              专业版库。核对完整型号、编号集合及已支持的主控脚名。尺寸、间距和多子部件需另行检查。
            </small>
            {r.draft && (
              <div className="drNotice">
                原理图 {r.draft.digest.slice(0, 8)} · {r.draft.pages}{" "}
                页回读一致。已核对 {r.draft.resolved.length}{" "}
                项结构提示，空白处显示回读建议。原选型和正式复核记录保持不变。
              </div>
            )}
            {r.edaTime && (
              <small>上次读取 {new Date(r.edaTime).toLocaleString()}</small>
            )}
            {!r.devices.length && (
              <div className="drNotice">
                请先在模块中选用具体器件，或获取可用的预选结果。
              </div>
            )}
            {r.devices.map((dev) => {
              const g = dev.geometry;
              if (dev.location === "external")
                return (
                  <div key={dev.key} className="drHit">
                    {dev.name} · {dev.model}{" "}
                    <small>板外 × {dev.count} · 复核板端连接器</small>
                  </div>
                );
              return (
                <details
                  className="boardFold"
                  key={dev.key}
                  tabIndex={-1}
                  id={"issue-part-" + dev.key}
                >
                  <summary>
                    <b>
                      {dev.ref} · {dev.model}
                    </b>
                    <Badge state={g.state} ok="编号匹配" />
                    <small>
                      {dev.code} · {dev.source}
                    </small>
                    <ChevronDown />
                  </summary>
                  <div className="boardFlex">
                    <b>
                      {dev.name} · {dev.package}
                    </b>
                    <button className="link" onClick={() => open(dev.module)}>
                      查看选型
                      <ArrowRight />
                    </button>
                  </div>
                  <div>
                    符号 {dev.pins.length} 脚 · 单件封装 {g.pads.length} 个焊盘
                    · {dev.pins.filter((x) => x.net).length} 脚已标注
                  </div>
                  {g.issues.map((x, i) => (
                    <p key={i} className="drWarn">
                      {x}
                    </p>
                  ))}
                  {expert && g.device && (
                    <small className="drSource">
                      器件 {g.device} · 符号 {g.symbol} · 封装 {g.footprint} ·{" "}
                      {g.package}
                    </small>
                  )}
                  {!!dev.pins.length && (
                    <>
                      <small>
                        按同名网络归组，留空表示待分配，NC
                        表示明确不接。灰色提示来自试排，需核实后填写。
                      </small>
                      <div className="drPins">
                        {dev.pins.map((a, i) => (
                          <label key={i}>
                            <code>
                              {a.ref}.{a.number}
                            </code>
                            <span>{a.name}</span>
                            <input
                              aria-label={a.ref + "." + a.number}
                              disabled={lock}
                              maxLength={48}
                              value={form.nets[a.key] ?? ""}
                              placeholder={
                                r.draft?.hints[a.key] || a.suggested || "网络名"
                              }
                              title={
                                r.draft?.hints[a.key]
                                  ? "草案回读 · " + r.draft?.hints[a.key]
                                  : ""
                              }
                              onChange={(e) =>
                                patch("nets", {
                                  ...form.nets,
                                  [a.key]: e.target.value,
                                })
                              }
                            />
                          </label>
                        ))}
                      </div>
                    </>
                  )}
                </details>
              );
            })}
            <details className="boardFold">
              <summary>
                <b>连接草案 · {Object.keys(r.nets).length} 个网络</b>
                <ChevronDown />
              </summary>
              {Object.entries(r.nets).map(([name, p]) => (
                <div className="drHit" key={name}>
                  <b>{name}</b>
                  <span>
                    {p
                      .map((a) => a.ref + "." + a.number + " " + a.pin)
                      .join(" · ")}
                  </span>
                </div>
              ))}
              {!Object.keys(r.nets).length && (
                <small>展开上方器件，给相连的引脚填写相同网络名并保存。</small>
              )}
            </details>
          </section>
          <section className="boardCard">
            <b>
              <BookOpenCheck />
              应用电路与手册依据
            </b>
            <small>
              核对外围、推荐值和适用条件，候选资料按编号区分。商城节选仅作线索。
            </small>
            {names.map((id) => (
              <details
                className="boardFold"
                key={id}
                tabIndex={-1}
                id={"issue-note-" + id}
              >
                <summary>
                  <b>{r.names[id]}</b>
                  <small>
                    {r.references[id]?.length || 0} 条资料 ·{" "}
                    {r.settings.notes[id] ? "已记录" : "待复核"}
                  </small>
                  <ChevronDown />
                </summary>
                {plan[id]?.reference && (
                  <div className="drNotice">{plan[id].reference}</div>
                )}
                {r.references[id]?.map((a, n) => (
                  <div className="drSource" key={n}>
                    {a.application && (
                      <p>
                        <b>原厂应用示例 · {a.heading}</b>
                      </p>
                    )}
                    <b>
                      {a.code} · {a.source} ·{" "}
                      {a.url ? (
                        <a
                          target="_blank"
                          rel="noreferrer"
                          href={a.url + "#page=" + a.page}
                        >
                          {a.file} 第 {a.page} 页
                        </a>
                      ) : (
                        a.file + " 第 " + a.page + " 页"
                      )}
                    </b>
                    <p>{a.quote}</p>
                  </div>
                ))}
                <textarea
                  className="drWide"
                  aria-label={r.names[id] + "复核依据"}
                  disabled={lock}
                  value={form.notes[id] || ""}
                  maxLength={600}
                  placeholder="记录适用型号、文档页码、外围取值及未采用配套件的原因"
                  onChange={(e) =>
                    patch("notes", { ...form.notes, [id]: e.target.value })
                  }
                />
              </details>
            ))}
          </section>
          <section className="boardCard">
            <div className="boardFlex">
              <b>绘图前复核 · {r.blockers.length} 项待处理</b>
              <button
                className="primary"
                disabled={blocked || !!r.blockers.length || r.confirmed}
                onClick={() => run("confirm", { digest: r.digest })}
              >
                {r.confirmed ? "已确认复核记录" : "确认复核记录"}
              </button>
            </div>
            {r.blockers.map((x, i) => (
              <div className="drHit" key={i}>
                <span>
                  {r.names[x.module] || "整板"} · {x.text}
                  {r.draft?.resolved.some(
                    (y) =>
                      y.module === x.module &&
                      y.text === x.text &&
                      y.target === x.target,
                  ) && <strong>　草案已核对 · 待正式确认</strong>}
                </span>
                <button
                  className="link"
                  onClick={() => {
                    if (x.module && x.tab === "plan") return open(x.module);
                    if (x.tab === "check" && !x.target) return board();
                    if (x.target.startsWith("case-"))
                      setCase(x.target.slice(5));
                    setTab(x.tab);
                    requestAnimationFrame(() => {
                      const node =
                        document.getElementById("issue-" + x.target) ||
                        document.querySelector(".drView");
                      if (node instanceof HTMLDetailsElement) node.open = true;
                      node?.scrollIntoView({ block: "center" });
                      if (node instanceof HTMLElement && x.target)
                        node.focus({ preventScroll: true });
                    });
                  }}
                >
                  去处理
                  <ArrowRight />
                </button>
              </div>
            ))}
            <small>{r.scope}</small>
          </section>
        </>
      )}
    </div>
  );
}
