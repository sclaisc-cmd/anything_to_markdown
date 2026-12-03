from __future__ import annotations

import argparse
import ctypes
import os
from pathlib import Path
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Sequence

from markitdown import MarkItDown

from src.converter import ConversionResult, collect_input_files, convert_file
from src.win_dnd import enable_file_drop


def _ensure_stdio() -> None:
    """Guard against None stdout/stderr in PyInstaller --windowed builds."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def _enable_dpi_awareness() -> None:
    """Enable high-DPI rendering on Windows."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


class AnythingToMarkdownApp:
    """Tkinter desktop window for drag-and-drop conversion to Markdown."""

    def __init__(self, root: tk.Tk, initial_paths: Sequence[str] = ()) -> None:
        self.root = root
        self.root.title("Anything to Markdown")
        self.root.geometry("700x580")
        self.root.minsize(560, 480)
        self.root.configure(bg="#F5F7FA")

        self._setup_style()

        self.output_mode = tk.StringVar(value="same")
        self.custom_dir = tk.StringVar(value="")
        self.overwrite_var = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar(value="就緒 — 拖曳檔案或資料夾到上方區域即可開始轉換")

        self.task_queue: queue.Queue[tuple[str, Path, Path | None, bool]] = queue.Queue()
        self.event_queue: queue.Queue[tuple] = queue.Queue()

        self.total_tasks = 0
        self.completed_tasks = 0
        self.success_count = 0
        self.fail_count = 0
        self.last_output_dir: Path | None = None
        self._item_counter = 0

        self._build_ui()

        # Hook native Windows WM_DROPFILES onto the root window.
        enable_file_drop(self.root, self.enqueue_paths)

        self._worker = threading.Thread(target=self._worker_loop, daemon=True)
        self._worker.start()

        self.root.after(50, self._poll_events)

        if initial_paths:
            self.root.after(120, lambda: self.enqueue_paths(list(initial_paths)))

    def _setup_style(self) -> None:
        style = ttk.Style(self.root)
        themes = style.theme_names()
        if "vista" in themes:
            style.theme_use("vista")
        elif "clam" in themes:
            style.theme_use("clam")

        self.font_family = "Microsoft JhengHei UI"
        style.configure(".", font=(self.font_family, 10), background="#F5F7FA")
        style.configure("Title.TLabel", font=(self.font_family, 15, "bold"), background="#F5F7FA", foreground="#1E293B")
        style.configure("Sub.TLabel", font=(self.font_family, 9), background="#F5F7FA", foreground="#64748B")
        style.configure("Card.TLabelframe", background="#FFFFFF", borderwidth=1, relief="solid")
        style.configure("Card.TLabelframe.Label", font=(self.font_family, 9, "bold"), background="#F5F7FA", foreground="#334155")
        style.configure("Panel.TFrame", background="#FFFFFF")
        style.configure("Panel.TRadiobutton", background="#FFFFFF", font=(self.font_family, 10))
        style.configure("Panel.TCheckbutton", background="#FFFFFF", font=(self.font_family, 10))
        style.configure("Treeview", font=(self.font_family, 9), rowheight=26)
        style.configure("Treeview.Heading", font=(self.font_family, 9, "bold"))

    def _build_ui(self) -> None:
        container = ttk.Frame(self.root, padding=(18, 16, 18, 14))
        container.pack(fill=tk.BOTH, expand=True)

        # Header
        header = ttk.Frame(container)
        header.pack(fill=tk.X, pady=(0, 12))
        ttk.Label(header, text="Anything to Markdown", style="Title.TLabel").pack(anchor=tk.W)
        ttk.Label(
            header,
            text="支援格式：PDF、Word (.docx)、Excel (.xlsx / .xls)、PowerPoint (.pptx)、HTML、CSV、ZIP、純文字等",
            style="Sub.TLabel",
        ).pack(anchor=tk.W, pady=(2, 0))

        # Drop Zone
        self.drop_canvas = tk.Canvas(
            container,
            height=124,
            bg="#EFF6FF",
            highlightthickness=0,
            cursor="hand2",
        )
        self.drop_canvas.pack(fill=tk.X, pady=(0, 12))
        self.drop_canvas.bind("<Configure>", self._redraw_drop_zone)
        self.drop_canvas.bind("<Button-1>", self._on_browse_files)
        self.drop_canvas.bind("<Enter>", lambda _e: self._set_drop_hover(True))
        self.drop_canvas.bind("<Leave>", lambda _e: self._set_drop_hover(False))
        self._drop_hover = False

        # Output Settings
        settings_frame = ttk.LabelFrame(container, text="輸出設定", padding=(12, 8))
        settings_frame.pack(fill=tk.X, pady=(0, 12))

        mode_row = ttk.Frame(settings_frame)
        mode_row.pack(fill=tk.X)

        ttk.Radiobutton(
            mode_row,
            text="輸出至原檔案同資料夾",
            variable=self.output_mode,
            value="same",
            command=self._on_mode_change,
        ).pack(side=tk.LEFT, padx=(0, 18))

        ttk.Radiobutton(
            mode_row,
            text="自訂輸出資料夾",
            variable=self.output_mode,
            value="custom",
            command=self._on_mode_change,
        ).pack(side=tk.LEFT)

        ttk.Checkbutton(
            mode_row,
            text="覆寫同名 .md 檔案",
            variable=self.overwrite_var,
        ).pack(side=tk.RIGHT)

        self.custom_row = ttk.Frame(settings_frame)
        self.custom_entry = ttk.Entry(self.custom_row, textvariable=self.custom_dir)
        self.custom_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
        self.custom_browse_btn = ttk.Button(self.custom_row, text="瀏覽...", command=self._on_browse_output_dir)
        self.custom_browse_btn.pack(side=tk.RIGHT)

        # Result List
        list_frame = ttk.Frame(container)
        list_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        columns = ("file", "status", "detail")
        self.tree = ttk.Treeview(list_frame, columns=columns, show="headings", selectmode="browse")
        self.tree.heading("file", text="檔案名稱")
        self.tree.heading("status", text="狀態")
        self.tree.heading("detail", text="輸出路徑 / 訊息")
        self.tree.column("file", width=180, minwidth=120, anchor=tk.W)
        self.tree.column("status", width=85, minwidth=70, anchor=tk.CENTER)
        self.tree.column("detail", width=360, minwidth=180, anchor=tk.W)

        scrollbar = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self.tree.tag_configure("done", foreground="#15803D")
        self.tree.tag_configure("fail", foreground="#B91C1C")
        self.tree.tag_configure("working", foreground="#1D4ED8")
        self.tree.tag_configure("pending", foreground="#475569")

        # Progress & Status
        self.progress = ttk.Progressbar(container, mode="determinate", maximum=100, value=0)
        self.progress.pack(fill=tk.X, pady=(0, 6))

        footer = ttk.Frame(container)
        footer.pack(fill=tk.X)

        ttk.Label(footer, textvariable=self.status_var, style="Sub.TLabel").pack(side=tk.LEFT, fill=tk.X, expand=True)

        self.open_dir_btn = ttk.Button(
            footer,
            text="開啟最後輸出資料夾",
            command=self._on_open_last_dir,
            state=tk.DISABLED,
        )
        self.open_dir_btn.pack(side=tk.RIGHT, padx=(8, 0))

        ttk.Button(footer, text="清除列表", command=self._on_clear_list).pack(side=tk.RIGHT)

    def _set_drop_hover(self, hover: bool) -> None:
        self._drop_hover = hover
        self._redraw_drop_zone()

    def _redraw_drop_zone(self, _event: tk.Event | None = None) -> None:
        c = self.drop_canvas
        w = max(c.winfo_width(), 100)
        h = max(c.winfo_height(), 80)
        c.delete("all")

        bg = "#DBEAFE" if self._drop_hover else "#EFF6FF"
        border = "#2563EB" if self._drop_hover else "#60A5FA"
        c.configure(bg=bg)

        pad = 6
        c.create_rectangle(
            pad,
            pad,
            w - pad,
            h - pad,
            outline=border,
            width=2,
            dash=(6, 4),
        )
        c.create_text(
            w // 2,
            h // 2 - 12,
            text="將檔案或資料夾拖曳到此處",
            font=(self.font_family, 12, "bold"),
            fill="#1E3A8A",
        )
        c.create_text(
            w // 2,
            h // 2 + 16,
            text="或點擊此區域選擇檔案（支援一次多個檔案與整個資料夾）",
            font=(self.font_family, 9),
            fill="#3B82F6",
        )

    def _on_mode_change(self) -> None:
        if self.output_mode.get() == "custom":
            self.custom_row.pack(fill=tk.X, pady=(8, 0))
        else:
            self.custom_row.pack_forget()

    def _on_browse_output_dir(self) -> None:
        selected = filedialog.askdirectory(title="選擇輸出資料夾")
        if selected:
            self.custom_dir.set(selected)

    def _on_browse_files(self, _event: tk.Event | None = None) -> None:
        paths = filedialog.askopenfilenames(title="選擇要轉換成 Markdown 的檔案")
        if paths:
            self.enqueue_paths(list(paths))

    def _on_open_last_dir(self) -> None:
        if self.last_output_dir and self.last_output_dir.exists():
            os.startfile(str(self.last_output_dir))

    def _on_clear_list(self) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)
        if self.completed_tasks >= self.total_tasks:
            self.total_tasks = 0
            self.completed_tasks = 0
            self.success_count = 0
            self.fail_count = 0
            self.progress["value"] = 0
            self.status_var.set("就緒 — 拖曳檔案或資料夾到上方區域即可開始轉換")

    def enqueue_paths(self, raw_paths: Sequence[str | Path]) -> None:
        output_dir: Path | None = None
        if self.output_mode.get() == "custom":
            raw_dir = self.custom_dir.get().strip()
            if not raw_dir:
                messagebox.showwarning("尚未指定輸出資料夾", "請先選擇自訂輸出資料夾，或切換為「輸出至原檔案同資料夾」。")
                return
            output_dir = Path(raw_dir)

        files = collect_input_files(raw_paths)
        if not files:
            self.status_var.set("未找到可轉換的檔案")
            return

        overwrite = self.overwrite_var.get()
        for file_path in files:
            self._item_counter += 1
            iid = f"item-{self._item_counter}"
            self.tree.insert(
                "",
                tk.END,
                iid=iid,
                values=(file_path.name, "等待中", str(file_path)),
                tags=("pending",),
            )
            self.tree.see(iid)
            self.total_tasks += 1
            self.task_queue.put((iid, file_path, output_dir, overwrite))

        self._update_progress_ui()

    def _update_progress_ui(self) -> None:
        if self.total_tasks <= 0:
            self.progress["value"] = 0
            return
        pct = (self.completed_tasks / self.total_tasks) * 100.0
        self.progress["value"] = pct
        if self.completed_tasks >= self.total_tasks:
            self.status_var.set(f"轉換完成：成功 {self.success_count}，失敗 {self.fail_count}")
        else:
            self.status_var.set(
                f"處理中 ({self.completed_tasks}/{self.total_tasks}) — 成功 {self.success_count}，失敗 {self.fail_count}"
            )

    def _worker_loop(self) -> None:
        md_instance: MarkItDown | None = None
        while True:
            iid, file_path, output_dir, overwrite = self.task_queue.get()
            try:
                if md_instance is None:
                    self.event_queue.put(("engine_init",))
                    md_instance = MarkItDown()
                    self.event_queue.put(("engine_ready",))

                self.event_queue.put(("started", iid))
                result = convert_file(
                    input_path=file_path,
                    output_dir=output_dir,
                    overwrite=overwrite,
                    md_instance=md_instance,
                )
                self.event_queue.put(("finished", iid, result))
            except Exception as exc:
                self.event_queue.put(
                    (
                        "finished",
                        iid,
                        ConversionResult(
                            input_path=file_path,
                            output_path=None,
                            success=False,
                            error=str(exc) or exc.__class__.__name__,
                        ),
                    )
                )
            finally:
                self.task_queue.task_done()

    def _poll_events(self) -> None:
        try:
            while True:
                event = self.event_queue.get_nowait()
                kind = event[0]
                if kind == "engine_init":
                    self.status_var.set("正在初始化轉換引擎...")
                elif kind == "engine_ready":
                    self._update_progress_ui()
                elif kind == "started":
                    iid = event[1]
                    if self.tree.exists(iid):
                        vals = self.tree.item(iid, "values")
                        self.tree.item(iid, values=(vals[0], "轉換中...", vals[2]), tags=("working",))
                        self.tree.see(iid)
                elif kind == "finished":
                    iid, result = event[1], event[2]
                    self.completed_tasks += 1
                    if result.success and result.output_path is not None:
                        self.success_count += 1
                        self.last_output_dir = result.output_path.parent
                        self.open_dir_btn.configure(state=tk.NORMAL)
                        if self.tree.exists(iid):
                            self.tree.item(
                                iid,
                                values=(result.input_path.name, "完成", str(result.output_path)),
                                tags=("done",),
                            )
                    else:
                        self.fail_count += 1
                        if self.tree.exists(iid):
                            self.tree.item(
                                iid,
                                values=(result.input_path.name, "失敗", result.error or "轉換失敗"),
                                tags=("fail",),
                            )
                    self._update_progress_ui()
        except queue.Empty:
            pass
        finally:
            self.root.after(50, self._poll_events)


def run_headless(paths: Sequence[str], output_dir: str | None, overwrite: bool) -> int:
    """Run batch conversion without GUI (used for CLI and exe verification)."""
    files = collect_input_files(paths)
    if not files:
        print("No input files found.")
        return 1

    target_dir = Path(output_dir) if output_dir else None
    md_instance = MarkItDown()
    failures = 0

    for file_path in files:
        res = convert_file(
            input_path=file_path,
            output_dir=target_dir,
            overwrite=overwrite,
            md_instance=md_instance,
        )
        if res.success:
            print(f"[OK] {res.input_path} -> {res.output_path}")
        else:
            failures += 1
            print(f"[FAIL] {res.input_path}: {res.error}")

    return 0 if failures == 0 else 1


def main(argv: Sequence[str] | None = None) -> int:
    _ensure_stdio()
    raw_args = list(sys.argv[1:] if argv is None else argv)

    if "--headless" in raw_args:
        parser = argparse.ArgumentParser(prog="AnythingToMarkdown")
        parser.add_argument("--headless", action="store_true")
        parser.add_argument("--output-dir", default=None)
        parser.add_argument("--overwrite", action="store_true")
        parser.add_argument("paths", nargs="*")
        parsed = parser.parse_args(raw_args)
        return run_headless(parsed.paths, parsed.output_dir, parsed.overwrite)

    _enable_dpi_awareness()
    initial_paths = [arg for arg in raw_args if not arg.startswith("-")]

    root = tk.Tk()
    AnythingToMarkdownApp(root, initial_paths=initial_paths)
    root.mainloop()
    return 0
