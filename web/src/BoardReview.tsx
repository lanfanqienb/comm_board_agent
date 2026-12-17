import { useEffect, useState } from "react";
import {
  Cpu,
  Zap,
  Cable,
  ShoppingBag,
  ArrowRight,
  Download,
  Save,
  ChevronDown,
} from "lucide-react";
import { api, type Detail } from "./api";
import { type Snapshot } from "./system";
import { type Item } from "./parts";
import "./board.css";

type Counts = Record<string, number>;
type Inputs = Record<string, string | number | null>;
type Pins = {
  chip?: string;
  need?: Counts;
  locks?: Record<string, string>;
  reserve?: string[];
  swdOnly?: boolean;
};
export type Config = {
  pins?: Pins;
  values?: Record<string, Inputs>;
  margin?: number;
  lots?: number;
  budget?: number | null;
  counts?: Counts;
  inventory?: Counts;
  extras?: Counts;
};
type State = "fail" | "pending" | "pass";
type PinPlan = {
  chip: string;
  suggested: string;
  module: string;
  need: Counts;
  skipped: string[];
  profile: { size: number; source: string; url: string } | null;
  assignments: {
    id: string;
    pin: string;
    number: number;
    kind: string;
    fn: string;
    unit: string;
    mode: string;
  }[];
  pads: { number: number; pin: string; fixed: string }[];
  options: Record<string, string[]>;
  notes: string[];
  free: number;
  state: State;
  reason: string;
};
type Wire = {
  key: string;
  source: string;
  target: string;
  label: string;
  detail: string;
  kind: string;
  analog: boolean;
  pull: boolean;
  values: Inputs;
  provenance: string[];
  basis: string;
  recheck: boolean;
  state: State;
  errors: string[];
  missing: string[];
  margins?: [string, number][];
  current?: number;
  peak?: number;
  currentMin: number;
  peakMin: number;
  currentFree?: number;
  peakFree?: number;
  currentIn?: number;
  peakIn?: number;
  loss?: number;
  junction?: number;
  hours?: number;
};
type Cost = {
  lots: number;
  known: number;
  per: number;
  extra: number;
  missing: number;
  over: boolean;
  lines: {
    model: string;
    time: string;
    stock: string;
    moq: number | null;
    step: number | null;
    nextQty: number | null;
    nextTotal: number | null;
    code: string;
    buy: number;
    need: number;
    per: number;
    unit: string;
    modules: string[];
    flags: string[];
    subtotal: number | null;
  }[];
};
type Result = {
  config: Config;
  pins: PinPlan;
  wires: Wire[];
  items: {
    item: Item;
    name: string;
    module: string;
    source: string;
    key: string;
    location: string;
    blocked: boolean;
  }[];
  unpriced: string[];
  costs: Cost[];
};
type Props = {
  d: Detail;
  plan: Snapshot;
  hidden: boolean;
  disabled: boolean;
  saved: (stamp: string, config: Config) => void;
  open: (id: string) => void;
};
type Edit = { cfg: Config; update: (patch: Config) => void };
const labels = { pass: "本项通过", pending: "待核对", fail: "有冲突" };
const kinds: Record<string, string> = {
  adc: "ADC",
  pwm: "PWM",
  encoder: "编码器",
  gpio: "GPIO",
  uart: "串口",
  i2c: "I²C",
  spi: "SPI",
  usb: "USB",
  can: "CAN",
};
const num = (x?: number | null) =>
  x == null ? "—" : x.toLocaleString("zh-CN", { maximumFractionDigits: 4 });
const money = (x: number | null) => (x == null ? "报价待查" : "¥ " + num(x));
function Field({
  label,
  value,
  change,
  min,
  integer,
}: {
  label: string;
  value?: string | number | null;
  change: (v: number | null) => void;
  min?: number;
  integer?: boolean;
}) {
  return (
    <label>
      {label}
      <input
        type="number"
        step={integer ? 1 : "any"}
        min={min}
        value={value ?? ""}
        placeholder="待补"
        onChange={(e) => change(e.target.value === "" ? null : +e.target.value)}
      />
    </label>
  );
}
function Tag({ state }: { state: State }) {
  return (
    <span className="boardTag" data-state={state}>
      {labels[state]}
    </span>
  );
}
function PinMap({
  cfg,
  update,
  p,
  open,
}: Edit & { p: PinPlan; open: Props["open"] }) {
  const input = cfg.pins || {},
    reserved = input.reserve || [],
    locks = input.locks || {};
  const change = (patch: Pins) => update({ pins: { ...input, ...patch } });
  const [focus, setFocus] = useState("");
  const active = p.pads.find((x) => x.pin === focus),
    selected = p.assignments.find((a) => a.pin === focus);
  const lock = (id: string, pin: string) => {
    const next = { ...locks };
    if (pin) next[id] = pin;
    else delete next[id];
    change({ locks: next });
  };
  const mapped = new Map(p.assignments.map((a) => [a.id, a]));
  const resources = new Map<string, string[]>();
  for (const a of p.assignments) {
    const key = a.unit || (a.kind === "adc" ? "ADC1" : "GPIO");
    resources.set(key, [...(resources.get(key) || []), a.id + " · " + a.pin]);
  }
  return (
    <>
      <div className="boardFlex">
        <label>
          试排型号
          <input
            aria-label="试排型号"
            maxLength={60}
            value={input.chip ?? ""}
            placeholder={p.suggested || "输入完整料号"}
            onChange={(e) => change({ chip: e.target.value.toUpperCase() })}
          />
        </label>
        <button
          className="outline"
          onClick={() => change({ chip: "STM32F103C8T6" })}
        >
          试排 48 脚
        </button>
        <button
          className="outline"
          onClick={() => change({ chip: "STM32F103RCT6" })}
        >
          试排 64 脚
        </button>
        {input.chip && (
          <button className="link" onClick={() => change({ chip: "" })}>
            跟随选型
          </button>
        )}
        {p.module && (
          <button className="link" onClick={() => open(p.module)}>
            查看主控
            <ArrowRight />
          </button>
        )}
      </div>
      <details className="boardFold">
        <summary>
          外设需求与调试口 · 　
          {Object.entries(p.need)
            .filter(([, v]) => v)
            .map(([k, v]) => kinds[k] + " × " + v)
            .join(" · ") || "手动配置"}
          <ChevronDown />
        </summary>
        <div className="boardFields">
          {Object.entries(p.need).map(([k, v]) => (
            <Field
              key={k}
              label={kinds[k]}
              value={input.need?.[k] ?? v}
              integer
              min={0}
              change={(n) => change({ need: { ...input.need, [k]: n ?? 0 } })}
            />
          ))}
        </div>
        <div className="boardFlex">
          <label>
            <input
              type="checkbox"
              checked={!!input.swdOnly}
              onChange={(e) => change({ swdOnly: e.target.checked })}
            />
            释放 JTAG，保留 SWD
          </label>
          <button className="link" onClick={() => change({ need: {} })}>
            恢复方案用量
          </button>
        </div>
      </details>
      <div className="boardHint" data-state={p.state}>
        <Tag state={p.state} /> {p.reason}
        {!p.profile && (
          <p>
            目前支持 STM32F103 的 C8、CB 和 R8、RB、RC、RD、RE 系列 LQFP
            封装。试排不会更换已选器件。
          </p>
        )}
        {p.notes.map((x) => (
          <p key={x}>{x}</p>
        ))}
        {p.skipped.length > 0 && (
          <p>请手工核对未计入的资源　{p.skipped.join(" · ")}</p>
        )}
      </div>
      {(reserved.length > 0 || Object.keys(locks).length > 0) && (
        <div className="boardFlex">
          <span>
            已锁定 {Object.keys(locks).length} 路　预留 {reserved.length} 脚
          </span>
          <button
            className="link"
            onClick={() => change({ locks: {}, reserve: [] })}
          >
            清除锁定和预留
          </button>
        </div>
      )}
      {p.profile && p.pads.length > 0 && (
        <div className="pinLayout">
          <div>
            <div className="boardFlex">
              <b>封装顶视图</b>
              <a href={p.profile.url} rel="noreferrer" target="_blank">
                {p.profile.source} ↗
              </a>
            </div>
            <div className="pinMap">
              <div className="pinCore">
                <strong>{p.chip}</strong>
                <span>LQFP · {p.pads.length}</span>
                <span>{p.free} 脚空闲</span>
              </div>
              {p.pads.map((pad) => {
                const a = p.assignments.find((x) => x.pin === pad.pin);
                const index = pad.number - 1,
                  n = p.pads.length / 4,
                  side = Math.floor(index / n),
                  pos = 15 + (70 * ((index % n) + 0.5)) / n;
                const x = [8, pos, 92, 100 - pos][side],
                  y = [pos, 92, 100 - pos, 8][side];
                return (
                  <button
                    key={pad.pin}
                    style={{
                      left: x + "%",
                      top: y + "%",
                      transform:
                        "translate(-50%,-50%) rotate(" +
                        (side % 2 ? -90 : 0) +
                        "deg)",
                    }}
                    className="pinPad"
                    aria-pressed={pad.pin === focus}
                    title={
                      pad.number +
                      " · " +
                      pad.pin +
                      " " +
                      (a?.fn || pad.fixed || "空闲")
                    }
                    data-kind={a?.kind || (pad.fixed ? "fixed" : "free")}
                    onClick={() => setFocus(pad.pin)}
                  >
                    {pad.number} {pad.pin}
                  </button>
                );
              })}
            </div>
            <div className="padKey">
              {[
                ["fixed", "预留"],
                ["free", "可用"],
                ["adc", "模拟"],
                ["pwm", "PWM"],
                ["encoder", "编码器"],
                ["i2c", "通信"],
                ["gpio", "GPIO"],
              ].map(([k, v]) => (
                <span data-kind={k} key={k}>
                  {v}
                </span>
              ))}
            </div>
            <div className="boardFlex padInfo">
              <select
                aria-label="定位引脚"
                value={active?.pin || ""}
                onChange={(e) => setFocus(e.target.value)}
              >
                <option value="">定位引脚</option>
                {p.pads.map((a) => (
                  <option value={a.pin} key={a.pin}>
                    {a.number + " · " + a.pin}
                  </option>
                ))}
              </select>
              {active ? (
                <>
                  <b>
                    {active.number} · {focus}
                  </b>
                  {selected
                    ? selected.id + " · " + selected.fn
                    : active.fixed || "可用"}
                  {selected ? (
                    <button
                      className="link"
                      onClick={() =>
                        lock(selected.id, locks[selected.id] ? "" : focus)
                      }
                    >
                      {locks[selected.id] ? "解锁" : "锁定此脚"}
                    </button>
                  ) : (
                    (!active.fixed || reserved.includes(focus)) && (
                      <button
                        className="link"
                        onClick={() =>
                          change({
                            reserve: reserved.includes(focus)
                              ? reserved.filter((z) => z !== focus)
                              : [...reserved, focus],
                          })
                        }
                      >
                        {reserved.includes(focus) ? "解除预留" : "预留此脚"}
                      </button>
                    )
                  )}
                </>
              ) : (
                <small>查看功能、锁定或预留</small>
              )}
            </div>
          </div>
          <div>
            <div className="boardFlex">
              <b>信号与外设</b>
              <small>下拉指定引脚即可锁定</small>
            </div>
            {resources.size > 0 && (
              <details className="boardFold allocation">
                <summary>
                  外设占用 · {resources.size} 组<ChevronDown />
                </summary>
                {Array.from(resources).map(([label, signals]) => (
                  <div key={label}>
                    <b>{label}</b>
                    <small>{signals.join("　")}</small>
                  </div>
                ))}
              </details>
            )}
            <div className="signalRows">
              {Object.entries(p.options).map(([id, opts]) => {
                const row = mapped.get(id);
                return (
                  <div
                    className="pinRow"
                    key={id}
                    data-focus={!!row && row.pin === focus}
                  >
                    <button onClick={() => setFocus(row?.pin || "")}>
                      <b>{id}</b>
                      <small>
                        {row ? row.fn + " · " + row.mode : "待重新分配"}
                      </small>
                    </button>
                    <select
                      aria-label={"锁定 " + id}
                      value={locks[id] || ""}
                      onChange={(e) => lock(id, e.target.value)}
                    >
                      <option value="">自动 {row?.pin}</option>
                      {Array.from(
                        new Set([...(locks[id] ? [locks[id]] : []), ...opts]),
                      ).map((x) => (
                        <option key={x} value={x}>
                          {x} · 锁定
                        </option>
                      ))}
                    </select>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      )}
      <small>
        只检查已建模的引脚和外设组合。复用、定时器频率、时钟与启动条件还需对照原厂资料和固件。
      </small>
    </>
  );
}

type Names = { names: Record<string, string>; open: Props["open"] };
function Connections({
  power,
  data,
  cfg,
  update,
  names,
  open,
}: Edit & Names & { power: boolean; data: Wire[] }) {
  const fields: Record<string, string> = {
    voltage: "工作电压 V",
    low: "负载下限 V",
    high: "负载上限 V",
    current: "本级持续 mA",
    peak: "本级峰值 mA",
    capacity: "可用持续 mA",
    peakCapacity: "可用峰值 mA",
    iq: "自耗 mA",
    efficiency: "效率 %",
    theta: "热阻 °C/W",
    ambient: "环境 °C",
    maxTemp: "结温上限 °C",
    mah: "电池容量 mAh",
    usable: "可用比例 %",
    voh: "输出 VOH 最低 V",
    vol: "输出 VOL 最高 V",
    vih: "输入 VIH 最低 V",
    vil: "输入 VIL 最高 V",
    maximum: "最高输出 V",
    limit: "输入耐压 V",
    minimum: "最低输出 V",
    pullup: "上拉电压 V",
  };
  const sorted: { w: Wire; depth: number }[] = [];
  const visit = (w: Wire, depth: number) => {
    if (sorted.some((row) => row.w === w)) return;
    sorted.push({ w, depth });
    if (power)
      data
        .filter((v) => v.values.upstream === w.key)
        .forEach((v) => visit(v, depth + 1));
  };
  data.filter((w) => !power || !w.values.upstream).forEach((w) => visit(w, 0));
  data.forEach((w) => visit(w, 0));
  const title = (w: Wire) => names[w.source] + " → " + names[w.target];
  return (
    <>
      {power ? (
        <>
          <div className="boardFlex">
            <b>逐级折算</b>
            <Field
              label="预留容量 %"
              min={0}
              value={cfg.margin ?? 0}
              change={(x) => update({ margin: x ?? 0 })}
            />
          </div>
          <small>
            本级只填直接负载，已连接的下级会自动计入。共用同一电源时，请指定汇总支路或按支路分配容量，避免重复使用额定值。按单个工作点估算，未包含启动瞬态。
          </small>
        </>
      ) : (
        <small>
          按信号方向分别核对。请填相同电源、温度和负载条件下的保证值。压差为零时仍需复核，时序与波形需另验。
        </small>
      )}
      {!data.length && <p>本版未记录此类连接。</p>}
      {sorted.map(({ w, depth }) => {
        const v = { ...w.values, ...cfg.values?.[w.key] };
        const patch = (values: Inputs) =>
          update({
            values: {
              ...cfg.values,
              [w.key]: { basis: w.basis, ...cfg.values?.[w.key], ...values },
            },
          });
        const group = (ids: string) => (
          <div className="boardFields">
            {ids.split(" ").map((k) => (
              <Field
                key={k}
                label={
                  w.analog && !power && k === "low"
                    ? "采样下限 V"
                    : w.analog && !power && k === "high"
                      ? "采样上限 V"
                      : fields[k]
                }
                value={v[k]}
                change={(x) => patch({ [k]: x })}
              />
            ))}
          </div>
        );
        return (
          <details
            id={"wire-" + w.key}
            key={w.key}
            data-state={w.state}
            className="boardFold railCheck"
            style={{ marginLeft: Math.min(depth, 3) * 12 }}
          >
            <summary>
              <Tag state={w.state} />
              <span>
                <b>{w.label}</b>
                <small>
                  {title(w)}
                  {power
                    ? "　" + num(w.current) + " / " + num(w.peak) + " mA"
                    : ""}
                </small>
              </span>
              <ChevronDown />
            </summary>
            <small>{w.detail}</small>
            {!power && (
              <label>
                信号类型
                <select
                  aria-label={"信号类型 " + w.key}
                  value={v.signalType || ""}
                  onChange={(e) =>
                    patch({ signalType: e.target.value || null })
                  }
                >
                  <option value="">
                    自动
                    {!v.signalType
                      ? " · " +
                        (w.analog
                          ? "模拟采样"
                          : w.pull
                            ? "开漏上拉"
                            : "数字电平")
                      : ""}
                  </option>
                  <option value="digital">数字电平</option>
                  <option value="openDrain">开漏上拉</option>
                  <option value="analog">模拟采样</option>
                </select>
              </label>
            )}
            {w.errors.map((x) => (
              <p data-state="fail" key={x}>
                {x}
              </p>
            ))}
            {!!w.missing.length && (
              <p data-state="pending">待核对　{w.missing.join("、")}</p>
            )}
            {power ? (
              <>
                <div className="boardFlex">
                  <label>
                    上级电源
                    <select
                      aria-label={"上级电源 " + w.key}
                      value={v.upstream || ""}
                      onChange={(e) =>
                        patch({ upstream: e.target.value || null })
                      }
                    >
                      <option value="">独立输入</option>
                      {data
                        .filter((x) => x !== w)
                        .map((x) => (
                          <option key={x.key} value={x.key}>
                            {title(x)} · {x.label}
                          </option>
                        ))}
                    </select>
                  </label>
                  {!!v.upstream && (
                    <label>
                      转换方式
                      <select
                        value={v.mode || ""}
                        onChange={(e) =>
                          patch({ mode: e.target.value || null })
                        }
                      >
                        <option value="">请选择</option>
                        <option value="buck">开关转换</option>
                        <option value="ldo">线性稳压</option>
                        <option value="direct">同压直连</option>
                      </select>
                    </label>
                  )}
                </div>
                {group("voltage low high current peak capacity peakCapacity")}
                {v.upstream
                  ? group(
                      "iq" +
                        (v.mode === "buck" ? " efficiency" : "") +
                        (v.mode === "direct" ? "" : " theta ambient maxTemp"),
                    )
                  : group("mah usable")}
                <div className="powerRead">
                  <b>持续 / 峰值</b>
                  <span>
                    总需求　
                    {w.current == null && w.currentMin > 0
                      ? "≥ " + num(w.currentMin)
                      : num(w.current)}{" "}
                    /{" "}
                    {w.peak == null && w.peakMin > 0
                      ? "≥ " + num(w.peakMin)
                      : num(w.peak)}{" "}
                    mA
                  </span>
                  <span>
                    剩余　{num(w.currentFree)} / {num(w.peakFree)} mA
                  </span>
                  {v.upstream && (
                    <span>
                      折算到上级　{num(w.currentIn)} / {num(w.peakIn)} mA
                    </span>
                  )}
                  {w.loss != null && <span>持续损耗　{num(w.loss)} W</span>}
                  {w.junction != null && (
                    <span>估算结温　{num(w.junction)} °C</span>
                  )}
                  {w.hours != null && <span>估算续航　{num(w.hours)} h</span>}
                </div>
              </>
            ) : (
              <>
                {group(
                  w.analog
                    ? "minimum maximum low high limit"
                    : "voh vol vih vil maximum limit" +
                        (w.pull ? " pullup" : ""),
                )}
                <div className="boardFlex">
                  {w.margins?.map(([name, x]) => (
                    <span
                      key={name}
                      data-state={x < 0 ? "fail" : x === 0 ? "pending" : "pass"}
                    >
                      {name}余量 {num(x)} V
                    </span>
                  ))}
                </div>
              </>
            )}
            {w.recheck && (
              <button
                className="outline"
                onClick={() => patch({ basis: w.basis })}
              >
                已按当前器件复核手填条件
              </button>
            )}
            {w.provenance.length > 0 && (
              <small>初始参考　{w.provenance.join("、")}。手填值优先。</small>
            )}
            <div className="boardFlex">
              {[w.source, w.target].map((mid) => (
                <button className="link" key={mid} onClick={() => open(mid)}>
                  {names[mid]}
                  <ArrowRight />
                </button>
              ))}
              {cfg.values?.[w.key] && (
                <button
                  className="link"
                  onClick={() => {
                    const copy = { ...cfg.values };
                    delete copy[w.key];
                    update({ values: copy });
                  }}
                >
                  还原本路
                </button>
              )}
            </div>
          </details>
        );
      })}
    </>
  );
}
function Costs({
  result,
  cfg,
  update,
  names,
  open,
}: Edit & Names & { result: Result }) {
  const c = result.costs[0];
  const modules = [...new Set(result.items.map((i) => i.module))];
  const set = (
    key: "counts" | "extras" | "inventory",
    id: string,
    value: number | null,
  ) => {
    const copy = { ...cfg[key] };
    if (value == null) delete copy[id];
    else copy[id] = value;
    update({ [key]: copy });
  };
  const partial = !!c.missing || !!result.unpriced.length;
  return (
    <>
      <div className="boardFlex">
        <Field
          label="制作板数"
          integer
          value={cfg.lots ?? 5}
          min={1}
          change={(x) => update({ lots: x ?? 1 })}
        />
        <Field
          label="总预算 ¥"
          min={0}
          value={cfg.budget}
          change={(budget) => update({ budget })}
        />
      </div>
      <div className="lotGrid">
        {result.costs.map((v) => (
          <button
            key={v.lots}
            aria-pressed={c === v}
            onClick={() => update({ lots: v.lots })}
          >
            <b>
              {v.lots} 块 ·{" "}
              {v.missing || result.unpriced.length ? "已知小计" : "估算小计"}
            </b>
            <strong>
              {v.lines.length && (!v.missing || v.known > 0)
                ? money(v.known)
                : "—"}
            </strong>
            <small>
              {!v.lines.length
                ? "暂无已选料"
                : v.missing && !v.known
                  ? "暂无有效报价"
                  : money(v.per) + " / 板"}
              {v.over ? " · 已超预算" : ""}
              {v.missing ? " · 缺 " + v.missing + " 份报价" : ""}
            </small>
          </button>
        ))}
      </div>
      {c.over && (
        <p data-state="fail">
          已知金额超预算 {money(c.known - (cfg.budget || 0))}
          。可减少板数或回到模块比较替代料。
        </p>
      )}
      {partial && (
        <p data-state="pending">
          金额不完整。
          {result.unpriced.length > 0 &&
            "未计入 " + result.unpriced.join("、") + "。"}
          {c.missing > 0 &&
            "有 " + c.missing + " 项缺少有效报价，请回模块刷新。"}{" "}
        </p>
      )}
      <small>
        优先使用已选用器件，空缺处采用有效的预选结果。按商城编号合并需求，再扣自有库存，按起订量和购买倍数向上取整。配套费用手填，未计运费、制板和贴片。
      </small>
      {c.lines.map((line) => (
        <section className="costLine" key={line.code}>
          <div className="boardFlex">
            <b>
              {line.model} · {line.code}
            </b>
            <b>{money(line.subtotal)}</b>
          </div>
          <small>
            商城快照　{line.stock || "供货待查"} ·{" "}
            {line.moq ? "起订 " + line.moq : "起订量待查"}
            {line.step ? " · " + line.step + " 的倍数" : ""} ·{" "}
            {new Date(line.time).toLocaleString("zh-CN")}
          </small>
          {line.nextTotal != null && (
            <small>
              下一报价档　{line.nextQty} {line.unit}合计 {money(line.nextTotal)}
              {line.subtotal != null && line.subtotal > line.nextTotal
                ? " · 比当前少 " + money(line.subtotal - line.nextTotal)
                : " · 未计入本批"}
            </small>
          )}
          {result.items
            .filter((i) => i.item.code === line.code)
            .map((row) => (
              <div className="boardFlex" key={row.key}>
                <button className="link" onClick={() => open(row.module)}>
                  {row.name} · {row.location === "external" ? "板外" : "板载"} ·{" "}
                  {row.source}
                  <ArrowRight />
                </button>
                <Field
                  label="每板用量"
                  integer
                  min={1}
                  value={cfg.counts?.[row.key] ?? 1}
                  change={(x) => set("counts", row.key, x)}
                />
              </div>
            ))}
          <div className="boardFlex">
            <Field
              label="自有库存"
              min={0}
              integer
              value={cfg.inventory?.[line.code] ?? 0}
              change={(x) => set("inventory", line.code, x)}
            />
            <span>
              还需 {line.need} · 采购 {line.buy} {line.unit} · 余{" "}
              {line.buy - line.need}
            </span>
          </div>
          <small>{line.flags.join(" · ")}</small>
        </section>
      ))}
      {modules.length > 0 && (
        <details className="boardFold">
          <summary>
            每板配套费用 · 本批 {money(c.extra)}
            <ChevronDown />
          </summary>
          <small>
            可填写电阻、电容、接插件等尚未单列的费用。已有单独料号的器件请勿重复计入。
          </small>
          <div className="boardFields">
            {modules.map((id) => (
              <Field
                key={id}
                label={names[id] + " ¥"}
                value={cfg.extras?.[id] ?? 0}
                min={0}
                change={(x) => set("extras", id, x)}
              />
            ))}
          </div>
        </details>
      )}
      <small>
        本内容由 AI
        依据立创商城商品详情数据整理，仅供参考。商品价格、库存、参数与规格书内容以立创商城页面及原厂文档为准。
      </small>
    </>
  );
}

export function Board({ d, plan, hidden, disabled, saved, open }: Props) {
  const [cfg, setCfg] = useState<Config>(d.boardConfig || {}),
    [data, setData] = useState<Result>(),
    [tab, setTab] = useState(0);
  const [saving, setSaving] = useState(false),
    [pending, setPending] = useState(true),
    [error, setError] = useState(""),
    [tick, setTick] = useState(0);
  const [changed, setChanged] = useState(false);
  const id = d.id,
    stamp = d.stamp,
    version = plan.version;
  function request(action: string) {
    return api<{ stamp: string; board: Result }>("/" + id + "/board", {
      version,
      stamp,
      action,
      config: cfg,
    });
  }
  useEffect(() => {
    if (hidden) return;
    let stale = false;
    setPending(true);
    const t = setTimeout(
      () =>
        request("preview")
          .then((x) => {
            if (!stale) {
              setData(x.board);
              setError("");
            }
          })
          .catch((e) => {
            if (!stale) setError(e.message);
          })
          .finally(() => {
            if (!stale) setPending(false);
          }),
      180,
    );
    const refresh = setInterval(() => setTick((x) => x + 1), 60000);
    return () => {
      stale = true;
      clearTimeout(t);
      clearInterval(refresh);
    };
  }, [hidden, cfg, id, version, stamp, tick]);
  async function save() {
    setSaving(true);
    try {
      const reply = await request("save");
      setData(reply.board);
      setCfg(reply.board.config);
      setChanged(false);
      setError("");
      saved(reply.stamp, reply.board.config);
    } catch (e) {
      setError(e instanceof Error ? e.message : "保存失败");
    } finally {
      setSaving(false);
    }
  }
  function download() {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(
      new Blob(
        [
          JSON.stringify(
            {
              created: new Date().toISOString(),
              review: data,
              notice: "整板试算，仅作参考，不能用于直接投产或下单。",
            },
            null,
            2,
          ),
        ],
        { type: "application/json" },
      ),
    );
    link.download = "整板检查-v" + version + ".json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }
  if (hidden) return null;
  const update = (patch: Config) => {
    setCfg((c) => ({ ...c, ...patch }));
    setPending(true);
    setChanged(true);
  };
  const names = Object.fromEntries(
    plan.handoff!.modules.map((m) => [m.id, m.name]),
  );
  const wires = data?.wires || [],
    rails = wires.filter((w) => w.kind === "power"),
    links = wires.filter((w) => w.kind !== "power");
  const hint = (rows: Wire[]) => {
    const bad = rows.filter((w) => w.state === "fail").length,
      wait = rows.filter((w) => w.state === "pending").length;
    return bad
      ? bad + " 项冲突"
      : wait
        ? wait + " 项待核对"
        : rows.length
          ? rows.length + " 项通过"
          : "未记录";
  };
  const c = data?.costs[0];
  const warnings = wires.filter((w) => w.state === "fail");
  const views = [
    [Cpu, "引脚分配", data ? labels[data.pins.state] : ""],
    [Zap, "供电树", hint(rails)],
    [Cable, "接口电平", hint(links)],
    [
      ShoppingBag,
      "采购成本",
      c?.lines.length
        ? c.over
          ? "超过预算"
          : c.missing || data?.unpriced.length
            ? c.missing && !c.known
              ? "报价待查"
              : "部分计价"
            : money(c.known)
        : "待选料",
    ],
  ] as const;
  return (
    <section className="boardUI boardPage">
      <div className="boardFlex">
        <h3>整板检查</h3>
        <small role="status">
          {saving
            ? "保存中"
            : pending
              ? "试算中"
              : changed
                ? "更改未保存"
                : "方案 v" + version + " · 本地试算"}
        </small>
        <button
          className="outline"
          disabled={pending || !!error || !data}
          onClick={download}
        >
          <Download />
          导出 JSON
        </button>
        <button
          className="primary"
          onClick={save}
          disabled={pending || disabled || saving || !!error || !data}
        >
          <Save />
          保存条件
        </button>
      </div>
      <div className="lotGrid boardTabs">
        {views.map(([Icon, label, detail], i) => (
          <button
            key={label}
            aria-pressed={i === tab}
            onClick={() => setTab(i)}
          >
            <b>
              <Icon />
              {label}
            </b>
            <small>{detail}</small>
          </button>
        ))}
      </div>
      {error && (
        <div role="alert" className="boardHint" data-state="fail">
          {error}　{data && "仍显示上次结果。"}
          <button
            className="link"
            onClick={() => {
              setCfg(d.boardConfig || {});
              setChanged(false);
              setTick((x) => x + 1);
            }}
          >
            恢复已保存条件
          </button>
        </div>
      )}
      {data && (
        <fieldset disabled={saving} className="boardCard">
          {warnings.length > 0 && (
            <details className="boardFold">
              <summary data-state="fail">
                {warnings.length} 路连接有冲突，展开定位
                <ChevronDown />
              </summary>
              {warnings.map((w) => (
                <button
                  key={w.key}
                  className="link"
                  onClick={() => {
                    setTab(w.kind === "power" ? 1 : 2);
                    requestAnimationFrame(() => {
                      const row = document.getElementById(
                        "wire-" + w.key,
                      ) as HTMLDetailsElement;
                      if (row) {
                        row.open = true;
                        row.scrollIntoView({ block: "center" });
                      }
                    });
                  }}
                >
                  {w.label} · {w.errors[0]}
                  <ArrowRight />
                </button>
              ))}
            </details>
          )}
          {tab === 0 ? (
            <PinMap {...{ cfg, update, open }} p={data.pins} />
          ) : tab === 3 ? (
            <Costs {...{ cfg, update, names, open }} result={data} />
          ) : (
            <Connections
              key={tab}
              {...{ cfg, update, names, open }}
              data={tab === 1 ? rails : links}
              power={tab === 1}
            />
          )}
        </fieldset>
      )}
    </section>
  );
}
