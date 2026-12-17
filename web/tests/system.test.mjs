import test from "node:test";
import assert from "node:assert/strict";
import { positions, progressCounts, snapshot, recommendMessage } from "../src/system.ts";
import { shownIds } from "../src/questionFlow.ts";

const architecture = {
  modules: [
    { id: "left", refs: [1] },
    { id: "host", refs: [1, 2] },
    { id: "right", refs: [] },
  ],
  links: [
    { source: "left", target: "host", kind: "power" },
    { source: "host", target: "right", kind: "bus" },
  ],
};
const proposal = {
  architecture,
  revision: "r1",
  version: 1,
  status: "ready",
  sources: [{ id: "1" }, { id: "2" }, { id: "3" }],
};

test("Only a structured proposal matching the active revision opens the panel", () => {
  const active = (p) => snapshot({ revisionId: "r1", preliminary: p });
  assert.equal(active(proposal), proposal);
  assert.equal(active({ ...proposal, revision: "r2" }), null);
  assert.equal(active({ ...proposal, status: "paused" }), null);
  assert.equal(active({ ...proposal, architecture: null }), null);
});

test("Mixed interfaces are counted once, shared facts count once, unused inputs stay visible", () => {
  const { power, signals, referenced, unmatched } = progressCounts(proposal);
  assert.equal(power.length, 1);
  assert.equal(signals.length, 1);
  assert.equal(referenced.size, 2);
  assert.deepEqual(unmatched, [{ id: "3" }]);
});

test("Layout places the busiest module in the center and gives every block a unique slot", () => {
  const { points, hub } = positions(architecture);
  assert.equal(hub, "host");
  assert.ok(points.get("host").x > points.get("left").x && points.get("host").x < points.get("right").x);
  for (let n = 1; n <= 32; n++) {
    const doc = { modules: Array.from({ length: n }, (_, i) => ({ id: String(i) })), links: [] };
    const { points, height } = positions(doc);
    assert.equal(new Set([...points.values()].map((p) => p.x + "," + p.y)).size, n);
    assert.ok([...points.values()].every((p) => p.y >= 29 && p.y < height - 29));
  }
});

test("Natural recommendation commands never absorb a qualification or a question", () => {
  for (const text of [
    "全部按推荐继续",
    "就按你的推荐吧",
    "剩下的按推荐",
    "按推荐生成系统方案",
    "请都按系统推荐继续。",
  ])
    assert.equal(recommendMessage(text), true, text);
  for (const text of [
    "全部按推荐，电机用外接",
    "为什么按推荐？",
    "按推荐可以吗",
    "这次先不按推荐",
    "推荐吗",
    "全部按推荐并确认选型",
  ])
    assert.equal(recommendMessage(text), false, text);
});

test("Numbered answers map to the visible choices ahead of supplementary inventory", () => {
  assert.deepEqual(
    shownIds({ questions: [{ id: "drive" }, { id: "motor", optionalFact: true }, { id: "interface" }] }),
    ["drive", "interface", "motor"],
  );
});
