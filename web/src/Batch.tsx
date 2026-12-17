import { useEffect, useRef, useState } from "react";
import { Sparkles, Pause, Play, ChevronDown, ArrowRight } from "lucide-react";
import { api, type Detail } from "./api";
import { type Snapshot } from "./system";
import { Strategy, type Screening, outdated } from "./Selection";
import "./board.css";

type Props = {
  d: Detail;
  plan: Snapshot;
  disabled: boolean;
  home: boolean;
  open: (id: string) => void;
  busy: (v: boolean) => void;
  onUpdate: (previous: string, stamp: string, reports: Screening[]) => void;
};
export function Batch({
  d,
  plan,
  disabled,
  home,
  open,
  busy,
  onUpdate,
}: Props) {
  const modules = plan.handoff!.modules;
  const previous = d.selections?.at(-1)?.inputs;
  const [quantity, setQuantity] = useState(String(previous?.quantity ?? 1)),
    [strategy, setStrategy] = useState(previous?.strategy || "balanced");
  const [settings, setSettings] = useState(() =>
    modules.map((m) => {
      const first = d.selections?.find((r) => r.module === m.id);
      return {
        id: m.id,
        name: m.name,
        enabled: true,
        edited: false,
        keyword: first?.inputs.keyword || "",
        location:
          first?.location ||
          (/电池组|电池包|电机与编码器|外接模块/.test(m.name)
            ? "external"
            : "onboard"),
      };
    }),
  );
  const [running, setRunning] = useState(false),
    [paused, setPaused] = useState(false);
  const [results, setResults] = useState<Record<string, string>>({}),
    [active, setActive] = useState(""),
    [step, setStep] = useState("");
  const halt = useRef(false),
    alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      halt.current = true;
    };
  }, []);
  useEffect(() => {
    if (!running) return;
    const t = setInterval(
      () =>
        api<{ progress: string }>("/" + d.id + "/selection")
          .then((x) => {
            if (alive.current) setStep(x.progress);
          })
          .catch(() => {}),
      1000,
    );
    return () => clearInterval(t);
  }, [running, d.id]);
  useEffect(() => {
    if (!home || running) return;
    setSettings((list) =>
      list.map((m) => {
        const r = d.selections?.find(
          (x) => x.module === m.id && x.location === m.location,
        );
        return m.edited || !r ? m : { ...m, keyword: r.inputs.keyword };
      }),
    );
  }, [d.selections, home, running]);
  const selected = settings.filter((m) => m.enabled);
  const valid =
    +quantity >= 1 &&
    +quantity <= 1000000 &&
    Number.isSafeInteger(+quantity) &&
    selected.length > 0;
  function update(i: number, patch: Partial<(typeof settings)[number]>) {
    setSettings(
      settings.map((m, n) => (i === n ? { ...m, ...patch, edited: true } : m)),
    );
    setResults({});
  }
  async function start() {
    if (!valid || running) return;
    let stamp = d.stamp;
    const done: Record<string, string> = {};
    setResults({});
    setRunning(true);
    busy(true);
    halt.current = false;
    setPaused(false);
    try {
      for (const m of selected) {
        if (halt.current || !alive.current) break;
        const prior = d.selections?.find(
          (r) => r.module === m.id && r.location === m.location,
        );
        const keyword = m.keyword.trim();
        if (
          prior &&
          !outdated(prior) &&
          prior.candidates.length &&
          !prior.candidates.some((c) => c.stale) &&
          prior.inputs.keyword === keyword &&
          prior.inputs.quantity === +quantity &&
          (prior.inputs.strategy || "balanced") === strategy
        ) {
          done[m.id] = "沿用有效结果";
        } else {
          setActive(m.name);
          setStep("核对本版条件");
          try {
            const reply = await api<{ stamp: string; reports: Screening[] }>(
              "/" + d.id + "/selection",
              {
                ...prior?.inputs,
                version: plan.version,
                module: m.id,
                location: m.location,
                quantity: +quantity,
                keyword,
                strategy,
                stamp,
                refresh: !!prior,
              },
            );
            if (!alive.current) break;
            onUpdate(stamp, reply.stamp, reply.reports);
            stamp = reply.stamp;
            const r = reply.reports.find(
              (x) => x.module === m.id && x.location === m.location,
            )!;
            done[m.id] = r.recommendation
              ? "优先核对 " + r.recommendation
              : r.candidates.length
                ? r.candidates.length + " 款 · 待核对"
                : "未找到候选 · 修改检索词";
          } catch (e) {
            const msg = e instanceof Error ? e.message : "查询失败";
            done[m.id] = msg;
            if (
              /项目.*变化|请刷新|未配置|先确认当前|正在筛选|等待本轮/.test(msg)
            ) {
              setResults({ ...done });
              break;
            }
          }
        }
        setResults({ ...done });
      }
    } finally {
      if (alive.current) {
        setActive("");
        setStep("");
        setRunning(false);
        busy(false);
        setPaused(halt.current);
      }
    }
  }
  const count = Object.keys(results).length;
  const reset = () => {
    setResults({});
    setPaused(false);
  };
  return (
    <section
      className={"boardUI batchBox" + (home ? "" : " batchMini")}
      hidden={!home && !running && !paused}
    >
      <div className="boardFlex">
        <b>
          <Sparkles />
          全模块预选
        </b>
        {home && (
          <>
            <label>
              每款查询量{" "}
              <input
                aria-label="每款查询量"
                disabled={running}
                type="number"
                min={1}
                value={quantity}
                onChange={(e) => {
                  setQuantity(e.target.value);
                  reset();
                }}
              />
            </label>
            <Strategy
              value={strategy}
              disabled={running}
              onChange={(v) => {
                setStrategy(v);
                reset();
              }}
            />
          </>
        )}
        {running ? (
          <button
            className="outline"
            disabled={paused}
            onClick={() => {
              halt.current = true;
              setPaused(true);
            }}
          >
            <Pause />
            {paused ? "本模块后暂停" : "暂停"}
          </button>
        ) : (
          <button
            className="primary"
            disabled={disabled || !valid}
            onClick={start}
          >
            <Play />
            {paused
              ? "继续预选"
              : count
                ? "补查未完成项"
                : "一键预选 " + selected.length + " 个模块"}
          </button>
        )}
      </div>
      {(running || count > 0) && (
        <div className="batchProgress" role="status">
          <progress max={selected.length || 1} value={count} />
          {count}/{selected.length}　
          {running
            ? active + " · " + step
            : paused
              ? "已暂停，已完成项已保存"
              : count === selected.length
                ? "本轮结束，查看各模块结果"
                : "本轮中断，请展开查看"}
        </div>
      )}
      {home && (
        <>
          <small>
            使用立创商城与原厂资料。保留各模块已保存的筛选条件，跳过仍有效的同条件结果。查询按模块保存，不自动选用。
          </small>
          <details open={running || !!count}>
            <summary>
              查询范围与结果 <ChevronDown />
            </summary>
            {settings.map((m, i) => (
              <div key={m.id} className="batchLine">
                <label>
                  <input
                    type="checkbox"
                    disabled={running}
                    checked={m.enabled}
                    onChange={() => update(i, { enabled: !m.enabled })}
                  />
                  {m.name}
                </label>
                <select
                  aria-label={m.name + "位置"}
                  disabled={running}
                  value={m.location}
                  onChange={(e) =>
                    update(i, {
                      location: e.target.value as "onboard" | "external",
                    })
                  }
                >
                  <option value="onboard">板载</option>
                  <option value="external">板外</option>
                </select>
                <input
                  aria-label={m.name + "检索词"}
                  value={m.keyword}
                  disabled={running}
                  maxLength={40}
                  placeholder="自动识别"
                  onChange={(e) => update(i, { keyword: e.target.value })}
                />
                <button className="link" onClick={() => open(m.id)}>
                  {results[m.id] || (m.name === active ? "查证中" : "查看模块")}
                  <ArrowRight />
                </button>
              </div>
            ))}
          </details>
        </>
      )}
    </section>
  );
}
