import test from "node:test";
import assert from "node:assert/strict";
import {
  answerProgress,
  answerReceipt,
  prepareTurn,
  projectName,
  changeSummary,
  changeType,
} from "../src/reviewFlow.ts";

const answerStates = [
  { id: "a", status: "pending", text: "普通室内" },
  { id: "b", status: "integrated", text: "仅显示" },
  { id: "c", status: "verify", text: "每 2 秒左右" },
];
const d = { revisionId: "r1", questions: [], answerStates };

test("Empty cards do not imply that all free answers have been integrated", () => {
  assert.deepEqual(answerProgress(answerStates), {
    remaining: 2, summary: "1 项待整理 · 1 项仍需核实 · 1 项已写入需求",
  });
  assert.equal(answerProgress().remaining, 0);
  assert.equal(answerProgress([answerStates[1]]).remaining, 0);
});

test("A local receipt separates written fields from stored originals", () => {
  assert.equal(answerReceipt({ stored: 1, pending: 2 }),
    "1 项已写入需求 · 2 项已保存原话，待整理 · 未调用模型");
  assert.doesNotMatch(answerReceipt({ stored: 0, pending: 1 }), /已写入/);
  assert.doesNotMatch(answerReceipt({ stored: 1, pending: 0 }), /待整理/);
});

test("Explicit organize command ignores pending chat text and consultation mode", () => {
  const text = "尚未发送的咨询";
  const organize = prepareTurn("organize", d, text, true);
  assert.deepEqual(organize, {
    prompt: "请整理已保存的补充回答，保留原话依据，只更新能核实的需求。",
    consult: false, useComposer: false,
  });
  assert.deepEqual(prepareTurn("message", d, text, true), {
    prompt: text, consult: true, useComposer: true,
  });
  assert.equal(prepareTurn("message", d, "  ", false), null);
});

test("An interrupted turn must resume before another merge is posted", () => {
  for (const detail of [
    null, { ...d, revisionId: "" }, { ...d, pending: 1 }, { ...d, resumable: true },
    { ...d, answerStates: [] }, { ...d, answerStates: [answerStates[1]] },
  ]) assert.equal(prepareTurn("organize", detail, "草稿", false), null);
  assert.deepEqual(prepareTurn("resume", { ...d, resumable: true }, "草稿", true), {
    prompt: null, consult: false, useComposer: false,
  });
  assert.ok(prepareTurn("organize", { ...d, answerStates: [answerStates[2]] }, "", false));
});

test("Title keeps the hardware subject, omitting follow-up clauses and partial characters", () => {
  assert.equal(projectName("我想设计一块 STM32 最小系统板。用途为学习实验。需要连接为显示屏。"), "STM32 最小系统板");
  assert.equal(projectName("请帮我做一个 USB 转四路 RS-485，用于调试"), "USB 转四路 RS-485");
  assert.equal(projectName("设计一台 3.3 V 数据记录器需要连接为温度传感器"), "3.3 V 数据记录器");
  assert.equal(projectName("请设计一款"), "新项目");
  assert.equal(projectName("🌱".repeat(30)), "🌱".repeat(25) + "…");
});

test("Version headlines count changes without copying long quoted values", () => {
  const changes = [
    { kind: "需求", before: null, after: "新条目" },
    { kind: "需求", before: "旧数值", after: "新数值" },
    { kind: "验收标准", before: "旧条目", after: null },
  ];
  assert.deepEqual(changes.map(changeType), ["新增", "修改", "移除"]);
  assert.equal(changeSummary(changes), "需求 2 项 · 验收标准 1 项");
  assert.match(changeSummary([...changes, { kind: "假设" }, { kind: "回答" }]), /共 5 项变更/);
});
