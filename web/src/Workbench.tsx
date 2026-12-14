import { useState, useEffect, useRef } from "react";
import {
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
  Lightbulb,
  PanelRightClose,
  RotateCw,
  X,
  Pencil,
  Send,
} from "lucide-react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Detail, Question } from "./api";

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
function Reply({ text }: { text: string }) {
  const body = (
    <Markdown
      remarkPlugins={[remarkGfm]}
      skipHtml
      components={{
        img: () => null,
        a: ({ href, children }) =>
          href?.startsWith("https://") ? (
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
  if (!text.includes("answer-question") && !/([a-f0-9]{32})/.test(text))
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
export function Bubbles({ d }: { d: Detail }) {
  return (
    <>
      {d.messages.map((m, i) => (
        <div key={i} className={"bubble " + (m.user ? "user" : "bot")}>
          {!m.user && (
            <div className="agentName">
              <img src="/chip.svg" />
              硬件 Agent{" "}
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
          </div>
        </div>
      ))}
    </>
  );
}
type Answer = (q: Question, text: string) => void;
export function Batch({
  d,
  index,
  jump,
  answer,
  disabled,
}: {
  d: Detail;
  index: number;
  jump: (n: number) => void;
  answer: Answer;
  disabled: boolean;
}) {
  const total = Math.ceil(d.questions.length / 3);
  const [active, setActive] = useState("");
  const [input, setInput] = useState("");
  return (
    <section className="batch">
      <header>
        <CircleHelp />
        待你补充<span className="counter">{d.questions.length} 项</span>
        {total > 1 && (
          <button
            className="link"
            aria-label="换一批"
            onClick={() => {
              setActive("");
              jump((index + 1) % total);
            }}
          >
            {index + 1} / {total}　换一批 <RotateCw />
          </button>
        )}
      </header>
      {d.questions.slice(index * 3, index * 3 + 3).map((q, i) => (
        <div key={q.id} className="question">
          <div className="qline">
            <i>{i + 1}</i>
            <b>{q.prompt}</b>
            {q.required && <small>必答</small>}
          </div>
          {q.advice && (
            <div className="advice">
              <Lightbulb />
              {q.advice}
            </div>
          )}
          <div className="choices">
            {q.options.map(([text, val]) => (
              <button
                key={val}
                disabled={disabled}
                className={q.choice === val ? "recommended" : ""}
                onClick={() => answer(q, val)}
              >
                {text}
                {q.choice === val && <small>推荐</small>}
              </button>
            ))}
            {q.assumption ? (
              <button
                disabled={disabled}
                onClick={() => answer(q, "接受该假设")}
              >
                核对假设与风险 <ChevronRight />
              </button>
            ) : (
              <button
                disabled={disabled}
                onClick={() => {
                  setActive(active === q.id ? "" : q.id);
                  setInput("");
                }}
              >
                {active === q.id
                  ? "收起"
                  : q.options.length
                    ? "自定义"
                    : "填写回答"}
                <Pencil />
              </button>
            )}
          </div>
          {active === q.id && (
            <form
              className="inline"
              onSubmit={(e) => {
                e.preventDefault();
                if (input.trim()) answer(q, input.trim());
              }}
            >
              <input
                autoFocus
                required
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder={q.unit ? "请带上单位 " + q.unit : "输入这项的答案"}
              />
              <button className="primary" disabled={disabled || !input.trim()}>
                <Send />
                提交
              </button>
            </form>
          )}
          {active === q.id && q.raw !== q.prompt && <small>{q.raw}</small>}
        </div>
      ))}
    </section>
  );
}
export function ReviewPanel({
  d,
  close,
  go,
  open,
  preview,
  edit,
  busy,
}: {
  d: Detail;
  close: () => void;
  go: (i: number) => void;
  open: (x: "versions" | "report") => void;
  preview: () => void;
  edit: (s: string) => void;
  busy: boolean;
}) {
  const [tab, setTab] = useState(0);
  const problems = [...d.conflicts, ...d.risks];
  return (
    <aside className="review">
      <header>
        <b>项目工作台</b>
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
            <Clock3 /> {d.revision ? "版本 " + d.revision : "暂无版本"}
          </button>
        </div>
        <h3>
          需求分析{" "}
          <span className="pill">
            {d.designReady
              ? "设计就绪"
              : d.confirmed
                ? "已确认"
                : d.questions.length
                  ? "澄清中"
                  : d.eligible
                    ? "待确认"
                    : "进行中"}
          </span>
        </h3>
        <p>{d.goal || "描述你的项目，Agent 将在这里整理需求。"}</p>
      </div>
      <nav className="tabs">
        {[
          "需求 " + d.items.length,
          "待答 " + d.questions.length,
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
        {problems.length > 0 && (
          <details className="warning" open>
            <summary>
              <AlertTriangle />
              风险与冲突 · {problems.length}
            </summary>
            {problems.map((s, i) => (
              <p key={i}>{s}</p>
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
                  {item.priority} · {item.valid ? "用户陈述" : "仍需核实"}
                </small>
                <p>{item.method}</p>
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
        {tab === 1 &&
          d.questions.map((q, i) => (
            <button
              className="qrow"
              key={q.id}
              onClick={() => go(Math.floor(i / 3))}
            >
              <CircleHelp />
              <span>{q.prompt}</span>
              <ArrowRight />
            </button>
          ))}
        {tab === 2 &&
          d.criteria.map((c, i) => (
            <details className="fact" key={i}>
              <summary>
                <ClipboardCheck />
                <span>{c.condition}</span>
                <ChevronDown />
              </summary>
              <div>
                <small>{c.defined ? "已定义，尚需实测" : "待完善"}</small>
                <p>{c.method}</p>
                <p>{c.evidence}</p>
              </div>
            </details>
          ))}
        {![d.items, d.questions, d.criteria][tab].length && (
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
              {d.blockers.length} 项设计准入条件待满足 <ChevronDown />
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
              预览与确认需求
              <ArrowRight />
            </>
          )}
        </button>
      </footer>
    </aside>
  );
}
