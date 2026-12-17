import { useState } from "react";
import {
  Calculator,
  Check,
  ArrowRight,
  ChevronRight,
  Info,
  Trash2,
} from "lucide-react";
import { api, type Detail } from "./api";

type Values = Record<string, string>;
type Estimate = {
  kind: string;
  title: string;
  formula: string;
  values: Values;
  inputs: [string, string][];
  rows: [string, string][];
  verdict: string;
  note: string;
};
type Spec = {
  kind: string;
  title: string;
  note: string;
  formula: string;
  values: Values;
  auto: Estimate | null;
  fields: {
    key: string;
    title: string;
    unit: string;
    units: string[];
    optional: boolean;
    zero: boolean;
    integer: boolean;
  }[];
};
export type Library = { tools: Spec[]; saved: Estimate[]; hints: string[] };
function Results({ result }: { result: Estimate }) {
  return (
    <div className="estimateResult" role="status">
      <strong
        className={
          /不足|超温|超过|没有余量/.test(result.verdict) ? "red" : "good"
        }
      >
        {result.verdict}
      </strong>
      <dl>
        {result.rows.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      <small>{result.note}</small>
    </div>
  );
}
export function Engineering({
  initial,
  d,
  library,
  busy,
  save,
  ask,
}: {
  initial?: string;
  d: Detail;
  library: Library;
  busy: boolean;
  save: (payload: object) => void;
  ask: (s: string) => void;
}) {
  const { tools, saved, hints } = library;
  const [kind, choose] = useState(
    tools.find((t) => t.kind === initial)?.kind ?? tools[0].kind,
  );
  const [all, edit] = useState<Record<string, Values>>({});
  const [outputs, setOutputs] = useState<Record<string, Estimate | null>>({});
  const [notice, warn] = useState("");
  const [waiting, wait] = useState(false);
  const spec = tools.find((t) => t.kind === kind)!;
  const stored = saved.find((s) => s.kind === kind);
  const values = all[kind] ?? stored?.values ?? spec.values;
  const result = kind in outputs ? outputs[kind] : (stored ?? spec.auto);
  const packet = { revision: d.revisionId, stamp: d.stamp, kind, values };
  const running = busy || waiting;
  function change(v: Values) {
    edit({ ...all, [kind]: v });
    setOutputs({ ...outputs, [kind]: null });
    warn("");
  }
  async function compute() {
    wait(true);
    warn("");
    try {
      const data = await api<{ result: Estimate }>(
        "/" + d.id + "/estimate",
        packet,
      );
      setOutputs({ ...outputs, [kind]: data.result });
    } catch (e) {
      warn((e as Error).message);
    } finally {
      wait(false);
    }
  }
  return (
    <div className="estimates">
      <div className="estIntro">
        <Calculator />
        <div>
          <b>本机计算 · 不消耗模型额度</b>
          <small>
            试算与当前需求分开保存，不会更改需求、确认状态或验收结果。
          </small>
        </div>
      </div>
      {hints.map((h) => (
        <p className="estHint" key={h}>
          {h}
        </p>
      ))}
      <div className="estGrid">
        <nav>
          {tools.map((t) => (
            <button
              disabled={running}
              key={t.kind}
              aria-pressed={kind === t.kind}
              onClick={() => {
                choose(t.kind);
                warn("");
              }}
            >
              {t.title}
              {saved.some((s) => s.kind === t.kind) ? (
                <Check />
              ) : t.auto ? (
                <small>已推算</small>
              ) : (
                <ChevronRight />
              )}
            </button>
          ))}
        </nav>
        <section>
          <div className="estTitle">
            <b>{spec.title}</b>
            <button
              className="link"
              disabled={running}
              onClick={() => {
                change(spec.values);
                setOutputs({ ...outputs, [kind]: spec.auto });
              }}
            >
              重置为需求值
            </button>
          </div>
          <p className="estFormula">{spec.formula}</p>
          <div className="estInputs">
            {spec.fields.map((f) => {
              const raw = values[f.key] || "";
              const u = f.units.find((a) => raw.endsWith(" " + a)) || f.unit;
              const n = raw.endsWith(" " + u)
                ? raw.slice(0, -u.length - 1)
                : raw;
              const from = spec.values[f.key] && spec.values[f.key] === raw;
              return (
                <div key={kind + f.key}>
                  <label htmlFor={"field-" + f.key}>
                    {f.title}{" "}
                    {from ? (
                      <small>需求值</small>
                    ) : f.optional ? (
                      <small>选填</small>
                    ) : null}
                  </label>
                  <div className="estNumber">
                    <input
                      id={"field-" + f.key}
                      inputMode="decimal"
                      maxLength={25}
                      placeholder={
                        f.zero ? "可填 0" : f.integer ? "填写整数" : "填写数值"
                      }
                      value={n}
                      disabled={running}
                      onChange={(e) => {
                        const v = e.target.value;
                        const pasted = f.units.find(
                          (unit) =>
                            v.trim().endsWith(unit) &&
                            /^\d+(?:\.\d+)?$/.test(
                              v.trim().slice(0, -unit.length).trim(),
                            ),
                        );
                        change({
                          ...values,
                          [f.key]: pasted
                            ? v.trim().slice(0, -pasted.length).trim() +
                              " " +
                              pasted
                            : v + " " + u,
                        });
                      }}
                    />
                    {f.units.length === 1 ? (
                      <span>{u}</span>
                    ) : (
                      <select
                        aria-label={f.title + "单位"}
                        value={u}
                        disabled={running}
                        onChange={(e) =>
                          change({
                            ...values,
                            [f.key]: n + " " + e.target.value,
                          })
                        }
                      >
                        {f.units.map((unit) => (
                          <option key={unit}>{unit}</option>
                        ))}
                      </select>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
          {notice && (
            <p role="alert" className="red">
              {notice}
            </p>
          )}
          <div className="estButtons">
            <button className="primary" disabled={running} onClick={compute}>
              开始试算
              <ArrowRight />
            </button>
            {stored && (
              <button
                className="link"
                disabled={running}
                onClick={() => {
                  change(spec.values);
                  save({ ...packet, remove: true });
                }}
              >
                <Trash2 />
                移出本版报告
              </button>
            )}
          </div>
          {result ? (
            <>
              <Results result={result} />
              <div className="estButtons">
                <button
                  className="outline"
                  disabled={
                    running ||
                    JSON.stringify(stored?.values) ===
                      JSON.stringify(result.values)
                  }
                  onClick={() => save(packet)}
                >
                  {JSON.stringify(stored?.values) ===
                  JSON.stringify(result.values)
                    ? "已加入本版报告"
                    : stored
                      ? "更新本版试算"
                      : "加入本版报告"}
                </button>
                <button
                  className="link"
                  disabled={running}
                  onClick={() =>
                    ask(
                      "请解释这组" +
                        spec.title +
                        "试算，指出需要核实的假设，不要修改需求。\n输入条件为 " +
                        result.inputs.map((row) => row.join(" ")).join("，") +
                        "。\n估算结果为 " +
                        result.rows.map((row) => row.join(" ")).join("，") +
                        "。",
                    )
                  }
                >
                  请 Agent 解释
                </button>
              </div>
            </>
          ) : (
            <p className="estNote">
              <Info />
              {spec.note}
            </p>
          )}
        </section>
      </div>
      <small>
        从当前需求自动推算的结果会随报告导出。每类额外试算仅展示本版最后一次保存的内容。切换版本不会沿用。
      </small>
    </div>
  );
}
