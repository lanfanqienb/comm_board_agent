import { useEffect, useRef, useState, useMemo } from "react";
import {
  ArrowRight,
  ArrowLeftRight,
  Cable,
  Check,
  ChevronDown,
  ChevronRight,
  CircleDot,
  ClipboardList,
  Download,
  FileCheck2,
  GitBranch,
  History,
  Layers3,
  Maximize2,
  Minimize2,
  Network,
  PanelRightClose,
  Pencil,
  Plus,
  Trash2,
  Zap,
} from "lucide-react";
import type { Detail } from "./api";
import {
  wireType,
  powerPaths,
  resourceRows,
  positions,
  progressCounts,
  relates,
  wireNames,
  type Block,
  type Change,
  type Snapshot,
  type Wire,
  type Architecture,
} from "./system";

import { Batch } from "./Batch";
import { Board } from "./BoardReview";
import { Schematic } from "./Schematic";
import { Design, type DesignProps } from "./Design";
import { PartsDesk, PartsOverview } from "./PartsDesk";
import type { Entry } from "./parts";
function Diagram({
  doc,
  select,
  focus,
}: {
  doc: Architecture;
  select: (id: string) => void;
  focus: string;
}) {
  const { points, height, hub } = useMemo(() => positions(doc), [doc]);
  const [zoom, setZoom] = useState(1);
  const [picked, pick] = useState<Wire | null>(null);
  const drag = useRef<{ x: number; y: number } | null>(null);
  const canvas = useRef<HTMLDivElement>(null);
  // Separate arrowheads on the same face, including parallel and return paths.
  function port(id: string, w: Wire) {
    const at = points.get(id)!;
    const other = (e: Wire) =>
      points.get(e.source === id ? e.target : e.source)!;
    const side = (e: Wire) => Math.sign(other(e).x - at.x);
    const neighbors = links
      .filter((e) => relates(e, id) && side(e) === side(w))
      .sort((a, b) => other(a).y - other(b).y);
    return (
      at.y +
      (neighbors.indexOf(w) - (neighbors.length - 1) / 2) *
        Math.min(19, 44 / Math.max(1, neighbors.length - 1))
    );
  }
  const routes = useMemo(() => powerPaths(doc), [doc]);
  const labels: { x: number; y: number }[] = [];
  const reset = () => {
    setZoom(1);
    canvas.current?.scrollTo(0, 0);
    pick(null);
  };
  const visibleLayers = [
    "全部",
    "信号",
    "供电",
    ...["通信", "控制", "反馈"].filter((l) =>
      doc.links.some((w) => wireType(w) === l),
    ),
  ];
  const [layer, setLayer] = useState("全部");
  const links = doc.links.filter(
    (w) =>
      layer === "全部" ||
      (layer === "信号" ? w.kind !== "power" : layer === wireType(w)),
  );
  const [hover, setHover] = useState("");
  const active = hover || (picked ? "" : focus);
  const lit = (w: Wire) =>
    active ? relates(w, active) : !picked || w === picked;
  const names = new Map(doc.modules.map((m) => [m.id, m.name]));
  function shortened(s: string, n: number) {
    return s.length > n ? s.slice(0, n - 1) + "…" : s;
  }
  return (
    <section className="sysSheet topology">
      <header>
        <Network />
        <b>系统框图</b>
        <div className="seg">
          {visibleLayers.map((l) => (
            <button
              key={l}
              aria-pressed={layer === l}
              onClick={() => {
                pick(null);
                setLayer(l);
              }}
            >
              {l}
            </button>
          ))}
        </div>
      </header>
      <div
        className="canvas"
        ref={canvas}
        onPointerDown={(e) => {
          if (
            e.button === 0 &&
            e.pointerType === "mouse" &&
            !(e.target as Element).closest("[role=button]")
          ) {
            drag.current = {
              x: e.clientX + e.currentTarget.scrollLeft,
              y: e.clientY + e.currentTarget.scrollTop,
            };
            e.currentTarget.setPointerCapture(e.pointerId);
          }
        }}
        onPointerMove={(e) => {
          if (drag.current)
            e.currentTarget.scrollTo(
              drag.current.x - e.clientX,
              drag.current.y - e.clientY,
            );
        }}
        onLostPointerCapture={() => {
          drag.current = null;
        }}
      >
        <svg
          className="board"
          style={
            zoom === 1
              ? undefined
              : {
                  width: zoom * 100 + "%",
                  minWidth: zoom * 590,
                  maxWidth: "none",
                }
          }
          viewBox={"0 0 820 " + height}
          aria-label="系统模块和连接方向"
        >
          <defs>
            {["power", "data"].map((k) => (
              <marker
                key={k}
                id={"tip-" + k}
                viewBox="0 0 10 10"
                refX="9"
                refY="5"
                markerWidth="6"
                markerHeight="6"
                orient="auto-start-reverse"
              >
                <path
                  d="M0 0 L10 5 L0 10 Z"
                  fill={k === "power" ? "#bd7824" : "#51869b"}
                />
              </marker>
            ))}
          </defs>
          {links.map((w, i) => {
            const a = points.get(w.source)!,
              b = points.get(w.target)!;
            const power = w.kind === "power",
              dir = Math.sign(b.x - a.x);
            const x = a.x + dir * 82,
              y = port(w.source, w),
              u = b.x - dir * 82,
              v = port(w.target, w);
            const span = Math.abs(b.x - a.x);
            const side = a.x < 410 ? -1 : 1;
            const lane = side < 0 ? 20 + (i % 4) * 7 : 800 - (i % 4) * 7;
            const dy = Math.sign(b.y - a.y);
            const cross = links.filter(
              (e) =>
                Math.abs(points.get(e.source)!.x - points.get(e.target)!.x) >
                300,
            );
            const top = (e: Wire) =>
              points.get(e.source)!.y + points.get(e.target)!.y < height;
            const lanes = cross.filter((e) => top(e) === top(w));
            const channel =
              12 +
              (lanes.indexOf(w) + 1) *
                Math.min(17, 39 / Math.max(1, lanes.length));
            const crossY = top(w) ? channel : height - channel;
            const path =
              span === 0
                ? "M" +
                  (a.x + side * 82) +
                  " " +
                  y +
                  " C" +
                  lane +
                  " " +
                  y +
                  " " +
                  lane +
                  " " +
                  (y + dy * 8) +
                  " " +
                  lane +
                  " " +
                  (y + dy * 19) +
                  " V" +
                  (v - dy * 19) +
                  " Q" +
                  lane +
                  " " +
                  v +
                  " " +
                  (b.x + side * 82) +
                  " " +
                  v
                : span > 300
                  ? "M" +
                    x +
                    " " +
                    y +
                    " C" +
                    (x + dir * 60) +
                    " " +
                    y +
                    " " +
                    (x + dir * 35) +
                    " " +
                    crossY +
                    " " +
                    (x + dir * 95) +
                    " " +
                    crossY +
                    " H" +
                    (u - dir * 95) +
                    " C" +
                    (u - dir * 35) +
                    " " +
                    crossY +
                    " " +
                    (u - dir * 60) +
                    " " +
                    v +
                    " " +
                    u +
                    " " +
                    v
                  : "M" +
                    x +
                    " " +
                    y +
                    " C" +
                    (x + dir * 50) +
                    " " +
                    y +
                    " " +
                    (u - dir * 50) +
                    " " +
                    v +
                    " " +
                    u +
                    " " +
                    v;
            const tx = (x + u) / 2,
              ty = span > 300 ? crossY : (y + v) / 2;
            const label = shortened(w.label, 7);
            const showLabel =
              span > 0 &&
              lit(w) &&
              !labels.some(
                (l) => Math.abs(l.x - tx) < 98 && Math.abs(l.y - ty) < 16,
              );
            if (showLabel) labels.push({ x: tx, y: ty });
            const toggle = () => pick(picked === w ? null : w);
            const marker = "url(#tip-" + (power ? "power" : "data") + ")";
            return (
              <g
                key={i}
                opacity={lit(w) ? 1 : 0.15}
                className="sysWire"
                role="button"
                tabIndex={0}
                aria-label={
                  "查看连接 " +
                  names.get(w.source) +
                  " " +
                  w.label +
                  " " +
                  names.get(w.target)
                }
                aria-pressed={picked === w}
                onClick={toggle}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    toggle();
                  }
                }}
              >
                <title>
                  {names.get(w.source)} · {w.label} · {names.get(w.target)}
                </title>
                <path
                  d={path}
                  stroke="transparent"
                  strokeWidth="12"
                  fill="none"
                />
                <path
                  d={path}
                  stroke={power ? "#bd7824" : "#51869b"}
                  fill="none"
                  strokeWidth={picked === w ? 3.1 : 1.7}
                  strokeDasharray={power ? "5 3" : undefined}
                  markerEnd={marker}
                  markerStart={w.kind === "bus" ? marker : undefined}
                />
                {showLabel && (
                  <text
                    className="wireLabel"
                    x={tx}
                    y={ty + 4}
                    textAnchor="middle"
                    fill={power ? "#98621e" : "#33596b"}
                  >
                    {label}
                  </text>
                )}
              </g>
            );
          })}
          {doc.modules.map((m, i) => {
            const { x, y } = points.get(m.id)!;
            const selected =
              active === m.id || (!!picked && relates(picked, m.id));
            const dim = active
              ? active !== m.id &&
                !links.some((e) => relates(e, active) && relates(e, m.id))
              : picked
                ? !selected
                : layer !== "全部" && !links.some((e) => relates(e, m.id));
            return (
              <g
                role="button"
                tabIndex={0}
                key={m.id}
                opacity={dim ? 0.36 : 1}
                aria-label={"查看模块 " + m.name}
                onClick={() => select(m.id)}
                onMouseEnter={() => setHover(m.id)}
                onMouseLeave={() => setHover("")}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    select(m.id);
                  }
                }}
                transform={"translate(" + x + " " + y + ")"}
                className={
                  "graphNode" +
                  (selected ? " selected" : m.id === hub ? " hub" : "")
                }
              >
                <title>{m.name + " · " + m.role}</title>
                <rect x="-81" y="-29" width="162" height="58" rx="10" />
                <text y="-3" textAnchor="middle">
                  {shortened(m.name, 10)}
                </text>
                <text y="16" textAnchor="middle" className="sub">
                  {String(i + 1).padStart(2, "0")} ·{" "}
                  {doc.links.filter((e) => relates(e, m.id)).length} 条连接
                </text>
              </g>
            );
          })}
        </svg>
      </div>
      <footer>
        <i />
        信号与数据 <i />
        供电 <span>选择连线或模块查看详情</span>
        <div className="mapZoom">
          <button
            aria-label="缩小框图"
            disabled={zoom <= 0.75}
            onClick={() => setZoom(zoom - 0.25)}
          >
            −
          </button>
          <button aria-label="重置框图" title="重置框图" onClick={reset}>
            {zoom * 100}%
          </button>
          <button
            aria-label="放大框图"
            disabled={zoom >= 3}
            onClick={() => setZoom(zoom + 0.25)}
          >
            ＋
          </button>
        </div>
      </footer>
      {picked && (
        <div className="wirePicked">
          <button className="link" onClick={() => pick(null)}>
            取消高亮
          </button>
          <strong>
            {wireType(picked)} · {picked.label}
          </strong>
          <Connection wire={picked} doc={doc} select={select} />
        </div>
      )}
      {layer === "供电" && (
        <div className="powerTree">
          <b>供电树</b> · {routes.length} 条路径
          {routes.map(({ wire, depth, loop }, i) => (
            <div key={i} style={{ marginLeft: Math.min(5, depth) * 12 }}>
              <button className="link" onClick={() => pick(wire)}>
                {names.get(wire.source)} → {names.get(wire.target)}　
                {wire.label}
              </button>
              {loop && <strong> 检查供电回路</strong>}
              <p>{wire.detail || "预算待核对"}</p>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function Notes({ title, list }: { title: string; list: string[] }) {
  return list.length ? (
    <div className="sheetNotes">
      <b>{title}</b>
      <ul>
        {list.map((s, i) => (
          <li key={i}>{s}</li>
        ))}
      </ul>
    </div>
  ) : null;
}

function Connection({
  wire: w,
  doc,
  select,
}: {
  wire: Wire;
  doc: Architecture;
  select: (id: string) => void;
}) {
  const node = (id: string) => (
    <button onClick={() => select(id)}>
      {doc.modules.find((m) => m.id === id)?.name}
    </button>
  );
  return (
    <div className={"connection " + w.kind}>
      <div>
        {node(w.source)}
        {w.kind === "bus" ? <ArrowLeftRight /> : <ArrowRight />}
        {node(w.target)}
        <em>{w.label}</em>
      </div>
      {w.detail && <p>{w.detail}</p>}
    </div>
  );
}

function Editor({
  plan,
  block,
  submit,
  cancel,
  disabled,
}: {
  plan: Snapshot;
  block?: Block;
  submit: (v: Change) => void;
  cancel: () => void;
  disabled: boolean;
}) {
  const doc = plan.architecture;
  const [links, setLinks] = useState(doc.links);
  const [modules, setModules] = useState(doc.modules);
  const [removed, setRemoved] = useState<string[]>([]);
  const patchBlock = (id: string, patch: Partial<Block>) =>
    setModules(modules.map((m) => (m.id === id ? { ...m, ...patch } : m)));
  const [refs, setRefs] = useState(block?.refs || []);
  const rows = (
    title: string,
    name: string,
    value: string | string[],
    limit = 600,
  ) => (
    <label>
      {title}
      {Array.isArray(value) && <small>每行一项</small>}
      <textarea
        name={name}
        maxLength={Array.isArray(value) ? 14400 : limit}
        rows={name === "name" ? 1 : 2}
        required={["name", "role", "summary"].includes(name)}
        defaultValue={Array.isArray(value) ? value.join("\n") : value}
      />
    </label>
  );
  return (
    <form
      className="sysSheet sysEdit"
      onSubmit={(e) => {
        e.preventDefault();
        const data = new FormData(e.currentTarget);
        const val = (key: string) => String(data.get(key) || "").trim();
        const lines = (key: string) =>
          val(key)
            .split("\n")
            .map((s) => s.trim())
            .filter(Boolean);
        submit(
          block
            ? {
                action: "edit",
                module: {
                  id: block.id,
                  name: val("name"),
                  role: val("role"),
                  resources: lines("resources"),
                  alternative: val("alternative"),
                  checks: lines("checks"),
                  refs,
                },
                links,
              }
            : {
                action: "edit",
                modules,
                summary: val("summary"),
                assumptions: lines("assumptions"),
                validation: lines("validation"),
                links,
              },
        );
      }}
    >
      <header>
        <Pencil />
        <b>{block ? "修改模块 · " + block.name : "修改系统架构"}</b>
      </header>
      <fieldset disabled={disabled}>
        {block ? (
          <>
            {rows("模块名称", "name", block.name, 80)}
            {rows("职责与工作方式", "role", block.role)}
            {rows("资源与约束", "resources", block.resources)}
            {rows("替代方案与取舍", "alternative", block.alternative)}
            {rows("待核对", "checks", block.checks)}
            <details>
              <summary>
                关联需求 · {refs.length} 项 <ChevronDown />
              </summary>
              {plan.sources.map((s, i) => (
                <label className="refCheck" key={s.id}>
                  <input
                    type="checkbox"
                    checked={refs.includes(i + 1)}
                    onChange={(e) =>
                      setRefs(
                        e.target.checked
                          ? [...refs, i + 1]
                          : refs.filter((r) => r !== i + 1),
                      )
                    }
                  />
                  {s.text}
                </label>
              ))}
            </details>
          </>
        ) : (
          <>
            {rows("系统方案摘要", "summary", doc.summary)}
            <details className="editModules">
              <summary>
                功能模块 · {modules.length} 项　添加或移除 <ChevronDown />
              </summary>
              {modules.map((m) => (
                <div key={m.id}>
                  <input
                    placeholder="模块名称"
                    aria-label="模块名称"
                    maxLength={80}
                    required
                    value={m.name}
                    onChange={(e) => patchBlock(m.id, { name: e.target.value })}
                  />
                  <textarea
                    placeholder="模块职责"
                    aria-label="模块职责"
                    maxLength={600}
                    required
                    value={m.role}
                    onChange={(e) => patchBlock(m.id, { role: e.target.value })}
                  />
                  <button
                    title="移除模块和关联连接"
                    type="button"
                    disabled={modules.length === 1}
                    onClick={() => {
                      setModules(modules.filter((other) => other.id !== m.id));
                      setLinks(links.filter((w) => !relates(w, m.id)));
                      if (doc.modules.some((old) => old.id === m.id))
                        setRemoved([...removed, m.name]);
                    }}
                  >
                    <Trash2 />
                  </button>
                </div>
              ))}
              <button
                type="button"
                className="link"
                disabled={modules.length >= 32}
                onClick={() =>
                  setModules([
                    ...modules,
                    {
                      id: crypto.randomUUID(),
                      name: "",
                      role: "",
                      resources: [],
                      checks: [],
                      refs: [],
                      alternative: "",
                    },
                  ])
                }
              >
                <Plus />
                添加模块
              </button>
            </details>
            {removed.length > 0 && (
              <p className="sysNotice">
                保存后将移除 {removed.join("、")} 及关联连接，可从版本记录恢复。
              </p>
            )}
            {rows("方案假设", "assumptions", doc.assumptions)}
            {rows("验收建议", "validation", doc.validation)}
          </>
        )}
        <b>供电与信号连接</b>
        {links.map((w, i) => {
          if (block && !relates(w, block.id)) return null;
          const patch = (change: Partial<Wire>) =>
            setLinks(links.map((l, j) => (j === i ? { ...l, ...change } : l)));
          const endpoint = (k: "source" | "target") => (
            <select
              aria-label={k === "source" ? "起点" : "终点"}
              value={w[k]}
              disabled={block?.id === w[k]}
              onChange={(e) => patch({ [k]: e.target.value })}
            >
              {modules.map((m) => (
                <option
                  value={m.id}
                  key={m.id}
                  disabled={m.id === w[k === "source" ? "target" : "source"]}
                >
                  {m.name}
                </option>
              ))}
            </select>
          );
          return (
            <div key={i} className="wireEdit">
              {endpoint("source")}
              <button
                type="button"
                title="交换方向"
                onClick={() => patch({ source: w.target, target: w.source })}
              >
                <ArrowRight />
              </button>
              {endpoint("target")}
              <button
                type="button"
                title="删除连接"
                onClick={() => setLinks(links.filter((_, j) => j !== i))}
              >
                <Trash2 />
              </button>
              <select
                aria-label="连接类型"
                value={w.kind}
                onChange={(e) =>
                  patch({ kind: e.target.value as Wire["kind"] })
                }
              >
                {Object.entries(wireNames).map(([key, v]) => (
                  <option value={key} key={key}>
                    {v}
                  </option>
                ))}
              </select>
              <input
                aria-label="连接名称"
                placeholder="信号或电源名称"
                maxLength={80}
                required
                value={w.label}
                onChange={(e) => patch({ label: e.target.value })}
              />
              <input
                aria-label="连接说明"
                placeholder="说明约束与核对方法"
                maxLength={600}
                value={w.detail}
                onChange={(e) => patch({ detail: e.target.value })}
              />
            </div>
          );
        })}
        {modules.length > 1 && (
          <button
            className="link"
            type="button"
            onClick={() => {
              const source = block?.id || modules[0].id;
              setLinks([
                ...links,
                {
                  source,
                  target: modules.find((m) => m.id !== source)!.id,
                  kind: "signal",
                  label: "",
                  detail: "",
                },
              ]);
            }}
          >
            <Plus />
            添加连接
          </button>
        )}
        <div className="editFoot">
          <small>仅保存到本机。修改后需重新确认方案。</small>
          <button type="button" className="outline" onClick={cancel}>
            取消
          </button>
          <button className="primary">
            <Check />
            保存新版本
          </button>
        </div>
      </fieldset>
    </form>
  );
}

function download(plan: Snapshot) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(plan.handoff, null, 2)], {
      type: "application/json",
    }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = "选型任务-V" + plan.version + ".json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function SystemPanel({
  designProps,
  d,
  plan,
  stage,
  ask,
  saved,
  boardSaved,
  batchUpdate,
  close,
  go,
  submit,
  disabled,
  alert,
  hidden,
}: {
  designProps: Pick<DesignProps, "provider" | "selection" | "refresh">;
  hidden: boolean;
  d: Detail;
  plan: Snapshot;
  stage: number;
  ask: (prompt: string) => void;
  boardSaved: (
    stamp: string,
    config: NonNullable<Detail["boardConfig"]>,
  ) => void;
  batchUpdate: (
    prev: string,
    stamp: string,
    reports: NonNullable<Detail["selections"]>,
  ) => void;
  saved: (
    stamp: string,
    parts: Entry[],
    selections?: Detail["selections"],
  ) => void;
  close: () => void;
  go: (n: number) => void;
  submit: (v: Change) => void;
  disabled: boolean;
  alert?: string;
}) {
  const [full, setFull] = useState(false);
  const [exportError, setExportError] = useState(false);
  const [target, setTarget] = useState("");
  const [designing, setDesigning] = useState(false);
  const [designBusy, setDesignBusy] = useState(false);
  const [checking, setChecking] = useState(false);
  const [batchBusy, setBatchBusy] = useState(false);
  const [editing, setEditing] = useState(false);
  useEffect(() => {
    if (stage === 3) setEditing(false);
    else {
      setChecking(false);
      setDesigning(false);
    }
  }, [stage]);
  const [history, setHistory] = useState(false);
  const scroller = useRef<HTMLDivElement>(null);
  const doc = plan.architecture;
  const { signals, power, referenced, unmatched } = progressCounts(plan);
  const block = doc.modules.find((m) => m.id === target);
  const pack = plan.handoff;
  const selection = stage === 3 && pack;
  const impact = plan.impact;
  const title = (ids: string[]) =>
    doc.modules
      .filter((m) => ids.includes(m.id))
      .map((m) => m.name)
      .join("、");
  const open = (id: string) => {
    setChecking(false);
    setDesigning(false);
    setTarget(id);
    setHistory(false);
    setEditing(false);
  };
  const navigation = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!hidden)
      navigation.current
        ?.querySelector("button[aria-current=true]")
        ?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [target, hidden, history, checking, designing]);
  useEffect(() => {
    scroller.current?.scrollTo(0, 0);
  }, [target, history, editing, stage, checking, designing]);
  const checks = Array.from(
    new Set([...(d.engineeringChecks || []), ...(d.planning?.checks || [])]),
  );
  const unknowns = d.planning?.open || [];
  const review = [
    ...new Set([
      ...unknowns,
      ...d.risks,
      ...checks,
      ...doc.modules.flatMap((m) => m.checks),
    ]),
  ];
  const resources = resourceRows(doc);
  const askHere = (s: string) => {
    setFull(false);
    ask(s);
  };
  const links = block
    ? doc.links.filter((e) => relates(e, block.id))
    : doc.links;
  const details = (w: Wire, i: number) => (
    <Connection key={i} wire={w} doc={doc} select={open} />
  );
  const toggleEdit = () => {
    setHistory(false);
    setEditing(true);
  };
  if (stage === 4 && pack) return <aside hidden={hidden} className={"systemPanel" + (full ? " fullscreen" : "")} aria-label="原理图工作台">
      <div className="sysBar">
        <div className="seg">
          <button onClick={()=>go(1)}>需求</button>
          <button onClick={()=>go(2)}>系统方案</button>
          <button onClick={()=>go(3)}>元器件选型</button>
          <button aria-pressed="true">原理图</button>
        </div>
        <button className="icon" title={full ? "还原" : "放大工作台"} onClick={()=>setFull(!full)}>{full?<Minimize2/>:<Maximize2/>}</button>
        <button className="icon" title="收起工作台" onClick={close}><PanelRightClose/></button>
      </div>
      <Schematic {...designProps} d={d} version={plan.version} disabled={disabled||designBusy||batchBusy} toDesign={()=>{setDesigning(true);go(3)}} />
    </aside>;
  return (
    <aside
      hidden={hidden}
      className={"systemPanel" + (full ? " fullscreen" : "")}
      aria-label="系统方案工作台"
    >
      <div className="sysBar">
        <div className="seg">
          <button disabled={editing} onClick={() => go(1)}>
            需求
          </button>
          <button
            disabled={editing}
            aria-pressed={!selection}
            onClick={() => go(2)}
          >
            系统方案
          </button>
          <button
            disabled={!pack || editing}
            title={pack ? "查看交接任务" : "确认系统方案后开放"}
            aria-pressed={!!selection}
            onClick={() => go(3)}
          >
            元器件选型
          </button>
          {pack && <button disabled={editing||designBusy||batchBusy} onClick={()=>go(4)}>原理图</button>}
        </div>
        <button
          className="icon"
          disabled={editing}
          title="方案版本"
          aria-pressed={history}
          onClick={() => setHistory(!history)}
        >
          <History />
        </button>
        <button
          className="icon"
          title={full ? "还原" : "放大工作台"}
          onClick={() => setFull(!full)}
        >
          {full ? <Minimize2 /> : <Maximize2 />}
        </button>
        <button className="icon" title="收起工作台" onClick={close}>
          <PanelRightClose />
        </button>
      </div>
      <div className="sysHeading">
        <div>
          <span>
            0{selection ? 3 : 2} / 07　·　V{plan.version}
          </span>
          <h2>
            {selection ? "器件选型" : "系统方案"}
            <em className={pack ? "approved" : ""}>
              {selection ? "候选比对" : pack ? "已确认" : "待确认"}
            </em>
          </h2>
        </div>
        {!editing && !history && (
          <div className="sysActions">
            {selection ? (
              <button className="outline" onClick={() => download(plan)}>
                <Download />
                导出任务
              </button>
            ) : (
              <>
                <button
                  className="outline reportAction"
                  title="导出系统方案报告（HTML）"
                  aria-label="导出系统方案报告"
                  onClick={async () => {
                    setExportError(false);
                    try {
                      const { exportSystemReport } =
                        await import("./SystemReport");
                      exportSystemReport({
                        plan,
                        goal: d.goal,
                        diagram: (
                          <Diagram doc={doc} select={() => {}} focus="" />
                        ),
                        risks: d.risks,
                        unknowns,
                        checks,
                      });
                    } catch {
                      setExportError(true);
                    }
                  }}
                >
                  <Download />
                  <span>导出方案</span>
                </button>
                <button
                  className="outline"
                  disabled={disabled}
                  onClick={toggleEdit}
                >
                  <Pencil />
                  {block ? "修改模块" : "修改方案"}
                </button>
                {pack ? (
                  <button className="primary" onClick={() => go(3)}>
                    查看选型任务
                    <ArrowRight />
                  </button>
                ) : (
                  <button
                    className="primary"
                    disabled={disabled}
                    onClick={() => submit({ action: "approve" })}
                  >
                    确认方案，进入选型
                    <ArrowRight />
                  </button>
                )}
              </>
            )}
          </div>
        )}
        <p>{d.goal}</p>
      </div>
      {exportError && (
        <div role="alert" className="sysAlert">
          方案报告导出失败，请刷新工作台后重试。
        </div>
      )}
      {alert && (
        <div role="alert" className="sysAlert">
          {alert}
        </div>
      )}
      <div className="sysBody">
        {!editing && (
          <nav ref={navigation} aria-label="方案模块">
            <button
              aria-current={!target && !history && !checking && !designing}
              onClick={() => open("")}
            >
              <Layers3 />
              {selection ? "全部任务" : "整机概览"}
            </button>
            {selection && (
              <button
                aria-current={checking && !history}
                onClick={() => {
                  open("");
                  setChecking(true);
                }}
              >
                <Layers3 />
                整板检查
              </button>
            )}
            {selection && (
              <button
                aria-current={designing && !history}
                onClick={() => {
                  open("");
                  setDesigning(true);
                }}
              >
                <Layers3 />
                设计复核
              </button>
            )}
            <small>功能模块 · {doc.modules.length}</small>
            {doc.modules.map((m, i) => (
              <button
                key={m.id}
                aria-current={m.id === target && !history}
                onClick={() => open(m.id)}
              >
                <span>{String(i + 1).padStart(2, "0")}</span>
                {m.name}
                {selection &&
                  !!d.parts?.some(
                    (p) => p.module === m.id && p.state !== "excluded",
                  ) && (
                    <small className="partCount">
                      {
                        d.parts.filter(
                          (p) => p.module === m.id && p.state !== "excluded",
                        ).length
                      }
                    </small>
                  )}
              </button>
            ))}
            <button aria-current={history} onClick={() => setHistory(true)}>
              <History />
              版本记录
            </button>
          </nav>
        )}
        <div className="sheetScroll" ref={scroller}>
          <div className="sheetStack">
            {selection && (
              <Design
                {...designProps}
                d={d}
                version={plan.version}
                active={designing && !history}
                disabled={disabled || batchBusy}
                busy={setDesignBusy}
                open={open}
                board={() => {
                  open("");
                  setChecking(true);
                }}
                onUpdate={batchUpdate}
              />
            )}
            {selection && !target && !checking && !designing && !history && (
              <button className="boardJump" onClick={() => setDesigning(true)}>
                设计复核 · 联合选型、工况与绘图准备 <ArrowRight />
              </button>
            )}
            {pack && (
              <Batch
                key={d.id + "-batch-" + plan.version}
                d={d}
                plan={plan}
                disabled={disabled || designBusy}
                home={
                  !!selection && !block && !checking && !designing && !history
                }
                open={open}
                busy={setBatchBusy}
                onUpdate={batchUpdate}
              />
            )}
            {selection && (
              <Board
                key={d.id + "-board-" + plan.version}
                d={d}
                plan={plan}
                hidden={!checking || history}
                disabled={disabled || batchBusy || designBusy}
                saved={boardSaved}
                open={open}
              />
            )}
            {history ? (
              <section className="sysSheet revisionSheet">
                <header>
                  <History />
                  <b>方案版本</b>
                  <small>独立于需求版本</small>
                </header>
                {plan.history.map((h, i) => (
                  <div className="snapshot" key={h.version}>
                    <b>
                      V{h.version}　{h.change}
                    </b>
                    <small>{new Date(h.time).toLocaleString("zh-CN")}</small>
                    <p>{h.summary}</p>
                    {i === 0 ? (
                      <em>当前版本</em>
                    ) : h.same ? (
                      <button
                        disabled={disabled}
                        className="link"
                        onClick={() =>
                          submit({ action: "restore", restore: h.version })
                        }
                      >
                        恢复为新草稿
                        <ArrowRight />
                      </button>
                    ) : (
                      <small>需求已变化，仅供对照</small>
                    )}
                  </div>
                ))}
              </section>
            ) : editing ? (
              <Editor
                plan={plan}
                block={block}
                disabled={disabled}
                submit={submit}
                cancel={() => setEditing(false)}
              />
            ) : (
              <>
                {selection ? (
                  checking || designing ? null : block ? (
                    <PartsDesk
                      key={block.id}
                      d={d}
                      plan={plan}
                      block={block}
                      saved={saved}
                      ask={askHere}
                      back={() => open("")}
                      disabled={disabled || batchBusy || designBusy}
                    />
                  ) : (
                    <>
                      <button
                        className="boardJump"
                        onClick={() => setChecking(true)}
                      >
                        整板检查　·　引脚分配、供电与接口、采购成本　→
                      </button>
                      <PartsOverview d={d} plan={plan} open={open} />
                    </>
                  )
                ) : (
                  !block && (
                    <div className="sysIntro">
                      <h3>架构与取舍</h3>
                      <p>{doc.summary}</p>
                    </div>
                  )
                )}
                {!selection && !block && (
                  <>
                    <section className="sysStats">
                      {[
                        [doc.modules.length, "功能模块"],
                        [power.length, "供电连接"],
                        [signals.length, "信号连接"],
                        [
                          referenced.size + "/" + plan.sources.length,
                          "关联需求",
                        ],
                      ].map(([n, k]) => (
                        <div key={k}>
                          <b>{n}</b>
                          <small>{k}</small>
                        </div>
                      ))}
                    </section>
                    <details className="engineeringStatus">
                      <summary>
                        <span>
                          待核对 <b>{review.length}</b>
                        </span>
                        <span>
                          需求冲突 <b>{d.conflicts.length}</b>
                        </span>
                        <span>
                          假设 <b>{doc.assumptions.length}</b>
                        </span>
                        <span>输入功率待核算</span>
                        <span>整板成本待选型</span>
                        <ChevronDown />
                      </summary>
                      <Notes title="需求冲突" list={d.conflicts} />
                      <Notes title="核对清单" list={review} />
                      <Notes title="架构假设" list={doc.assumptions} />
                      <p>
                        连接数按路径统计。需要各路电压、电流和转换效率才能核算总功率。未计价的物料不会按零元估算。
                      </p>
                    </details>
                    {impact &&
                      !!(
                        impact.changed.length +
                        impact.review.length +
                        (impact.removed?.length || 0)
                      ) && (
                        <div className="sysNotice">
                          {!!impact.removed?.length && (
                            <p>移除模块　{impact.removed.join("、")}</p>
                          )}
                          {impact.changed.length > 0 && (
                            <p>本次调整　{title(impact.changed)}</p>
                          )}
                          {impact.review.length > 0 && (
                            <p>需联动复核　{title(impact.review)}</p>
                          )}
                        </div>
                      )}
                    {!!unmatched.length && (
                      <details className="sysNotice">
                        <summary>
                          尚未关联到模块的需求 · {unmatched.length}{" "}
                          <ChevronDown />
                        </summary>
                        {unmatched.map((i) => (
                          <p key={i.id}>{i.text}</p>
                        ))}
                      </details>
                    )}
                    <Diagram doc={doc} select={open} focus={target} />
                    <details className="sysSheet ledger">
                      <summary>
                        <Layers3 />
                        <b>资源预算与备选方案</b>
                        {resources.length} 项<ChevronDown />
                      </summary>
                      <p>
                        按模块核对需求量，重复引用的总线和通道不相加。可用数量、复用冲突和引脚映射需按最终型号复核。
                      </p>
                      {resources.map(({ module: m, category, text }, i) => (
                        <div key={i}>
                          <button className="link" onClick={() => open(m.id)}>
                            {m.name}
                          </button>
                          <small>{category}</small>
                          <span>{text}</span>
                        </div>
                      ))}
                      <header>
                        <b>实现取舍</b>
                      </header>
                      {doc.modules.map((m) => (
                        <div key={m.id}>
                          <button className="link" onClick={() => open(m.id)}>
                            {m.name}
                          </button>
                          <span>{m.role}</span>
                          <span>{m.alternative || "暂无备选"}</span>
                          <button
                            className="link"
                            onClick={() =>
                              askHere(
                                "请比较「" +
                                  m.name +
                                  "」现有方案与备选的成本、实现难度和风险，说明需要联动修改哪些接口。请勿修改需求。",
                              )
                            }
                          >
                            对比取舍
                          </button>
                        </div>
                      ))}
                    </details>
                    <div className="pair">
                      <details className="sysSheet" open={power.length > 0}>
                        <summary>
                          <Zap />
                          <b>供电路径</b>
                          {power.length}
                          <ChevronDown />
                        </summary>
                        {power.length ? (
                          power.map(details)
                        ) : (
                          <p>暂未定义供电连接。</p>
                        )}
                      </details>
                      <details className="sysSheet" open={signals.length > 0}>
                        <summary>
                          <Cable />
                          <b>接口明细</b>
                          {signals.length}
                          <ChevronDown />
                        </summary>
                        {signals.length ? (
                          signals.map(details)
                        ) : (
                          <p>暂未定义信号连接。</p>
                        )}
                      </details>
                    </div>
                    <details className="sysSheet">
                      <summary>
                        <Layers3 />
                        <b>模块与资源</b>
                        {doc.modules.length}
                        <ChevronDown />
                      </summary>
                      {doc.modules.map((m) => (
                        <button
                          className="moduleLine"
                          key={m.id}
                          onClick={() => open(m.id)}
                        >
                          <b>{m.name}</b>
                          <span>{m.resources.join(" · ") || m.role}</span>
                          <ChevronRight />
                        </button>
                      ))}
                    </details>
                  </>
                )}
                {!block &&
                  !checking &&
                  !designing &&
                  selection &&
                  pack.modules.map((m, i) => (
                    <section key={m.id} className="sysSheet selectionTask">
                      <header>
                        <CircleDot />
                        <b>
                          {i + 1}. {m.name}
                        </b>
                        <button className="link" onClick={() => open(m.id)}>
                          查器件
                          <ChevronRight />
                        </button>
                      </header>
                      <p>{m.role}</p>
                      <Notes title="选型约束" list={m.resources} />
                      <div className="tags">
                        {m.connections.map((w, j) => (
                          <em key={j}>{w.label}</em>
                        ))}
                      </div>
                      <Notes title="需要查证" list={m.checks} />
                    </section>
                  ))}
                {block && (
                  <>
                    {!selection && (
                      <button className="link" onClick={() => open("")}>
                        ← 返回整机概览
                      </button>
                    )}
                    <section className="sysSheet moduleInfo">
                      <header>
                        <GitBranch />
                        <b>{block.name}</b>
                        <button
                          className="link"
                          onClick={() =>
                            askHere(
                              "关于「" +
                                block.name +
                                "」，请解释模块职责、接口依赖和选型时最需要核对的三项条件。",
                            )
                          }
                        >
                          向 Agent 提问
                        </button>
                      </header>
                      <p>{block.role}</p>
                      <Notes title="资源与约束" list={block.resources} />
                      <Notes
                        title="备选与取舍"
                        list={block.alternative ? [block.alternative] : []}
                      />
                      <Notes title="风险与后续核对" list={block.checks} />
                      <Notes
                        title="关联需求"
                        list={
                          block.refs.length
                            ? block.refs.map(
                                (i) =>
                                  (plan.sources[i - 1].origin || "需求") +
                                  " · " +
                                  plan.sources[i - 1].text,
                              )
                            : ["暂无直接关联，请核对设计依据。"]
                        }
                      />
                    </section>
                    <section className="sysSheet">
                      <header>
                        <Cable />
                        <b>关联接口与供电</b>
                        {links.length}
                      </header>
                      {links.map(details)}
                    </section>
                    {!selection && (
                      <Diagram doc={doc} select={open} focus={target} />
                    )}
                  </>
                )}
                {!block && !designing && (
                  <>
                    {!!(doc.assumptions.length + doc.validation.length) && (
                      <section className="sysSheet">
                        <header>
                          <FileCheck2 />
                          <b>假设与验收建议</b>
                        </header>
                        <Notes title="方案假设" list={doc.assumptions} />
                        <Notes title="验证方法" list={doc.validation} />
                      </section>
                    )}
                    {!!review.length && (
                      <details className="sysSheet">
                        <summary>
                          <ClipboardList />
                          <b>待核对与风险</b>
                          {review.length}
                          <ChevronDown />
                        </summary>
                        <Notes title="未决条件" list={unknowns} />
                        <Notes title="风险" list={d.risks} />
                        <Notes title="工程核对" list={checks} />
                        {doc.modules
                          .filter((m) => m.checks.length)
                          .map((m) => (
                            <Notes key={m.id} title={m.name} list={m.checks} />
                          ))}
                      </details>
                    )}
                  </>
                )}
                <small className="sysDisclaimer">
                  确认仅用于传递选型条件。需求确认、工程验证和绘图授权均独立处理。
                </small>
              </>
            )}
          </div>
        </div>
      </div>
    </aside>
  );
}
