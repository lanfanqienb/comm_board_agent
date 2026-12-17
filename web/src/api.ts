const key = "workspace-" + location.port;
if (location.hash.length > 1) {
  sessionStorage.setItem(key, location.hash.slice(1));
  history.replaceState(null, "", location.pathname);
}
export const token = sessionStorage.getItem(key) || "";
export type Project = {
  id: string;
  name: string;
  archived: boolean;
  updated: string | null;
};
export type Provider = "codex" | "api";
export type CodexChoice = { model: string; effort: string };
export type CodexModel = {
  id: string;
  label: string;
  efforts: string[];
  preferred: string;
};
export type CodexStatus = {
  models: CodexModel[];
  defaultModel: string | null;
  signedIn: boolean;
  plan: string;
  windows: {
    remaining: number;
    minutes: number | null;
    reset: number | null;
  }[];
  issue: string;
};
export type Catalog = {
  mode?: Mode;
  provider: Provider;
  selection: CodexChoice;
  projects: Project[];
  model: string;
  configured: boolean;
};
export type Mode = "beginner" | "standard" | "expert";
export type Decision = "defer" | "delegate" | "resume";
export type AnswerState = {
  id: string;
  prompt: string;
  text: string;
  status: "pending" | "integrated" | "verify" | "historical";
};
export type AnswerReceipt = { ok: true; stored: number; pending: number };
export type Question = {
  optionalFact?: boolean;
  role?: "choice" | "fact" | "engineering" | null;
  decision?: Exclude<Decision, "resume"> | null;
  canDelegate?: boolean;
  canDefer?: boolean;
  kind: string | null;
  title: string;
  category: string;
  candidate: string | null;
  id: string;
  digest: string;
  prompt: string;
  raw: string;
  field: string | null;
  required: boolean;
  unit: string | null;
  advice: string | null;
  choice: string | null;
  options: [string, string][];
  assumption?: {
    statement: string;
    risk: string;
    impact: string[];
    digest: string;
  };
};
export type Detail = {
  engineering?: import("./Engineering").Library;
  id: string;
  mode: string;
  stamp: string;
  status: string;
  issue?: { code: string; message: string; hint: string };
  lastProvider?: Provider;
  pending: number;
  resumable: boolean;
  revision: number | null;
  revisionId: string;
  goal: string;
  tokens: number;
  lastTokens: number;
  usage: {
    operations?: {title:string; count:number; input:number; output:number; time:string; unknown:number}[];
    count: number;
    input: number;
    output: number;
    recent: {
      time: string;
      kind: string;
      model: string;
      input: number;
      output: number;
      known: boolean;
    }[];
  };
  confirmed: boolean;
  eligible: boolean;
  designReady: boolean;
  parts?:import("./parts").Entry[];
  selections?:import("./Selection").Screening[];
  boardConfig?:import("./BoardReview").Config;
  preliminary?: Partial<import("./system").Snapshot> & {
    status: "ready" | "paused" | "running" | "failed" | "outdated" | "blocked";
    text: string;
    message: string;
    revision: string;
    provider?: string;
  } | null;
  planning?: {
    ready: boolean;
    reasons: string[];
    open: string[];
    checks: string[];
  } | null;
  questions: Question[];
  answerStates?: AnswerState[];
  laterQuestions?: Question[];
  engineeringChecks?: string[];
  blockers: string[];
  conflicts: string[];
  fixes: [string, string][];
  stage: string;
  verified: boolean;
  needsCriteria: boolean;
  risks: string[];
  recommendations?: string[];
  adoptedRecommendations?: string[];
  messages: {
    user: boolean;
    text: string;
    steps: string[];
    time: string;
    question?: string;
    fullText?: string;
  }[];
  items: {
    id: string;
    content: string;
    category: string;
    sources: string[];
    valid: boolean;
    adopted?: boolean;
    priority: string;
    method: string;
  }[];
  criteria: {
    condition: string;
    method: string;
    evidence: string;
    defined: boolean;
  }[];
  versions: {
    id: string;
    number: number;
    goal: string;
    time: string;
    changes: number;
    release: string | null;
    name: string;
    note: string;
  }[];
};
export type Preview = {
  html: string;
  receipt: Record<string, unknown>;
  limitations: string[];
  eligible: boolean;
  stamp: string;
};
export type Report = { path: string; name: string; content: string };
export type Activity = Record<string, { steps: string[]; pausing: boolean }>;
export function api<T>(path: string, body?: unknown): Promise<T> {
  return request<T>("/projects" + path, body);
}
export async function request<T>(path: string, body?: unknown): Promise<T> {
  const r = await fetch("/api" + path, {
    method: body ? "POST" : "GET",
    headers: { "X-Workspace": token, "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await r.json();
  if (!r.ok)
    throw Error(
      typeof data.detail === "string"
        ? data.detail
        : "请核对填写内容和项目状态。",
    );
  return data;
}
export function subscribe(update: (a: Activity) => void) {
  let alive = true,
    timer = 0,
    socket: WebSocket;
  function open() {
    socket = new WebSocket("ws://" + location.host + "/api/activity");
    socket.onopen = () => socket.send(token);
    socket.onmessage = (e) => update(JSON.parse(e.data));
    socket.onclose = (e) => {
      if (alive && e.code !== 1008) timer = window.setTimeout(open, 2500);
    };
  }
  open();
  return () => {
    alive = false;
    clearTimeout(timer);
    socket.close();
  };
}
