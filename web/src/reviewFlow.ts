import type { AnswerReceipt, AnswerState, Detail } from "./api";

export const answerLabels = {
  pending: "已保存原话，待整理",
  integrated: "已写入需求",
  verify: "仍需核实",
  historical: "已由后续修订替换",
};

export function answerProgress(rows: AnswerState[] = []) {
  const pending = rows.filter((a) => a.status === "pending").length;
  const verify = rows.filter((a) => a.status === "verify").length;
  const integrated = rows.filter((a) => a.status === "integrated").length;
  const historical = rows.filter((a) => a.status === "historical").length;
  const summary = [
    pending && pending + " 项待整理",
    verify && verify + " 项仍需核实",
    integrated && integrated + " 项已写入需求",
    historical && historical + " 项历史回答",
  ].filter(Boolean).join(" · ");
  return { remaining: pending + verify, summary };
}

export function answerReceipt(receipt: AnswerReceipt) {
  return [
    receipt.stored && receipt.stored + " 项已写入需求",
    receipt.pending && receipt.pending + " 项已保存原话，待整理",
    "未调用模型",
  ].filter(Boolean).join(" · ");
}

export type Turn = "message" | "resume" | "organize";

// A dedicated command only references saved answers in the selected project.
// Never copy the user's unsent message or consultation mode into that command.
export function prepareTurn(kind: Turn, d: Detail | null, text: string, consult: boolean) {
  if (kind === "organize") {
    if (!d?.revisionId || d.pending || d.resumable || !answerProgress(d.answerStates).remaining)
      return null;
    return {
      prompt: "请整理已保存的补充回答，保留原话依据，只更新能核实的需求。",
      consult: false,
      useComposer: false,
    };
  }
  if (kind === "resume")
    return d?.resumable ? { prompt: null, consult: false, useComposer: false } : null;
  return text.trim() ? { prompt: text.trim(), consult, useComposer: true } : null;
}

export function projectName(prompt: string) {
  const head = prompt.trim()
    .replace(/^(?:我想要?|我要|我需要|请帮我|帮我|请)?\s*(?:做|设计|制作|开发|搭建)?\s*(?:一[个块台套款只])?\s*/, "")
    .split(/[，,。；;！？!?\n\r]/, 1)[0]
    .replace(/\s+/g, " ")
    .trim();
  const subject = head.replace(/^(.{2,}?)(?:需要连接|用于|用途为|用来|主要功能|要求是|供电方式|希望支持).*$/, "$1").trim();
  const chars = Array.from(subject);
  if (chars.length <= 26) return subject || "新项目";
  return chars.slice(0, 25).join("").trimEnd() + "…";
}

export type Change = { kind: string; before: string | null; after: string | null };

export function changeType(c: Change) {
  return c.before == null ? "新增" : c.after == null ? "移除" : "修改";
}

export function changeSummary(changes: Change[]) {
  if (!changes.length) return "两次保存的内容相同";
  const counts = new Map<string, number>();
  for (const c of changes) counts.set(c.kind, (counts.get(c.kind) || 0) + 1);
  const parts = [...counts].map(([name, n]) => name + " " + n + " 项");
  if (parts.length > 3)
    return parts.slice(0, 2).join(" · ") + " 等共 " + changes.length + " 项变更";
  return parts.join(" · ");
}
