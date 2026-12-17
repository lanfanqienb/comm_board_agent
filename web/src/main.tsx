import { lazy, Suspense, useEffect, useState, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  Plus,
  Search,
  PanelLeft,
  PanelRight,
  ChevronRight,
  Folder,
  Archive,
  CircleHelp,
  Settings2,
  Ellipsis,
  Pencil,
  Trash2,
  RotateCw,
  ArchiveRestore,
  ArrowUp,
  Paperclip,
  Cpu,
  ArrowUpRight,
  Thermometer,
  Waypoints,
  Cable,
  ChevronDown,
  Check,
  Activity,
  LoaderCircle,
  Pause,
  RefreshCw,
  FileText,
  AlertTriangle,
  MessageSquare,
  Download,
  Lightbulb,
} from "lucide-react";
import {
  api,
  request,
  type CodexStatus,
  type CodexChoice,
  type Provider,
  subscribe,
  type Preview,
  type Decision,
  type AnswerReceipt,
  type Question,
  type Detail,
  type Report,
  type Catalog,
  type Project,
  type Activity as Jobs,
} from "./api";
import { Modal, Bubbles, ReviewPanel, SavedAnswers, Stages, Preliminary } from "./Workbench";
import { answerProgress, answerReceipt, prepareTurn, projectName, type Turn } from "./reviewFlow";
import { automaticPlan, consultPrefill, preliminaryState, progress } from "./planning";
import { Versions, versionTitle } from "./Versions";
import { Batch, modes } from "./Guided";
import {
  shownIds, visibleQuestions, selection, empty, retainAnswers, decisionPayload, type Inputs, type Selection,
} from "./questionFlow";
import type { Mode } from "./api";
import { Engineering } from "./Engineering";
import { Starters } from "./Starters";
import { PdfPages } from "./PdfPages";
import { Board } from "./Board";
import { Services, accountText, modelText } from "./Services";
import "./style.css";
import "./guided.css";
import "./engineering.css";
import { snapshot, recommendMessage, type Change } from "./system";
import "./system.css";

const SystemPanel = lazy(() => import("./SystemPanel"));

const examples = [
  {
    icon: Thermometer,
    name: "温度记录器",
    desc: "电池供电，连续记录一个月",
    text: "我想做一个电池供电的温度记录器，连续记录一个月。",
  },
  {
    icon: Cable,
    name: "UART 转接板",
    desc: "连接电脑和 MCU 调试口",
    text: "我想做一个 UART 转接板，用于连接电脑和 MCU 的调试口。",
  },
  {
    icon: Waypoints,
    name: "机器人控制板",
    desc: "多路通信与传感器采集",
    text: "我想做一块四足机器人控制板，需要多路通信和传感器采集。",
  },
];
type Popup =
  | "settings"
  | "help"
  | "label"
  | "delete"
  | "report"
  | "starters"
  | "usage"
  | "engineering"
  | "pdf"
  | "preview"
  | "versions"
  | "adopt"
  | "new";
const titles = {
  starters: "项目引导库",
  settings: "工作台设置",
  help: "使用帮助",
  label: "重命名项目",
  delete: "永久删除项目",
  report: "导出需求报告",
  usage: "项目 Token 用量",
  engineering: "工程试算",
  pdf: "选择 PDF 摘录",
  preview: "预览当前需求",
  versions: "版本记录",
  adopt: "核对设计假设",
  new: "新建项目",
};
function App() {
  const [catalog, setCatalog] = useState<Catalog>({
    provider: "codex",
    selection: { model: "", effort: "" },
    projects: [],
    model: "",
    configured: false,
  });
  const [account, setAccount] = useState<CodexStatus | null>(null);
  const [checking, setChecking] = useState(false);
  const [signingIn, setSigningIn] = useState(false);
  const codex = catalog.provider === "codex";
  const service = codex
    ? modelText(account, catalog.selection)
    : "API · " + catalog.model;
  const ready = codex ? account?.signedIn : catalog.configured;
  const overLimit = codex && account?.windows.some((w) => w.remaining === 0);
  const [d, setDetail] = useState<Detail | null>(null);
  const [busy, setBusy] = useState(false);
  const [jobs, setJobs] = useState<Jobs>({});
  const [estimateKind, setEstimateKind] = useState<string>();
  const [popup, show] = useState<Popup | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [pdf, setPdf] = useState<File | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [assume, setAssume] = useState<Question | null>(null);
  const [problem, setProblem] = useState("");
  const [toast, setToast] = useState("");
  const [filter, search] = useState("");
  const [archived, setArchived] = useState(false);
  const [menu, setMenu] = useState("");
  const [target, setTarget] = useState<Project | null>(null);
  const [name, setName] = useState("");
  const [text, setText] = useState("");
  const [pending, setPending] = useState("");
  const [mode, setMode] = useState<Mode>("beginner");
  const [major, setMajor] = useState(false);
  const [consult, setConsult] = useState(false);
  const [advancing, setAdvancing] = useState(false);
  const [selections, setSelections] = useState<Record<string, Inputs>>({});
  const inputs = d?.revisionId ? selections[d.revisionId] || empty : empty;
  const visible = d ? visibleQuestions(d, inputs) : [];
  const staged = Object.values(inputs.answers).some((v) => v.trim());
  const [width, setWidth] = useState(innerWidth);
  const [sidebar, setSide] = useState(innerWidth > 880);
  const [review, setReview] = useState(innerWidth > 1130);
  const [font, setFont] = useState(localStorage.fontsize || "15");
  const [tips, setTips] = useState(localStorage.tips !== "off");
  const box = useRef<HTMLTextAreaElement>(null);
  const file = useRef<HTMLInputElement>(null);
  const log = useRef<HTMLDivElement>(null);
  const revealPlan = useRef(false);
  const runningProject = useRef<string | null>(null);
  const draft = useRef<Record<string, { text: string; consult: boolean }>>({});
  const project = catalog.projects.find((p) => p.id === d?.id);
  const job = d ? jobs[d.id] : null;
  const blocked = busy || !!job;
  const welcome =
    !d ||
    (!d.messages.length &&
      !d.revision &&
      !pending &&
      d.mode === "requirements");
  const isReq = d?.mode === "requirements";
  const current = d ? progress(d) : null;
  const plan = d ? preliminaryState(d) : null;
  const scheme = snapshot(d);
  const [stage,setStage]=useState(1);
  const panelOpen=!!scheme && stage>1 && review && !welcome;
  function openStage(n:number) {
    setStage(n);
    setReview(true);
    if(n>1 || innerWidth<=880) setSide(false);
  }
  useEffect(()=>{
    if (scheme) {
      setStage(scheme.handoff?3:2);
      setSide(false);
      setReview(innerWidth>760);
    } else {
      setStage(1);
      if (innerWidth<=1130) setReview(false);
    }
  },[d?.id,scheme?.version]);
  function changeArchitecture(change:Change) {
    if (!d || !scheme || blocked) return;
    if (staged) return setProblem("请先保存或清除尚未提交的选择，再调整方案。");
    task(async()=>{
      await api("/"+d.id+"/architecture",{...change,stamp:d.stamp,version:scheme.version});
      await Promise.all([load(d.id),sync()]);
      openStage(change.action==="approve"?3:2);
      notify(change.action==="approve"?"方案已确认，已生成选型任务":"系统方案已另存为新版本");
    });
  }
  const switched = d?.lastProvider && d.lastProvider !== catalog.provider;
  const list = catalog.projects.filter(
    (p) =>
      p.archived === archived &&
      (p.name + " " + p.id).toLowerCase().includes(filter.toLowerCase().trim()),
  );
  function notify(s: string) {
    setToast(s);
    window.setTimeout(() => setToast((old) => (old === s ? "" : old)), 3800);
  }
  function error(e: unknown) {
    setProblem(
      e instanceof Error && e.message !== "Failed to fetch"
        ? e.message
        : "工作台连接已断开，请检查本机服务后刷新。",
    );
  }
  async function sync() {
    const result = await api<Catalog>("");
    setCatalog(result);
    return result;
  }
  async function checkAccount(login = false) {
    if (checking || signingIn) return;
    if (login) setSigningIn(true);
    else setChecking(true);
    try {
      const result = await request<CodexStatus>(
        login ? "/codex/login" : "/codex",
        login ? {} : undefined,
      );
      setAccount(result);
    } catch (e) {
      if (login) error(e);
      else
        setAccount({
          signedIn: false,
          plan: "",
          windows: [],
          issue: "service",
          models: [],
          defaultModel: null,
        });
    } finally {
      setChecking(false);
      setSigningIn(false);
    }
  }
  function choose(provider: Provider) {
    if (provider === catalog.provider) return;
    task(async () => {
      await request("/provider/" + provider, {});
      setCatalog((old) => ({ ...old, provider }));
      notify(
        provider === "codex" ? "已切换到 Codex 订阅" : "已切换到按量计费的 API",
      );
    });
  }
  function applyModel(choice: CodexChoice) {
    task(async () => {
      const selection = await request<CodexChoice>("/codex/selection", {
        choice,
        previous: catalog.selection,
      });
      setCatalog((old) => ({ ...old, selection }));
      notify("已保存模型设置，下次发送或恢复时生效");
    });
  }
  async function task(fn: () => Promise<void>) {
    if (busy) return;
    setProblem("");
    setBusy(true);
    setMenu("");
    try {
      await fn();
    } catch (e) {
      error(e);
    } finally {
      setBusy(false);
      setPending("");
    }
  }
  async function load(pid: string) {
    const next = await api<Detail>("/" + pid);
    applyDetail(next);
    return next;
  }
  function applyDetail(next: Detail) {
    if (next.id !== d?.id) setConsult(false);
    if (d?.id === next.id && d.revisionId)
      setSelections((prev) => {
        const prior = prev[d.revisionId];
        if (!prior) return prev;
        const copy = { ...prev };
        delete copy[d.revisionId];
        copy[next.revisionId] = retainAnswers(d, next, prior);
        return copy;
      });
    setDetail(next);
    sessionStorage.selected = next.id;
  }
  function focus(s: string) {
    setText(s);
    setTimeout(() => {
      box.current?.focus();
      box.current?.setSelectionRange(s.length, s.length);
    }, 20);
  }
  function home() {
    draft.current[d?.id || ""] = { text, consult };
    setConsult(draft.current[""]?.consult || false);
    setDetail(null);
    sessionStorage.removeItem("selected");
    setArchived(false);
    search("");
    setMenu("");
    setProblem("");
    focus(draft.current[""]?.text || "");
    if (innerWidth <= 880) setSide(false);
  }
  function select(id: string) {
    task(async () => {
      draft.current[d?.id || ""] = { text, consult };
      await load(id);
      setText(draft.current[id]?.text || "");
      setConsult(draft.current[id]?.consult || false);
      if (innerWidth <= 880) setSide(false);
      setReview(innerWidth > 1130);
    });
  }
  function scroll() {
    requestAnimationFrame(() => {
      if (log.current) log.current.scrollTop = log.current.scrollHeight;
    });
  }
  useEffect(() => {
    function resize() {
      if (width > 880 !== innerWidth > 880) setSide(innerWidth > 880 && stage===1);
      if (width > 1130 !== innerWidth > 1130 && stage !== 4) setReview(innerWidth > 1130);
      setWidth(innerWidth);
    }
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, [width,stage]);
  function jump(id: string) {
    if (innerWidth <= 1130) setReview(false);
    requestAnimationFrame(() => {
      const field = document.getElementById("question-" + id);
      const group=field?.closest("details");
      if (group) group.open=true;
      field?.focus({ preventScroll: true });
      field?.scrollIntoView({ block: "center" });
    });
  }
  useEffect(() => {
    task(async () => {
      const c = await sync();
      setMode(c.mode || "beginner");
      if (c.provider === "codex") void checkAccount();
      const p = c.projects.find((x) => x.id === sessionStorage.selected);
      if (p) {
        setArchived(p.archived);
        await load(p.id);
      }
    });
    return subscribe(setJobs);
  }, []);
  useEffect(() => {
    scroll();
  }, [d?.id, d?.messages.length, pending]);
  useEffect(() => {
    // A reload can reconnect while a job is running. The originating window
    // already refreshes in its request's finally block.
    if (job) {
      runningProject.current = busy && plan?.status !== "running" ? null : d?.id || null;
    } else if (d && runningProject.current === d.id && !busy) {
      runningProject.current = null;
      revealPlan.current = true;
      task(async () => { await Promise.all([load(d.id), sync()]); });
    }
  }, [job, d?.id]);
  useEffect(() => {
    if (busy || job || pending || advancing || !revealPlan.current) return;
    revealPlan.current = false;
    if (plan && plan.status !== "outdated") {
      requestAnimationFrame(() => {
        document.getElementById("preliminary")?.scrollIntoView({ block: "start" });
      });
    }
  }, [busy, job, pending, advancing, plan?.status]);
  useEffect(() => {
    if (box.current) {
      box.current.style.height = "auto";
      box.current.style.height = Math.min(185, box.current.scrollHeight) + "px";
    }
  }, [text, d?.id]);
  useEffect(() => {
    document.documentElement.style.setProperty("--font", font + "px");
    localStorage.fontsize = font;
    localStorage.tips = tips ? "on" : "off";
  }, [font, tips]);
  useEffect(() => {
    function handle(e: KeyboardEvent) {
      if (e.key === "Escape" && !popup) {
        setMenu("");
        if (innerWidth <= 880) setSide(false);
        if (innerWidth <= 1130) setReview(false);
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSide(true);
        if(panelOpen) setReview(false);
        setTimeout(() => document.getElementById("search")?.focus(), 30);
      }
    }
    window.addEventListener("keydown", handle);
    return () => window.removeEventListener("keydown", handle);
  }, [popup,panelOpen]);

  async function create(title: string) {
    const { id } = await api<{ id: string }>("", { name: title });
    setArchived(false);
    search("");
    await sync();
    return load(id);
  }
  function manage(action: Popup, p?: Project) {
    if (action === "settings") void checkAccount();
    setProblem("");
    setTarget(p || null);
    setName(action === "label" ? p!.name : "");
    setMenu("");
    setPreview(null);
    setReport(null);
    show(action);
  }
  function saveProject(
    op: "label" | "delete" | "archive" | "new",
    p: Project | null = target,
  ) {
    task(async () => {
      if (op === "new") {
        draft.current[d?.id || ""] = { text, consult };
        await create(name.trim());
        focus("");
        setReview(innerWidth > 1130);
        if (innerWidth <= 880) setSide(false);
      } else if (p) {
        const current = d?.id === p.id ? d : await api<Detail>("/" + p.id);
        await api("/" + p.id + (op === "delete" ? "/delete" : "/label"), {
          name: op === "archive" ? p.name : name.trim(),
          archived: op === "archive" ? !p.archived : p.archived,
          stamp: current.stamp,
        });
        await sync();
        if (d?.id === p.id) {
          if (op === "label") await load(p.id);
          else home();
        }
        if (op === "delete") delete draft.current[p.id];
        notify(
          op === "delete"
            ? "已删除项目"
            : op === "archive"
              ? p.archived
                ? "项目已恢复"
                : "项目已归档"
              : "已更新项目名称",
        );
      }
      show(null);
    });
  }
  function send(kind: Turn = "message") {
    if (blocked || (kind === "organize" && staged)) return;
    if (kind==="message" && !consult && d?.revisionId && recommendMessage(text) && !d.pending && !d.resumable) {
      if (scheme && !staged) openStage(scheme.handoff?3:2);
      else advance(selection(visible,inputs,true));
      setText("");
      return;
    }
    const turn = prepareTurn(kind, d, text, consult);
    if (!turn) return;
    const { prompt, useComposer } = turn;
    task(async () => {
      const autoPlan = automaticPlan(kind, turn.consult);
      revealPlan.current = autoPlan;
      const active = d || (await create(projectName(prompt!)));
      if (prompt) setPending(prompt);
      if (useComposer) {
        setText("");
        delete draft.current[d?.id || ""];
      }
      try {
        await api("/" + active.id + "/turn", {
          provider: catalog.provider,
          selection: catalog.selection,
          prompt,
          stamp: active.stamp,
          message_id: crypto.randomUUID(),
          mode,
          consult: turn.consult,
          auto_plan: autoPlan,
          shown: kind === "organize" ? [] : shownIds(active, inputs),
        });
        if (useComposer) setConsult(false);
      } catch (e) {
        if (useComposer && prompt) setText(prompt);
        throw e;
      } finally {
        await Promise.all([load(active.id), sync()]);
        if (codex) void checkAccount();
      }
    });
  }
  function askQuestion(prompt: string) {
    const prefill = consultPrefill(text, prompt);
    if (!prefill) {
      setProblem("输入框已有内容，已保留。请先处理原内容，再请求咨询。");
      return;
    }
    setConsult(prefill.consult);
    focus(prefill.text);
  }
  function decide(q: Question, action: Decision) {
    if (!d || blocked) return;
    task(async () => {
      const next = await api<Detail>(
        "/" + d.id + "/decision",
        decisionPayload(d, q, action, inputs),
      );
      if (next.id !== d.id) throw Error("项目已变更，请刷新后核对。");
      applyDetail(next);
      if (action === "delegate") {
        notify("已交给 AI 随方案推荐，尚未选定答案。");
      } else if (action === "resume") {
        notify("已恢复填写");
        jump(q.id);
        return;
      } else notify("已标为待定，可随时恢复填写。");
    });
  }
  function answer(q: Question, value: string, confirmed = false) {
    if (!d) return;
    if (q.assumption && !confirmed) {
      setAssume(q);
      show("adopt");
      return;
    }
    task(async () => {
      const res = await api<{ message: string }>("/" + d.id + "/answer", {
        stamp: d.stamp,
        question: q.id,
        digest: q.digest,
        revision: d.revisionId,
        text: value,
        assumption: q.assumption?.digest || null,
      });
      await load(d.id);
      await sync();
      show(null);
      notify(res.message);
      scroll();
    });
  }
  function saveBatch(selected: Question[]) {
    if (!d) return;
    task(async () => {
      const receipt = await api<AnswerReceipt>("/" + d.id + "/answers", {
        stamp: d.stamp,
        revision: d.revisionId,
        answers: selection(selected, inputs, false).answers,
      });
      await load(d.id);
      await sync();
      notify(answerReceipt(receipt));
      scroll();
    });
  }
  function advance(data: Selection) {
    if (blocked || !d?.revisionId || d.pending || d.resumable) return;
    task(async () => {
      setAdvancing(true);
      revealPlan.current = true;
      try {
        await api<{ status: string }>("/" + d.id + "/advance", {
          stamp: d.stamp,
          revision: d.revisionId,
          provider: catalog.provider,
          selection: catalog.selection,
          mode,
          message_id: crypto.randomUUID(),
          answers: data.answers,
          delegates: data.delegates,
          rebuild: plan?.status==="ready" && !scheme,
        });
      } finally {
        // Answers may already be committed when the model fails. Reload
        // before retrying and keep the independent chat draft untouched.
        try {
          await Promise.all([load(d.id), sync()]);
        } finally {
          setAdvancing(false);
          scroll();
          if (codex) void checkAccount();
        }
      }
    });
  }
  function editPlan() {
    if (!text.trim()) setConsult(false);
    else if (consult) setProblem("已保留输入框中的咨询。修改需求前，请先处理原文并退出只咨询。");
    box.current?.focus();
  }
  function pause() {
    if (d) api("/" + d.id + "/pause", {}).catch(error);
  }
  function reviewVersion() {
    setMajor(false);
    if (!d) return;
    task(async () => {
      const data = await api<Preview>("/" + d.id + "/preview", {
        stamp: d.stamp,
      });
      setPreview(data);
      setDetail({ ...d, stamp: data.stamp });
      show("preview");
    });
  }
  function confirm() {
    if (!d || !preview) return;
    task(async () => {
      await api("/" + d.id + "/confirm", { ...preview.receipt, major });
      await load(d.id);
      await sync();
      show(null);
      notify("已确认当前版本的需求记录");
    });
  }
  function exportFile(fmt: string) {
    if (!d) return;
    task(async () => {
      const data = await api<Report>("/" + d.id + "/report/" + fmt, {
        stamp: d.stamp,
      });
      setReport(data);
      notify("已保存到 reports/private");
    });
  }
  async function attach(f: File) {
    if (/\.pdf$/i.test(f.name)) {
      if (f.size > 12 * 1024 * 1024)
        return setProblem("PDF 文件超过 12 MB，请先截取需要的章节。");
      setPdf(f);
      manage("pdf");
      return;
    }
    if (f.size > 60000 || !/\.(txt|md|csv|json)$/i.test(f.name))
      return setProblem(
        "请选择 60 KB 以内的 TXT、Markdown、CSV 或 JSON 文本。",
      );
    const content = (
      text +
      "\n\n【" +
      f.name +
      "】\n" +
      (await f.text())
    ).trim();
    if (content.length > 60000) return setProblem("内容过长，请先精简资料。");
    focus(content);
    notify("文本已放入输入框，请检查后再发送");
  }
  const composer = (
    <div className="composer">
      <small className="readonly">
        {consult
          ? "本次只解答，不修改需求或生成方案 · 发送将使用所选模型"
          : (scheme?"可直接提问，修改需求后会重新评估方案。":"条件明确后自动生成系统方案。") +
            (codex ? "使用订阅额度。" : "API 按用量计费。")}
      </small>
      <textarea
        disabled={busy || !!popup}
        placeholder={
          consult
            ? "知识咨询 · 这次只解答，不修改需求"
            : welcome
              ? "描述你想做的硬件、使用场景或关键参数…"
              : "补充需求、回答问题或提出修改…"
        }
        ref={box}
        rows={2}
        maxLength={60000}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (!e.nativeEvent.isComposing && e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            send();
          }
        }}
      />
      <div className="actions">
        <input
          hidden
          type="file"
          ref={file}
          accept=".txt,.md,.csv,.json,.pdf"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) attach(f).catch(error);
            e.target.value = "";
          }}
        />
        <button
          className="icon"
          title="添加文本或 PDF 资料"
          disabled={blocked}
          aria-label="添加文本或 PDF 资料"
          onClick={() => file.current?.click()}
        >
          <Paperclip />
        </button>
        <button
          className="consult"
          type="button"
          aria-pressed={consult}
          disabled={blocked}
          title="只解答问题，不改变需求。发送一次后恢复正常"
          onClick={() => setConsult(!consult)}
        >
          {consult ? "✓ 只咨询" : "只咨询"}
        </button>
        <span className="divide" />
        <button
          className="model"
          title={service + " · 切换模型服务与查看额度"}
          onClick={() => manage("settings")}
        >
          <Cpu />
          <span>{service}</span>
          <ChevronDown />
        </button>
        <span className="shortcut">Shift + Enter 换行</span>
        {job ? (
          <button
            className="send"
            title="当前步骤结束后暂停"
            disabled={job.pausing}
            onClick={pause}
          >
            <Pause />
          </button>
        ) : (
          <button
            className="send"
            title="发送"
            aria-label="发送"
            disabled={!text.trim() || blocked}
            onClick={() => send()}
          >
            <ArrowUp />
          </button>
        )}
      </div>
    </div>
  );
  const alert = problem && (
    <div className="notice" role="alert">
      <AlertTriangle />
      <span>{problem}</span>
      <button onClick={() => setProblem("")}>知道了</button>
    </div>
  );
  const overlay =
    (sidebar && width <= 880) || (review && width <= 1130 && isReq && !welcome);
  return (
    <div
      className={
        "app" +
        (sidebar ? " sideOn" : "") + (panelOpen ? " wideSystem" : "") +
        (review && isReq && !welcome ? " workOn" : "")
      }
      onClick={() => setMenu("")}
    >
      {overlay && (
        <div
          className="scrim"
          onClick={() => {
            if (innerWidth <= 880) setSide(false);
            setReview(false);
          }}
        />
      )}
      {sidebar && (
        <aside className="side">
          <div className="brand">
            <img src="/chip.svg" />
            硬件工作台
            <button
              className="icon"
              title="收起侧栏"
              onClick={() => setSide(false)}
            >
              <PanelLeft />
            </button>
          </div>
          <button
            className="new primary"
            disabled={busy}
            onClick={() => manage("new")}
          >
            <Plus />
            新建项目
          </button>
          <label className="search">
            <Search />
            <input
              id="search"
              placeholder="搜索项目"
              value={filter}
              onChange={(e) => search(e.target.value)}
            />
            <kbd>Ctrl K</kbd>
          </label>
          <div className="groupTitle">
            {archived ? "已归档" : "最近项目"} <span>{list.length}</span>
          </div>
          <div className="projects">
            {list.map((p, i) => (
              <div
                key={p.id}
                className={"project " + (d?.id === p.id ? "current" : "")}
              >
                <button
                  disabled={busy}
                  className="projectName"
                  title={p.name + " · " + p.id}
                  onClick={() => select(p.id)}
                >
                  <MessageSquare />
                  <span>{p.name}</span>
                </button>
                <button
                  className={"icon dots " + (menu === p.id ? "active" : "")}
                  aria-label={p.name + " 更多"}
                  onClick={(e) => {
                    e.stopPropagation();
                    setMenu(menu === p.id ? "" : p.id);
                  }}
                >
                  <Ellipsis />
                </button>
                {menu === p.id && (
                  <div
                    className={
                      "popover " + (i >= 3 && i > list.length - 4 ? "up" : "")
                    }
                  >
                    <button onClick={() => manage("label", p)}>
                      <Pencil />
                      重命名
                    </button>
                    <button onClick={() => saveProject("archive", p)}>
                      {archived ? <ArchiveRestore /> : <Archive />}
                      {archived ? "恢复项目" : "归档项目"}
                    </button>
                    <button className="red" onClick={() => manage("delete", p)}>
                      <Trash2 />
                      删除项目
                    </button>
                  </div>
                )}
              </div>
            ))}
            {!list.length && (
              <p className="nothing">
                {filter
                  ? "无匹配项目"
                  : archived
                    ? "还没有归档项目"
                    : "还没有项目"}
              </p>
            )}
          </div>
          <footer>
            <button
              onClick={() => {
                setArchived(!archived);
                search("");
              }}
            >
              {archived ? <Folder /> : <Archive />}
              {archived ? "返回最近项目" : "已归档项目"}
            </button>
            <button onClick={() => manage("settings")}>
              <Settings2 />
              工作台设置
            </button>
          </footer>
        </aside>
      )}
      <main>
        <header className="top">
          {!sidebar && (
            <button
              className="icon"
              title="展开侧栏"
              onClick={() => {setSide(true); if(panelOpen) setReview(false)}}
            >
              <PanelLeft />
            </button>
          )}
          <button className="crumb" disabled={busy} onClick={home}>
            <Folder />
            工作空间
          </button>
          <ChevronRight />
          <b>{project?.name || "新项目"}</b>
          {d?.revision && (
            <button className="version" onClick={() => manage("versions")}>
              {scheme?"需求 · ":""}{versionTitle(d)}
            </button>
          )}
          <div className="right">
            {d && (
              <button
                title="刷新"
                className="icon"
                disabled={blocked}
                onClick={() =>
                  task(async () => {
                    await sync();
                    await load(d.id);
                  })
                }
              >
                <RefreshCw />
              </button>
            )}
            {isReq && !welcome && (
              <button
                className="icon"
                title="项目工作台"
                onClick={() => {if (!review && stage>1) setSide(false); setReview(!review)}}
              >
                <PanelRight />
              </button>
            )}
            <button
              className="icon"
              title="帮助"
              onClick={() => manage("help")}
            >
              <CircleHelp />
            </button>
          </div>
        </header>
        {!welcome && isReq && d && <Stages d={d} stage={stage} go={openStage} />}
        {!popup && alert}

        {welcome ? (
          <div className="welcomeScroll">
            <div className="welcome">
              <Board />
              <h1>{project?.name || "今天想设计什么硬件？"}</h1>
              <p>从一个想法开始，和 Agent 一起梳理需求、核对参数。</p>
              {composer}
              {tips && (
                <>
                  <div className="exampleLabel">
                    <Lightbulb />
                    试试这些项目
                    <button
                      className="link"
                      style={{ marginLeft: "auto" }}
                      onClick={() => manage("starters")}
                      disabled={blocked}
                    >
                      项目引导库 <ChevronRight />
                    </button>
                  </div>
                  <div className="examples">
                    {examples.map((ex, i) => (
                      <button
                        key={i}
                        className={"ex ex" + i}
                        onClick={() => focus(ex.text)}
                      >
                        <i>
                          <ex.icon />
                        </i>
                        <ArrowUpRight />
                        <strong>{ex.name}</strong>
                        <span>{ex.desc}</span>
                      </button>
                    ))}
                  </div>
                </>
              )}
            </div>
          </div>
        ) : (
          d && (
            <>
              <div ref={log} className="log">
                <div className="conversation">
                  <Bubbles d={d} />
                  {pending && (
                    <div className="bubble user">
                      <div className="body">{pending}</div>
                    </div>
                  )}
                  {(pending || job || advancing) && (
                    <div className="thinking" role="status">
                      <LoaderCircle className="spin" />
                      {job?.pausing
                        ? "将在当前步骤结束后暂停"
                        : job?.steps.at(-1) || (advancing ? "正在处理选择" : "正在保存输入")}
                      {job && job.steps.length > 1 && (
                        <details className="runningLog"><summary>查看进度 · {job.steps.length}</summary>
                          <ol>{job.steps.map((s,i)=><li key={i}>{s}{i===job.steps.length-1?" · 进行中":""}</li>)}</ol>
                        </details>
                      )}
                      {job && (
                        <button className="link" disabled={job.pausing} onClick={pause}>
                          {job.pausing ? "暂停中" : "暂停"}
                        </button>
                      )}
                    </div>
                  )}
                  {!job && !pending && d.resumable && isReq && (
                    <div className="restore">
                      <AlertTriangle />
                      <div>
                        <b>
                          {switched
                            ? "上次运行已暂停，原消息已保存"
                            : d.issue?.message || "上次运行还有未处理的内容"}
                        </b>
                        <p>
                          {!switched && (d.issue?.hint || "无需重发原话。")}{" "}
                          {codex
                            ? "继续运行将使用 Codex 订阅额度。"
                            : "继续运行将使用按量计费的 API。"}
                        </p>
                      </div>
                      <button
                        className="outline"
                        disabled={blocked}
                        onClick={() => send("resume")}
                      >
                        <RotateCw />
                        继续运行
                      </button>
                    </div>
                  )}
                  {!job && !pending && !advancing && <SavedAnswers d={d} />}
                  {!job && !pending && !advancing && !d.pending && !d.resumable && !!d.revision && isReq && plan?.status !== "running" && (
                    <div className={scheme && !staged?"supplement":""}>
                    {scheme && <section className="planSummary" id="preliminary">
                      <header><Waypoints/><b>系统方案 · V{scheme.version}</b><em>{scheme.handoff?"已确认":"待确认"}</em></header>
                      <p>{scheme.architecture.summary}</p>
                      <div>{scheme.architecture.modules.map(m=><span key={m.id}>{m.name}</span>)}</div>
                      <button className="link" onClick={()=>openStage(scheme.handoff?3:2)}>{scheme.handoff?"查看选型任务":"查看系统方案"}<ArrowUpRight/></button>
                    </section>}
                    <Batch
                      key={d.revisionId}
                      d={d}
                      visible={visible}
                      mode={mode}
                      inputs={inputs}
                      service={service}
                      cost={codex ? "消耗订阅额度" : "产生 API 按量费用"}
                      update={(v) =>
                        setSelections((prev) => ({
                          ...prev,
                          [d.revisionId]: v,
                        }))
                      }
                      save={saveBatch}
                      advance={advance}
                      decide={decide}
                      ask={askQuestion}
                      answer={answer}
                      disabled={blocked || d.resumable}
                    />
                    </div>
                  )}
                  {!job && !pending && !advancing && isReq && !scheme && (
                    <Preliminary
                      d={d}
                      busy={blocked || !!d.pending || d.resumable}
                      service={service}
                      retry={() => advance({ answers: [], delegates: [] })}
                      edit={editPlan}
                      pause={pause}
                    />
                  )}
                  {!pending &&
                    d.revision &&
                    !d.planning &&
                    !d.questions.length &&
                    !d.laterQuestions?.length &&
                    !answerProgress(d.answerStates).remaining &&
                    !d.pending &&
                    !d.resumable && (
                      <div className="info">
                        {current?.record} · {current?.design}
                      </div>
                    )}
                </div>
              </div>
              {isReq ? (
                <div className="composeDock">{composer}</div>
              ) : (
                <div className="info">
                  这是早期工具对话，仅供查阅。请新建项目进行需求分析。
                </div>
              )}
            </>
          )
        )}
        <footer className="bottom">
          <span>
            <i className={ready && !overLimit ? "on" : ""} />
            {codex
              ? overLimit
                ? "Codex 额度已用尽"
                : accountText(account)
              : ready
                ? "API 已配置"
                : "API 未配置"}
          </span>
          <span>
            <Activity />
            上次操作 {(d?.lastTokens || 0).toLocaleString()} Token
          </span>
          <button
            className="usageLink"
            onClick={() => manage("usage")}
            disabled={!d || busy}
          >
            累计 {(d?.tokens || 0).toLocaleString()} Token{" "}
            {d && <ChevronDown />}
          </button>
          <span>本地工作空间</span>
        </footer>
      </main>
      {d && scheme && (
        <Suspense fallback={panelOpen ? <aside className="systemPanel" role="status">正在打开系统方案…</aside> : null}>
          <SystemPanel
            designProps={{provider:catalog.provider,selection:catalog.selection,refresh:async()=>{
              const data=await api<Detail>("/"+d.id);
              setDetail(last=>last?.id===data.id?data:last);void sync();
            }}}
            hidden={!panelOpen}
            key={d.id + "-" + scheme.version}
            d={d}
            plan={scheme}
            close={() => setReview(false)}
            stage={stage}
            go={openStage}
            submit={changeArchitecture}
            ask={(s)=>{askQuestion(s); if(width<=1130 && !text.trim())setReview(false)}}
            batchUpdate={(prev,stamp,selections)=>{setDetail(last=>last?.id===d.id&&last.stamp===prev?{...last,stamp,selections}:last);void sync()}}
            boardSaved={(stamp,boardConfig)=>{setDetail(last=>last?.id===d.id&&last.stamp===d.stamp?{...last,stamp,boardConfig}:last);void sync()}}
            saved={(stamp,parts,selections)=>{setDetail(last=>last?.id===d.id&&last.stamp===d.stamp?{...last,stamp,parts,selections}:last);void sync()}}
            disabled={blocked || !!d.pending || d.resumable || staged}
            alert={problem}
          />
        </Suspense>
      )}
      {d && review && !panelOpen && isReq && !welcome && (
        <ReviewPanel
          key={d.id}
          d={{ ...d, questions: visible }}
          close={() => setReview(false)}
          busy={blocked}
          mode={mode}
          go={jump}
          open={(action, kind) => {
            setEstimateKind(kind);
            manage(action);
          }}
          preview={() => {
            if (staged) {
              setProblem(
                "有尚未保存的选择。请先保存草稿，或清除选择后再预览。",
              );
              scroll();
            } else reviewVersion();
          }}
          edit={(s) => {
            if (text.trim() && text !== s) {
              setProblem("输入框已有内容，已保留。请先处理原内容。");
              return;
            }
            setConsult(s.startsWith("请帮我分析以下冲突"));
            if (innerWidth <= 1130) setReview(false);
            focus(s);
          }}
        />
      )}
      {popup && (
        <Modal
          title={titles[popup]}
          wide={
            popup === "starters" ||
            popup === "engineering" ||
            popup === "pdf" ||
            popup === "versions" ||
            popup === "preview" ||
            (!!report && popup === "report")
          }
          close={() => {
            if (!busy) {
              show(null);
              setPdf(null);
              setProblem("");
            }
          }}
        >
          {alert}
          {(popup === "new" || popup === "label" || popup === "delete") && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                saveProject(popup);
              }}
            >
              {popup === "delete" && (
                <p className="red">
                  将永久删除「{target?.name}
                  」的对话、版本、确认与审核记录。已导出的报告保留。此操作无法撤销。
                </p>
              )}
              <label>
                {popup === "delete" ? "输入完整项目名以确认" : "项目名称"}
                <input
                  className="nameInput"
                  placeholder={
                    popup === "delete" ? target?.name : "例如，无线温度记录器"
                  }
                  maxLength={70}
                  autoFocus
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </label>
              <div className="modalActions">
                <button
                  type="button"
                  className="outline"
                  onClick={() => show(null)}
                >
                  取消
                </button>
                <button
                  disabled={
                    busy ||
                    !name.trim() ||
                    (popup === "delete" && name.trim() !== target?.name)
                  }
                  className={"primary " + (popup === "delete" ? "danger" : "")}
                >
                  {popup === "delete"
                    ? "永久删除"
                    : popup === "new"
                      ? "创建项目"
                      : "保存"}
                </button>
              </div>
            </form>
          )}
          {popup === "settings" && (
            <>
              <label className="row">
                需求引导
                <select
                  value={mode}
                  disabled={blocked}
                  onChange={(e) => {
                    const next = e.target.value as Mode;
                    task(async () => {
                      await request("/guidance/" + next, {});
                      setMode(next);
                    });
                  }}
                >
                  {Object.entries(modes).map(([v, text]) => (
                    <option key={v} value={v}>
                      {text}
                    </option>
                  ))}
                </select>
              </label>
              <p>
                {
                  {
                    beginner:
                      "先问用途和外部条件，提供通俗解释，技术细节往后放。",
                    standard: "优先必答项，按需展开建议和原因。",
                    expert: "展示原始问题、参数名、单位与依据。",
                  }[mode]
                }
                切换不会更改已有需求。
              </p>
              <Services
                catalog={catalog}
                account={account}
                checking={checking}
                signingIn={signingIn}
                applyModel={applyModel}
                blocked={blocked || signingIn}
                choose={choose}
                refresh={() => checkAccount()}
                login={() => checkAccount(true)}
              />
              <div className="row">
                对话字号
                <select value={font} onChange={(e) => setFont(e.target.value)}>
                  <option value="14">紧凑</option>
                  <option value="15">标准</option>
                  <option value="17">大号</option>
                </select>
              </div>
              <label className="row">
                首页显示示例项目
                <input
                  type="checkbox"
                  checked={tips}
                  onChange={(e) => setTips(e.target.checked)}
                />
              </label>
              {d && <p>项目 ID　{d.id}</p>}
            </>
          )}
          {popup === "help" && (
            <>
              <h4>开始对话</h4>
              <p>
                输入想法后按 Enter
                发送。点击回形针可把本地文本放进输入框，检查后再发送。模型会收到发送的内容，请勿包含密钥。
              </p>
              <h4>补充与修改</h4>
              <p>
                问题集中展示。可自己填写、暂时待定或交给 AI 随方案推荐。「仅保存草稿」在本地保存原话和可直接写入的字段。
                「全部按推荐继续」保留手填内容，采用标有推荐的选择，并按按钮旁的说明授权未选项。明确选择优先在本地整理，其他回答按需调用当前模型。条件足够时生成系统方案。
              </p>
              <h4>核对记录</h4>
              <p>
                点击右上角工作台图标，查看需求、风险和验收标准。系统方案可按模块修改，确认后可按模块查立创商城、比参数、看规格书和保存候选。查货仅发送查询词或商品编号，不会下单。
                「只咨询」可比较方案，不会修改需求。确认需求仅针对本版，
                正式设计仍需通过准入检查。设计就绪不表示已完成硬件设计或实物测试。
              </p>
              <h4>本地保存</h4>
              <p>
                数据与终端项目共用。报告保存在
                reports/private，关闭浏览器不会删除项目。使用完毕后在启动窗口按
                Ctrl+C 关闭服务。
              </p>
            </>
          )}
          {popup === "versions" && d && (
            <Versions
              d={d}
              busy={blocked}
              run={(action, payload) =>
                task(async () => {
                  await api("/" + d.id + "/" + action, {
                    stamp: d.stamp,
                    ...payload,
                  });
                  await load(d.id);
                  await sync();
                  if (action === "restore") {
                    show(null);
                    notify("已恢复为新草稿，请重新核对");
                  } else notify("已保存标记");
                })
              }
            />
          )}
          {popup === "adopt" && assume?.assumption && (
            <>
              <h4>{assume.assumption.statement}</h4>
              <p>影响　{assume.assumption.impact.join("、")}</p>
              <p className="warning">风险　{assume.assumption.risk}</p>
              <button
                className="primary"
                disabled={busy}
                onClick={() => answer(assume, "接受该假设", true)}
              >
                我已了解风险，接受这项假设
              </button>
            </>
          )}
          {popup === "preview" && preview && (
            <>
              {current && (
                <p className="previewState">
                  {current.record} · {current.discussion} · {current.design}
                </p>
              )}
              <iframe title="需求预览" sandbox="" srcDoc={preview.html} />
              {!!answerProgress(d?.answerStates).remaining && (
                <p className="warning">
                  补充回答中还有待整理或待核实的内容。请以预览中的需求明细为准。
                </p>
              )}
              {!!preview.limitations.length && <p>{preview.limitations.join(" ")}</p>}
              <p>
                {d?.confirmed
                  ? "本版需求已确认。验收标准仍需按实际设计验证。"
                  : "确认仅适用于本版需求记录。正式设计仍需通过准入检查。"}
              </p>
              {!d?.confirmed && preview.eligible && d?.versions.some((v) => v.release) && (
                <label className="row">
                  作为重大变更，升级主版本
                  <input
                    type="checkbox"
                    checked={major}
                    onChange={(e) => setMajor(e.target.checked)}
                  />
                </label>
              )}
              <div className="modalActions">
                <button className="outline" onClick={() => show(null)}>
                  返回
                </button>
                {!d?.confirmed && (
                  <button
                    disabled={busy || !preview.eligible}
                    className="primary"
                    onClick={confirm}
                  >
                    <Check />
                    确认本版需求记录
                  </button>
                )}
              </div>
            </>
          )}
          {popup === "starters" && (
            <Starters
              insert={(value) => {
                const next = [text, value].filter(Boolean).join("\n\n");
                if (next.length > 60000)
                  return setProblem("输入内容过长，请先精简。");
                show(null);
                focus(next);
              }}
            />
          )}
          {popup === "usage" && d && (
            <>
              <div className="estIntro">
                <Activity />
                <div>
                  <b>
                    {d.tokens.toLocaleString()} Token · {d.usage.count}{" "}
                    次模型返回
                  </b>
                  <small>
                    输入 {d.usage.input.toLocaleString()}　输出{" "}
                    {d.usage.output.toLocaleString()}
                  </small>
                </div>
              </div>
              <p>
                按模型返回的用量统计，不能直接换算成订阅剩余额度或费用。一次对话可能请求多次。填写问题、工程试算、预览和导出都在本机完成。
              </p>
              {!!d.usage.operations?.length && <><h4>按操作统计</h4>
                {d.usage.operations.map((op,i)=><div key={i} className="usageRow">
                  <div><b>{op.title}</b> · {(op.input+op.output).toLocaleString()} Token</div>
                  <small>{new Date(op.time).toLocaleString("zh-CN")}　{op.count} 次返回{op.unknown>0?" · 部分用量未知":""}</small>
                </div>)}</>}
              <h4>最近的模型返回</h4>
              {!d.usage.count && <p>这个项目还没有模型返回记录。</p>}
              {d.usage.recent.map((row, i) => (
                <div className="usageRow" key={i}>
                  <div>
                    <b>{row.kind==="初步方案"?"系统方案":row.kind}</b>{" "}
                    <small>{new Date(row.time).toLocaleString("zh-CN")}</small>
                  </div>
                  <small>
                    {row.model && <>{row.model}{"　"}</>}
                    {row.known
                      ? "输入 " +
                        row.input.toLocaleString() +
                        "　输出 " +
                        row.output.toLocaleString()
                      : "未返回用量"}
                  </small>
                </div>
              ))}
            </>
          )}
          {popup === "engineering" && d?.engineering && (
            <Engineering
              initial={estimateKind}
              d={d}
              library={d.engineering}
              busy={busy}
              save={(payload) =>
                task(async () => {
                  await api("/" + d.id + "/estimate?save=true", payload);
                  await load(d.id);
                  notify("已更新本版报告的试算记录");
                })
              }
              ask={(value) => {
                const next = [text, value].filter(Boolean).join("\n\n");
                if (next.length > 60000)
                  return setProblem("输入框内容过长，请先精简。");
                show(null);
                setConsult(true);
                if (innerWidth <= 1130) setReview(false);
                focus(next);
              }}
            />
          )}
          {popup === "pdf" && pdf && (
            <PdfPages
              file={pdf}
              insert={(value) => {
                const next = [text, value].filter(Boolean).join("\n\n");
                if (next.length > 60000)
                  return setProblem("内容过长，请减少所选页或精简输入。");
                setConsult(true);
                show(null);
                setPdf(null);
                focus(next);
                notify("已放入输入框，请检查后再发送");
              }}
            />
          )}
          {popup === "report" && (
            <>
              {report ? (
                <>
                  {report.name.endsWith("pdf") ? (
                    <p>PDF 已生成，可从下方路径打开。</p>
                  ) : report.name.endsWith("html") ? (
                    <iframe
                      title="需求报告"
                      sandbox=""
                      srcDoc={report.content}
                    />
                  ) : (
                    <pre>{report.content}</pre>
                  )}
                  <p>已保存到 {report.path}</p>
                </>
              ) : (
                <p>
                  导出当前{d && versionTitle(d)}
                  ，包含需求、待答问题、风险和验收标准。文件将保存到本机
                  reports/private 目录。
                </p>
              )}
              <div className="modalActions fileActions">
                <button
                  className="outline"
                  disabled={busy}
                  onClick={() => exportFile("pdf")}
                >
                  <Download />
                  导出 PDF
                </button>
                <button
                  className="outline"
                  disabled={busy}
                  onClick={() => exportFile("md")}
                >
                  <FileText />
                  Markdown
                </button>
                <button
                  className="primary"
                  disabled={busy}
                  onClick={() => exportFile("html")}
                >
                  <Download />
                  导出 HTML
                </button>
              </div>
            </>
          )}
        </Modal>
      )}
      {toast && (
        <div className="toast" role="status">
          <Check />
          {toast}
        </div>
      )}
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
