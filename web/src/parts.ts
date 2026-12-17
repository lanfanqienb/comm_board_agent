export type Tier = { start: number; end: number | null; price: number };
export type Item = {
  code: string;
  model: string;
  brand: string;
  package: string;
  category: string;
  stock: string;
  moq: number | null;
  step?: number | null;
  unit: string;
  packQty: number | null;
  packUnit: string;
  days: number | null;
  lifecycle: string;
  smt: string;
  eda: string;
  url: string;
  params: Record<string, string>;
  tiers: Tier[];
  time: string;
  source: string;
  detailed: boolean;
};
export type Citation = {
  id: string;
  parameter: string;
  value: string | null;
  judgment: "pending" | "consistent" | "conflict";
  file: string;
  page: number;
  quote: string;
  digest: string;
  time: string;
  source: string;
};
export type Entry = {
  module: string;
  code: string;
  location: "onboard" | "external";
  state: "candidate" | "preferred" | "excluded";
  item: Item;
  quantity: number;
  updated: string;
  note: string;
  citations?: Citation[];
  evidence: Citation | null;
};
export type Result = { time: string; snapshot: string; cached?: boolean; stale?: boolean; items: Item[] };
export type Sheet = Omit<Result, "items"> & {
  code: string;
  file: string;
  digest: string;
  total: number;
  pages: { page: number; text: string; truncated: boolean }[];
};
export function quote(item: Item, qty: number) {
  if (!Number.isSafeInteger(qty) || qty < 1 || qty > 1000000) return null;
  if ((item.moq && qty < item.moq) || (item.step && qty % item.step !== 0)) return null;
  const matches = item.tiers.filter((t) => t.start <= qty && (t.end === null || t.end >= qty));
  return matches.length === 1 ? matches[0].price : null;
}
export function targetMatches(p: Item, q: string) {
  return [p.model, p.code].some((v) => v.toUpperCase() === q.trim().toUpperCase());
}
export function money(n: number) {
  return "¥" + n.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 8 });
}
export function pricing(p: Item, qty: number) {
  if (qty < 1 || !Number.isSafeInteger(qty) || qty > 1000000) return "请核对数量";
  if (p.moq && qty < p.moq) return "未达起订量";
  if (p.step && qty % p.step) return "需按 " + p.step + " 的倍数采购";
  const unit = quote(p, qty);
  return unit === null ? "该数量暂无报价" : money(unit) + " / " + (p.unit || "件");
}
export function expired(iso: string, now = Date.now()) {
  const at = Date.parse(iso);
  return !Number.isFinite(at) || at > now + 60000 || now - at > 900000;
}
export function comparison(items: Item[], qty: number, diff: boolean) {
  const rows: [string, (p: Item) => string][] = [
    ["品牌", (p) => p.brand],
    ["封装", (p) => p.package],
    ["供货状态", (p) => p.stock],
    ["起订量", (p) => (p.moq ? String(p.moq) + p.unit : "")],
    ["查询数量单价", (p) => pricing(p, qty)],
    ["贴片库", (p) => p.smt],
    ["生命周期标记", (p) => p.lifecycle],
  ];
  const keys = new Set(items.flatMap((p) => Object.keys(p.params)));
  for (const k of keys) rows.push([k, (p) => (Object.hasOwn(p.params, k) ? p.params[k] : "")]);
  return rows
    .map(([label, read]) => ({ label, values: items.map((i) => read(i) || "—") }))
    .filter((r) => !diff || new Set(r.values).size > 1);
}
export function tierRange(t: Tier) {
  return t.end === null ? "≥" + t.start : t.end === t.start ? String(t.start) : t.start + "–" + t.end;
}
export function supplySummary(rows: Entry[], now = Date.now()) {
  const preferred = rows.filter((e) => e.state === "preferred");
  const unknown = preferred.filter((e) => !e.item.stock || expired(e.item.time, now)).length;
  const missing = preferred.filter((e) => quote(e.item, e.quantity) === null).length;
  return { preferred, unknown, missing, excluded: rows.filter((e) => e.state === "excluded").length };
}

export function priceBreak(item: Item, qty: number) {
  const current = quote(item, qty);
  if (current === null) return;
  const step = item.step || 1;
  for (const tier of item.tiers) {
    if (tier.start <= qty || tier.price >= current) continue;
    const next = Math.ceil(tier.start / step) * step;
    if (quote(item, next) === tier.price) {
      return { qty: next, unit: tier.price, delta: next * tier.price - qty * current };
    }
  }
}
export function compareCost(items: Item[], qty: number, now = Date.now()) {
  if (
    items.length < 2 ||
    !items[0].unit ||
    items.some(
      (i) =>
        i.unit !== items[0].unit ||
        expired(i.time, now) ||
        !i.moq ||
        !["有货", "现货", "充足"].includes(i.stock) ||
        quote(i, qty) === null,
    )
  )
    return;
  const ranked = items
    .map((i) => ({ item: i, total: quote(i, qty)! * qty }))
    .sort((a, b) => a.total - b.total);
  const delta = ranked[ranked.length - 1].total - ranked[0].total;
  return delta > 0 ? { ...ranked[0], delta } : undefined;
}

export function citationStatus(c: Citation, item: Item) {
  if (c.parameter && item.params[c.parameter] !== c.value) return "商城值有变化，需复核";
  return { pending: "待核对", consistent: "个人核对相符", conflict: "个人标记有差异" }[c.judgment];
}
