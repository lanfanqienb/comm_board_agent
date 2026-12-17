import { test } from "node:test";
import assert from "node:assert/strict";
import { evaluate } from "../src/drive.ts";
const trial = {
  initial: "8.4",
  energy: "1",
  effective: "10",
  stall: "1.2",
  other: "0.3",
  limit: "2.4",
};
test("capacitor energy in mJ and capacitance in µF", () => {
  const r = evaluate(trial);
  assert.ok(Math.abs(r.vm ** 2 - 270.56) < 1e-8);
  assert.equal(r.voltageAlert, true);
  assert.equal(r.currentAlert, true);
  assert.ok(Math.abs(r.margin + 0.3) < 1e-8);
});
test("empty fields are not zero, no assumed peak or storage", () => {
  const r = evaluate({ ...trial, effective: "", other: "" });
  assert.equal(r.vm, null);
  assert.equal(r.current, null);
  assert.equal(r.invalid, false);
  assert.equal(evaluate({ ...trial, energy: "0", other: "0" }).vm, 8.4);
  assert.equal(evaluate({ ...trial, other: "0" }).currentAlert, true);
});
test("reject non-finite and nonphysical inputs", () => {
  for (const value of ["0", "-1", "NaN", "1e900", "0x10"]) {
    const r = evaluate({ ...trial, effective: value });
    assert.equal(r.invalid, true);
    assert.equal(r.vm, null);
  }
});

import { evaluateThermal } from "../src/drive.ts";
test("steady junction uses total driver loss and board-specific thermal resistance", () => {
  const values = { ambient: "35", loss: "2", resistance: "35", target: "100" };
  const r = evaluateThermal(values);
  assert.equal(r.junction, 105);
  assert.equal(r.margin, -5);
  assert.equal(r.warning, true);
  assert.equal(evaluateThermal({ ...values, ambient: "-10" }).junction, 60);
  assert.equal(evaluateThermal({ ...values, resistance: "" }).junction, null);
  assert.equal(evaluateThermal({ ...values, target: "" }).margin, null);
  for (const bad of [
    { target: "155" },
    { resistance: "0" },
    { loss: "-2" },
    { ambient: "-280" },
  ]) {
    assert.equal(evaluateThermal({ ...values, ...bad }).invalid, true);
  }
  assert.equal(
    evaluateThermal({ ...values, ambient: "80", target: "" }).warning,
    true,
  );
});
