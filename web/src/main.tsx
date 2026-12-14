import { useEffect, useState, useRef } from "react";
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
  subscribe,
  type Preview,
  type Question,
  type Detail,
  type Report,
  type Catalog,
  type Project,
  type Activity as Jobs,
} from "./api";
import { Modal, Bubbles, ReviewPanel, Batch } from "./Workbench";
import { Board } from "./Board";
import "./style.css";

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
  | "preview"
  | "versions"
  | "adopt"
  | "new";
const titles = {
  settings: "工作台设置",
  help: "使用帮助",
  label: "重命名项目",
  delete: "永久删除项目",
  report: "导出需求报告",
  preview: "预览当前需求",
  versions: "版本记录",
  adopt: "核对设计假设",
  new: "新建项目",
};
function App() {
  const [catalog, setCatalog] = useState<Catalog>({
    projects: [],
    model: "",
    configured: false,
  });
  const [d, setDetail] = useState<Detail | null>(null);
  const [busy, setBusy] = useState(false);
  const [jobs, setJobs] = useState<Jobs>({});
  const [popup, show] = useState<Popup | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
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
  const [index, setIndex] = useState(0);
  const [width, setWidth] = useState(innerWidth);
  const [sidebar, setSide] = useState(innerWidth > 880);
  const [review, setReview] = useState(innerWidth > 1130);
  const [font, setFont] = useState(localStorage.fontsize || "15");
  const [tips, setTips] = useState(localStorage.tips !== "off");
  const box = useRef<HTMLTextAreaElement>(null);
  const file = useRef<HTMLInputElement>(null);
  const log = useRef<HTMLDivElement>(null);
  const draft = useRef<Record<string, string>>({});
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
    setDetail(next);
    setIndex(0);
    sessionStorage.selected = pid;
    return next;
  }
  function focus(s: string) {
    setText(s);
    setTimeout(() => {
      box.current?.focus();
      box.current?.setSelectionRange(s.length, s.length);
    }, 20);
  }
  function home() {
    draft.current[d?.id || ""] = text;
    setDetail(null);
    sessionStorage.removeItem("selected");
    setArchived(false);
    search("");
    setMenu("");
    setProblem("");
    focus(draft.current[""] || "");
    if (innerWidth <= 880) setSide(false);
  }
  function select(id: string) {
    task(async () => {
      draft.current[d?.id || ""] = text;
      await load(id);
      setText(draft.current[id] || "");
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
      if (width > 880 !== innerWidth > 880) setSide(innerWidth > 880);
      if (width > 1130 !== innerWidth > 1130) setReview(innerWidth > 1130);
      setWidth(innerWidth);
    }
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, [width]);
  function jump(i: number) {
    setIndex(i);
    if (innerWidth <= 1130) setReview(false);
    scroll();
  }
  useEffect(() => {
    task(async () => {
      const c = await sync();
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
        setTimeout(() => document.getElementById("search")?.focus(), 30);
      }
    }
    window.addEventListener("keydown", handle);
    return () => window.removeEventListener("keydown", handle);
  }, [popup]);

  async function create(title: string) {
    const { id } = await api<{ id: string }>("", { name: title });
    setArchived(false);
    search("");
    await sync();
    return load(id);
  }
  function manage(action: Popup, p?: Project) {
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
        draft.current[d?.id || ""] = text;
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
  function send(retry = false) {
    if (blocked || (!retry && !text.trim())) return;
    const prompt = retry ? null : text.trim();
    task(async () => {
      const active =
        d ||
        (await create(
          prompt!
            .replace(/^(我想|我要|请帮我|我需要)(做|设计)?(一个|一块)?/, "")
            .replace(/\s+/g, " ")
            .slice(0, 26) || "新项目",
        ));
      if (!retry) {
        setText("");
        setPending(prompt!);
        delete draft.current[d?.id || ""];
      }
      try {
        await api("/" + active.id + "/turn", {
          prompt,
          stamp: active.stamp,
          message_id: crypto.randomUUID(),
          shown: active.questions
            .slice(index * 3, index * 3 + 3)
            .map((q) => q.id),
        });
      } catch (e) {
        if (prompt) setText(prompt);
        throw e;
      } finally {
        await Promise.all([load(active.id), sync()]);
      }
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
  function reviewVersion() {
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
      await api("/" + d.id + "/confirm", preview.receipt);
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
      <textarea
        disabled={busy || !!popup}
        placeholder={
          welcome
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
          accept=".txt,.md,.csv,.json"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) attach(f).catch(error);
            e.target.value = "";
          }}
        />
        <button
          className="icon"
          title="添加文本资料"
          disabled={blocked}
          aria-label="添加文本资料"
          onClick={() => file.current?.click()}
        >
          <Paperclip />
        </button>
        <span className="divide" />
        <button
          className="model"
          title="查看模型配置"
          onClick={() => manage("settings")}
        >
          <Cpu />
          {catalog.model || "模型配置"}
          <ChevronDown />
        </button>
        <span className="shortcut">Shift + Enter 换行</span>
        {job ? (
          <button
            className="send"
            title="当前步骤结束后暂停"
            disabled={job.pausing}
            onClick={() => api("/" + d!.id + "/pause", {}).catch(error)}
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
        (sidebar ? " sideOn" : "") +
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
              onClick={() => setSide(true)}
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
              V{d.revision}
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
                onClick={() => setReview(!review)}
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
                  {(pending || job) && (
                    <div className="thinking">
                      <LoaderCircle className="spin" />
                      {job?.pausing
                        ? "将在当前步骤结束后暂停"
                        : job?.steps.at(-1) || "正在保存输入"}
                      {job && job.steps.length > 1 && (
                        <small>第 {job.steps.length - 1} 步</small>
                      )}
                    </div>
                  )}
                  {!job && !pending && d.resumable && isReq && (
                    <div className="restore">
                      <AlertTriangle />
                      <div>
                        <b>{d.issue?.message || "上次运行还有未处理的内容"}</b>
                        <p>
                          {d.issue?.hint ||
                            "可从保存的进度继续，无需重发原话。"}{" "}
                          恢复可能产生模型费用。
                        </p>
                      </div>
                      <button
                        className="outline"
                        disabled={blocked}
                        onClick={() => send(true)}
                      >
                        <RotateCw />
                        继续运行
                      </button>
                    </div>
                  )}
                  {!job && !pending && !d.pending && d.questions.length > 0 && (
                    <Batch
                      key={d.revisionId}
                      d={d}
                      index={index}
                      jump={jump}
                      answer={answer}
                      disabled={blocked}
                    />
                  )}
                  {!pending &&
                    d.revision &&
                    !d.questions.length &&
                    !d.pending &&
                    !d.resumable && (
                      <div className="info">
                        {d.designReady
                          ? "需求记录已确认，可进入设计。"
                          : d.confirmed
                            ? "已确认需求记录，设计准入仍有待满足的条件。"
                            : d.eligible
                              ? "当前没有待答问题，可预览并确认需求记录。"
                              : "请在工作台核对当前阻塞项。"}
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
            <i className={catalog.configured ? "on" : ""} />
            {catalog.configured ? "模型已配置" : "模型未配置"}
          </span>
          <span>
            <Activity />
            本轮 {(d?.lastTokens || 0).toLocaleString()} Token
          </span>
          <span>累计 {(d?.tokens || 0).toLocaleString()} Token</span>
          <span>本地工作空间</span>
        </footer>
      </main>
      {d && review && isReq && !welcome && (
        <ReviewPanel
          key={d.id}
          d={d}
          close={() => setReview(false)}
          busy={blocked}
          go={jump}
          open={manage}
          preview={reviewVersion}
          edit={(s) => {
            if (innerWidth <= 1130) setReview(false);
            focus(s);
          }}
        />
      )}
      {popup && (
        <Modal
          title={titles[popup]}
          wide={popup === "preview" || (!!report && popup === "report")}
          close={() => {
            if (!busy) {
              show(null);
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
              <div className="row">
                当前模型 <b>{catalog.model}</b>
              </div>
              <div className="row">
                API 密钥 <b>{catalog.configured ? "已配置" : "未配置"}</b>
              </div>
              <p>
                模型和密钥由本机项目的 .env
                文件管理。修改后请重启服务。发送需求或恢复任务可能产生费用。
              </p>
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
                每次展示最多 3
                个问题。点击选项会直接提交该回答，推荐值需要你主动选择。也可以直接在对话里补充多个参数。
              </p>
              <h4>核对记录</h4>
              <p>
                点击右上角工作台图标，查看需求、风险和验收标准。确认需求记录不会跳过设计准入检查。
              </p>
              <h4>本地保存</h4>
              <p>
                数据与终端项目共用。报告保存在
                reports/private，关闭浏览器不会删除项目。使用完毕后在启动窗口按
                Ctrl+C 关闭服务。
              </p>
            </>
          )}
          {popup === "versions" &&
            d?.versions.map((v) => (
              <div className="history" key={v.id}>
                <b>
                  第 {v.number} 版 · {v.changes} 条变更
                </b>
                <span>{new Date(v.time).toLocaleString()}</span>
                <p>{v.goal}</p>
                <small>{v.id}</small>
              </div>
            ))}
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
              <iframe title="需求预览" sandbox="" srcDoc={preview.html} />
              <p>
                {preview.limitations.join(" ") ||
                  "确认仅适用于上方展示的当前版本。"}
              </p>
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
          {popup === "report" && (
            <>
              {report ? (
                <>
                  {report.name.endsWith("html") ? (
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
                  导出当前第 {d?.revision}{" "}
                  版，包含需求、待答问题、风险和验收标准。文件将保存到本机
                  reports/private 目录。
                </p>
              )}
              <div className="modalActions">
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
