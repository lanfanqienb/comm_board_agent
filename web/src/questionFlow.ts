import type { Decision, Detail, Question } from "./api";

export type Inputs = { answers: Record<string, string>; recommendations?: string[] };
export const empty: Inputs = { answers: {} };

// Match the API bound without silently dropping edits during a reprioritization.
export const maxQuestions = 40;
export function visibleQuestions(d: Pick<Detail, "questions">, inputs = empty) {
  if (d.questions.length <= maxQuestions) return d.questions;
  let room = maxQuestions - d.questions.filter((q) => inputs.answers[q.id]?.trim()).length;
  return d.questions.filter((q) => inputs.answers[q.id]?.trim() || room-- > 0).slice(0, maxQuestions);
}

export function shownIds(d: Pick<Detail, "questions">, inputs = empty) {
  const visible=visibleQuestions(d, inputs);
  const shown=[...visible.filter(q=>!q.optionalFact),...visible.filter(q=>q.optionalFact)];
  return shown.map((q) => q.id);
}

function asksForFact(q: Question) {
  // Old snapshots predate the explicit role. Err on the side of leaving
  // physical facts and constraints to the user rather than delegating them.
  return q.role === "fact" || (!q.role &&
    /已有|现有|手头|手里|是否有|有没有|已经|已买|购买|买了|实物|指定|限制|必须|预算|上限|要求|环境|在哪里|用途|实际|现成|接口标识/.test(q.prompt));
}

export function canDelegate(q: Question) {
  return !!q.canDelegate && !q.assumption && !q.required && !q.decision && !q.field &&
    !q.candidate && q.role !== "engineering" && !asksForFact(q);
}

export function visibleChoice(q: Question) {
  if (q.assumption || q.decision || q.required || q.field || q.candidate || asksForFact(q) ||
      q.role === "engineering" || !q.choice?.trim()) return null;
  return q.options.some(([label, value]) => label.trim() && value === q.choice)
    ? q.choice : null;
}

type Reference = { question: string; digest: string };
export type Selection = {
  answers: (Reference & { text: string; recommended?: boolean })[];
  delegates: Reference[];
};

export function selection(visible: Question[], inputs: Inputs, useRecommendations: boolean): Selection {
  const result: Selection = { answers: [], delegates: [] };
  for (const q of visible) {
    if (q.assumption || q.decision) continue;
    const ref = { question: q.id, digest: q.digest };
    const text = inputs.answers[q.id]?.trim();
    if (text) {
      const recommended = !!inputs.recommendations?.includes(q.id) && visibleChoice(q) === text;
      result.answers.push({ ...ref, text, recommended });
      continue;
    }
    if (!useRecommendations) continue;
    const choice = visibleChoice(q);
    if (choice) result.answers.push({ ...ref, text: choice, recommended: true });
    else if (!q.choice && canDelegate(q)) result.delegates.push(ref);
  }
  return result;
}

export function retainAnswers(before: Detail, after: Detail, inputs: Inputs): Inputs {
  if (before.id !== after.id) return empty;
  const answers: Record<string, string> = {};
  for (const q of after.questions) {
    if (inputs.answers[q.id] &&
        before.questions.some((old) => old.id === q.id && old.digest === q.digest))
      answers[q.id] = inputs.answers[q.id];
  }
  const recommendations = inputs.recommendations?.filter((id) => answers[id]);
  return recommendations?.length ? { answers, recommendations } : { answers };
}

export function decisionPayload(d: Detail, q: Question, action: Decision, inputs: Inputs) {
  const pool = action === "resume" ? d.laterQuestions : d.questions;
  const current = pool?.find((item) => item.id === q.id && item.digest === q.digest);
  if (!current || current.assumption || !d.revisionId || d.pending || d.resumable ||
      (action === "defer" && !current.canDefer) ||
      (action === "delegate" && !canDelegate(current)))
    throw Error("此问题暂时无法操作，请核对项目状态或刷新页面。");
  if (inputs.answers[q.id]?.trim())
    throw Error("这项已有填写内容，请先保存或清除这一项。");
  return {
    stamp: d.stamp,
    revision: d.revisionId,
    question: q.id,
    digest: q.digest,
    action,
  };
}
