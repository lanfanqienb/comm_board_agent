import { useEffect, useState } from "react";
import { token } from "./api";
import { FileText, ArrowRight } from "lucide-react";
type Page = { page: number; text: string; truncated: boolean };
type Pages = { total: number; pages: Page[] };
export function PdfPages({
  file,
  insert,
}: {
  file: File;
  insert: (s: string) => void;
}) {
  const [first, start] = useState("1"),
    [last, end] = useState("3");
  const [active, select] = useState<number[]>([]);
  const [reading, setReading] = useState(true);
  const [issue, error] = useState("");
  const [pages, show] = useState<Pages | null>(null);
  async function read(signal?: AbortSignal) {
    setReading(true);
    error("");
    show(null);
    select([]);
    try {
      const a = Number(first),
        b = Number(last);
      if (
        !Number.isInteger(a) ||
        !Number.isInteger(b) ||
        a < 1 ||
        a > b ||
        b - a >= 8
      )
        throw Error("每次最多 8 页，请核对页码。");
      const r = await fetch("/api/pdf-pages?first=" + a + "&last=" + b, {
        method: "POST",
        signal,
        headers: { "Content-Type": "application/pdf", "X-Workspace": token },
        body: file,
      });
      const data = await r.json();
      if (!r.ok)
        throw Error(
          typeof data.detail === "string" ? data.detail : "请核对页码和文件。",
        );
      show(data);
    } catch (e) {
      if (!signal?.aborted) error((e as Error).message);
    } finally {
      if (!signal?.aborted) setReading(false);
    }
  }
  useEffect(() => {
    const c = new AbortController();
    read(c.signal);
    return () => c.abort();
  }, [file]);
  const picked = pages?.pages.filter((p) => active.includes(p.page)) || [];
  const content = picked
    .map(
      (p) =>
        "【参考资料 " +
        file.name +
        " · PDF 第 " +
        p.page +
        " 页" +
        (p.truncated ? " · 节选" : "") +
        "】\n" +
        p.text,
    )
    .join("\n\n");
  return (
    <div className="pdfImport">
      <div className="estIntro">
        <FileText />
        <div>
          <b>{file.name}</b>
          {pages && <small>共 {pages.total} 页</small>}
        </div>
      </div>
      <p>
        文件只在本机提取文字。请勾选有用的页，核对单位、表格和上下标。点击发送后，摘录才会交给所选模型。
      </p>
      <div className="pageRange">
        <label>
          从第{" "}
          <input
            type="number"
            min="1"
            disabled={reading}
            value={first}
            onChange={(e) => start(e.target.value)}
          />{" "}
          页
        </label>
        <label>
          到第{" "}
          <input
            type="number"
            min="1"
            disabled={reading}
            value={last}
            onChange={(e) => end(e.target.value)}
          />{" "}
          页
        </label>
        <button className="outline" disabled={reading} onClick={() => read()}>
          {reading ? "正在读取…" : "读取所选页"}
        </button>
      </div>
      {issue && (
        <p className="red" role="alert">
          {issue}
        </p>
      )}
      <div className="pageChoices">
        {pages?.pages.map((p) => (
          <div key={p.page}>
            <label>
              <input
                type="checkbox"
                disabled={!p.text}
                checked={active.includes(p.page)}
                onChange={(e) =>
                  select(
                    e.target.checked
                      ? [...active, p.page]
                      : active.filter((k) => k !== p.page),
                  )
                }
              />
              第 {p.page} 页　
              <small>
                {p.text
                  ? p.text.length + " 字"
                  : p.truncated
                    ? "已达本次上限，请单独读取"
                    : "无可提取文字，暂不支持扫描件识别"}
                {p.truncated && p.text ? " · 已截短" : ""}
              </small>
            </label>
            {p.text && <pre>{p.text}</pre>}
          </div>
        ))}
      </div>
      <div className="estButtons">
        <button
          className="primary"
          disabled={reading || !picked.length}
          onClick={() => insert(content)}
        >
          放入输入框并开启只咨询
          <ArrowRight />
        </button>
        <small>
          已选 {picked.length} 页 · {content.length} 字
        </small>
      </div>
    </div>
  );
}
