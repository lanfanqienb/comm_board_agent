import { useState, useEffect } from "react";
import { api, type Detail } from "./api";
import { changeSummary, changeType, type Change } from "./reviewFlow";
import { Download, History, Bookmark } from "lucide-react";

type Version = Detail["versions"][number];
type Inspection = {
  html: string;
  confirmed: boolean;
  changes: Change[];
};
export function versionTitle(d: Detail) {
  if (!d.revision) return "尚未保存";
  const release = d.versions.find((v) => v.release)?.release;
  return d.confirmed
    ? release || "已确认"
    : release
      ? "草稿 · 基于 " + release
      : "草稿 · 已自动保存";
}
export function Versions({
  d,
  busy,
  run,
}: {
  d: Detail;
  busy: boolean;
  run: (action: string, payload: object) => void;
}) {
  const [id, setId] = useState(d.revisionId);
  const active = d.versions.find((v) => v.id === id)!;
  const [compare, setCompare] = useState("");
  const [all, setAll] = useState(false);
  const [report, setReport] = useState(false);
  const [restore, setRestore] = useState(false);
  const [name, setName] = useState(active.name);
  const [note, setNote] = useState(active.note);
  const [info, setInfo] = useState<Inspection | null>(null);
  const [problem, error] = useState("");
  const visible = d.versions.filter(
    (v) => v.id === d.revisionId || v.release || v.name || v.note,
  );
  const other = d.versions.filter((v) => v.id !== id);
  const older = other.filter((v) => v.number < active.number);
  const against = compare || older.find((v) => v.release)?.id || older[0]?.id;
  const title = (v: Version) =>
    [
      v.release ||
        (v.id === d.revisionId
          ? "当前草稿"
          : v.name
            ? "保存点"
            : "自动保存 " + v.number),
      v.name,
    ]
      .filter(Boolean)
      .join(" · ");
  useEffect(() => {
    let alive = true;
    error("");
    setInfo(null);
    api<Inspection>("/" + d.id + "/version", {
      stamp: d.stamp,
      revision: id,
      against,
    })
      .then((r) => {
        if (alive) setInfo(r);
      })
      .catch((e) => {
        if (alive) error(e.message);
      });
    return () => {
      alive = false;
    };
  }, [id, against, d.stamp, d.id]);
  function download() {
    if (!info) return;
    const a = document.createElement("a");
    a.href = URL.createObjectURL(
      new Blob([info.html], { type: "text/html;charset=utf-8" }),
    );
    a.download =
      "需求记录-" + (active.release || "草稿-" + active.number) + ".html";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1500);
  }
  return (
    <div className="timeline">
      <nav>
        <h4>需求分析</h4>
        <p>草稿和保存点均保留。确认本版需求后生成需求版本号。</p>
        {(all ? d.versions : visible).map((v) => (
          <button
            key={v.id}
            aria-pressed={id === v.id}
            onClick={() => {
              setId(v.id);
              setName(v.name);
              setNote(v.note);
              setCompare("");
              setRestore(false);
              setReport(false);
            }}
          >
            <b>{title(v)}</b>
            <small>{new Date(v.time).toLocaleString()}</small>
          </button>
        ))}
        {visible.length < d.versions.length && (
          <button className="link" onClick={() => setAll(!all)}>
            <History />
            {all ? "收起自动保存" : "查看全部自动保存"}
          </button>
        )}
      </nav>
      <section>
        <h3>{title(active)}</h3>
        <p>{active.goal}</p>
        <div className="savedNote">
          <input
            maxLength={60}
            aria-label="保存点名称"
            placeholder="命名保存点，例如 首轮评审"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <input
            maxLength={500}
            aria-label="备注"
            placeholder="备注（可选）"
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
          <button
            className="outline"
            disabled={busy || (name === active.name && note === active.note)}
            onClick={() => run("note", { revision: id, name, note })}
          >
            <Bookmark />
            保存标记
          </button>
        </div>
        <div className="compare">
          <button className="link" onClick={() => setReport(!report)}>
            {report ? "返回变更对比" : "查看完整记录"}
          </button>
          <button className="link" disabled={!info} onClick={download}>
            <Download />
            下载此版
          </button>
        </div>
        {problem && <p className="warning">{problem}</p>}
        {report ? (
          info && <iframe title="版本内容" sandbox="" srcDoc={info.html} />
        ) : (
          <>
            {!!other.length && (
              <label>
                对比基准　
                <select
                  value={against || ""}
                  onChange={(e) => setCompare(e.target.value)}
                >
                  {!against && <option value="">最初记录</option>}
                  {other.map((v) => (
                    <option key={v.id} value={v.id}>
                      {title(v)} · {new Date(v.time).toLocaleString()}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {info && (info.changes.length ? (
              <details className="changes" key={id + ":" + against}>
                <summary>{changeSummary(info.changes)} · 查看明细</summary>
                {info.changes.map((c, i) => (
                  <article key={i}>
                    <small>{c.kind} · {changeType(c)}</small>
                    {c.before != null && <del>{c.before}</del>}
                    {c.after != null && <ins>{c.after}</ins>}
                  </article>
                ))}
              </details>
            ) : (
              <p className="changes">两次保存的需求内容相同。</p>
            ))}
          </>
        )}
        {id !== d.revisionId &&
          (restore ? (
            <div className="warning">
              <p>
                将「{title(active)}
                」复制成新的未确认草稿。现有记录会保留，恢复后需要重新核对。
              </p>
              <button
                className="outline"
                disabled={busy}
                onClick={() => setRestore(false)}
              >
                取消
              </button>{" "}
              <button
                className="primary"
                disabled={busy}
                onClick={() => run("restore", { revision: id })}
              >
                确认恢复为草稿
              </button>
            </div>
          ) : (
            <button
              className="outline"
              disabled={busy || !info || !!d.pending || d.resumable}
              onClick={() => setRestore(true)}
            >
              恢复为新草稿
            </button>
          ))}
      </section>
    </div>
  );
}
