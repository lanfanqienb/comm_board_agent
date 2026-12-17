import type { Detail } from "./api";

const planLabels = {
  ready: "本版草案",
  paused: "已暂停",
  running: "正在生成",
  failed: "生成失败",
  outdated: "此前草案，已过期",
  blocked: "待补充条件",
};

export function preliminaryState(d: Detail) {
  const plan = d.preliminary;
  if (!plan) return null;
  const stale = plan.revision !== d.revisionId || plan.status === "outdated";
  const status = stale ? "outdated" : plan.status;
  const retry = (status === "failed" || status === "paused") &&
    !d.resumable && !d.pending;
  return {
    status,
    label: stale && !plan.text ? "上次请求已过期" : planLabels[status],
    retry,
    text: status === "ready" || stale ? plan.text : "",
    message: stale ? "需求或委托范围已变更，请以当前需求记录为准。" : plan.message,
  };
}

export function automaticPlan(turn: "message" | "resume" | "organize", consult: boolean) {
  return turn === "resume" || (turn === "message" && !consult);
}

export function canGenerate(d: Detail) {
  const state = preliminaryState(d);
  return progress(d).discuss && (!state || state.status === "outdated");
}

// Discussion, user approval and formal design admission are independent decisions.
export function progress(d: Detail) {
  const record = d.confirmed
    ? "本版需求已确认"
    : d.revision ? "草稿已保存" : "尚未保存";
  const waiting = !!d.pending || d.resumable;
  const discuss = !!d.planning?.ready && !waiting;
  const discussion = waiting
    ? "等待上次对话完成"
    : discuss
      ? "可讨论初步方案"
      : d.planning ? "讨论方案前还需核对" : "初步方案尚未评估";
  const design = d.designReady ? "正式设计就绪" : "正式设计未就绪";
  const checks = [...new Set([...(d.planning?.checks || []), ...(d.engineeringChecks || [])])];
  return { record, discussion, design, discuss, checks };
}

export function consultPrefill(text: string, prompt: string) {
  if (!prompt.trim() || (text.trim() && text !== prompt)) return null;
  return { text: prompt, consult: true };
}

export function discussionPrompt(d: Detail) {
  if (!progress(d).discuss) return "";
  return "请根据已记录的目标和条件，讨论初步系统方案。说明主要模块、连接方式、可选方案和取舍。" +
    "把待定项和假设单独列出，说明后续需要核实什么，不要改动或确认需求，也不要声称已完成设计或测试。";
}
