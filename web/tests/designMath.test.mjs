import test from "node:test";
import assert from "node:assert/strict";
import { calculation as calc, recipes } from "../src/designMath.ts";
const compute = (kind, ...a) => calc(kind, a.map(String));
test("Empty and invalid fields cannot propose parts", () => {
  for (const kind of Object.keys(recipes)) {
    const fields = recipes[kind].slice(1).map(() => "1");
    for (const value of ["", "0", "3V", "-1", "Infinity", "1e6", "0.1111111"]) {
      fields[0] = value;
      assert.equal(calc(kind, fields).formula, "");
    }
  }
});
test("I2C uses tolerance and rejects an empty interval", () => {
  assert.match(compute("pull", 150, 300, 0.4, 3).message, /1000 Ω/);
  assert.equal(compute("pull", 450, 100, 0.4, 3).warn, true);
  assert.equal(compute("pull", 100, 300, 3.3, 5).warn, true);
});
test("Finite R and C choices stay within bounds", () => {
  assert.match(compute("rc", 1500).message, /1591.55 Hz/);
  assert.ok(compute("rc", 500000).warn);
  assert.match(compute("sense", 5, 3.1).message, /2.525 V/);
  assert.ok(compute("sense", 8, 4).warn);
  assert.match(compute("light", 1.6, 3).message, /1.717 mA/);
  assert.ok(compute("light", 1.6, 0.01).warn);
});
test("Buck ripple, LDO headroom, MOS conduction and switching", () => {
  assert.match(compute("buck", 10, 5, 500, 10, 1).message, /0.500 A.*1.250 A/);
  assert.ok(compute("buck", 10, 5, 500, 10, 0.1).warn);
  assert.match(compute("ldo", 5, 3.3, 84, 0.2).message, /142.80 mW/);
  assert.ok(compute("ldo", 3.4, 3.3, 200, 0.2).warn);
  assert.match(
    compute("fet", 2, 10, 12, 2, 50, 100).message,
    /40.00 mW.*60.00 mW/,
  );
});
test("ADC time and clamping margins flag unsafe comparisons", () => {
  assert.ok(compute("adc", 12, 10000, 1000, 10, 10, 3).warn);
  assert.equal(compute("adc", 12, 1000, 1000, 10, 10, 3).warn, false);
  assert.ok(compute("adc", 1.2, 1000, 1000, 10, 10, 3).warn);
  assert.equal(compute("protection", 5, 6, 8, 10).warn, false);
  assert.ok(compute("protection", 5, 6, 11, 10).warn);
});
