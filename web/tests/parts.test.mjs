import test from "node:test";
import assert from "node:assert/strict";
import {
  citationStatus,
  pricing,
  quote,
  priceBreak,
  expired,
  targetMatches,
  comparison,
  supplySummary,
  compareCost,
} from "../src/parts.ts";
import { wireType, powerPaths, resourceRows } from "../src/system.ts";

const now = Date.now(),
  part = {
    model: "TEST",
    code: "C123",
    stock: "充足",
    params: { A: "1", B: "2" },
    time: new Date(now).toISOString(),
    moq: 5,
    unit: "个",
    tiers: [
      { start: 5, end: 9, price: 3 },
      { start: 10, end: null, price: 2 },
    ],
  };
test("Respect MOQ, gaps, end points, ambiguous ranges, and total at next tier", () => {
  assert.equal(pricing(part, 3), "未达起订量");
  assert.equal(quote(part, 9), 3);
  assert.equal(quote(part, 10), 2);
  assert.equal(quote({ ...part, tiers: [part.tiers[1]] }, 8), null);
  assert.equal(quote({ ...part, tiers: [...part.tiers, part.tiers[0]] }, 6), null);
  assert.equal(priceBreak(part, 9).delta, -7);
  assert.equal(priceBreak(part, 6).delta, 2);
  assert.equal(priceBreak(part, 2), undefined);
  assert.equal(quote(part, 5.1), null);
});
test("Comparison never substitutes a similar part, missing value, unavailable price or old quote", () => {
  const alt = {
    ...part,
    model: "TEST-1",
    params: { A: "1", C: "2" },
    tiers: [{ start: 5, end: null, price: 4 }],
  };
  assert.equal(targetMatches(part, "test"), true);
  assert.equal(targetMatches(alt, "TEST"), false);
  assert.equal(expired(part.time, now + 901000), true);
  assert.deepEqual(
    comparison([part, alt], 3, true).map((r) => r.label),
    ["B", "C"],
  );
  assert.equal(compareCost([part, alt], 5, now).delta, 5);
  for (const changed of [
    { time: "old" },
    { stock: "无货" },
    { moq: null },
    { unit: "卷" },
    { tiers: [] },
  ]) {
    assert.equal(compareCost([part, { ...alt, ...changed }], 5, now), undefined);
  }
  const result = supplySummary(
    [
      { state: "excluded", item: part },
      { state: "preferred", item: part, quantity: 1 },
    ],
    now + 901000,
  );
  assert.equal(result.unknown, 1);
  assert.equal(result.excluded, 1);
  assert.equal(result.missing, 1);
});
test("Power tree covers fan-out and cycles without counting control wires", () => {
  const links = [
    ["a", "b"],
    ["b", "c"],
    ["c", "b"],
    ["b", "d"],
    ["e", "f"],
    ["f", "e"],
  ].map(([source, target]) => ({ kind: "power", source, target }));
  links.push({ kind: "signal", label: "PWM", source: "a", target: "b" });
  const paths = powerPaths({ links });
  assert.equal(paths.length, 6);
  assert.equal(paths.filter((p) => p.loop).length, 2);
  assert.equal(wireType(links.at(-1)), "控制");
  assert.equal(wireType({ kind: "signal", label: "编码反馈" }), "反馈");
  assert.equal(wireType({ kind: "bus", label: "I²C" }), "通信");
  assert.equal(resourceRows({ modules: [{ resources: ["ADC × 5", "ADC × 5"] }] }).length, 1);
});

test("An old human decision cannot silently carry over to different parameters", () => {
  const evidence = { parameter: "A", value: "1", judgment: "consistent" };
  assert.equal(citationStatus(evidence, part), "个人核对相符");
  assert.match(citationStatus(evidence, { ...part, params: { A: "2" } }), /需复核/);
});

test("Purchase multiples are respected when comparing the next tier", () => {
  const p = { ...part, step: 4 };
  assert.equal(quote(p, 7), null);
  assert.match(pricing(p, 7), /4 的倍数/);
  assert.equal(quote(p, 8), 3);
  assert.deepEqual(priceBreak(p, 8), {qty:12,unit:2,delta:0});
  assert.equal(priceBreak({...p,tiers:[part.tiers[0],{start:10,end:11,price:2}]},8),undefined);
});
