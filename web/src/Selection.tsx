import { useEffect, useState } from "react";
import {
  ArrowRight,
  BookOpenCheck,
  ChevronDown,
  ExternalLink,
  RefreshCw,
  SlidersHorizontal,
  Sparkles,
} from "lucide-react";
import { api } from "./api";
import { type Entry, type Item, expired, money } from "./parts";
import "./selection.css";

export const strategies: Record<string, string> = {
  balanced: "综合推荐",
  cost: "性价比优先",
  contest: "电赛交期",
  reliable: "在产优先",
  power: "低静态电流",
  compact: "小型封装",
  hand: "手工焊接",
  domestic: "国产优先",
};
export function Strategy({
  value,
  onChange,
  disabled,
}: {
  value: string;
  onChange: (v: string) => void;
  disabled: boolean;
}) {
  return (
    <select
      aria-label="选型偏好"
      disabled={disabled}
      value={value}
      onChange={(e) => onChange(e.target.value)}
    >
      {Object.entries(strategies).map(([k, v]) => (
        <option value={k} key={k}>
          {v}
        </option>
      ))}
    </select>
  );
}
type Check = {
  name: string;
  key: string;
  origin: string;
  need: string;
  listed: string;
  original: string;
  status: "verified" | "listed" | "unknown" | "fail" | "conflict";
};
type Source = {
  source: string;
  url: string;
  identity: string;
  time: string;
  file: string;
  digest: string;
  passages?: { page: number; heading: string; quote: string }[];
  facts: Record<string, { page: number; quote: string; columns?: string }>;
};
type Candidate = {
  item: Item;
  preference?: string;
  checks: Check[];
  verified: number;
  evidence: Source | null;
  total: number | null;
  stale: boolean;
  status: "shortlist" | "review" | "rejected";
  reasons: string[];
  blockers: string[];
  pending: string[];
};
type Limits = {
  outputMa: string;
  budget: string;
  voltage: string;
  pins: string;
  flash: string;
};
export type Screening = {
  module: string;
  location: Entry["location"];
  generated: string;
  words: string[];
  target: string;
  inputs: Record<keyof Limits, number | null> & {
    quantity: number;
    keyword: string;
    terms?: string[];
    strategy?: string;
  };
  candidates: Candidate[];
  considered: number;
  recommendation: string | null;
  explanation: string;
  follow: string[];
  warnings: string[];
  excluded: string[];
  outdated?: boolean;
  notice: string;
  trace: {
    query: string;
    action: string;
    failed?: boolean;
    cached?: boolean;
    stale?: boolean;
  }[];
};
type Props = {
  project: string;
  qty: number;
  keyword: string;
  report?: Screening;
  disabled: boolean;
  motor: boolean;
  run: (body: object) => Promise<void>;
  open: (code: string) => void;
};

const status = {
  verified: "原厂查证",
  listed: "仅商城",
  unknown: "待核对",
  fail: "不符合",
  conflict: "数据冲突",
};
const day = (iso: string) =>
  new Date(iso).toLocaleString("zh-CN", { hour12: false });
export function useExpiry(reports?: Screening[]) {
  const [, tick] = useState(0);
  useEffect(() => {
    if (!reports?.length) return;
    const timer = setInterval(() => tick((n) => n + 1), 15000);
    return () => clearInterval(timer);
  }, [reports]);
}
export function outdated(r: Screening) {
  return (
    !!r.outdated ||
    expired(r.generated) ||
    r.candidates.some((c) => expired(c.item.time))
  );
}
function CheckList({ candidate: c }: { candidate: Candidate }) {
  const ref = c.evidence;
  return (
    <details className="readProof">
      <summary>
        <BookOpenCheck />
        参数依据 · {c.verified} 项原厂查证 <ChevronDown />
      </summary>
      <div>
        {c.checks.map((check, i) => {
          const fact = ref?.facts[check.key];
          return (
            <div className="proofLine" key={i}>
              <div className="partToolbar">
                <b>{check.name}</b>
                <span data-screen={check.status}>{status[check.status]}</span>
              </div>
              {check.need && (
                <span>
                  {check.origin} · {check.need}
                </span>
              )}
              <span>
                商城 {check.listed || "未提供"}
                {check.original && "　原厂 " + check.original}
              </span>
              {fact && (
                <small lang="en">
                  {ref?.url ? (
                    <a
                      target="_blank"
                      rel="noopener noreferrer"
                      href={ref.url + "#page=" + fact.page}
                    >
                      PDF 第 {fact.page} 页 <ExternalLink />
                    </a>
                  ) : (
                    "第 " + fact.page + " 页 "
                  )}
                  {fact.columns && fact.columns + " · "}
                  {fact.quote}
                </small>
              )}
            </div>
          );
        })}
        {ref ? (
          <div className="proofLine">
            <b>
              {ref.source} · {ref.identity}
            </b>
            {ref.url ? (
              <a target="_blank" href={ref.url} rel="noopener noreferrer">
                {ref.file} <ExternalLink />
              </a>
            ) : (
              <span>商城手册已定位型号，需人工确认适用条件。</span>
            )}
            {!!ref.passages?.length && (
              <details className="clues">
                <summary>参数线索 · {ref.passages.length} 处，待复核</summary>
                {ref.passages.map((q, i) => (
                  <small key={i}>
                    第 {q.page} 页 · {q.quote}
                  </small>
                ))}
              </details>
            )}
            <small title={ref.digest}>
              {day(ref.time)} · SHA-256 {ref.digest.slice(0, 10)}…
            </small>
          </div>
        ) : (
          <small>
            暂未取得可匹配的手册证据，可在详情中逐页核对并保存摘录。
          </small>
        )}
      </div>
    </details>
  );
}

function initial(r?: Screening): Limits {
  const p = r?.inputs;
  return {
    voltage: String(p?.voltage ?? ""),
    budget: String(p?.budget ?? ""),
    pins: String(p?.pins ?? ""),
    outputMa: String(p?.outputMa ?? ""),
    flash: String(p?.flash ?? ""),
  };
}
const traceLabel: Record<string, string> = {
  search: "检索",
  detail: "商品",
  alternatives: "替代料",
  sheet: "商城手册",
};
export function Selection({
  project,
  qty,
  keyword,
  report: r,
  disabled,
  motor,
  run,
  open,
}: Props) {
  const [strategy, setStrategy] = useState(r?.inputs.strategy || "balanced");
  const [limits, setLimits] = useState(() => initial(r));
  const [working, setWorking] = useState(false);
  const [progress, setProgress] = useState("");
  useEffect(() => {
    if (!working) return;
    let live = true;
    const timer = setInterval(() => {
      api<{ progress: string }>("/" + project + "/selection")
        .then((x) => {
          if (live && x.progress) setProgress(x.progress);
        })
        .catch(() => {});
    }, 950);
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, [project, working]);
  const fields = {
    outputMa: ["最少输出电流（mA）", 1000000],
    budget: ["本批预算上限（元）", 100000000],
    voltage: [motor ? "电机电压（V）" : "工作电压（V）", 1000],
    flash: ["最少 Flash（KB）", 10000000],
    pins: ["最少 I/O（个）", 10000],
  } as const;
  const keys = Object.keys(fields) as (keyof Limits)[];
  const invalid = keys.some(
    (k) =>
      limits[k] &&
      (!(+limits[k] > 0) ||
        +limits[k] > fields[k][1] ||
        ((k === "pins" || k === "flash") && !Number.isInteger(+limits[k]))),
  );
  const changed =
    r &&
    (strategy !== (r.inputs.strategy || "balanced") ||
      qty !== r.inputs.quantity ||
      keyword.trim() !== r.inputs.keyword ||
      keys.some((k) => Number(limits[k] || 0) !== Number(r.inputs[k] || 0)));
  const old = r && (changed || outdated(r));
  const pick =
    !old && r
      ? r.candidates.find((c) => r.recommendation === c.item.code)
      : undefined;
  async function start() {
    setProgress("读取模块约束");
    setWorking(true);
    try {
      await run({
        keyword: keyword.trim(),
        quantity: qty,
        strategy,
        refresh: !!r,
        ...Object.fromEntries(
          keys.map((k) => [k, limits[k] ? Number(limits[k]) : null]),
        ),
      });
    } finally {
      setWorking(false);
    }
  }
  return (
    <section className="sourcing">
      <div className="sourceHead">
        <div>
          <b>
            <Sparkles /> Agent 预选
          </b>
          <small>
            {keyword.trim()
              ? "沿用上方查询词，结合模块条件筛选。"
              : "留空型号，按模块自动找料。"}
            每轮最多查证 4 款，不自动选用。
          </small>
        </div>
        <Strategy
          value={strategy}
          onChange={setStrategy}
          disabled={disabled || working}
        />
        <button
          type="button"
          className="primary"
          disabled={
            disabled || working || invalid || keyword.trim().length > 40
          }
          onClick={start}
        >
          {working ? (
            <RefreshCw className="spin" />
          ) : r ? (
            <RefreshCw />
          ) : (
            <Sparkles />
          )}
          {working ? "查证中" : r ? "重新筛选" : "自动找料"}
        </button>
      </div>
      <details className="limits">
        <summary>
          <SlidersHorizontal />
          筛选条件
          {keys.some((k) => limits[k])
            ? " · 已设置 " + keys.filter((k) => limits[k]).length + " 项"
            : "（可选）"}
          <ChevronDown />
        </summary>
        <div>
          {keys.map((k) => (
            <label key={k}>
              {fields[k][0]}
              <input
                type="number"
                inputMode="decimal"
                disabled={working}
                min="0"
                max={fields[k][1]}
                step={k === "pins" || k === "flash" ? 1 : "any"}
                placeholder="不限"
                value={limits[k]}
                onChange={(e) => setLimits({ ...limits, [k]: e.target.value })}
              />
            </label>
          ))}
        </div>
        <small>
          预算按本次采购量计算。电压只核对指定工作点，完整输入范围和瞬态仍需复核。
        </small>
      </details>
      {invalid && (
        <small role="alert">请填写有效的正数，容量与 I/O 数量需为整数。</small>
      )}
      {keyword.trim().length > 40 && (
        <small>请将预选关键词缩短到 40 字以内。</small>
      )}
      {working && (
        <div className="screenProgress" role="status">
          <RefreshCw className="spin" />
          {progress}
        </div>
      )}
      {r && (
        <div className="screenResult">
          <div className={"screenSummary" + (pick ? " suggested" : "")}>
            <b>
              {old
                ? "上次筛选已失效"
                : pick
                  ? "优先核对 " + pick.item.model
                  : "暂不推荐"}
            </b>
            <span>
              {old
                ? (r.outdated
                    ? "候选或人工查证记录已变化。"
                    : changed
                      ? "采购量、查询词或条件已更改。"
                      : "供货快照已超过 15 分钟。") +
                  "请重新筛选，以下为历史记录。"
                : r.explanation}
            </span>
            <small>
              {day(r.generated)} · {r.inputs.quantity} 件 · 已核对{" "}
              {r.candidates.length}/{r.considered} 款 · 已排除{" "}
              {r.excluded.length} 款
            </small>
            {!old && r.follow.length > 0 && (
              <span className="screenNext">下一项 · {r.follow[0]}</span>
            )}
          </div>
          {r.warnings.map((w) => (
            <small className="caution" key={w}>
              {w}
            </small>
          ))}
          <div className="screenGrid">
            {r.candidates.map((c) => {
              const p = c.item;
              return (
                <article
                  key={p.code}
                  className={old ? "historic" : c === pick ? "firstPick" : ""}
                >
                  <div className="partToolbar">
                    <b>{p.model}</b>
                    <span data-screen={old ? "" : c.status}>
                      {old
                        ? "历史"
                        : c === pick
                          ? "优先核对"
                          : c.status === "rejected"
                            ? "不符合"
                            : c.status === "review"
                              ? "待核对"
                              : "可比较"}
                    </span>
                  </div>
                  <small>
                    {[p.brand, p.package].filter(Boolean).join(" · ")}
                  </small>
                  <div className="screenSpecs">
                    {c.checks
                      .filter(
                        (x, i) =>
                          x.original &&
                          c.checks.findIndex((other) => other.key === x.key) ===
                            i,
                      )
                      .slice(0, 5)
                      .map((x) => (
                        <span key={x.key}>
                          {x.name
                            .replace("程序存储容量", "Flash")
                            .replace("CPU最大主频", "主频")
                            .replace("I/O数量", "I/O")
                            .replace("电机驱动电压(Vm)", "电机电压")
                            .replace("H桥数量", "H 桥")}{" "}
                          {x.original}
                        </span>
                      ))}
                  </div>
                  <div className="screenCost">
                    <span>
                      {c.stale ? "供货待更新" : p.stock || "库存未知"} ·{" "}
                      {p.moq
                        ? p.moq + " " + (p.unit || "件") + "起订"
                        : "起订量未知"}
                    </span>
                    <b>
                      {c.total === null
                        ? "本档缺价"
                        : money(c.total / r.inputs.quantity) +
                          " × " +
                          r.inputs.quantity +
                          " = " +
                          money(c.total)}
                    </b>
                  </div>
                  {c.preference && <small>{c.preference}</small>}
                  {c.blockers.length > 0 && (
                    <p data-screen="rejected">{c.blockers.join(" · ")}</p>
                  )}
                  {c.pending.length > 0 && (
                    <p data-screen="review">{c.pending.join(" · ")}</p>
                  )}
                  <CheckList candidate={c} />
                  <div className="partToolbar">
                    {p.url ? (
                      <a href={p.url} target="_blank" rel="noopener noreferrer">
                        立创 {p.code} <ExternalLink />
                      </a>
                    ) : (
                      <span>{p.code}</span>
                    )}
                    <button
                      className="link"
                      disabled={disabled}
                      onClick={() => open(p.code)}
                    >
                      查看与选用
                      <ArrowRight />
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
          <details className="screenNotes">
            <summary>
              待复核与查询记录 <ChevronDown />
            </summary>
            <ul>
              {r.follow.map((s, i) => (
                <li key={i}>{s}</li>
              ))}
            </ul>
            <p>
              先筛查型号、硬性条件、人工冲突和供货，再按原厂查证项数、同档总价排序。未核对的封装适配、库存数量和引脚分配不计入结论。
            </p>
            {r.trace.map((t, i) => (
              <small key={i}>
                {traceLabel[t.action]} · {t.query}　
                {t.failed
                  ? "未取得"
                  : t.stale
                    ? "旧快照"
                    : t.cached
                      ? "缓存"
                      : "已查询"}
              </small>
            ))}
          </details>
          <small>{r.notice}</small>
        </div>
      )}
    </section>
  );
}
