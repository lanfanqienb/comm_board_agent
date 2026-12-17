"""Read only a bounded selection of text, in a short-lived offline process."""
import json
import subprocess
import sys
from pathlib import Path

MAX_BYTES = 12 * 1024 * 1024
MAX_PAGES = 8
MAX_CHARS = 18000


def read_pages(data, first, last):
    if not 0 < len(data) <= MAX_BYTES or b"%PDF-" not in data[:1024]:
        raise ValueError("请选择 12 MB 以内的 PDF 文件。")
    if first < 1 or last < first or last - first >= MAX_PAGES:
        raise ValueError("一次最多读取连续 8 页，请核对页码。")
    try:
        output = subprocess.run([sys.executable, "-I", str(Path(__file__).resolve()), str(first), str(last)],
                                input=data, capture_output=True, timeout=14, check=True,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        result = json.loads(output.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        raise ValueError("未能提取 PDF，请缩小页码范围，或检查 PDF 是否损坏。") from None
    if "error" in result:
        raise ValueError(result["error"])
    return result


def _extract(first, last):
    from io import BytesIO
    try:
        from pypdf import PdfReader
    except ImportError:
        return dict(error="请更新工作台依赖，安装 pypdf 后再读取 PDF。")
    reader = PdfReader(BytesIO(sys.stdin.buffer.read(MAX_BYTES + 1)))
    if reader.is_encrypted:
        return dict(error="PDF 已加密。请先在本机解锁后再选择。")
    total = len(reader.pages)
    if first > total:
        return dict(error=f"文件共有 {total} 页，请修改起始页。")
    pages, left = [], MAX_CHARS
    for n in range(first, min(last, total) + 1):
        text = reader.pages[n-1].extract_text(extraction_mode="plain").replace("\x00", "").strip()
        size = min(left, 6000)
        pages.append(dict(page=n, text=text[:size], truncated=len(text) > size))
        left -= len(text[:size])
    return dict(total=total, pages=pages)


if __name__ == "__main__":
    print(json.dumps(_extract(int(sys.argv[1]), int(sys.argv[2])), ensure_ascii=True))
