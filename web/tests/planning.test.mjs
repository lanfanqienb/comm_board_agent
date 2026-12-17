import assert from "node:assert/strict";
import test from "node:test";
import {
  automaticPlan, canGenerate, preliminaryState, consultPrefill, discussionPrompt, progress,
} from "../src/planning.ts";
import { prepareTurn } from "../src/reviewFlow.ts";

const planning = {
  ready: true, reasons: [], open: ["假设未采纳 · 候选1"], checks: ["核算功耗"],
};
const draft = {
  revision: 3, planning, confirmed: false, eligible: false, designReady: false,
  questions: [{ required: true }], engineeringChecks: ["核算功耗", "核对引脚"],
};

test("A draft can support comparison despite open questions and no confirmation", () => {
  const before = structuredClone(draft);
  assert.deepEqual(progress(draft), {
    record: "草稿已保存", discuss: true, discussion: "可讨论初步方案",
    design: "正式设计未就绪", checks: ["核算功耗", "核对引脚"],
  });
  assert.deepEqual(draft, before);
});

test("Only explicit record and design flags enable their respective labels", () => {
  assert.equal(progress({ ...draft, eligible: true }).record, "草稿已保存");
  const confirmed = { ...draft, confirmed: true, verified: true };
  assert.equal(progress(confirmed).record, "本版需求已确认");
  assert.equal(progress(confirmed).design, "正式设计未就绪");
  assert.equal(progress({ ...confirmed, designReady: true }).design, "正式设计就绪");
  assert.equal(progress({ ...draft, revision: null }).record, "尚未保存");
});

test("No discussion action with unresolved direction, unavailable status or paused turn", () => {
  for (const change of [
    { planning: { ...planning, ready: false, reasons: ["核对冲突"] } },
    { planning: null }, { planning: undefined }, { pending: 1 }, { resumable: true },
  ]) {
    const d = { ...draft, confirmed: true, ...change };
    assert.equal(progress(d).discuss, false);
    assert.equal(discussionPrompt(d), "");
    assert.equal(consultPrefill("", discussionPrompt(d)), null);
  }
});

test("Discussion prefills a consultation without overwriting unsent text", () => {
  const prompt = discussionPrompt(draft);
  assert.match(prompt, /初步系统方案/);
  assert.doesNotMatch(prompt, /候选1/);
  assert.equal(consultPrefill("我还没有发送", prompt), null);
  const prefill = consultPrefill("", prompt);
  assert.deepEqual(prefill, { text: prompt, consult: true });
  assert.equal(prepareTurn("message", draft, prefill.text, prefill.consult).consult, true);
});

test("Replaced answers do not trigger a new merge", () => {
  const d = { ...draft, revisionId: "r", answerStates: [{ status: "historical" }] };
  assert.equal(prepareTurn("organize", d, "", false), null);
});

test("Only ordinary turns and an authorized resume request can generate a draft", () => {
  assert.equal(automaticPlan("message", true), false);
  assert.equal(automaticPlan("message", false), true);
  assert.equal(automaticPlan("organize", false), false);
  assert.equal(automaticPlan("resume", false), true);
});

const result = (status, revision = "r3") => ({
  ...draft, revisionId: "r3",
  preliminary: { revision, status, text: "仅供比较的方案", message: "原说明" },
});

test("A draft belongs to its own revision and never grants approval", () => {
  const d = result("ready");
  assert.equal(preliminaryState(d).text, d.preliminary.text);
  assert.equal(preliminaryState(d).status, "ready");
  assert.equal(canGenerate(d), false);
  assert.equal(progress(d).design, "正式设计未就绪");
  assert.equal(progress(d).record, "草稿已保存");
  const old = result("ready", "r2");
  assert.equal(preliminaryState(old).status, "outdated");
  assert.equal(canGenerate(old), true);
  assert.notEqual(preliminaryState(old).message, old.preliminary.message);
});

test("Retry only a current paused or failed plan with no pending requirement turn", () => {
  for (const status of ["failed", "paused"]) {
    const d = result(status);
    assert.equal(preliminaryState(d).retry, true);
    assert.equal(preliminaryState(d).text, "");
    assert.equal(preliminaryState({ ...d, pending: 1 }).retry, false);
    assert.equal(preliminaryState({ ...d, resumable: true }).retry, false);
    assert.equal(preliminaryState(result(status, "r2")).retry, false);
    assert.equal(canGenerate(d), false);
  }
  for (const status of ["blocked", "running", "ready"]) {
    assert.equal(preliminaryState(result(status)).retry, false);
    assert.equal(canGenerate(result(status)), false);
  }
  assert.equal(canGenerate(draft), true);
});
