import { useEffect, useRef, useState } from "react";
import {
  Calculator,
  CircuitBoard,
  FileDown,
  Focus,
  ZoomIn,
  ZoomOut,
  Search,
  TriangleAlert,
  CheckCircle2,
  RefreshCw,
  Layers,
  Boxes,
  ScanSearch,
  ArrowRight,
  ChevronRight,
  PanelLeft,
  ExternalLink,
  LoaderCircle,
} from "lucide-react";
import { api } from "./api";
import type { DesignProps } from "./Design";
import { expired } from "./parts";
import { DriveCheck } from "./DriveCheck";
import {
  DesignLab,
  type Quality,
  type Paper,
  type Rules,
  type Computed,
} from "./DesignLab";
import "./schematic.css";

const drawingModes = {
  live: { name: "实时绘制", note: "在嘉立创窗口看器件和连线逐批出现。" },
  demo: { name: "分步演示", note: "在嘉立创窗口分小批绘制，每批停留约 2 秒。" },
  background: {
    name: "后台绘制",
    note: "不打开绘图窗口，完成后从工程路径打开。",
  },
} as const;
type DrawMode = keyof typeof drawingModes;

type Pin = {
  key: string;
  name: string;
  number: string;
  x: number;
  y: number;
  net: string;
};
type Part = {
  page: number;
  ref: string;
  role: string;
  value: string;
  origin: string;
  code: string;
  model: string;
  package: string;
  x: number;
  y: number;
  pins: Pin[];
};
type Sheet = {
  template: boolean;
  calculations?: Computed[];
  pages: {
    quality?: Quality;
    frames?: { x: number; y: number; width: number; height: number }[];
    captions?: { x: number; y: number; text: string }[];
    title: string;
    refs: string[];
    digest: string;
  }[];
  crossings: Record<string, number[]>;
  options: string[];
  title: string;
  parts: Part[];
  notes: string[];
  sources: { label: string; url: string }[];
  errors: string[];
  lines: { page?: number; net: string; line: number[][] }[];
  nets: Record<string, string[]>;
  nc: string[];
};
type Quote = {
  tiers: { start: number; end?: number; price: number }[];
  lifecycle: string;
  smt: string;
  stock: string;
  need: number;
  buy: number;
  unit: string;
  subtotal: number | null;
  moq: number;
  flags: string[];
  time: string;
};
type PickRow = {
  model: string;
  verified: number;
  stock: string;
  active: boolean;
  total: number | null;
};
type Data = {
  documents?: Paper[];
  rules?: Rules;
  cases?: {
    title: string;
    state: string;
    assumptions: string[];
    failed: string[];
    pending: string[];
  }[];
  undo: boolean;
  changes: { key: string; label: string }[];
  proposal?: {
    token: string;
    options: string[];
    affected: string[];
    notes: string[];
    errors: string[];
    rows: { ref: string; before: string; after: string; pins: string[] }[];
  };
  resolved?: { text: string; evidence: string }[];
  ledger?: Record<
    string,
    {
      approved: boolean;
      origin: string;
      module: string;
      evidence: { source: string; file?: string; page?: number }[];
    }
  >;
  questions?: string[];
  issues?: {
    severity: string;
    text: string;
    action: string;
    module: string;
    net: string;
    ref: string;
  }[];
  wires?: {
    label: string;
    source: string;
    target: string;
    state: string;
    values: Record<string, unknown>;
    provenance: string[];
    errors: string[];
    missing: string[];
  }[];
  verified?: boolean;
  stamp: string;
  mode: string;
  stale: boolean;
  quantity: number;
  digest: string;
  sheet?: Sheet;
  names: Record<string, string>;
  notice: string;
  candidates: {
    module: string;
    balanced: PickRow;
    cost: PickRow | null;
    reliable: PickRow;
    count: number;
    incomplete: boolean;
  }[];
  audit: {
    model?: string;
    checks?: {
      module: string;
      issue: string;
      action: string;
      question: string;
    }[];
  };
  proposedPins?: { number: string; pin: string; fn: string; id: string }[];
  blocks: { module: string; text: string; tab: string }[];
  bom: {
    code: string;
    model: string;
    package: string;
    refs: string[];
    quote: Quote | null;
    url: string;
  }[];
  receipt?: {
    drawMode?: DrawMode;
    preview?: boolean;
    path: string;
    drc: boolean;
    overlaps: number;
    errors: string[];
    warnings: number;
    client: string;
    count: number;
    pins: number;
    nets: number;
  };
};
type Props = Pick<
  DesignProps,
  "d" | "version" | "provider" | "selection" | "refresh" | "disabled"
> & { toDesign: () => void };
const tabs = [
  ["图纸", Layers],
  ["物料", Boxes],
  ["复核", ScanSearch],
  ["设计核算", Calculator],
] as const;
const money = (n: number | null | undefined) =>
  n == null
    ? "待询价"
    : "¥" + n.toLocaleString("zh-CN", { maximumFractionDigits: 4 });
const stamp = (iso: string) =>
  new Date(iso).toLocaleString("zh-CN", { hour12: false });
function exportBom(data: Data) {
  const quote = (s: unknown) => {
    let x = String(s ?? "");
    if (/^[\s]*[=+@-]/.test(x)) x = "'" + x;
    return '"' + x.replaceAll('"', '""') + '"';
  };
  const rows = [
    [
      "位号",
      "完整型号",
      "封装",
      "立创编号",
      "每板用量",
      "板数",
      "净需",
      "起订",
      "按包装折算",
      "超出需求",
      "单位",
      "库存快照",
      "小计(元)",
      "查询时间",
      "资料链接",
    ],
    ...data.bom.map((d) => [
      d.refs.join(" "),
      d.model,
      d.package,
      d.code,
      d.refs.length,
      data.quantity,
      d.quote?.need,
      d.quote?.moq,
      d.quote?.buy,
      d.quote ? d.quote.buy - d.quote.need : "",
      d.quote?.unit,
      d.quote?.stock,
      d.quote && !expired(d.quote.time)
        ? (d.quote.subtotal ?? "待询价")
        : "待刷新",
      d.quote?.time,
      d.url,
    ]),
    ["仅供评审。" + data.notice],
  ];
  const a = document.createElement("a");
  a.download = "草案物料-" + data.digest.slice(0, 8) + ".csv";
  a.href = URL.createObjectURL(
    new Blob(["\ufeff", rows.map((r) => r.map(quote).join(",")).join("\r\n")], {
      type: "text/csv;charset=utf-8",
    }),
  );
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 500);
}
function download(data: Data) {
  const a = document.createElement("a");
  a.download = "原理图草案-" + data.digest.slice(0, 8) + ".json";
  const { sheet, bom, names, audit, blocks, digest, notice, receipt } = data;
  a.href = URL.createObjectURL(
    new Blob(
      [
        JSON.stringify(
          {
            sheet,
            bom,
            names,
            audit,
            blocks,
            digest,
            notice,
            documents: data.documents,
            rules: data.rules,
            issues: data.issues,
            resolved: data.resolved,
            ledger: data.ledger,
            questions: data.questions,
            wires: data.wires,
            cases: data.cases,
            verification: receipt && { ...receipt, path: undefined },
          },
          null,
          2,
        ),
      ],
      { type: "application/json" },
    ),
  );
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 500);
}
function bounds(xs: number[], ys: number[], margin: number) {
  const l = Math.min(...xs) - margin,
    t = -Math.max(...ys) - margin;
  return {
    x: l,
    y: t,
    w: Math.max(...xs) + margin - l,
    h: -Math.min(...ys) + margin - t,
  };
}
function Connections({
  sheet,
  page,
  show,
  signal,
}: {
  sheet: Sheet;
  page: number;
  show: (p: Part) => void;
  signal: (net: string) => void;
}) {
  const visible = sheet.parts.filter((p) => p.page === page);
  const lookup = new Map(sheet.parts.map((p) => [p.ref, p]));
  const ref = (s: string) => lookup.get(s.split(".")[0])!;
  const supply = visible.some((d) => d.code === "C780769");
  const rows = Object.entries(sheet.nets).filter(([, ends]) =>
    ends.some((e) => ref(e).page === page),
  );
  const ranking = supply
    ? ["BAT_IN", "VM", "SW", "V3V3", "BST"]
    : ["WAKE", "FAULT_N", "I2C1_SCL", "I2C1_SDA", "SWDIO", "SWCLK", "NRST"];
  function score(n: string) {
    return n === "GND"
      ? 100
      : ranking.includes(n)
        ? ranking.indexOf(n)
        : n === "V3V3" || n === "VM"
          ? 99
          : 50;
  }
  rows.sort(([a], [b]) => score(a) - score(b));
  function end(k: string) {
    const d = ref(k);
    return (
      <button title={d.role + " · " + d.model} onClick={() => show(d)}>
        <span>
          {d.page !== page && <em>P{d.page} · </em>}
          {k}
        </span>
        <small>{d.ref.startsWith("J") ? d.role : d.value}</small>
      </button>
    );
  }
  return (
    <div className="scMap" key={page}>
      <div className="scMapHeader">
        <span>网络连接</span>
        <small>{rows.length} 条网络　·　点选查看全部端点</small>
      </div>
      {rows.map(([name, ends]) => {
        const priority = ["J1", "D1", "U90", "L1"][ranking.indexOf(name)];
        const order = [...ends].sort(
          (a, b) => Number(ref(b).page === page) - Number(ref(a).page === page),
        );
        const start =
          supply && priority
            ? order.find((e) => ref(e).ref === priority) || order[0]
            : order[0];
        const finish =
          (supply && name === "SW"
            ? order.find((e) => ref(e).ref === "L1")
            : null) ||
          (supply && name === "VM"
            ? order.find((e) => ref(e).code === "C780769" && e.endsWith(".3"))
            : null) ||
          order.find((e) => ref(e).page !== page && e !== start) ||
          order.find(
            (e) => ref(e) !== ref(start) && ref(e).ref.startsWith("U"),
          ) ||
          order.find((e) => ref(e) !== ref(start)) ||
          order.find((e) => e !== start);
        return (
          <div
            className={
              "scNetRow" +
              (["V3V3", "VM", "BAT_IN"].includes(name) ? " rail" : "")
            }
            key={name}
          >
            {end(start)}
            <button className="scLine" onClick={() => signal(name)}>
              <span>{name}</span>
              <small>
                {ends.length} 端点{sheet.crossings[name] ? " · 跨页" : ""}
              </small>
            </button>
            {finish ? end(finish) : <span className="scDanger">待连接</span>}
          </div>
        );
      })}
    </div>
  );
}

type Target = { ref?: string; net?: string; page?: number };
function Canvas({
  sheet: s,
  data,
  target,
  toDesign,
}: {
  sheet: Sheet;
  data: Data;
  target: Target;
  toDesign: () => void;
}) {
  const canMap = s.parts.length > 3 && !!Object.keys(s.nets).length;
  const [map, setMap] = useState(canMap);
  const [page, setPage] = useState(target.page || 1);
  const [q, setQ] = useState(""),
    [focus, setFocus] = useState(""),
    [net, setNet] = useState(""),
    [list, setList] = useState(true);
  const parts = s.parts,
    visible = parts.filter((d) => d.page === page),
    pageSpec = s.pages[page - 1],
    frames = pageSpec?.frames || [],
    captions = pageSpec?.captions || [],
    coords = [
      ...visible.flatMap((p) => [p, ...p.pins]),
      ...frames.flatMap((f) => [f, { x: f.x + f.width, y: f.y + f.height }]),
      ...captions,
      ...s.lines
        .filter((w) => (w.page || 1) === page)
        .flatMap((w) => w.line.map(([x, y]) => ({ x, y }))),
    ];
  const all = bounds(
    [0, ...coords.map((p) => p.x)].slice(coords.length ? 1 : 0),
    coords.length ? coords.map((p) => p.y) : [0],
    s.title.includes("指示灯") ? 155 : 106,
  );
  const [view, setView] = useState(all);
  const drag = useRef<{
    x: number;
    y: number;
    v: typeof all;
    scale: number;
  } | null>(null);
  const overview = view.w > (frames.length ? 1850 : 1000);
  const selected = parts.find((p) => p.ref === focus);
  const matches = (text: string) =>
    text.toUpperCase().includes(q.trim().toUpperCase());
  const nets = Object.keys(s.nets).filter(
    (n) =>
      matches(n) && (q || visible.some((d) => d.pins.some((p) => p.net === n))),
  );
  const filtered = (q ? parts : visible).filter((p) =>
    matches([p.ref, p.model, p.role, p.value, p.code].join(" ")),
  );
  function zoom(amount: number) {
    setMap(false);
    const k = Math.min((all.w * 1.3) / view.w, Math.max(115 / view.w, amount));
    setView({
      ...view,
      x: view.x + ((1 - k) * view.w) / 2,
      y: view.y + ((1 - k) * view.h) / 2,
      w: view.w * k,
      h: view.h * k,
    });
  }
  function show(p: Part, signal = "") {
    setMap(false);
    setPage(p.page);
    setFocus(p.ref);
    setNet(signal);
    setQ("");
    setList(true);
    const span = Math.max(
      155,
      Math.max(0, ...p.pins.map((pin) => Math.abs(pin.y - p.y))) * 2 + 92,
    );
    setView({ x: p.x - span, y: -p.y - span / 2, w: span * 2, h: span });
  }
  function signal(key: string, preferred = page) {
    setMap(false);
    setNet(key);
    setFocus("");
    setList(true);
    const dest = parts.some(
      (d) => d.page === preferred && d.pins.some((p) => p.net === key),
    )
      ? preferred
      : parts.find((d) => d.pins.some((p) => p.net === key))?.page || preferred;
    setPage(dest);
    const pts = parts
      .filter((d) => d.page === dest)
      .flatMap((p) => p.pins.filter((pin) => pin.net === key));
    if (pts.length)
      setView(
        bounds(
          pts.map((p) => p.x),
          pts.map((p) => p.y),
          120,
        ),
      );
  }
  function reset() {
    setView(all);
    setFocus("");
    setNet("");
    setQ("");
  }
  const quote = data.bom.find((i) => i.code === selected?.code);
  const source = selected && data.ledger?.[selected.ref];
  const [jump, setJump] = useState<Target>(target);
  useEffect(() => {
    setJump(target);
  }, [target]);
  useEffect(() => {
    if (jump.ref) {
      const d = parts.find((p) => p.ref === jump.ref);
      if (d) show(d, jump.net);
    } else if (jump.net) signal(jump.net);
    else reset();
  }, [jump]);
  function switchPage(i: number) {
    setPage(i);
    setJump(net && s.crossings[net]?.includes(i) ? { net } : {});
  }
  return (
    <div className="scEditor">
      {s.pages.length > 1 && (
        <div className="scPages" aria-label="原理图页">
          {s.pages.map((p, i) => (
            <button
              key={i}
              aria-pressed={i + 1 === page}
              onClick={() => switchPage(i + 1)}
            >
              <b>P{i + 1}</b>
              {p.title}
              <small>{p.refs.length}</small>
            </button>
          ))}
        </div>
      )}
      <div className="scRow scTools">
        <button title="显示或隐藏导航" onClick={() => setList(!list)}>
          <PanelLeft />
        </button>
        <label>
          <Search />
          <input
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setFocus("");
              setNet("");
              setList(true);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                if (nets.includes(q.toUpperCase())) signal(q.toUpperCase());
                else if (filtered[0]) show(filtered[0]);
                else if (nets[0]) signal(nets[0]);
              }
            }}
            placeholder="查位号、型号或网络"
          />
        </label>
        {canMap && (
          <button
            className="scView"
            aria-pressed={map}
            onClick={() => {
              reset();
              setMap(!map);
            }}
          >
            {map ? "逐脚图" : "连接总览"}
          </button>
        )}
        <button title="缩小" onClick={() => zoom(1.35)}>
          <ZoomOut />
        </button>
        <small>{Math.round((100 * all.w) / view.w)}%</small>
        <button title="放大" onClick={() => zoom(0.73)}>
          <ZoomIn />
        </button>
        <button title="适合窗口" onClick={reset}>
          <Focus />
        </button>
      </div>
      <div className="scSplit">
        {list && (
          <nav aria-label="原理图导航">
            {focus || net ? (
              <>
                <button onClick={reset}>← 全部器件与网络</button>
                {selected && (
                  <>
                    <b>
                      {selected.ref} · {selected.value}
                    </b>
                    <small>
                      {selected.model}
                      <br />
                      {selected.package} · {selected.origin}
                      <br />
                      {selected.role}
                    </small>
                    <div className="scInfo">
                      <strong>
                        {source?.approved ? "已选用" : "草案建议"}
                      </strong>{" "}
                      · {source?.evidence.length || 0} 条选型依据
                      <p>
                        {quote?.url ? (
                          <a href={quote.url} target="_blank" rel="noreferrer">
                            {selected.code}
                            <ExternalLink />
                          </a>
                        ) : (
                          selected.code
                        )}
                        　
                        {quote?.quote && !expired(quote.quote.time)
                          ? quote.quote.stock +
                            " · " +
                            money(quote.quote.subtotal)
                          : "供货待刷新"}
                      </p>
                      {!!source?.evidence.length && (
                        <details>
                          <summary>查看来源</summary>
                          {[
                            ...new Set(
                              source.evidence.map((f) =>
                                [
                                  f.source,
                                  f.file,
                                  f.page ? "第 " + f.page + " 页" : "",
                                ]
                                  .filter(Boolean)
                                  .join(" · "),
                              ),
                            ),
                          ].map((x) => (
                            <p key={x}>{x}</p>
                          ))}
                        </details>
                      )}
                      {source?.module && (
                        <button onClick={toDesign}>
                          查看选型与替换 <ArrowRight />
                        </button>
                      )}
                    </div>
                    {selected.pins.map((p) => (
                      <button
                        key={p.key}
                        disabled={!p.net || p.net === "NC"}
                        onClick={() => signal(p.net)}
                      >
                        <span>
                          {p.number} {p.name}
                        </span>
                        <strong>{p.net || "待接"}</strong>
                      </button>
                    ))}
                  </>
                )}
                {net && (
                  <>
                    <b>
                      {net} · {s.nets[net].length} 个端点
                    </b>
                    <small>
                      {s.crossings[net]
                        ? "跨页 · P" + s.crossings[net].join(" / P")
                        : "页内连接"}
                      　
                      {net === "GND"
                        ? "公共地"
                        : net === "V3V3"
                          ? "3.3 V 电源"
                          : net === "VM"
                            ? "输入母线"
                            : ""}
                    </small>
                    {s.nets[net].map((k) => {
                      const p = parts.find((d) => d.ref === k.split(".")[0])!;
                      return (
                        <button key={k} onClick={() => show(p, net)}>
                          <strong>
                            P{p.page} · {k}
                          </strong>
                          <span>{p.value}</span>
                        </button>
                      );
                    })}
                  </>
                )}
              </>
            ) : (
              <>
                <b>器件 · {filtered.length}</b>
                {filtered.map((p) => (
                  <button key={p.ref} onClick={() => show(p)}>
                    <strong>{p.ref}</strong>
                    <span>{p.ref.startsWith("J") ? p.role : p.value}</span>
                  </button>
                ))}
                <b>网络 · {nets.length}</b>
                {nets.map((n) => (
                  <button key={n} onClick={() => signal(n)}>
                    {n}
                    <small>{s.nets[n].length}</small>
                  </button>
                ))}
              </>
            )}
          </nav>
        )}
        {map ? (
          <Connections sheet={s} show={show} signal={signal} page={page} />
        ) : (
          <div className="scCanvas">
            <svg
              role="img"
              aria-label="可拖动的原理图连接预览"
              viewBox={[view.x, view.y, view.w, view.h].join(" ")}
              onDoubleClick={reset}
              onPointerDown={(e) => {
                const svg = e.currentTarget;
                if (e.target !== svg) return;
                svg.setPointerCapture(e.pointerId);
                drag.current = {
                  x: e.clientX,
                  y: e.clientY,
                  v: view,
                  scale: svg.getScreenCTM()?.a || 1,
                };
              }}
              onPointerMove={(e) => {
                const d = drag.current;
                if (d)
                  setView({
                    ...d.v,
                    x: d.v.x - (e.clientX - d.x) / d.scale,
                    y: d.v.y - (e.clientY - d.y) / d.scale,
                  });
              }}
              onPointerUp={() => (drag.current = null)}
              onLostPointerCapture={() => (drag.current = null)}
            >
              <g pointerEvents="none">
                {frames.map((f, i) => (
                  <rect
                    key={i}
                    x={f.x}
                    y={-f.y - f.height}
                    width={f.width}
                    height={f.height}
                    rx={5}
                    stroke="#c8deda"
                    fill="#fcfefd"
                  />
                ))}
                {captions.map((a, i) => (
                  <text
                    key={i}
                    x={a.x}
                    y={-a.y}
                    style={{ whiteSpace: "pre" }}
                    fill="#286761"
                    fontSize={12}
                  >
                    {a.text}
                  </text>
                ))}
              </g>
              {s.lines
                .filter((w) => (w.page || 1) === page)
                .map(({ net: n, line }, i) => {
                  let long = 0;
                  for (let j = 1; j + 1 < line.length; j++)
                    if (
                      Math.abs(line[j + 1][0] - line[j][0]) >
                      Math.abs(line[long + 1][0] - line[long][0])
                    )
                      long = j;
                  const [x, y] = line[long],
                    [u, v] = line[long + 1];
                  const active = net
                    ? net === n
                    : !!selected?.pins.some((p) => p.net === n);
                  const color = active
                    ? "#d47a09"
                    : n === "GND"
                      ? "#647c88"
                      : n === "V3V3" || n === "VM"
                        ? "#be593e"
                        : "#16817c";
                  return (
                    <g
                      key={i}
                      onClick={() => signal(n)}
                      opacity={net && !active ? 0.24 : 1}
                      style={{ cursor: "pointer" }}
                    >
                      <polyline
                        points={line.map(([a, b]) => a + "," + -b).join(" ")}
                        fill="none"
                        stroke={color}
                        strokeWidth={active ? 1.6 : 1.18}
                      />
                      <text
                        x={(x + u) / 2}
                        y={-(y + v) / 2 - 2}
                        textAnchor="middle"
                        fontSize={
                          overview ||
                          (!active && Math.abs(x - u) < n.length * 4.3)
                            ? 0
                            : 7.6
                        }
                        fill={color}
                      >
                        {n}
                      </text>
                    </g>
                  );
                })}
              {visible.map((p) => {
                const x = p.x,
                  y = -p.y;
                const w = Math.max(
                    12,
                    ...p.pins.map((n) => Math.abs(n.x - x) - 8),
                  ),
                  h = Math.max(8, ...p.pins.map((n) => Math.abs(n.y + y) + 5));
                const on =
                  focus === p.ref || (net && p.pins.some((n) => n.net === net));
                const compact = overview && !p.ref.startsWith("U");
                const display = p.ref.startsWith("J")
                  ? p.role.split(/[ ·]/)[0]
                  : p.value;
                if (compact)
                  return (
                    <g
                      key={p.ref}
                      className="scPart"
                      onClick={() => show(p)}
                      opacity={net && !on ? 0.35 : 1}
                    >
                      <title>
                        {p.ref} · {p.role}
                      </title>
                      <rect
                        x={x - 88}
                        y={y - 27}
                        width={176}
                        height={54}
                        rx={9}
                        fill={on ? "#ffefce" : "#f8fcfc"}
                        stroke={on ? "#c87a1b" : "#a5c7c5"}
                        strokeWidth={2}
                      />
                      <text
                        fontSize={21}
                        fill="#086a62"
                        fontWeight="bold"
                        x={x}
                        y={y - 4}
                        textAnchor="middle"
                      >
                        {p.ref}
                      </text>
                      <text
                        fontSize={19}
                        fill="#294951"
                        x={x}
                        y={y + 18}
                        textAnchor="middle"
                      >
                        {display.slice(0, 9)}
                      </text>
                    </g>
                  );
                return (
                  <g
                    key={p.ref}
                    className="scPart"
                    onClick={() => show(p)}
                    opacity={(net || focus) && !on ? 0.42 : 1}
                    fill="#1b454c"
                  >
                    <title>
                      {p.ref} · {p.model} · {p.role}
                    </title>
                    <rect
                      x={x - w}
                      y={y - h}
                      width={w * 2}
                      height={h * 2}
                      rx="2.5"
                      fill={on ? "#fff1d6" : "#effaf7"}
                      stroke={on ? "#cd7610" : "#226f6c"}
                      strokeWidth="1.2"
                    />
                    {p.pins.map((pin) => {
                      const left = pin.x < x;
                      return (
                        <g key={pin.key}>
                          <path
                            d={
                              "M" +
                              pin.x +
                              " " +
                              -pin.y +
                              " H" +
                              (x + (left ? -w : w))
                            }
                            stroke="#53858b"
                          />
                          {pin.net === "NC" ? (
                            <path
                              d={
                                "M" +
                                (pin.x - 2) +
                                " " +
                                (-pin.y - 2) +
                                "l4 4m0 -4l-4 4"
                              }
                              stroke="#bf6356"
                            />
                          ) : (
                            <circle
                              cx={pin.x}
                              cy={-pin.y}
                              r="1.55"
                              fill="#29505b"
                            />
                          )}
                          <text
                            fontSize="6.4"
                            x={x + (left ? 3 - w : w - 3)}
                            y={-pin.y + 2}
                            textAnchor={left ? "start" : "end"}
                          >
                            {p.pins.length > 8
                              ? pin.number + " " + pin.name
                              : pin.name}
                          </text>
                        </g>
                      );
                    })}
                    <text
                      fontWeight="bold"
                      x={x}
                      y={y - h - 7}
                      fontSize={overview ? 25 : 11}
                      textAnchor="middle"
                    >
                      {p.ref}
                    </text>
                    <text
                      x={x}
                      y={y + h + (overview ? 28 : 13)}
                      fontSize={overview ? 22 : 9.5}
                      textAnchor="middle"
                    >
                      {p.ref.startsWith("J") ? p.role : p.value}
                    </text>
                  </g>
                );
              })}
            </svg>
            <small>{net || focus || "P" + page}　·　拖动平移，双击复位</small>
          </div>
        )}
      </div>
    </div>
  );
}

export function Schematic({
  d,
  version,
  provider,
  selection,
  refresh,
  disabled,
  toDesign,
}: Props) {
  const [mode, setMode] = useState("auto"),
    [tab, setTab] = useState("图纸"),
    [data, setData] = useState<Data>();
  const [drawMode, setDrawMode] = useState<DrawMode>("live");
  const [running, setRunning] = useState(""),
    [step, setStep] = useState(""),
    [error, setError] = useState(""),
    [confirm, setConfirm] = useState(false);
  const [request, setRequest] = useState(""),
    [target, setTarget] = useState<Target>({});
  const scroll = useRef<HTMLDivElement>(null);
  function locate(item: Target) {
    setTarget(item);
    setTab("图纸");
    scroll.current?.scrollTo(0, 0);
  }
  const sample = !["auto", "manual"].includes(mode);
  const url = "/" + d.id,
    base = { version, mode, provider, selection };
  const s = data?.sheet,
    r = data?.receipt;
  const locked = !!running || disabled;
  useEffect(() => {
    if (running || (data?.stamp === d.stamp && data.mode === mode)) return;
    let active = true;
    setConfirm(false);
    setError("");
    api<Data>(url + "/design", { ...base, action: "sheet", stamp: d.stamp })
      .then((res) => {
        if (active) setData(res);
      })
      .catch((e) => {
        if (active) {
          setError(e.message);
          setData(undefined);
        }
      });
    return () => {
      active = false;
    };
  }, [d.stamp, mode, running]);
  useEffect(() => {
    if (!running) return;
    const t = setInterval(
      () =>
        api<{ progress: string }>(url + "/selection")
          .then((x) => setStep(x.progress))
          .catch(() => {}),
      1300,
    );
    return () => clearInterval(t);
  }, [running]);
  async function run(action: string, text = request) {
    if (locked) return;
    setStep("");
    setError("");
    setConfirm(false);
    if (action === "propose" && data?.proposal)
      setData({ ...data, proposal: undefined });
    setRunning(action);
    try {
      const x = await api<Data>(url + "/design", {
        ...base,
        stamp: data?.stamp ?? d.stamp,
        action,
        request: text,
        token: action === "apply_change" ? data?.proposal?.token || "" : "",
        digest: data?.digest ?? "",
        drawMode: action === "create_local" ? drawMode : undefined,
        consent: action === "create_local" ? "new_local_draft" : "",
      });
      setData(x);
      if (action === "propose" && text.startsWith("试算/")) {
        setTab("图纸");
        requestAnimationFrame(() =>
          scroll.current
            ?.querySelector(".scChanges")
            ?.scrollIntoView({ block: "start" }),
        );
      }
      if (["apply_change", "undo_change", "compile"].includes(action)) {
        setTarget({});
        setRequest("");
        scroll.current?.scrollTo(0, 0);
        setTab(x.sheet?.errors.length ? "复核" : "图纸");
      }
    } catch (e) {
      if (action === "propose" && text.startsWith("试算/")) setRequest("");
      setError((e as Error).message);
    } finally {
      try {
        await refresh();
      } finally {
        setRunning("");
      }
    }
  }
  const verified = !!data?.verified;
  const reviewCount = data?.issues?.length || 0;
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30000);
    return () => clearInterval(timer);
  }, []);
  const priced =
    data?.bom.filter(
      (d) => d.quote?.subtotal != null && !expired(d.quote.time, now),
    ) ?? [];
  const extra = (data?.bom ?? [])
    .flatMap(({ code, quote: q }) =>
      q && q.need > 0 && q.buy > q.need ? [{ ...q, code }] : [],
    )
    .sort((a, b) => b.buy / b.need - a.buy / a.need);
  const top = extra[0];
  const label =
    running === "audit"
      ? "模型正在复核"
      : running === "evidence"
        ? "正在核对原厂文档"
        : running === "requote"
          ? "正在核对供货"
          : running === "create_local"
            ? "嘉立创 · " + drawingModes[drawMode].name
            : running === "sheet"
              ? "正在核对工程文件"
              : "正在查库与生成";
  return (
    <div className="sch">
      <header>
        <div className="scRow">
          <span className="scOver">04 / 07　·　V{version}</span>
          <span className={"scFlag " + (verified ? "good" : "")}>
            {verified
              ? "回读一致"
              : s?.errors.length
                ? "连线待修正"
                : s
                  ? "待验证"
                  : "未生成"}
          </span>
          <select
            aria-label="绘图来源"
            disabled={locked}
            value={mode}
            onChange={(e) => {
              setTarget({});
              setRequest("");
              setMode(e.target.value);
              setData(undefined);
              setTab("图纸");
              setConfirm(false);
            }}
          >
            <option value="auto">项目自动草案</option>
            <option value="manual">项目连接表</option>
            <option value="f407">独立 STM32F407 样例</option>
            <option value="climate">独立温湿度显示样例</option>
            <option value="ttl">独立 USB 串口样例</option>
            <option value="led">独立 LED 样例</option>
          </select>
        </div>
        <div className="scRow">
          <h2>{s?.title || "原理图工作台"}</h2>
          {s && (
            <button title="导出草案 JSON" onClick={() => download(data!)}>
              <FileDown />
              导出
            </button>
          )}
          <button
            className={s ? "" : "scPrimary"}
            disabled={locked || !data}
            onClick={() => run("compile")}
          >
            <RefreshCw />
            {s ? "重新生成" : "查库并生成"}
          </button>
        </div>
        {s ? (
          <small>
            {s.pages.length} 页　 /　{s.parts.length} 个器件　 /　{" "}
            {Object.keys(s.nets).length} 条网络　 /　 {s.nc.length} 个未接脚　
            ·　 仅供评审
          </small>
        ) : (
          <p>
            沿用当前方案和引脚分配。生成时在后台查嘉立创器件库，不调用模型。
          </p>
        )}
      </header>
      {running && (
        <div className="scStatus" role="status">
          <LoaderCircle />
          {running === "create_local" && step
            ? label + " · " + step
            : step || label}
        </div>
      )}
      {error && (
        <div role="alert" className="scWarn">
          {error}{" "}
          <button
            onClick={() => {
              setError("");
              void refresh();
            }}
          >
            刷新项目
          </button>
        </div>
      )}
      {data && (
        <>
          {s && (
            <div className="scRow scTabs">
              {tabs.map(([name, Icon]) => (
                <button
                  aria-pressed={tab === name}
                  key={name}
                  onClick={() => {
                    setTab(name);
                    scroll.current?.scrollTo(0, 0);
                  }}
                >
                  <Icon />
                  {name}{" "}
                  {name === "复核"
                    ? reviewCount
                    : name === "物料"
                      ? data.bom.length
                      : ""}
                </button>
              ))}
            </div>
          )}
          <div className="scScroll" ref={scroll}>
            {!s && (
              <section className="scStart">
                <CircuitBoard />
                <h3>
                  {data.stale
                    ? "上游数据已变化，请重新生成"
                    : "先看连接，再写工程"}
                </h3>
                <p>
                  {sample
                    ? "此样例独立查库、生成和验证。与当前项目的选型及物料分开保存。"
                    : mode === "manual"
                      ? "按绘图准备中的位号和网络绘制。可返回选型修改逐脚网络，空白脚位会阻止写入。"
                      : "支持 STM32F103C8T6、STM32F407VET6TR、DRV8833、AHT20、AP63203 等指定料号组合。其他组合沿用绘图准备中的逐脚网络。"}
                </p>
                {!sample && (
                  <button onClick={toDesign}>
                    查看选型与绘图准备 <ArrowRight />
                  </button>
                )}
              </section>
            )}
            {s && (
              <DesignLab
                visible={tab === "设计核算"}
                key={data.digest}
                docs={data.documents || []}
                rules={data.rules}
                onVerify={() => run("evidence")}
                onPreview={(q) => {
                  setRequest(q);
                  void run("propose", q);
                }}
                blocked={locked}
                editable={mode === "auto"}
                custom={!s.template}
                calculations={s.calculations || []}
                nets={Object.keys(s.nets)}
                onLocate={(net, ref) => locate({ net, ref })}
                pages={s.pages}
              />
            )}
            {s && tab === "图纸" && (
              <>
                <Canvas
                  key={data.digest}
                  sheet={s}
                  data={data}
                  target={target}
                  toDesign={toDesign}
                />
                {!!(data.changes.length || data.undo || data.proposal) && (
                  <section className="scChanges">
                    <div className="scRow">
                      <h3>调整草案</h3>
                      <small>缺料号时后台查库，确认后更新草案</small>
                      {data.undo && (
                        <button
                          disabled={locked}
                          onClick={() => run("undo_change")}
                        >
                          撤销上次调整
                        </button>
                      )}
                    </div>
                    {request.startsWith("试算/") && data.proposal ? (
                      <p>
                        按设计核算的输入条件试配，确认前请核对下方的位号和参数。
                      </p>
                    ) : (
                      <form
                        className="scRow"
                        onSubmit={(e) => {
                          e.preventDefault();
                          if (request.trim()) run("propose");
                        }}
                      >
                        <input
                          aria-label="修改要求"
                          placeholder="例如，增加 2S 降压和模拟输入滤波"
                          maxLength={240}
                          value={request}
                          disabled={locked}
                          onChange={(e) => {
                            setRequest(e.target.value);
                            setData({ ...data, proposal: undefined });
                          }}
                        />
                        <button
                          className="scPrimary"
                          disabled={locked || !request.trim()}
                        >
                          比较改动
                        </button>
                      </form>
                    )}
                    <div className="scRow">
                      {data.changes.map((x) => (
                        <button
                          key={x.key}
                          disabled={locked}
                          onClick={() => {
                            setRequest(x.label);
                            run("propose", x.label);
                          }}
                        >
                          {x.label}
                        </button>
                      ))}
                    </div>
                    {data.proposal && (
                      <article>
                        <b>
                          涉及 {data.proposal.rows.length} 个位号　
                          {data.proposal.affected.join(" / ")}
                        </b>
                        {data.proposal.errors.map((x, i) => (
                          <p key={i} className="scDanger">
                            {x}
                          </p>
                        ))}
                        {data.proposal.notes.map((x, i) => (
                          <p key={i}>{x}</p>
                        ))}
                        {!data.proposal.rows.length &&
                          !data.proposal.errors.length && (
                            <p>新参数与现有器件和连线相同，无需修改。</p>
                          )}
                        <div className="scDiff">
                          {data.proposal.rows.map((x) => (
                            <div key={x.ref}>
                              <strong>{x.ref}</strong>
                              <div>
                                {x.before || "新增"} → {x.after || "移除"}
                                {x.pins.map((i) => (
                                  <small key={i}>{i}</small>
                                ))}
                              </div>
                            </div>
                          ))}
                        </div>
                        <div className="scRow">
                          <button
                            onClick={() => {
                              setData({ ...data, proposal: undefined });
                              if (request.startsWith("试算/")) {
                                setTab("设计核算");
                                scroll.current?.scrollTo(0, 0);
                              }
                              setRequest("");
                            }}
                          >
                            {request.startsWith("试算/")
                              ? "返回调整参数"
                              : "取消"}
                          </button>
                          <button
                            disabled={
                              locked ||
                              !!data.proposal.errors.length ||
                              !data.proposal.rows.length
                            }
                            className="scPrimary"
                            onClick={() => run("apply_change")}
                          >
                            确认修改草案
                          </button>
                          <small>保留原工程。新版需重新核价和验证。</small>
                        </div>
                      </article>
                    )}
                  </section>
                )}
                <section className="scDetails">
                  <h3>范围与假设 · {data.digest.slice(0, 8)}</h3>
                  {!!data.proposedPins?.length && (
                    <article>
                      <b>本版新增引脚建议 · 未替换主控试排</b>
                      {data.proposedPins.map((x) => (
                        <p key={x.number}>
                          {x.pin}（{x.number} 脚）　{x.id}　{x.fn}
                        </p>
                      ))}
                    </article>
                  )}
                  {s.notes.map((n) => (
                    <p key={n}>{n}</p>
                  ))}
                  {s.sources.map((link) => (
                    <a
                      href={link.url}
                      key={link.url}
                      target="_blank"
                      rel="noreferrer"
                    >
                      {link.label}
                      <ExternalLink />
                    </a>
                  ))}
                </section>
              </>
            )}
            {s && tab === "物料" && (
              <>
                <section>
                  <div className="scRow">
                    <h3>
                      {data.quantity} 块板 · {data.bom.length} 种物料
                    </h3>
                    <button onClick={() => exportBom(data)}>
                      <FileDown />
                      导出物料
                    </button>
                    <button disabled={locked} onClick={() => run("requote")}>
                      <RefreshCw />
                      查立创供货
                    </button>
                  </div>
                  <p>
                    {priced.length
                      ? "有报价小计 " +
                        money(
                          priced.reduce(
                            (sum, i) => sum + i.quote!.subtotal!,
                            0,
                          ),
                        ) +
                        " · "
                      : ""}
                    {data.bom.length - priced.length}{" "}
                    种待询价，按起订量和包装倍数合并。合并全图器件，未计运费与板外设备。
                  </p>
                  {top && (
                    <details className="scSurplus">
                      <summary>
                        {extra.length} 种物料超出净需求 · 优先核对 {top.code}
                      </summary>
                      <p>
                        按采购量与需求量之比排序。先核实能否拆零、是否有其他包装，再考虑替代料。下列数量来自查询时的起订和包装信息。
                      </p>
                      {extra.map((item) => (
                        <div key={item.code}>
                          <b>{item.code}</b>　净需 {item.need}，按包装需{" "}
                          {item.buy}，多出 {item.buy - item.need} {item.unit}{" "}
                          {expired(item.time, now) ? "· 待刷新" : ""}
                        </div>
                      ))}
                    </details>
                  )}
                  <small>
                    点击查询仅发送全图器件编号。报价与库存均为查询时快照。
                  </small>
                </section>
                {data.bom.map(
                  ({ code, model, package: pkg, refs, quote: b, url }) => (
                    <section key={code}>
                      <div className="scRow">
                        <b>{model}</b>
                        {url ? (
                          <a href={url} rel="noreferrer" target="_blank">
                            {code}
                            <ExternalLink />
                          </a>
                        ) : (
                          <small>{code}</small>
                        )}
                        <strong>
                          {b && expired(b.time, now)
                            ? "待刷新"
                            : money(b?.subtotal)}
                        </strong>
                      </div>
                      <p>
                        {refs.join(" · ")}　{pkg}　× {refs.length} / 板
                      </p>
                      {b ? (
                        <>
                          <p>
                            {expired(b.time, now) ? "历史库存" : "库存"}{" "}
                            {b.stock || "未知"}　净需 {b.need}　起订{" "}
                            {b.moq ?? "未知"}　按包装折算 {b.buy} {b.unit}
                          </p>
                          <small>
                            {stamp(b.time)}　{b.flags.join(" · ")}　{b.smt}　
                            {b.lifecycle}
                            {b.tiers?.length > 0 && (
                              <div>
                                已返回价档　
                                {b.tiers
                                  .map(
                                    (t) =>
                                      t.start +
                                      (t.end ? "–" + t.end : "+") +
                                      (b.unit || "件") +
                                      " × " +
                                      money(t.price),
                                  )
                                  .join("　/　")}
                                {b.subtotal == null && b.buy < b.tiers[0].start
                                  ? "　未覆盖本批数量"
                                  : ""}
                              </div>
                            )}
                          </small>
                        </>
                      ) : (
                        <small>尚无匹配的商城数据</small>
                      )}
                    </section>
                  ),
                )}
                <i>{data.notice}</i>
              </>
            )}
            {s && tab === "复核" && (
              <>
                {s.template && s.parts.some((p) => p.code === "C50506") && (
                  <DriveCheck
                    key={data.digest}
                    blocked={s.parts.some((p) => p.code === "C154551")}
                    locate={(net) => locate({ net })}
                  />
                )}
                {!!s.errors.length && (
                  <section>
                    <h3>写入前需处理 · {s.errors.length}</h3>
                    {s.errors.map((x, i) => (
                      <p key={i} className="scDanger">
                        {x}
                      </p>
                    ))}
                  </section>
                )}
                {!sample && (
                  <>
                    <section>
                      <div className="scRow">
                        <h3>优先处理</h3>
                        <button disabled={locked} onClick={() => run("audit")}>
                          <ScanSearch />
                          模型复核
                        </button>
                      </div>
                      <small>
                        发送全图网络、料号和项目约束。
                        {provider === "codex" ? "使用当前订阅" : "使用付费 API"}
                        ，最多列三项建议。
                      </small>
                      {!!data.questions?.length && (
                        <div className="scQuestions">
                          <b>先确认这几件事</b>
                          {data.questions.map((q, i) => (
                            <p key={i}>
                              {i + 1}　{q}
                            </p>
                          ))}
                          <button onClick={toDesign}>
                            回到选型补充资料 <ArrowRight />
                          </button>
                        </div>
                      )}
                      {data.audit.checks?.map((x, i) => (
                        <article key={i}>
                          <b>
                            {i + 1}　{data.names[x.module]}
                          </b>
                          <p>{x.issue}</p>
                          <p>{x.action}</p>
                          {x.question && <strong>{x.question}</strong>}
                        </article>
                      ))}
                    </section>
                    <section className="scChecklist">
                      <div className="scRow">
                        <h3>本版核对 · {data.blocks.length} 项上游待处理</h3>
                        <button onClick={toDesign}>
                          编辑连接 <ChevronRight />
                        </button>
                      </div>
                      {!!data.resolved?.length && (
                        <details className="scPassed">
                          <summary>
                            回读已核对 {data.resolved.length} 项结构提示
                          </summary>
                          {data.resolved.map((x, i) => (
                            <p key={i}>
                              {x.text} · {x.evidence}
                            </p>
                          ))}
                        </details>
                      )}
                      <small>
                        仅核对本版连接。选型、故障处理和实物验证需分别确认。
                      </small>
                      {["冲突", "待决定", "待查证", "优化"].map((severity) => {
                        const rows = (data.issues || []).filter(
                          (t) => t.severity === severity,
                        );
                        return rows.length ? (
                          <details
                            key={severity}
                            open={severity === "冲突" || severity === "待决定"}
                          >
                            <summary>
                              {severity}　{rows.length}
                            </summary>
                            {rows.map((x, i) => (
                              <article key={i}>
                                <b>
                                  {data.names[x.module] || "整板"}　{x.text}
                                </b>
                                <p>{x.action}</p>
                                {(x.ref || x.net) && (
                                  <button onClick={() => locate(x)}>
                                    定位 {x.ref} {x.net} <ArrowRight />
                                  </button>
                                )}
                              </article>
                            ))}
                          </details>
                        ) : null;
                      })}
                      {!!data.cases?.length && (
                        <details>
                          <summary>供电工况 · {data.cases.length} 组</summary>
                          {data.cases.map((x) => (
                            <article key={x.title}>
                              <b>
                                {x.title} ·{" "}
                                {x.state === "pass"
                                  ? "已算"
                                  : x.state === "fail"
                                    ? "冲突"
                                    : "待核对"}
                              </b>
                              <p>
                                超限 {x.failed.length} 路　缺数据{" "}
                                {x.pending.length} 路
                              </p>
                              <small>{x.assumptions.join("　")}</small>
                            </article>
                          ))}
                        </details>
                      )}
                      {!!data.wires?.length && (
                        <details>
                          <summary>供电和信号 · {data.wires.length} 条</summary>
                          {data.wires.map((w, i) => (
                            <article key={i}>
                              <b>
                                {w.label} ·{" "}
                                {w.state === "pass"
                                  ? "已算"
                                  : w.state === "fail"
                                    ? "冲突"
                                    : "待核对"}
                              </b>
                              <p>
                                {data.names[w.source]} → {data.names[w.target]}
                              </p>
                              <p>{[...w.errors, ...w.missing].join(" / ")}</p>
                            </article>
                          ))}
                        </details>
                      )}
                    </section>
                  </>
                )}
                <section>
                  <h3>全图未接引脚 · {s.nc.length}</h3>
                  <p>{s.nc.join("　") || "无"}</p>
                </section>
              </>
            )}
            {(!s || tab === "复核") && !!data.candidates.length && (
              <section>
                <h3>选型取舍 · 按每板 1 件试算</h3>
                <p>
                  仅比较通过初筛的候选。综合优先考虑查证项，稳妥优先考虑在产和供货标记。结果不会替换已选器件。
                </p>
                {data.candidates.map((c, i) => (
                  <article key={i}>
                    <b>
                      {data.names[c.module]} · {c.count} 个候选
                    </b>
                    <div className="scOptions">
                      {(
                        [
                          ["经济", c.cost],
                          ["综合", c.balanced],
                          ["稳妥", c.reliable],
                        ] as const
                      ).map(([name, opt]) => (
                        <div key={name}>
                          <strong>{name}</strong>
                          <p>{opt?.model || "无可比报价"}</p>
                          <small>
                            {opt
                              ? money(opt.total) +
                                " · 查证 " +
                                opt.verified +
                                " 项"
                              : "待刷新"}
                          </small>
                        </div>
                      ))}
                    </div>
                    {c.incomplete && (
                      <small>部分报价缺失或过期，无法确定最低总价。</small>
                    )}
                  </article>
                ))}
                <i>{data.notice}</i>
              </section>
            )}
          </div>
          {s && (
            <footer>
              {confirm && (
                <div className="scApproval">
                  <div className="scRow">
                    <b>新建本地嘉立创工程</b>
                    <small>
                      {s.pages.length} 页 · {reviewCount} 项复核提示
                    </small>
                  </div>
                  <fieldset
                    className="scModes"
                    aria-label="绘图方式"
                    disabled={locked}
                  >
                    {(Object.keys(drawingModes) as DrawMode[]).map((key) => (
                      <label key={key}>
                        <input
                          type="radio"
                          name="drawMode"
                          checked={drawMode === key}
                          onChange={() => setDrawMode(key)}
                        />
                        {drawingModes[key].name}
                      </label>
                    ))}
                  </fieldset>
                  <p aria-live="polite">
                    {drawingModes[drawMode].note}
                    {drawMode !== "background" &&
                      "请等回读结束再编辑或切换图页。"}
                  </p>
                  <small>
                    通过 CLI 新建并回读，不接管鼠标键盘，不覆盖旧工程。
                  </small>
                  {!!s.notes.length && (
                    <details>
                      <summary>草案说明与限制 · {s.notes.length} 条</summary>
                      {s.notes.map((note, i) => (
                        <p key={i}>{note}</p>
                      ))}
                    </details>
                  )}
                  <div className="scRow">
                    <button onClick={() => setConfirm(false)}>取消</button>
                    <button
                      className="scPrimary"
                      disabled={locked}
                      onClick={() => run("create_local")}
                    >
                      确认新建并验证
                    </button>
                  </div>
                </div>
              )}
              {r && (
                <details className="scResult">
                  <summary>
                    {verified ? "回读一致" : "验证未通过"} · {r.count} 个器件 /{" "}
                    {r.pins} 脚 / {r.nets} 条网络
                  </summary>
                  <p>
                    {drawingModes[r.drawMode ?? "background"].name} ·
                    嘉立创专业版 {r.client}　常规 DRC{" "}
                    {r.drc ? "通过" : "待处理"}　重叠 {r.overlaps}　格式警告{" "}
                    {r.warnings}
                  </p>
                  {r.errors.map((e, i) => (
                    <p key={i} className="scDanger">
                      {e}
                    </p>
                  ))}
                  <code>{r.path}</code>
                  <p>
                    用嘉立创打开
                    .eprj3，备份时保留整个文件夹。工作台保存生成时的草案，嘉立创里的手动修改不会同步到草案。
                  </p>
                  {r.preview && (
                    <p>
                      同一目录内可查看 schematic.png
                      {s.pages.length > 1 ? " 和 P2 起的各页预览" : ""}。
                    </p>
                  )}
                  <button
                    onClick={async () => {
                      try {
                        await navigator.clipboard.writeText(r.path);
                      } catch {
                        setError("请手动复制上方工程路径。");
                      }
                    }}
                  >
                    复制路径
                  </button>
                  <button
                    disabled={locked || !!data.proposal}
                    onClick={() => run("sheet", "")}
                  >
                    <RefreshCw />
                    检查文件变动
                  </button>
                </details>
              )}
              {!confirm && (
                <div className="scRow">
                  <span>
                    {verified ? <CheckCircle2 /> : <TriangleAlert />}
                    {verified
                      ? "连接已核对，仍需电气与实物验证"
                      : s.errors.length
                        ? "先解决连线或查库问题"
                        : "仅创建独立评审草案"}
                  </span>
                  {!verified && (
                    <button
                      className="scPrimary"
                      disabled={locked || !s.parts.length || !!data.proposal}
                      onClick={() =>
                        s.errors.length ? setTab("复核") : setConfirm(true)
                      }
                    >
                      {s.errors.length ? "查看问题" : "生成嘉立创工程"}
                      <ArrowRight />
                    </button>
                  )}
                </div>
              )}
            </footer>
          )}
        </>
      )}
    </div>
  );
}
