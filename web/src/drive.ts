// Ideal, isolated DC link after a blocking diode. All inputs are supplied by the reviewer.
export type DriveInputs = {
  initial: string;
  energy: string;
  effective: string;
  stall: string;
  other: string;
  limit: string;
};
export function evaluate(input: DriveInputs) {
  function number(x: string, zero = false) {
    const n = Number(x);
    return /^(?:\d+(?:\.\d*)?|\.\d+)$/.test(x.trim()) &&
      n <= 1e7 &&
      n >= 0 &&
      (zero || n > 0)
      ? n
      : null;
  }
  const v = number(input.initial),
    e = number(input.energy, true),
    c = number(input.effective);
  const i = number(input.stall),
    other = number(input.other, true),
    limit = number(input.limit);
  const vm =
    v !== null && e !== null && c !== null
      ? Math.sqrt(v * v + (2000 * e) / c)
      : null;
  const current = i !== null && other !== null ? 2 * i + other : null;
  const invalid = Object.entries(input).some(
    ([k, x]) =>
      x.trim() !== "" && number(x, k === "energy" || k === "other") === null,
  );
  return {
    invalid,
    vm,
    current,
    voltageAlert:
      (v !== null && (v < 2.7 || v >= 10.8)) || (vm !== null && vm >= 10.8),
    currentAlert: current !== null && limit !== null && current >= limit,
    margin: current !== null && limit !== null ? limit - current : null,
  };
}

export type ThermalInputs = {
  ambient: string;
  loss: string;
  resistance: string;
  target: string;
};

// Use board-specific effective thermal resistance and full device loss, not motor output power.
export function evaluateThermal(input: ThermalInputs) {
  let invalid = false;
  function read(
    key: keyof ThermalInputs,
    min: number,
    max: number,
  ): number | null {
    const text = input[key].trim();
    if (!text) return null;
    const value = Number(text);
    if (
      !/^-?(?:\d+(?:\.\d*)?|\.\d+)$/.test(text) ||
      value < min ||
      value > max ||
      (key === "resistance" && value === 0)
    ) {
      invalid = true;
      return null;
    }
    return value;
  }
  const ambient = read("ambient", -273.15, 150);
  const loss = read("loss", 0, 1e5);
  const resistance = read("resistance", 0, 1e5);
  const target = read("target", -40, 150);
  const junction =
    ambient === null || loss === null || resistance === null
      ? null
      : ambient + loss * resistance;
  const margin =
    junction !== null && target !== null ? target - junction : null;
  return {
    invalid,
    junction,
    margin,
    warning:
      (margin !== null && margin <= 0) ||
      (junction !== null && (junction >= 150 || junction < -40)),
  };
}
