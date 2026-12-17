import { useState } from "react";
import {
  BookOpenCheck,
  Calculator,
  CornerDownRight,
  ArrowRight,
  CircleCheck,
  AlertCircle,
} from "lucide-react";
import { recipes, calculation, type Kind } from "./designMath";
import "./designLab.css";

export type Paper = {
  key: string;
  title: string;
  page: number;
  url: string;
  checked?: boolean;
  time?: string;
  sha256?: string;
  result?: string;
};
export type Rules = {
  checked: string[];
  findings: {
    text: string;
    ref: string;
    net: string;
    action: string;
    severity: string;
  }[];
  missingPulls: string[];
  conflicts: number;
};
export type Computed = {
  title: string;
  kind: string;
  formula: string;
  detail: string;
  limit: string;
  codes: string[];
  key: string;
};
export type Quality = { wires: number; direct: number; warnings: string[] };
export function DesignLab({
  visible,
  docs,
  rules,
  onVerify,
  onPreview,
  blocked,
  editable,
  custom,
  calculations,
  nets,
  onLocate,
  pages,
}: {
  visible: boolean;
  docs: Paper[];
  rules?: Rules;
  onVerify: () => void;
  onPreview: (q: string) => void;
  blocked: boolean;
  editable: boolean;
  custom: boolean;
  calculations: Computed[];
  nets: string[];
  onLocate: (n: string, ref: string) => void;
  pages: { title: string; quality?: Quality }[];
}) {
  const [which, select] = useState<Kind>(
    nets.some((n) => n.endsWith("_SCL"))
      ? "pull"
      : nets.includes("ADC1")
        ? "rc"
        : "light",
  );
  const [values, set] = useState<Record<string, string>>({});
  const [confirmed, allow] = useState(false);
  if (!visible) return null;
  const fields = recipes[which].slice(1);
  const inputs = fields.map((label, i) => values[which + i] ?? "");
  const { message, formula, warn } = calculation(which, inputs);
  const hasInputs = nets.some((n) => /^ADC\d+$/.test(n));
  const pull = nets.some((n) => n.endsWith("_SCL"));
  const canApply =
    editable &&
    (custom
      ? which === "pull" && !!rules?.missingPulls.length
      : which === "light" ||
        (which === "pull" && pull) ||
        ((which === "rc" || which === "sense") && hasInputs));
  const cached = docs.filter((x) => x.checked).length;
  const verified = docs.some((x) => x.time);
  return (
    <div className="dlab">
      <section className="labHero">
        <div className="scRow">
          <Calculator size={18} />
          <h3>外围参数试算</h3>
          <small>本地计算 · 不消耗模型额度</small>
        </div>
        <div className="labOptions">
          {(Object.keys(recipes) as Kind[]).map((k) => (
            <button
              key={k}
              aria-pressed={which === k}
              onClick={() => {
                select(k);
                allow(false);
              }}
            >
              {recipes[k][0]}
            </button>
          ))}
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (canApply && formula && !warn && confirmed && !blocked) {
              allow(false);
              onPreview(["试算", which, ...inputs].join("/"));
            }
          }}
        >
          <div className="labFields">
            {fields.map((label, i) => (
              <label key={label}>
                {label}
                <input
                  maxLength={14}
                  placeholder="待填写"
                  inputMode="decimal"
                  autoComplete="off"
                  value={inputs[i]}
                  onChange={(e) => {
                    set({ ...values, [which + i]: e.target.value });
                    allow(false);
                  }}
                />
              </label>
            ))}
          </div>
          <div
            className={"labResult " + (warn ? "labBad" : "")}
            aria-live="polite"
          >
            <strong>{message}</strong>
            {formula && <p>{formula}</p>}
          </div>
          {canApply ? (
            <>
              <label className="labConsent">
                <input
                  type="checkbox"
                  checked={confirmed}
                  onChange={(e) => allow(e.target.checked)}
                />
                {which === "pull"
                  ? "按 3.3 V、无板外上拉试配，并逐路复核"
                  : "用这些输入条件预览整组改动"}
              </label>
              <button
                className="scPrimary"
                type="submit"
                disabled={blocked || !confirmed || warn || !formula}
              >
                计算并比较改动 <ArrowRight />
              </button>
            </>
          ) : (
            <small>仅供核算。当前项目或计算类型不支持直接生成这组器件。</small>
          )}
        </form>
      </section>
      {!!calculations.length && (
        <section>
          <h3>本版已采用的计算条件</h3>
          {calculations.map((x) => (
            <article key={x.key}>
              <strong>{x.title}</strong>
              <p>{x.detail}</p>
              <small>
                {x.formula} · {x.codes.join(" / ")}
                <br />
                {x.limit}
              </small>
            </article>
          ))}
        </section>
      )}
      <section className="labProof">
        <div className="scRow">
          <BookOpenCheck size={18} />
          <h3>原厂依据</h3>
          {docs.length > 0 && (
            <button disabled={blocked} onClick={onVerify}>
              {verified ? "重新核对原文" : "核对手册原文"}
            </button>
          )}
        </div>
        <p>
          {!docs.length
            ? "当前电路没有可自动核对的参考页，请在绘图准备中补充依据。"
            : (verified
                ? "已匹配 " + cached + " / " + docs.length + " 页。"
                : "") +
              "点击后仅下载预设原厂文档，不上传工程。匹配结果限于所列页，仍需核对实物与工况。"}
        </p>
        {docs.map((x) => (
          <article key={x.key}>
            <div className="scRow">
              <a target="_blank" rel="noreferrer" href={x.url}>
                {x.title} · 第 {x.page} 页
              </a>
              <span className={x.checked ? "labGood" : ""}>
                {x.checked ? "原文匹配" : x.time ? "待复核" : "尚未查证"}
              </span>
            </div>
            {x.result && <p>{x.result}</p>}
            {x.sha256 && (
              <details>
                <summary>查询记录</summary>
                <small>
                  查询于 {new Date(x.time!).toLocaleString("zh-CN")}
                  <br /> SHA-256　{x.sha256}
                </small>
              </details>
            )}
          </article>
        ))}
      </section>
      {rules && (
        <section>
          <div className="scRow">
            <h3>电气规则</h3>
            <small>{rules.conflicts} 项冲突 · 仅覆盖下列检查</small>
          </div>
          <div className="labFlags">
            {rules.checked.map((label) => (
              <span key={label}>{label}</span>
            ))}
          </div>
          {rules.findings.map((x, i) => (
            <article key={i}>
              <strong>
                {x.severity} · {x.text}
              </strong>
              <p>{x.action}</p>
              {(x.net || x.ref) && (
                <button onClick={() => onLocate(x.net, x.ref)}>
                  <CornerDownRight size={14} />
                  定位 {x.ref} {x.net}
                </button>
              )}
            </article>
          ))}
        </section>
      )}
      <section>
        <h3>图纸几何检查</h3>
        <p>
          按引脚、器件区、导线路径及自定义文字边界估算，原生字体与位号仍需看图确认。
        </p>
        {pages.map(
          ({ title, quality: q }, i) =>
            q && (
              <article key={i}>
                <div className="scRow">
                  {q.warnings.length ? (
                    <AlertCircle size={16} />
                  ) : (
                    <CircleCheck size={16} />
                  )}
                  <strong>
                    P{i + 1}　{title}
                  </strong>
                  <small>
                    {q.wires} 条导线 · {q.warnings.length} 条提醒
                  </small>
                </div>
                {q.warnings.map((w) => (
                  <p key={w}>{w}</p>
                ))}
              </article>
            ),
        )}
      </section>
    </div>
  );
}
