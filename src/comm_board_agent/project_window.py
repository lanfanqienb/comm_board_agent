"""Offline desktop browser for the local Agent database."""

from __future__ import annotations

import sqlite3
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

from comm_board_agent.reporting.projects import ProjectReport, deletion_notice, local_time, project_report
from comm_board_agent.state.store import ProjectStore
from comm_board_agent.reporting.requirements import export_report


class ProjectWindow:
    def __init__(self, root: tk.Tk, store: ProjectStore) -> None:
        self.root = root
        self.store = store
        self.report: ProjectReport | None = None
        self.projects: list[tuple[str, str | None]] = []
        root.title("硬件 Agent · 本地项目")
        root.geometry("1060x700")
        root.minsize(780, 490)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)
        header = ttk.Frame(root, padding=(18, 14))
        header.grid(row=0, column=0, sticky="ew")
        self.count = ttk.Label(header, font=("Microsoft YaHei UI", 14, "bold"))
        self.count.pack(side="left")
        ttk.Button(header, text="刷新", command=self.refresh).pack(side="right")
        ttk.Label(header, text="搜索项目").pack(side="left", padx=(30, 8))
        self.query = tk.StringVar()
        ttk.Entry(header, textvariable=self.query, width=28).pack(side="left")

        panes = ttk.PanedWindow(root, orient="horizontal")
        panes.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 16))
        sidebar = ttk.Frame(panes)
        panes.add(sidebar, weight=1)
        self.table = ttk.Treeview(sidebar, columns=("project", "updated"), show="headings",
                                  selectmode="browse")
        self.table.heading("project", text="项目名", anchor="w")
        self.table.heading("updated", text="最近活动", anchor="w")
        self.table.column("project", width=205, minwidth=105)
        self.table.column("updated", width=145, minwidth=120)
        scroll = ttk.Scrollbar(sidebar, command=self.table.yview)
        scroll.pack(side="right", fill="y")
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(fill="both", expand=True)

        detail = ttk.Frame(panes, padding=(12, 0, 0, 0))
        panes.add(detail, weight=3)
        self.title = ttk.Label(detail, font=("Microsoft YaHei UI", 12, "bold"), wraplength=440)
        self.title.pack(anchor="w", pady=(2, 12))
        actions = ttk.Frame(detail)
        actions.pack(side="bottom", fill="x", pady=(10, 0))
        self.delete_button = ttk.Button(actions, text="删除此项目…", command=self.delete)
        self.delete_button.pack(side="right")
        self.export_button = ttk.Button(actions, text="导出需求报告", command=self.export)
        self.export_button.pack(side="left")
        tabs = ttk.Notebook(detail)
        tabs.pack(fill="both", expand=True)
        self.pages = []
        for name in ("项目概况", "对话记录", "验收标准"):
            page = ttk.Frame(tabs)
            tabs.add(page, text=f"  {name}  ")
            text = tk.Text(page, wrap="char", width=40, height=10, padx=16, pady=12, relief="flat",
                           font=("Microsoft YaHei UI", 10), foreground="#1e3446", spacing3=5)
            scrollbar = ttk.Scrollbar(page, command=text.yview)
            scrollbar.pack(side="right", fill="y")
            text.configure(yscrollcommand=scrollbar.set)
            text.pack(fill="both", expand=True)
            self.pages.append(text)
        self.query.trace_add("write", lambda *_: self.filter_projects())
        self.table.bind("<<TreeviewSelect>>", self.show_selected)
        self.refresh()

    def refresh(self) -> None:
        try:
            self.projects = self.store.list_projects()
        except sqlite3.Error as exc:
            messagebox.showerror("无法读取项目", str(exc), parent=self.root)
            return
        self.filter_projects()

    def filter_projects(self) -> None:
        previous = self.table.focus()
        query = self.query.get().strip().casefold()
        self.table.delete(*self.table.get_children())
        for project_id, updated in self.projects:
            if query in project_id.casefold():
                self.table.insert("", "end", iid=project_id, values=(project_id, local_time(updated)))
        rows = self.table.get_children()
        self.count.configure(text=f"本地项目 · {len(rows)}")
        self.clear("没有匹配的项目" if self.projects else "暂无本地项目")
        if rows:
            selected = previous if previous in rows else rows[0]
            self.table.focus(selected)
            self.table.selection_set(selected)
            self.table.see(selected)

    def clear(self, title: str) -> None:
        self.report = None
        self.title.configure(text=title)
        self.delete_button.configure(state="disabled")
        self.export_button.configure(state="disabled")
        self.set_pages("", "", "")

    def set_pages(self, *contents: str) -> None:
        for page, content in zip(self.pages, contents):
            page.configure(state="normal")
            page.delete("1.0", "end")
            page.insert("1.0", content)
            page.yview_moveto(0)
            page.configure(state="disabled")

    def show_selected(self, event: tk.Event) -> None:
        selection = self.table.selection()
        if not selection:
            return
        project_id = selection[0]
        if self.report and self.report.project_id == project_id:
            return
        try:
            report = project_report(self.store, project_id)
        except (ValueError, sqlite3.Error) as exc:
            self.clear("无法读取项目，请刷新")
            self.set_pages(str(exc), "", "")
            return
        self.report = report
        self.title.configure(text=project_id)
        self.set_pages(report.overview, report.dialogue, report.criteria)
        self.delete_button.configure(state="normal")
        self.export_button.configure(state="normal" if report.can_export else "disabled")

    def export(self) -> None:
        report = self.report
        if not report or self.table.selection() != (report.project_id,):
            return
        try:
            path = export_report(self.store, report.project_id, expected_stamp=report.stamp)
        except (ValueError, OSError, sqlite3.Error) as exc:
            messagebox.showerror("导出失败", str(exc), parent=self.root)
            return
        messagebox.showinfo("已导出需求报告", f"用浏览器打开或打印\n{path}", parent=self.root)

    def delete(self) -> None:
        report = self.report
        if report is None or self.table.selection() != (report.project_id,):
            return
        answer = simpledialog.askstring("确认永久删除", deletion_notice(report.project_id), parent=self.root)
        if answer is None:
            return
        if answer != report.project_id:
            messagebox.showinfo("已取消删除", "输入的项目名不匹配。", parent=self.root)
            return
        try:
            self.store.delete_project(report.project_id, expected_stamp=report.stamp)
        except (ValueError, OSError, sqlite3.Error) as exc:
            messagebox.showerror("删除失败", str(exc), parent=self.root)
        else:
            self.clear("已删除")
        self.refresh()


def open_project_window(data_root: Path) -> int:
    root = tk.Tk()
    try:
        ProjectWindow(root, ProjectStore(data_root))
    except (OSError, sqlite3.Error) as exc:
        messagebox.showerror("无法打开项目库", str(exc), parent=root)
        root.destroy()
        return 1
    root.mainloop()
    return 0
