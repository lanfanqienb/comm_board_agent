import type { Detail } from "./api";

export type Block = {
  id: string;
  name: string;
  role: string;
  refs: number[];
  resources: string[];
  alternative: string;
  checks: string[];
};
export type Wire = {
  source: string;
  target: string;
  kind: "signal" | "power" | "bus";
  label: string;
  detail: string;
};
export type Architecture = {
  summary: string;
  modules: Block[];
  links: Wire[];
  assumptions: string[];
  validation: string[];
};
export type Snapshot = {
  architecture: Architecture;
  sources: { id: string; text: string; origin?: string }[];
  version: number;
  history: { version: number; time: string; change: string; same: boolean; summary: string }[];
  impact?: { changed: string[]; review: string[]; removed?: string[] };
  handoff?: {
    modules: (Block & { connections: Wire[]; requirementIds: string[] })[];
    pending: string[];
    checks: string[];
    risks: string[];
  } | null;
};
export type Change = {
  action: "edit" | "approve" | "restore";
  restore?: number;
  module?: Block;
  modules?: Block[];
  links?: Wire[];
  summary?: string;
  assumptions?: string[];
  validation?: string[];
};

export function snapshot(d?: Detail | null) {
  const p = d?.preliminary;
  return p?.status === "ready" && p.architecture && p.revision === d?.revisionId && p.version
    ? (p as Snapshot)
    : null;
}
export function recommendMessage(text: string) {
  if (text.length > 80) return false;
  return /^(?:(?:那就|那|就|请|都|这次|剩下的|其余的|其他的|全部|全都|所有|都可以|直接|一键)\s*){0,6}(?:按|采用|用|选|交给)(?:照|你的|你|AI|系统|默认|你给的){0,3}推荐(?:的|方案|选项|来|继续|执行|生成系统方案|生成方案|吧|往下走|，|,|\s)*[!！。.]?$/iu.test(
    text.trim(),
  );
}

export const wireNames = { power: "供电", signal: "单向信号", bus: "双向接口" };
export const relates = (w: Wire, id: string) => w.source === id || w.target === id;

// Place the busiest module in the middle. Assign incoming and outgoing nodes
// to opposite sides while keeping the drawing height balanced for large graphs.
export function positions(doc: Architecture) {
  const rank = doc.modules
    .map((m) => ({
      id: m.id,
      degree: doc.links.reduce((n, e) => n + (relates(e, m.id) ? (e.kind === "power" ? 1 : 2) : 0), 0),
    }))
    .sort((a, b) => b.degree - a.degree);
  const hub = rank[0].id;
  const columns: string[][] = [[], [hub], []];
  const limit = Math.ceil((rank.length - 1) / 2);
  for (const node of rank.slice(1)) {
    const input = doc.links.some((w) => w.source === node.id && w.target === hub);
    const best =
      input ||
      (!doc.links.some((w) => w.target === node.id && w.source === hub) &&
        columns[0].length <= columns[2].length)
        ? 0
        : 2;
    columns[columns[best].length >= limit ? 2 - best : best].push(node.id);
  }
  // Keep connected peripherals together, and align cross-column routes.
  const neighbors = (id: string) =>
    doc.links.filter((w) => relates(w, id)).map((w) => (w.source === id ? w.target : w.source));
  const cost = () => {
    const slot = (id: string) => columns.findIndex((c) => c.includes(id));
    const row = (id: string) => columns[slot(id)].indexOf(id);
    return doc.links.reduce((sum, w) => {
      const a = slot(w.source),
        b = slot(w.target);
      if (a === 1 || b === 1) return sum;
      return (
        sum +
        (a === b
          ? Math.abs(row(w.source) - row(w.target))
          : 4 + Math.min(row(w.source) + row(w.target), 2 * (limit - 1) - row(w.source) - row(w.target)))
      );
    }, 0);
  };
  if (rank.length <= 14 && doc.links.length) {
    let score = cost();
    for (const a of rank.slice(1))
      for (const b of rank.slice(1)) {
        if (a === b || !neighbors(a.id).length) continue;
        const ca = columns.find((c) => c.includes(a.id))!,
          cb = columns.find((c) => c.includes(b.id))!;
        const i = ca.indexOf(a.id),
          j = cb.indexOf(b.id);
        ca[i] = b.id;
        cb[j] = a.id;
        const next = cost();
        if (next < score) score = next;
        else {
          ca[i] = a.id;
          cb[j] = b.id;
        }
      }
  }
  const height = Math.max(180, limit * 110 + 64);
  const points = new Map<string, { x: number; y: number }>();
  columns.forEach((col, c) =>
    col.forEach((id, i) =>
      points.set(id, { x: 136 + 274 * c, y: height / 2 + (i - (col.length - 1) / 2) * 110 }),
    ),
  );
  return { points, height, hub };
}

export function progressCounts(plan: Snapshot) {
  const doc = plan.architecture;
  const power = doc.links.filter((e) => e.kind === "power");
  const signals = doc.links.filter((e) => e.kind !== "power");
  const referenced = new Set(doc.modules.flatMap((m) => m.refs));
  return { power, signals, referenced, unmatched: plan.sources.filter((_, i) => !referenced.has(i + 1)) };
}

export function wireType(w: Wire) {
  if (w.kind === "power") return "供电";
  if (w.kind === "bus" || /UART|I²C|I2C|SPI|CAN\b|RS.?485|USB|总线|串口|通信/i.test(w.label)) return "通信";
  if (/反馈|编码|采集|检测|测量|采样|传感|循迹|ADC|ENC\b|测速|回传|^AB\b/i.test(w.label + " " + w.detail))
    return "反馈";
  if (/使能|PWM|控制|驱动|方向|调速|复位|开关/i.test(w.label + " " + w.detail)) return "控制";
  return "信号";
}

export function powerPaths(doc: Architecture) {
  const links = doc.links.filter((e) => e.kind === "power"),
    used = new Set<Wire>();
  const paths: { wire: Wire; depth: number; loop: boolean }[] = [];
  function walk(id: string, via: string[]) {
    for (const wire of links.filter((e) => e.source === id)) {
      if (used.has(wire)) continue;
      used.add(wire);
      const loop = via.includes(wire.target);
      paths.push({ wire, depth: via.length - 1, loop });
      if (!loop) walk(wire.target, [...via, wire.target]);
    }
  }
  for (const w of links) if (!links.some((x) => x.target === w.source)) walk(w.source, [w.source]);
  for (const w of links) if (!used.has(w)) walk(w.source, [w.source]);
  return paths;
}
export function resourceRows(doc: Architecture) {
  const keys: [string, RegExp][] = [
    ["模拟采集", /ADC|模拟|模数|采样/i],
    ["编码反馈", /编码|正交|测速|捕获/i],
    ["驱动控制", /PWM|电机|使能|控制输出/i],
    ["显示", /显示|OLED|LCD/i],
    ["调试", /调试|SWD|JTAG|下载/i],
    ["通信", /UART|串口|I²C|I2C|CAN|SPI|总线|通信|USB/i],
    ["电源", /电源|电流|稳压|供电|电池|电压|降压|升压/],
    ["数字接口", /GPIO|数字|开关|中断/i],
  ];
  return doc.modules.flatMap((m) =>
    Array.from(new Set(m.resources)).map((text) => {
      const groups = keys.filter(([, re]) => re.test(text)).map(([label]) => label);
      return { module: m, text, category: groups.join(" · ") || "其他资源" };
    }),
  );
}
