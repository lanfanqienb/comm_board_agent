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
export type Catalog = {
  projects: Project[];
  model: string;
  configured: boolean;
};
export type Question = {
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
  id: string;
  mode: string;
  stamp: string;
  status: string;
  issue?: { message: string; hint: string };
  pending: number;
  resumable: boolean;
  revision: number | null;
  revisionId: string;
  goal: string;
  tokens: number;
  lastTokens: number;
  confirmed: boolean;
  eligible: boolean;
  designReady: boolean;
  questions: Question[];
  blockers: string[];
  conflicts: string[];
  risks: string[];
  messages: {
    user: boolean;
    text: string;
    steps: string[];
    time: string;
    question?: string;
  }[];
  items: {
    id: string;
    content: string;
    category: string;
    valid: boolean;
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
export async function api<T>(path: string, body?: unknown): Promise<T> {
  const r = await fetch("/api/projects" + path, {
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
