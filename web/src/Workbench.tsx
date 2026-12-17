import { useState, useEffect, useRef } from "react";
import {
  Calculator,
  AlertTriangle,
  ArrowRight,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Circle,
  CircleHelp,
  ClipboardCheck,
  Clock3,
  FileText,
  PanelRightClose,
  X,
  Pencil,
} from "lucide-react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { AnswerState, Detail, Mode } from "./api";
import { answerLabels, answerProgress } from "./reviewFlow";
import { preliminaryState, progress } from "./planning";
import { versionTitle } from "./Versions";

export function Modal({
  title,
  close,
  children,
  wide = false,
}: {
  title: string;
  close: () => void;
  children: React.ReactNode;
  wide?: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = dialog.current!;
    d.showModal();
    return () => d.close();
  }, []);
  return (
    <dialog
      ref={dialog}
      className={wide ? "wide" : ""}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
      onClick={(e) => {
        if (e.target === dialog.current) close();
      }}
    >
      <div className="sheet">
        <div className="modalTitle">
          <h3>{title}</h3>
          <button className="icon" aria-label="关闭" onClick={close}>
            <X />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  );
}
function Reply({ text, plan = false }: { text: string; plan?: boolean }) {
  const body = (
    <Markdown
      remarkPlugins={[remarkGfm]}
      skipHtml
      components={{
        img: () => null,
        a: ({ href, children }) =>
          !plan && href?.startsWith("https://") ? (
            <a href={href} target="_blank" rel="noreferrer">
              {children}
            </a>
          ) : (
            <span>{children}</span>
          ),
      }}
    >
      {text}
    </Markdown>
  );
  if (plan || (!text.includes("answer-question") && !/([a-f0-9]{32})/.test(text)))
    return body;
  return (
    <details className="legacy">
      <summary>
        查看原始回复与版本信息 <ChevronDown />
      </summary>
      {body}
    </details>
  );
}

export function Preliminary({
  d, busy, service, retry, edit, pause,
}: {
  d: Detail;
  busy: boolean;
  service: string;
  retry: () => void;
  edit: () => void;
  pause: () => void;
}) {
  const plan = preliminaryState(d);
  if (!plan) return null;
  const ready = plan.status === "ready";
  const stale = plan.status === "outdated";
  const reasons = plan.status === "blocked"
    ? d.planning?.reasons.filter((reason) => !plan.message.includes(reason)) || [] : [];
  return (
    <section className={"preliminary " + plan.status} id="preliminary" aria-label="系统方案">
      <details open={!stale} key={d.preliminary?.revision + plan.status}>
        <summary>
          <b>系统方案</b><span>{plan.label}</span><ChevronDown />
        </summary>
        {plan.message && <p>{plan.message}</p>}
        {!!reasons.length && <ul>{reasons.map((reason, i) => <li key={i}>{reason}</li>)}</ul>}
        {plan.text && <div className="body"><Reply text={plan.text} plan /></div>}
        <footer>
          {ready && (
            <>
              <small>供比较和修改，尚未确认方案或完成实物验证。</small>
              <button className="outline" disabled={busy} onClick={edit}>
                <Pencil /> 输入修改要求
              </button>
            </>
          )}
          {(plan.retry || ready) && (
            <>
              <small>将用 {service} 重新生成，消耗订阅额度或按 API 用量计费。仅使用已保存内容。</small>
              <button className="outline" disabled={busy} onClick={retry}>重新生成系统方案</button>
            </>
          )}
          {plan.status === "running" && (
            <button className="outline" onClick={pause}>暂停生成</button>
          )}
          {plan.status === "blocked" && (
            <button className="link" disabled={busy} onClick={edit}>补充需求 <ArrowRight /></button>
          )}
        </footer>
      </details>
    </section>
  );
}
export function Bubbles({ d }: { d: Detail }) {
  return (
    <>
      {d.messages.map((m, i) => (
        <div key={i} className={"bubble " + (m.user ? "user" : "bot")}>
          {!m.user && (
            <div className="agentName">
              <img src="/chip.svg" />
              硬件 Agent{" "}
              {d.confirmed && i === d.messages.length - 1 && !m.question && (
                <small>历史回复 · 当前记录已确认</small>
              )}
              <time>
                {new Date(m.time).toLocaleTimeString("zh-CN", {
                  hour: "2-digit",
                  minute: "2-digit",
                })}
              </time>
            </div>
          )}
          {m.steps.length > 0 && (
            <details className="tools">
              <summary>
                完成 {m.steps.length} 次工具调用 <ChevronDown />
              </summary>
              {m.steps.join("  →  ")}
            </details>
          )}
          <div className="body">
            {m.question && <small>{m.question}</small>}
            {m.user ? m.text : <Reply text={m.text} />}
            {m.fullText && <details className="legacy"><summary>查看含选型内容的原始回复 <ChevronDown/></summary><Reply text={m.fullText} /></details>}
          </div>
        </div>
      ))}
    </>
  );
}
function AnswerList({ rows }: { rows: AnswerState[] }) {
  return (
    <details className="answerList">
      <summary>
        {answerProgress(rows).summary}
        <ChevronDown />
      </summary>
      {rows.map((row) => (
        <div key={row.id}>
          <small className={row.status === "integrated" ? "good" : "warn"}>
            {answerLabels[row.status]}
          </small>
          <p>{row.prompt}</p>
          <b>{row.text}</b>
        </div>
      ))}
    </details>
  );
}

export function SavedAnswers({ d }: { d: Detail }) {
  const rows = d.answerStates || [];
  if (!answerProgress(rows).remaining) return null;
  return (
    <section className="savedAnswers" aria-label="已保存的补充回答">
      <AnswerList rows={rows} />
      <p>{d.pending || d.resumable
        ? "原话已保留，请恢复上次对话，无需重复提交。"
        : "继续时会一起整理这些回答。"}</p>
    </section>
  );
}

export function Stages({ d, stage, go }: { d: Detail; stage:number; go:(n:number)=>void }) {
  const plan = preliminaryState(d);
  const available = plan?.status==="ready" && !!d.preliminary?.architecture;
  return <nav className="stages" aria-label="硬件设计阶段">
    {["需求分析","系统方案","元器件选型","原理图","PCB","设计检查","生产交付"].map((name,i)=>{
      const enabled=i===0 || (i===1 && available) || ((i===2 || i===3) && available && !!d.preliminary?.handoff);
      const title=enabled?name:i===1?"需求明确后生成系统方案":i===2||i===3?"确认系统方案后开放":"尚未开放";
      return <button key={name} title={title} disabled={!enabled} aria-current={stage===i+1?"step":undefined}
        onClick={()=>go(i+1)}><i>{i+1}</i>{name}</button>;
    })}
  </nav>
}

function discussText(text: string) {
  return text.replace("可讨论初步方案","可生成系统方案").replace("初步方案尚未评估","等待需求分析");
}

function Notes({ name, rows }: { name: string; rows?: string[] }) {
  if (!rows?.length) return null;
  return (
    <details className="reviewNotes">
      <summary>{name} · {rows.length} 项 <ChevronDown /></summary>
      {rows.map((text, index) => <p key={index}>{text}</p>)}
    </details>
  );
}

export function ReviewPanel({
  d,
  close,
  go,
  mode,
  open,
  preview,
  edit,
  busy,
}: {
  d: Detail;
  close: () => void;
  go: (id: string) => void;
  mode: Mode;
  open: (x: "versions" | "report" | "engineering", kind?: string) => void;
  preview: () => void;
  edit: (s: string) => void;
  busy: boolean;
}) {
  const [tab, setTab] = useState(0);
  const required = d.questions.filter((q) => q.required);
  const answers = answerProgress(d.answerStates);
  const { record, discussion, design, checks } = progress(d);
  const plan = preliminaryState(d);
  const [panelWidth, setPanelWidth] = useState(() => Number(localStorage.panelWidth) || 340);
  function resizePanel(px: number) {
    const next = Math.max(300, Math.min(520, px));
    setPanelWidth(next);
    localStorage.panelWidth = String(next);
  }
  return (
    <aside className="review" style={{ "--panel-width": panelWidth + "px" } as React.CSSProperties}>
      <div
        className="resizePanel"
        role="separator"
        tabIndex={0}
        aria-label="调整工作台宽度"
        aria-orientation="vertical"
        aria-valuemin={300}
        aria-valuemax={520}
        aria-valuenow={panelWidth}
        onPointerDown={(event) => event.currentTarget.setPointerCapture(event.pointerId)}
        onPointerMove={(event) => {
          if (event.currentTarget.hasPointerCapture(event.pointerId))
            resizePanel(innerWidth - event.clientX);
        }}
        onKeyDown={(event) => {
          if (event.key === "ArrowLeft") resizePanel(panelWidth + 12);
          if (event.key === "ArrowRight") resizePanel(panelWidth - 12);
        }}
        onDoubleClick={() => resizePanel(340)}
      />
      <header>
        <b>项目工作台</b>
        {d.engineering && (
          <button
            className="link calcButton"
            disabled={busy}
            onClick={() => open("engineering")}
          >
            <Calculator /> 工程试算
          </button>
        )}
        <button className="icon" title="收起工作台" onClick={close}>
          <PanelRightClose />
        </button>
      </header>
      <div className="phase">
        <div>
          <span className="label">当前阶段</span>
          <button
            className="link"
            onClick={() => open("versions")}
            disabled={!d.revision}
          >
            <Clock3 /> {versionTitle(d)}
          </button>
        </div>
        <h3>
          需求分析 <span className="pill">{record}</span>
        </h3>
        <p>{d.goal || "描述你的项目，Agent 将在这里整理需求。"}</p>
        {!!answers.remaining && (
          <button className="link" onClick={() => setTab(1)}>
            补充回答 · {answers.summary}
          </button>
        )}
        <p className="road">{plan ? "系统方案 · " + (d.preliminary?.handoff ? "已确认" : plan.label) : discussText(discussion)} · {design}</p>
        {d.needsCriteria && !required.length && tab === 2 && (
          <button
            className="link"
            onClick={() =>
              edit(
                "请保留已有验收标准，为其余必须项补充检查方法、通过条件和证据要求。不更改参数，不确认版本，不标记为通过。",
              )
            }
          >
            帮我补齐验收标准 →
          </button>
        )}
      </div>
      <nav className="tabs">
        {[
          "需求 " + d.items.length,
          mode === "beginner" ? "问答" : "待处理 " + (d.questions.length + answers.remaining),
          "验收 " + d.criteria.length,
        ].map((s, i) => (
          <button
            key={i}
            className={tab === i ? "picked" : ""}
            onClick={() => setTab(i)}
          >
            {s}
          </button>
        ))}
      </nav>
      <div className="reviewList">
        {tab === 0 && (
          <>
            <Notes name="AI 建议，尚未采纳" rows={d.recommendations} />
            <Notes name="本版已采纳的建议" rows={d.adoptedRecommendations} />
            <Notes name="后续工程核对" rows={checks} />
            <Notes name="风险提示" rows={d.risks} />
          </>
        )}
        {tab === 0 &&
          d.engineering?.tools
            .filter((t) => t.auto)
            .map((t) => (
              <button
                className="quickEstimate"
                key={t.kind}
                disabled={busy}
                onClick={() => open("engineering", t.kind)}
              >
                <Calculator />
                <span>
                  {t.title} · {t.auto!.rows[0].join(" ")}
                  <small>按本版需求推算 · {t.auto!.verdict}</small>
                </span>
                <ChevronRight />
              </button>
            ))}
        {d.conflicts.length > 0 && (
          <details className="warning" open>
            <summary>
              <AlertTriangle />
              需处理的冲突 · {d.conflicts.length}
            </summary>
            {d.conflicts.map((s, i) => (
              <p key={i}>{s}</p>
            ))}
            {d.fixes.map(([name, message], i) => (
              <button className="outline" key={i} onClick={() => edit(message)}>
                {name} →
              </button>
            ))}
          </details>
        )}
        {tab === 0 &&
          d.items.map((item) => (
            <details className="fact" key={item.id}>
              <summary>
                {item.valid ? (
                  <CheckCircle2 className="good" />
                ) : (
                  <Circle className="warn" />
                )}
                <span>{item.content}</span>
                <ChevronDown />
              </summary>
              <div>
                <small>
                  {item.priority} · {item.valid ? item.adopted ? "采纳建议" : "用户陈述" : "仍需核实"}
                </small>
                <p>{item.method}</p>
                {item.sources.length > 0 && (
                  <details open={mode === "expert"}>
                    <summary>查看依据</summary>
                    {item.sources.map((s, i) => (
                      <p key={i}>{s}</p>
                    ))}
                  </details>
                )}
                <button
                  className="link"
                  onClick={() => edit("请将「" + item.content + "」修改为：")}
                >
                  <Pencil />
                  修改需求
                </button>
              </div>
            </details>
          ))}
        {tab === 1 && !!d.answerStates?.length && (
          <AnswerList rows={d.answerStates} />
        )}
        {tab === 1 &&
          d.questions.map((q) => (
            <button className="qrow" key={q.id} onClick={() => go(q.id)}>
              <CircleHelp />
              <span>
                <small>
                  {q.required ? "需核实 · " : ""}{q.category}
                </small>
                <br />
                {q.prompt}
              </span>
              <ArrowRight />
            </button>
          ))}
        {tab === 1 && !!d.laterQuestions?.length && (
          <p className="hint">
            另有 {d.laterQuestions.length} 项待定或已交给 AI 推荐。
            在问题区下方可以查看或恢复填写。
          </p>
        )}
        {tab === 2 &&
          d.criteria.map((c, i) => (
            <details className="fact" key={i}>
              <summary>
                <ClipboardCheck />
                <span>{c.condition}</span>
                <ChevronDown />
              </summary>
              <div>
                  <small>{c.defined ? "标准已定义，结果待验证" : "标准待完善"}</small>
                <p>{c.method}</p>
                <p>{c.evidence}</p>
              </div>
            </details>
          ))}
        {![d.items, d.questions, d.criteria][tab].length &&
          !(tab === 1 && (d.laterQuestions?.length || d.answerStates?.length)) && (
            <div className="empty">
              <ClipboardCheck />
              <span>
                {["还没有记录需求", "目前没有待答问题", "暂无验收标准"][tab]}
              </span>
            </div>
          )}
      </div>
      <footer>
        {d.blockers.length > 0 && (
          <details>
            <summary>
              {mode === "beginner"
                ? "查看正式设计前需核对的条件"
                : d.blockers.length + " 项设计准入条件待满足"}{" "}
              <ChevronDown />
            </summary>
            <p>{d.blockers.join("、")}</p>
          </details>
        )}
        <button
          className="outline"
          disabled={!d.revision || busy}
          onClick={() => open("report")}
        >
          <FileText />
          导出需求报告
        </button>
        <button
          className="primary"
          disabled={!d.revision || busy}
          onClick={preview}
        >
          {d.confirmed ? (
            <>
              <Check />
              查看已确认版本
            </>
          ) : (
            <>
              预览本版需求
              <ArrowRight />
            </>
          )}
        </button>
      </footer>
    </aside>
  );
}
