// Independent local estimates. Units are defined on the input labels.
export const recipes = {
  pull: [
    "I²C 上拉",
    "总线电容 (pF)",
    "最长上升时间 (ns)",
    "VOL 上限 (V)",
    "灌电流能力 (mA)",
  ],
  rc: ["RC 滤波", "目标截止频率 (Hz)"],
  sense: ["输入分压", "信号上限 (V)", "采样目标上限 (V)"],
  light: ["电源指示", "LED 最低正向压降 (V)", "最大电流 (mA)"],
  buck: [
    "降压电感",
    "输入上限 (V)",
    "输出电压 (V)",
    "开关频率 (kHz)",
    "电感 (µH)",
    "输出电流 (A)",
  ],
  ldo: ["LDO", "输入电压 (V)", "输出电压 (V)", "输出电流 (mA)", "最大压差 (V)"],
  fet: [
    "MOS 管",
    "有效电流 (A)",
    "热态导通电阻 (mΩ)",
    "漏源电压 (V)",
    "开关电流 (A)",
    "上升与下降时间之和 (ns)",
    "频率 (kHz)",
  ],
  adc: [
    "ADC 采样",
    "分辨率 (位)",
    "信号源等效阻抗 (Ω)",
    "采样开关电阻 (Ω)",
    "采样电容 (pF)",
    "采样时钟 (MHz)",
    "采样周期数",
  ],
  protection: [
    "接口钳位",
    "正常工作上限 (V)",
    "反向工作电压 (V)",
    "指定脉冲钳位电压 (V)",
    "被保护端容许瞬态 (V)",
  ],
} as const;
export type Kind = keyof typeof recipes;
export function calculation(kind: Kind, fields: string[]) {
  const [a, b, c, d, e, f] = fields.map(Number);
  const stop = (message: string) => ({ message, warn: true, formula: "" });
  if (
    fields.length !== recipes[kind].length - 1 ||
    fields.some((x) => !x.trim())
  )
    return { message: "填写各项边界值后计算", formula: "", warn: false };
  if (fields.some((x) => !/^\d{1,7}(?:\.\d{1,6})?$/.test(x) || Number(x) <= 0))
    return stop("请输入正数，最多六位小数。");
  switch (kind) {
    case "pull": {
      if (c >= 3.3) return stop("VOL 须低于 3.3 V。");
      const lo = ((3.3 - c) * 1000) / d,
        hi = (1000 * b) / (0.8473 * a);
      const r = [10000, 4700, 1000].find(
        (x) => x * 0.99 >= lo && x * 1.01 <= hi,
      );
      return {
        message:
          "允许 " +
          lo.toFixed(1) +
          " 至 " +
          hi.toFixed(1) +
          " Ω · " +
          (r ? "试选 " + r + " Ω" : "现有阻值不满足"),
        formula:
          "3.3 V 单组上拉 · Rmin = (VDD − VOL) / IOL，Rmax = tr / (0.8473 Cb)。按 ±1% 筛选，板外上拉需要并联折算。",
        warn: !r,
      };
    }
    case "rc": {
      const [h, r, n] = [1000, 4700, 10000]
        .flatMap((r) =>
          [10, 100, 1000].map((n) => [1e9 / (2 * Math.PI * r * n), r, n]),
        )
        .sort(
          (x, y) => Math.abs(a - x[0]) - Math.abs(a - y[0]) || x[1] - y[1],
        )[0];
      const dev = (100 * (h - a)) / a;
      return {
        message:
          r +
          " Ω × " +
          n +
          " nF · " +
          h.toFixed(2) +
          " Hz，偏差 " +
          dev.toFixed(1) +
          "%" +
          (Math.abs(dev) > 20 ? "，超过试配范围" : ""),
        formula:
          "fc = 1 / (2πRC) · 同时调整所有外接模拟通道。仅估算标称值，不含信号源和采样负载。",
        warn: Math.abs(dev) > 20,
      };
    }
    case "sense": {
      if (b > 3.3 || a <= b)
        return stop("目标须低于输入上限，且不高于 3.3 V。");
      const rs = [1000, 4700, 10000];
      const best = rs
        .flatMap((r) =>
          rs.map((s) => [(a * 1.01 * s) / (r * 0.99 + s * 1.01), r, s]),
        )
        .filter(([x]) => x < b)
        .sort((x, y) => y[0] - x[0] || y[1] - x[1])[0];
      if (!best) return stop("没有满足输入边界的阻值组合。");
      return {
        message:
          "上臂 " +
          best[1] +
          " Ω · 下臂 " +
          best[2] +
          " Ω · 最高约 " +
          best[0].toFixed(3) +
          " V",
        formula:
          "按电阻 ±1% 估算，高端取下臂最大、上臂最小。对全部外接 ADC 替换原 RC 级，需重新核实带宽、源阻抗与保护。",
        warn: false,
      };
    }
    case "light": {
      if (a >= 3.3) return stop("压降须低于标称供电。");
      const r = [1000, 4700, 10000].find(
        (x) => (1000 * (3.3 - a)) / (x * 0.99) <= b,
      );
      return {
        message: r
          ? "试选 " +
            r +
            " Ω，电流上限约 " +
            ((1000 * (3.3 - a)) / (r * 0.99)).toFixed(3) +
            " mA"
          : "无满足条件的现有电阻",
        formula:
          "Imax = (3.3 − Vf,min) / (0.99 R) · 另核对供电偏差、实际亮度与额定值。",
        warn: !r,
      };
    }
    case "buck": {
      if (a <= b) return stop("降压输入需高于输出。");
      const ripple = (1000 * b * (1 - b / a)) / (c * d);
      return {
        message:
          "纹波 " +
          ripple.toFixed(3) +
          " A，估计峰值 " +
          (e + ripple / 2).toFixed(3) +
          " A" +
          (ripple >= 2 * e ? "，可能进入断续导通" : ""),
        formula:
          "连续导通理想降压 · ΔI = Vo(1 − Vo/Vin)/(fL)。需核实限流、饱和电流和温升。",
        warn: ripple >= 2 * e,
      };
    }
    case "ldo":
      if (a <= b) return stop("输入需高于输出。");
      return {
        message:
          "估算损耗 " +
          ((a - b) * c).toFixed(2) +
          " mW · 压差余量 " +
          (a - b - d).toFixed(3) +
          " V",
        formula: "P ≈ (Vin − Vout) × Iout，未含静态电流，需单独核对散热。",
        warn: a - b <= d,
      };
    case "fet":
      return {
        message:
          "导通损耗 " +
          (a * a * b).toFixed(2) +
          " mW · 开关损耗 " +
          ((c * d * e * f) / 2000).toFixed(2) +
          " mW",
        formula:
          "Irms²R 与 V I (tr + tf) f / 2，仅估算线性重叠，不含门极、反向恢复和寄生损耗。",
        warn: false,
      };
    case "adc": {
      if (!Number.isInteger(a) || a > 32)
        return stop("分辨率须为 1 至 32 的整数。");
      const ns = ((a + 1) * Math.LN2 * (b + c) * d) / 1000;
      const avail = (f * 1000) / e;
      return {
        message:
          "预计至少 " +
          ns.toFixed(2) +
          " ns，可用 " +
          avail.toFixed(2) +
          " ns" +
          (avail <= ns ? "，无采样余量" : ""),
        formula:
          "满量程阶跃至 ½ LSB · t ≥ (N+1) ln(2) RC。单极点估算，外部储能电容和芯片时序需另核对。",
        warn: avail <= ns,
      };
    }
    case "protection":
      if (c < b) return stop("请检查给定脉冲下的钳位电压与反向工作电压。");
      return {
        message:
          "工作余量 " +
          (b - a).toFixed(2) +
          " V · 钳位余量 " +
          (d - c).toFixed(2) +
          " V",
        formula:
          "按同一极性和脉冲条件比较。未检查能量、寄生电感、响应时间和信号完整性。",
        warn: b <= a || d <= c,
      };
  }
}
