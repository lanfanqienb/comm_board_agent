"""Local PDF output using the same escaped, self-contained HTML as preview."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def browser_path():
    for name in ("msedge", "google-chrome", "chromium", "chrome", "chromium-browser"):
        if binary := shutil.which(name):
            return binary
    for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        if root := os.getenv(key):
            for name in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
                if (path := Path(root) / name).is_file():
                    return str(path)
    raise ValueError("未找到本机 Edge 或 Chrome。请先导出 HTML，在浏览器里打印为 PDF。")


def print_report(html):
    # Only call with output from requirements.render, never arbitrary attachments.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        root = Path(folder).resolve()
        page, dest = root / "report.html", root / "report.pdf"
        page.write_text(html, encoding="utf-8")
        try:
            subprocess.run([browser_path(), "--headless", "--disable-gpu", "--disable-extensions",
                            "--no-first-run", "--disable-background-networking", "--no-pdf-header-footer",
                            "--user-data-dir=" + str(root / "profile"), "--print-to-pdf=" + str(dest),
                            page.as_uri()], check=True, timeout=40, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            data = dest.read_bytes()
            if data.startswith(b"%PDF-") and b"%%EOF" in data[-1024:]:
                return data
        except (OSError, subprocess.SubprocessError):
            pass
    raise ValueError("本机浏览器未能生成 PDF。请先导出 HTML，使用浏览器打印。")
