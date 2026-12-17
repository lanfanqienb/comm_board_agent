import { useState } from "react";
import {
  evaluate,
  evaluateThermal,
  type ThermalInputs,
  type DriveInputs,
} from "./drive";
const fields: Record<keyof DriveInputs, string> = {
  initial: "制动前 VM（V）",
  energy: "净回灌能量（mJ）",
  effective: "有效总电容（µF）",
  stall: "单台堵转电流（A）",
  other: "其余输入电流（A）",
  limit: "供电路径峰值上限（A）",
};
export function DriveCheck({
  locate,
  blocked,
}: {
  locate: (n: string) => void;
  blocked: boolean;
}) {
  const [values, set] = useState<DriveInputs>({
    initial: "",
    energy: "",
    effective: "",
    stall: "",
    other: "",
    limit: "",
  });
  const result = evaluate(values);
  return (
    <section className="scDrive">
      <div className="scRow">
        <h3>带载前先核对</h3>
        <button onClick={() => locate("VM")}>定位动力电源</button>
        <button onClick={() => locate("WAKE")}>定位休眠控制</button>
      </div>
      {blocked && (
        <p>
          <b>制动回灌</b>
          　串联二极管阻断了电流回到电池的路径。图中没有专用浪涌钳位，需先核算母线峰值。
        </p>
      )}
      <p>
        <b>双路堵转</b>
        　采样脚接地，未配置外部电流调节。还需核对驱动散热、连接器和保险措施。
      </p>
      <p>
        <b>故障关断</b>　IN1 为低、IN2
        为高时仍会反转。复位、断线、换向和故障时都要验证两路输入与休眠时序。
      </p>
      <details>
        <summary>试算母线峰值和双电机堵转负载</summary>
        <p>填写实测或有依据的边界值。本地试算不修改设计，留空表示未知。</p>
        <div className="scDriveInputs">
          {(Object.keys(fields) as (keyof DriveInputs)[]).map((k) => (
            <label key={k}>
              {fields[k]}
              <input
                inputMode="decimal"
                value={values[k]}
                placeholder="待填写"
                onChange={(e) => set({ ...values, [k]: e.target.value })}
              />
            </label>
          ))}
        </div>
        {result.invalid && (
          <p className="scDanger">请输入有效的正数，能量和其余电流可以为零。</p>
        )}
        <p className={result.voltageAlert ? "scDanger" : ""}>
          理想母线峰值　
          {result.vm === null ? "待补充" : result.vm.toFixed(3) + " V"}　
          {result.voltageAlert
            ? "超出工作范围或无上限余量，请调整储能与保护。"
            : "DRV8833 工作范围 2.7–10.8 V，需保留瞬态余量。"}
        </p>
        <p className={result.currentAlert ? "scDanger" : ""}>
          输入合计　
          {result.current === null
            ? "待补充"
            : result.current.toFixed(3) + " A"}
          　
          {result.margin !== null
            ? "峰值余量 " + result.margin.toFixed(3) + " A"
            : ""}
          　{result.currentAlert ? "供电能力不足或没有余量。" : ""}
        </p>
        <small>
          按电容单独吸收净能量估算，V² = V₀² +
          2E/C（J、F）。按两台相同电机同时堵转叠加其他负载。忽略寄生参数、动态限流和热效应，仍需台架测试。
        </small>
      </details>
      <ThermalCheck />
      <a
        href="https://www.ti.com/lit/ds/symlink/drv8833.pdf"
        target="_blank"
        rel="noreferrer"
      >
        TI DRV8833 · 工作条件、热参数与母线储能
      </a>
    </section>
  );
}

const thermalFields: Record<keyof ThermalInputs, string> = {
  ambient: "板周环境温度（°C）",
  loss: "驱动总损耗（W）",
  resistance: "本板有效热阻（°C/W）",
  target: "设计结温上限（°C）",
};
function ThermalCheck() {
  const [values, set] = useState<ThermalInputs>({
    ambient: "",
    loss: "",
    resistance: "",
    target: "",
  });
  const { junction, margin, warning, invalid } = evaluateThermal(values);
  return (
    <details className="scThermal">
      <summary>试算驱动稳态结温</summary>
      <p>
        填入两路同时工作时芯片的总损耗，包含导通和开关损耗。热阻需对应实际封装、铜皮、散热焊盘和风速。
      </p>
      <div className="scDriveInputs">
        {(Object.keys(thermalFields) as (keyof ThermalInputs)[]).map((k) => (
          <label key={k}>
            {thermalFields[k]}
            <input
              value={values[k]}
              placeholder="待填写"
              onChange={(e) => set({ ...values, [k]: e.target.value })}
            />
          </label>
        ))}
      </div>
      {invalid && (
        <p className="scDanger">
          请核对输入。损耗不能为负，热阻需为正，目标值须在 −40 至 150 °C 内。
        </p>
      )}
      <p className={warning ? "scDanger" : ""}>
        稳态结温　{junction === null ? "待补充" : junction.toFixed(1) + " °C"}　
        设计余量　{margin === null ? "待补充" : margin.toFixed(1) + " °C"}　
        {warning ? "已达设计上限或触及器件温度边界，请复核散热。" : ""}
      </p>
      <small>
        按 Tⱼ ≈ Tₐ + P × θⱼₐ 估算。150 °C
        为绝对上限，设计需留余量。请单独评估短时堵转和热冲击，最终以实际板级测试为准。
      </small>
    </details>
  );
}
