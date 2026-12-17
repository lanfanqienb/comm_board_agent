// node --test web/tests/questionFlow.test.mjs  (Node 22.18+)
import test from "node:test";
import assert from "node:assert/strict";
import {
  shownIds,
  visibleQuestions,
  canDelegate,
  empty,
  decisionPayload,
  retainAnswers,
  selection,
  visibleChoice,
} from "../src/questionFlow.ts";

const item = (id, overrides = {}) => ({
  id,
  digest: "digest-" + id,
  prompt: "是否指定主控型号？",
  canDefer: true,
  canDelegate: true,
  ...overrides,
});
const first = item("1", { role: "choice" });
const later = item("later", { decision: "delegate" });
const detail = {
  id: "project",
  stamp: "now",
  revisionId: "rev",
  questions: [
    first,
    item("2", { category: "使用偏好" }),
    item("3", { category: "工程核对", required: true }),
    item("4"),
  ],
  laterQuestions: [later],
  engineeringChecks: ["方案阶段核算功耗"],
};

test("Question numbers follow server order and exclude follow-ups", () => {
  assert.deepEqual(shownIds(detail), ["1", "2", "3", "4"]);
  assert.deepEqual(shownIds({ ...detail, questions: [] }), []);
  assert.equal(shownIds({ questions: Array.from({ length: 42 }, (_, i) => item(i)) }).length, 40);
});

test("Keep the active list within the request limit even after reordering", () => {
  const d = { questions: Array.from({ length: 45 }, (_, i) => choice(String(i))) };
  const inputs = { answers: { "44": "手填内容" } };
  const shown = visibleQuestions(d, inputs);
  assert.equal(shown.length, 40);
  assert.equal(shown.at(-1).id, "44");
  assert.deepEqual(shownIds(d, inputs), shown.map((q) => q.id));
  const full = selection(shown, inputs, true);
  assert.equal(full.answers.length, 40);
  assert.equal(full.answers.at(-1).text, "手填内容");
  assert.equal(full.answers.some((x) => x.question === "40"), false);
});

test("Legacy facts, typed fields and unverified candidates cannot be delegated", () => {
  for (const q of [
    item("p", { prompt: "手里已有电机吗？" }),
    item("b", { prompt: "预算上限是多少？" }),
    item("f", { role: "fact" }),
    item("e", { role: "engineering" }),
    item("r", { role: "choice", field: "input_voltage_v" }),
    item("a", { role: "choice", candidate: "5 V" }),
  ]) assert.equal(canDelegate(q), false);
});

test("Deferred and delegated decisions carry no fact or assumption", () => {
  for (const action of ["defer", "delegate"]) {
    assert.deepEqual(decisionPayload(detail, first, action, empty), {
      stamp: "now", revision: "rev", question: "1", digest: "digest-1", action,
    });
  }
  assert.equal(decisionPayload(detail, later, "resume", empty).question, "later");
  assert.throws(() => decisionPayload(detail, first, "resume", empty));
  assert.throws(() => decisionPayload(detail, later, "delegate", empty));
});

const choice = (id, extra = {}) => item(id, {
  role: "choice", choice: "A", options: [["建议 A", "A"]], ...extra,
});

test("Advance keeps edits and distinguishes adopted suggestions from delegated choices", () => {
  const rows = [choice("one"), choice("own"), choice("two", { choice: null })];
  const inputs = { answers: { own: "我的型号", hidden: "先前草稿" } };
  assert.deepEqual(selection(rows, inputs, true), {
    answers: [
      { question: "one", digest: "digest-one", text: "A", recommended: true },
      { question: "own", digest: "digest-own", text: "我的型号", recommended: false },
    ],
    delegates: [{ question: "two", digest: "digest-two" }],
  });
  assert.deepEqual(selection(rows, inputs, false), {
    answers: [{ question: "own", digest: "digest-own", text: "我的型号", recommended: false }],
    delegates: [],
  });
  assert.deepEqual(selection([], inputs, true), { answers: [], delegates: [] });
});

test("Automatic choices cannot invent a fact or bypass confirmation checks", () => {
  const rows = [
    choice("required", { required: true }),
    choice("bound", { field: "usb_connector" }),
    choice("fact", { role: "fact" }),
    choice("legacy", { role: null, prompt: "手头已有电池吗？" }),
    choice("deferred", { decision: "defer" }),
    choice("assumption", { assumption: { digest: "assumption" } }),
    choice("unseen", { options: [] }),
    choice("candidate", { candidate: "A" }),
    choice("openFact", { role: "fact", choice: null }),
    choice("no", { choice: null, canDelegate: false }),
  ];
  assert.deepEqual(selection(rows, empty, true), { answers: [], delegates: [] });
  const inputs = { answers: { required: "A", assumption: "A" }, recommendations: ["required"] };
  assert.equal(visibleChoice(rows[0]), null);
  assert.deepEqual(selection(rows, inputs, true).answers,
    [{ question: "required", digest: "digest-required", text: "A", recommended: false }]);
});

test("Only explicit clicks on a visible recommendation are tagged as adopted", () => {
  const rows = [choice("one")];
  const typed = { answers: { one: "A" } };
  const clicked = { ...typed, recommendations: ["one"] };
  assert.equal(selection(rows, clicked, false).answers[0].recommended, true);
  assert.equal(selection(rows, typed, false).answers[0].recommended, false);
  assert.deepEqual(retainAnswers(detail, detail, clicked), empty);
});

test("Reject stale pages, paused turns, assumptions and unsaved edits", () => {
  for (const changes of [
    { pending: 1 },
    { resumable: true },
    { questions: [item("1", { digest: "changed" })] },
    { questions: [item("1", { assumption: { digest: "assumption" } })] },
    { questions: [item("1", { canDefer: false, canDelegate: false })] },
  ]) {
    for (const action of ["defer", "delegate"])
      assert.throws(() => decisionPayload({ ...detail, ...changes }, first, action, empty));
  }
  assert.throws(() => decisionPayload(detail, first, "defer", { answers: { "1": "草稿" } }));
});

test("Keep unrelated edits only for the same project and question digest", () => {
  const inputs = { answers: { "2": "已有模块", "4": "室内" } };
  const after = {
    ...detail, stamp: "new", questions: [item("2"), item("4", { digest: "other" })],
  };
  assert.equal(decisionPayload(detail, first, "defer", inputs).question, "1");
  assert.deepEqual(retainAnswers(detail, after, inputs), { answers: { "2": "已有模块" } });
  assert.deepEqual(retainAnswers(detail, { ...after, id: "other" }, inputs), empty);
  assert.equal(inputs.answers["4"], "室内");
});
