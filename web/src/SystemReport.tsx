import type { ReactElement } from "react";
import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import { progressCounts, type Snapshot, type Wire } from "./system";

type Report = {
  plan: Snapshot;
  goal: string;
  diagram: ReactElement;
  unknowns: string[];
  risks: string[];
  checks: string[];
};

const css = `
*{box-sizing:border-box}
body{margin:0 auto;max-width:980px;padding:4vw;color:#1e353e;background:white;overflow-wrap:anywhere;font:15px/1.75 "Microsoft YaHei",sans-serif}
header{padding:22px 0;border-top:4px solid #007b70}
h1,h2,h3,p,ul,ol{margin:0 0 10px}
h1{font-size:28px;line-height:1.4}
h2{color:#006d62;font-size:19px;margin:28px 0 12px;break-after:avoid}
h3{font-size:16px} small,footer{color:#526d74} strong{color:#00776b}
aside,article,figure{margin:12px 0;padding:18px;border:1px solid #d2e2e0;border-radius:12px;break-inside:avoid}
aside{background:#eff9f6}
ul,ol{padding-left:1.5em}
li{margin:4px 0}
svg{display:block;width:100%;max-height:80vh}
.graphNode rect{fill:white;stroke:#86b1ad;stroke-width:1.6}
.hub rect{fill:#e0f4ed;stroke:#008070}
.graphNode text{font-size:15px;fill:#154844;font-weight:bold}
.graphNode .sub{font-weight:400;font-size:12px;fill:#4f6970}
.wireLabel{font-size:12px;paint-order:stroke;stroke:white;stroke-width:5px}
figcaption{font-size:13px;color:#526d74;text-align:center}
table{width:100%;border-collapse:collapse;table-layout:fixed}
tr{break-inside:avoid}
th,td{padding:8px;text-align:left;vertical-align:top;border-bottom:1px solid #d2e2e0}
th:first-child{width:32%}th:nth-child(2){width:21%}
footer{border-top:1px solid #d2e2e0;padding:12px 0;margin-top:28px}
@media(max-width:580px){body{font-size:14px}figure,article,aside{padding:10px}figure{overflow:auto}svg{min-width:610px}}
@media print{@page{size:A4;margin:16mm}body{font-size:10pt;padding:0}svg{min-width:0;max-height:210mm}figure{overflow:visible}}
`;

function Content({ plan, goal, diagram, unknowns, risks, checks }: Report) {
  const doc = plan.architecture;
  const { signals, power, referenced } = progressCounts(plan);
  const names = new Map(doc.modules.map((m) => [m.id, m.name]));
  const list = (title: string, items: string[]) =>
    items.length > 0 && (
      <>
        <h3>{title}</h3>
        <ul>
          {items.map((s, i) => (
            <li key={i}>{s}</li>
          ))}
        </ul>
      </>
    );
  const table = (title: string, links: Wire[]) => (
    <>
      <h2>
        {title} · {links.length}
      </h2>
      {links.length ? (
        <table>
          <thead>
            <tr>
              <th>连接方向</th>
              <th>名称</th>
              <th>接口与约束</th>
            </tr>
          </thead>
          <tbody>
            {links.map((w, i) => (
              <tr key={i}>
                <td>
                  {names.get(w.source)} {w.kind === "bus" ? "↔" : "→"} {names.get(w.target)}
                </td>
                <td>{w.label}</td>
                <td>{w.detail || "待核对"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p>本版尚未定义。</p>
      )}
    </>
  );
  return (
    <>
      <header>
        <strong>
          硬件工作台　 /　 系统方案 V{plan.version}　·　{plan.handoff ? "架构已确认" : "待确认草稿"}
        </strong>
        <h1>{goal || "系统方案"}</h1>
        <p>{doc.summary}</p>
        <small>
          {doc.modules.length} 个功能模块　·　{doc.links.length} 条连接　·　已关联需求 {referenced.size} /{" "}
          {plan.sources.length}
        </small>
      </header>
      <figure>
        {diagram}
        <figcaption>实线表示信号与数据，虚线表示供电。各条连接请见下表。</figcaption>
      </figure>
      {doc.assumptions.length > 0 && <aside>{list("本版采用的假设", doc.assumptions)}</aside>}
      {table("供电路径", power)}
      {table("信号与接口", signals)}
      <h2>模块职责与取舍</h2>
      {doc.modules.map((m, i) => (
        <article key={m.id}>
          <h3>
            {String(i + 1).padStart(2, "0")}　{m.name}
          </h3>
          <p>{m.role}</p>
          {list("资源与约束", m.resources)}
          {m.alternative && (
            <p>
              <strong>替代方案与取舍　</strong>
              {m.alternative}
            </p>
          )}
          {list("待核对", m.checks)}
          <small>
            {m.refs.length ? "关联需求　" + m.refs.map((ref) => "#" + ref).join("、") : "尚未关联需求"}
          </small>
        </article>
      ))}
      {unknowns.length + risks.length + checks.length + doc.validation.length > 0 && (
        <>
          <h2>后续核对与验收建议</h2>
          {list("未决条件", unknowns)}
          {list("风险", risks)}
          {list("工程核对", checks)}
          {list("建议验证方法", doc.validation)}
        </>
      )}
      <h2>需求依据</h2>
      <ol>
        {plan.sources.map((s, i) => (
          <li key={s.id}>
            <strong>{s.origin || "需求记录"}　</strong>
            {s.text}
            {!referenced.has(i + 1) && <small>　尚未关联模块</small>}
          </li>
        ))}
      </ol>
      <footer>本报告记录系统架构。器件选型、设计授权及实物验证需单独完成。</footer>
    </>
  );
}

export function exportSystemReport(data: Report) {
  // Render an unfiltered diagram off-screen. Keep user text escaped by React,
  // and retain only the static SVG in the standalone document.
  const page = document.implementation.createHTMLDocument("系统方案 V" + data.plan.version);
  page.documentElement.lang = "zh-CN";
  const meta = page.createElement("meta");
  meta.setAttribute("charset", "utf-8");
  page.head.prepend(meta);
  const style = page.createElement("style");
  style.textContent = css;
  const viewport = page.createElement("meta");
  viewport.name = "viewport";
  viewport.content = "width=device-width, initial-scale=1";
  page.head.append(viewport, style);
  const root = createRoot(page.body);
  let html: string;
  try {
    flushSync(() => root.render(<Content {...data} />));
    const copy = page.documentElement.cloneNode(true) as HTMLElement;
    const diagram = copy.querySelector(".topology")!;
    diagram.replaceWith(diagram.querySelector("svg.board")!);
    for (const node of copy.querySelectorAll(".graphNode")) {
      node.removeAttribute("role");
      node.removeAttribute("tabindex");
      node.removeAttribute("aria-label");
    }
    html = "<!doctype html>" + copy.outerHTML;
  } finally {
    root.unmount();
  }
  const link = document.createElement("a");
  link.download = "系统方案-V" + data.plan.version + ".html";
  link.href = URL.createObjectURL(new Blob([html], { type: "text/html;charset=utf-8" }));
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
