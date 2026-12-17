import { ChevronDown } from "lucide-react";
import { useState } from "react";
import {
  Lightbulb,
  ArrowRight,
  Check,
  CircleHelp,
} from "lucide-react";
import type { Decision, Detail, Mode, Question } from "./api";
import { canDelegate, visibleChoice, selection, type Selection, type Inputs } from "./questionFlow";
import { answerProgress } from "./reviewFlow";
import { canGenerate, discussionPrompt, preliminaryState, progress } from "./planning";

export const modes = {
  beginner: "新手引导",
  standard: "标准模式",
  expert: "专业模式",
};
type Decide = (q: Question, action: Decision) => void;

function label(q: Question, value: string) {
  const option = q.options.find(([, v]) => v === value);
  if (option) return option[0];
  if (value.startsWith("[")) {
    try {
      return JSON.parse(value).join("、");
    } catch {}
  }
  return value.replace(/^other[:：]/, "");
}
function serialize(q: Question, text: string) {
  const v = text.trim();
  if (!v) return "";
  if (q.field === "host_os_families" || q.field === "uart_signals") {
    if (v === "不限系统" || v === "no_constraint") return "no_constraint";
    if (!v.startsWith("["))
      return JSON.stringify(
        v
          .split(/[、，,；;]+/)
          .map((s) => s.trim())
          .filter(Boolean),
      );
  }
  if (
    (q.field === "usage_environment" || q.field === "usb_connector") &&
    !/^other[:：]/.test(v) &&
    !q.options.some(([, x]) => x === v)
  )
    return "other:" + v;
  return q.options.find(([name]) => name === v)?.[1] || v;
}
const units: Record<string, Record<string, number>> = {
  V: { V: 1, mV: 0.001 },
  mA: { mA: 1, A: 1000 },
  bps: { bps: 1, kbps: 1000, Mbps: 1000000 },
  mm: { mm: 1, cm: 10 },
};
function Numeric({
  q,
  value,
  change,
}: {
  q: Question;
  value: string;
  change: (s: string) => void;
}) {
  const base = q.unit || "";
  const options = units[base] || { [base]: 1 };
  const [unit, set] = useState(base);
  const [raw, setRaw] = useState(value.split(" ")[0]);
  function update(input: string, u: string) {
    setRaw(input);
    const v = input.trim();
    const match = v.match(/^([+-]?(?:\d+\.?\d*|\.\d+))\s*(\S*)$/);
    if (!match || (match[2] && !Object.hasOwn(options, match[2])))
      return change(v);
    const scale = options[match[2] || u];
    const [a, b = ""] = match[1].replace(/^[+-]/, "").split(".");
    const digits = (a || "0") + b;
    const pos = (a || "0").length + Math.round(Math.log10(scale));
    const result =
      pos < 1
        ? "0." + "0".repeat(-pos) + digits
        : pos >= digits.length
          ? digits.padEnd(pos, "0")
          : digits.slice(0, pos) + "." + digits.slice(pos);
    const normalized = result.includes(".")
      ? result.replace(/0+$/, "").replace(/\.$/, "")
      : result;
    change(((v.startsWith("-") ? "-" : "") + normalized + " " + base).trim());
  }
  return (
    <div className="inline">
      <input
        aria-label={q.title || q.prompt}
        maxLength={256}
        inputMode="decimal"
        value={raw}
        placeholder="输入数值"
        onChange={(e) => update(e.target.value, unit)}
      />
      {Object.keys(options).length > 1 ? (
        <select
          aria-label="单位"
          value={unit}
          onChange={(e) => {
            set(e.target.value);
            update(raw, e.target.value);
          }}
        >
          {Object.keys(options).map((u) => (
            <option key={u}>{u}</option>
          ))}
        </select>
      ) : (
        base
      )}
      {value && unit !== base && <small>保存为 {value}</small>}
    </div>
  );
}
function Field({
  q,
  number,
  value,
  change,
  mode,
  adopt,
  decide,
  ask,
}: {
  q: Question;
  number?: number;
  value: string;
  change: (v: string, recommended?: boolean) => void;
  mode: Mode;
  adopt: () => void;
  decide: Decide;
  ask: (v: string) => void;
}) {
  const [custom, setCustom] = useState(
    !q.options.length || (!!value && !q.options.some(([, v]) => value === v)),
  );
  const [help, setHelp] = useState(false);
  const [raw, setRaw] = useState(label(q, value));
  const numeric = ["integer", "decimal", "number"].includes(q.kind || "");
  const multi = q.field === "host_os_families";
  const choice = visibleChoice(q);
  const selected =
    multi && value.startsWith("[")
      ? (() => {
          try {
            const x = JSON.parse(value);
            return Array.isArray(x) ? x : [];
          } catch {
            return [];
          }
        })()
      : [];
  function choose(v: string) {
    if (multi && v.startsWith("[")) {
      const name = JSON.parse(v)[0];
      const list = selected.includes(name)
        ? selected.filter((x) => x !== name)
        : [...selected, name];
      v = list.length ? JSON.stringify(list) : "";
    } else if (v === value) v = "";
    setCustom(false);
    setRaw(label(q, v));
    change(v, v === choice);
  }
  return (
    <div className="question" id={"question-" + q.id} tabIndex={-1}>
      <div className="qline">
        {number && <i>{number}</i>}
        <b>{q.prompt}</b>
        <small>
          {q.required ? "需核实" : q.role === "fact" ? "已有条件" : q.category}
        </small>
      </div>
      {mode === "expert" && (
        <small>
          {q.raw !== q.prompt ? q.raw : ""} {q.field} {q.unit}
        </small>
      )}
      {(mode === "beginner" || help || q.candidate || q.choice) && q.advice && (
        <div className="advice">
          <Lightbulb />
          {q.advice}
        </div>
      )}
      <div className="choices">
        {q.options.map(([name, v]) => {
          const on =
            v === value ||
            (multi && v.startsWith("[") && selected.includes(JSON.parse(v)[0]));
          return (
            <button
              key={v}
              aria-pressed={on}
              className={on ? "picked" : v === choice ? "recommended" : ""}
              onClick={() => choose(v)}
            >
              {on && <Check />}
              {name}
              {choice === v && <small>{on ? "已选建议" : "推荐"}</small>}
            </button>
          );
        })}
        {q.assumption ? (
          <button onClick={adopt}>核对假设与风险</button>
        ) : (
          !!q.options.length && (
            <button
              onClick={() => {
                setCustom(!custom);
                setRaw(label(q, value));
              }}
            >
              手动填写
            </button>
          )
        )}
      </div>
      {!q.assumption &&
        custom &&
        (numeric ? (
          <Numeric q={q} value={value} change={change} />
        ) : (
          <div className="inline">
            <input
              maxLength={8000}
              aria-label={q.title || q.prompt}
              placeholder={
                multi || q.field === "uart_signals"
                  ? "可用逗号分开多项"
                  : "也可以用自己的话说明"
              }
              value={raw}
              onChange={(e) => {
                setRaw(e.target.value);
                change(serialize(q, e.target.value));
              }}
            />
          </div>
        ))}
      <div className="assist">
        {!q.assumption && (
          <button onClick={() => setHelp(!help)}>
            {help ? "收起帮助" : "我不确定"}
          </button>
        )}
        {canDelegate(q) && (
          <button
            disabled={!!value.trim()}
            onClick={() => decide(q, "delegate")}
          >
            交给 AI 推荐
          </button>
        )}
        {!q.assumption && q.canDefer && (
          <button
            disabled={!!value.trim()}
            onClick={() => decide(q, "defer")}
          >
            暂时待定
          </button>
        )}
        {value && (
          <button
            onClick={() => {
              change("");
              setRaw("");
              setCustom(!q.options.length);
            }}
          >
            清除选择
          </button>
        )}
      </div>
      {help && (
        <div className="hint">
          可以先留空，或咨询各个选择的区别。咨询不会替你填写答案。
          <button
            className="link"
            onClick={() =>
              ask(
                "请用通俗的话解释为什么需要知道「" +
                  q.prompt +
                  "」，帮我选择，说明依据和需要查证的地方。",
              )
            }
          >
            只咨询，帮我比较 <ArrowRight />
          </button>
        </div>
      )}
    </div>
  );
}

function FollowUps({
  d, decide,
}: {
  d: Detail;
  decide: Decide;
}) {
  const later = d.laterQuestions || [];
  const { record, discussion, design, checks } = progress(d);
  const open = d.planning?.open || [];
  const delegated = later.filter((q) => q.decision === "delegate").length;
  return (
    <div className="followUps">
      {!!later.length && (
        <details>
          <summary>
            暂时待定 {later.length - delegated} 项 · 随方案推荐 {delegated} 项
          </summary>
          {later.map((q) => (
            <div className="question qline" key={q.id}>
              <span>{q.prompt}</span>
              <small>{q.decision === "delegate" ? "随方案推荐" : "暂时待定"}</small>
              <button className="link" onClick={() => decide(q, "resume")}>
                恢复填写
              </button>
            </div>
          ))}
        </details>
      )}
      {(!d.planning?.ready || !!open.length) && <details>
        <summary>{discussion.replace("可讨论初步方案","可生成系统方案")} · {open.length} 项未决条件与假设</summary>
        <p>{record} · {design}</p>
        {!!open.length && <ul>{open.map((item, i) => <li key={i}>{item}</li>)}</ul>}
      </details>}
      {!!checks.length && (
        <details>
          <summary>后续工程核对 · {checks.length} 项</summary>
          <ul>{checks.map((check, i) => <li key={i}>{check}</li>)}</ul>
        </details>
      )}
    </div>
  );
}

export function Batch({
  d, visible, mode, answer, decide, disabled, inputs, update, save, advance, ask, service, cost,
}: {
  d: Detail;
  visible: Question[];
  mode: Mode;
  answer: (q: Question, text: string) => void;
  decide: Decide;
  disabled: boolean;
  inputs: Inputs;
  update: (v: Inputs) => void;
  save: (q: Question[]) => void;
  advance: (data: Selection) => void;
  ask: (s: string) => void;
  service: string;
  cost: string;
}) {
  const { answers } = inputs;
  const selected = visible.filter((q) => !q.assumption && !q.decision && answers[q.id]?.trim());
  const manual = selection(visible, inputs, false);
  const suggested = selection(visible, inputs, true);
  const recommended = suggested.answers.length - manual.answers.length;
  const delegations = suggested.delegates.length;
  const extras = recommended + delegations;
  const skipped = visible.length - extras - selected.length;
  const pending = answerProgress(d.answerStates).remaining;
  const ready = progress(d).discuss;
  const plan = preliminaryState(d);
  const canContinue = !!(canGenerate(d) || selected.length || pending);
  const generate = !selected.length && !pending;
  if (plan && !visible.length && !d.laterQuestions?.length && !canContinue) return null;
  const done = plan?.status==="ready";
  const primary = done ? [] : visible.filter(q=>!q.optionalFact);
  const supplementary = done ? [...visible.filter(q=>!q.optionalFact),...visible.filter(q=>q.optionalFact)] : visible.filter(q=>q.optionalFact);
  const fields = (list:Question[])=>list.map((q,i)=>(
        <Field
          q={q}
          mode={mode}
          key={q.id + q.digest}
          number={i+1+(list===supplementary?primary.length:0)}
          value={answers[q.id] || ""}
          change={(v, recommended) => {
            const recommendations = (inputs.recommendations || []).filter((id) => id !== q.id);
            if (recommended) recommendations.push(q.id);
            update({ answers: { ...answers, [q.id]: v }, recommendations });
          }}
          ask={ask}
          adopt={() => answer(q, "接受该假设")}
          decide={decide}
        />
      ));
  return (
    <fieldset className={"batch guided"+(done?" afterPlan":"")} disabled={disabled}>
      {!!primary.length && (
        <header>
          <CircleHelp />
          {ready?"影响系统方案的选择":"请先核对关键条件"} · {primary.length}
          <small>
            {d.questions.length > visible.length
              ? "另有 " + (d.questions.length - visible.length) + " 项，本次不提交"
              : "可自填，也可暂时留空"}
          </small>
        </header>
      )}
      {fields(primary)}
      {!!(supplementary.length || (done && d.laterQuestions?.length)) && (
        <details className="optionalGroup">
          <summary>{done?"补充与调整":"已有设备与指定条件"} · {supplementary.length+(done?d.laterQuestions?.length||0:0)} 项 <ChevronDown/></summary>
          <p>{done?"可在核实后补充。修改需求会更新系统方案。":"有指定型号或已购实物时可填写。留空会列入后续核对。"}</p>
          {fields(supplementary)}
          {done && !!d.laterQuestions?.length && <FollowUps d={d} decide={decide}/>}
        </details>
      )}
      {!done && <FollowUps d={d} decide={decide} />}
      {(canContinue || (!!extras && !done) || !plan) && <footer className="advance">
        {!ready && plan?.status !== "blocked" && !!d.planning?.reasons.length && (
          <div className="advanceReason">{d.planning.reasons.join(" ")}</div>
        )}
        {!!extras && (
          <p>
            全部按推荐将
            {[
              recommended && "采用上方 " + recommended + " 项具体建议",
              delegations && "把 " + delegations + " 项交给 AI 随方案推荐",
            ].filter(Boolean).join("，")}
            。{selected.length > 0 && "保留你的填写。"}{skipped > 0 && "其余 " + skipped + " 项保留待核对。"}
          </p>
        )}
        <div className="advanceButtons">
          {!!selected.length && (
            <button className="link" onClick={() => save(selected)}>
              仅保存草稿
            </button>
          )}
          {ready && (
            <button className="link" onClick={() => ask(discussionPrompt(d))}>
              只咨询
            </button>
          )}
          {!!extras && (
            <button
              className={selected.length ? "outline" : "primary"}
              onClick={() => advance(suggested)}
            >
              全部按推荐继续 <ArrowRight />
            </button>
          )}
          {canContinue && (
            <button
              className={extras && !selected.length ? "outline" : "primary"}
              disabled={!canContinue}
              onClick={() => advance(manual)}
            >
              {generate ? "生成系统方案" : selected.length ? "保存选择并继续" : "整理回答并继续"}
              <ArrowRight />
            </button>
          )}
        </div>
        {(canContinue || !!extras) && <small>
          继续时按需调用 {service} 整理回答、生成系统方案，{cost}。
          不会确认需求或发送输入框中的文字。{selected.length > 0 && "仅保存草稿不调用模型。"}
        </small>}
      </footer>}
    </fieldset>
  );
}
