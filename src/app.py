from __future__ import annotations

import argparse
import os
from pathlib import Path
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Callable, Sequence

import customtkinter as ctk
from markitdown import MarkItDown

from src.converter import ConversionResult, collect_input_files, convert_file
from src.win_dnd import enable_file_drop

# Dual (Light, Dark) Modern Slate Palette
BG_WINDOW = ("#F1F5F9", "#0F172A")
BG_CARD = ("#FFFFFF", "#1E293B")
BORDER_CARD = ("#CBD5E1", "#334155")
BG_ROW = ("#F8FAFC", "#0F172A")
BG_SECONDARY_HOVER = ("#E2E8F0", "#334155")
BG_BROWSE = ("#E2E8F0", "#334155")
BG_BROWSE_HOVER = ("#CBD5E1", "#475569")
BG_DROP = ("#EFF6FF", "#172554")
BG_DROP_HOVER = ("#DBEAFE", "#1E3A8A")
BORDER_DROP = ("#3B82F6", "#3B82F6")
BORDER_DROP_HOVER = ("#2563EB", "#60A5FA")
TEXT_PRIMARY = ("#0F172A", "#F8FAFC")
TEXT_MUTED = ("#64748B", "#94A3B8")
TEXT_ACCENT = ("#2563EB", "#93C5FD")
COLOR_DONE = ("#16A34A", "#4ADE80")
COLOR_WORKING = ("#2563EB", "#60A5FA")
COLOR_FAIL = ("#DC2626", "#F87171")
COLOR_PENDING = ("#64748B", "#94A3B8")


def _ensure_stdio() -> None:
    """Guard against None stdout/stderr in PyInstaller --windowed builds."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


class AnythingToMarkdownApp:
    """CustomTkinter Light/Dark desktop app with full & mini always-on-top modes."""

    def __init__(self, root: ctk.CTk, initial_paths: Sequence[str] = ()) -> None:
        self.root = root
        self.root.title("Anything to Markdown")
        self.root.geometry("740x620")
        self.root.minsize(600, 520)
        self.root.configure(fg_color=BG_WINDOW)

        self.font_family = "Microsoft JhengHei UI"
        self.appearance_mode = "dark"

        self.output_mode = tk.StringVar(value="same")
        self.custom_dir = tk.StringVar(value="")
        self.overwrite_var = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar(value="就緒 — 拖曳檔案或資料夾到上方區域即可開始轉換")
        self.mini_status_var = tk.StringVar(value="就緒")

        self.task_queue: queue.Queue[tuple[str, Path, Path | None, bool]] = queue.Queue()
        self.event_queue: queue.Queue[tuple] = queue.Queue()

        self.total_tasks = 0
        self.completed_tasks = 0
        self.success_count = 0
        self.fail_count = 0
        self.last_output_dir: Path | None = None
        self._item_counter = 0
        self._rows: dict[str, tuple[ctk.CTkFrame, ctk.CTkLabel, ctk.CTkLabel, ctk.CTkLabel]] = {}

        self.is_mini_mode = False
        self._full_geometry = "740x620"
        self._mini_geometry: str | None = None

        self._build_full_ui()
        self._build_mini_ui()
        self.full_frame.pack(fill="both", expand=True, padx=18, pady=16)

        # Hook native Windows WM_DROPFILES once onto the top-level window so it works in both modes.
        enable_file_drop(self.root, self.enqueue_paths)

        self._worker = threading.Thread(target=self._worker_loop, daemon=True)
        self._worker.start()

        self.root.after(50, self._poll_events)

        if initial_paths:
            self.root.after(120, lambda: self.enqueue_paths(list(initial_paths)))

    def _font(self, size: int, weight: str = "normal") -> ctk.CTkFont:
        return ctk.CTkFont(family=self.font_family, size=size, weight=weight)

    def _bind_drop_card(
        self,
        card: ctk.CTkFrame,
        widgets: Sequence[ctk.CTkBaseClass],
        on_hover: Callable[[bool], None],
    ) -> None:
        def _on_enter(_event: tk.Event) -> None:
            on_hover(True)

        def _on_leave(event: tk.Event) -> None:
            try:
                x0 = card.winfo_rootx()
                y0 = card.winfo_rooty()
                x1 = x0 + card.winfo_width()
                y1 = y0 + card.winfo_height()
                if x0 <= event.x_root <= x1 and y0 <= event.y_root <= y1:
                    return
            except tk.TclError:
                pass
            on_hover(False)

        for target in (card, *widgets):
            target.bind("<Button-1>", self._on_browse_files)
            target.bind("<Enter>", _on_enter)
            target.bind("<Leave>", _on_leave)

    def _build_full_ui(self) -> None:
        self.full_frame = ctk.CTkFrame(self.root, fg_color="transparent")

        # Header
        header = ctk.CTkFrame(self.full_frame, fg_color="transparent")
        header.pack(fill="x", pady=(0, 12))

        title_col = ctk.CTkFrame(header, fg_color="transparent")
        title_col.pack(side="left", fill="x", expand=True)

        ctk.CTkLabel(
            title_col,
            text="Anything to Markdown",
            font=self._font(22, "bold"),
            text_color=TEXT_PRIMARY,
            anchor="w",
        ).pack(anchor="w")

        ctk.CTkLabel(
            title_col,
            text="PDF · Word · Excel · PowerPoint · HTML · CSV · ZIP → Markdown",
            font=self._font(12),
            text_color=TEXT_MUTED,
            anchor="w",
        ).pack(anchor="w", pady=(2, 0))

        self.mini_mode_btn = ctk.CTkButton(
            header,
            text="📌 迷你懸浮模式",
            width=136,
            height=34,
            corner_radius=10,
            font=self._font(12, "bold"),
            fg_color=BG_CARD,
            hover_color=BG_SECONDARY_HOVER,
            border_width=1,
            border_color=BORDER_CARD,
            text_color=TEXT_PRIMARY,
            command=self._enter_mini_mode,
        )
        self.mini_mode_btn.pack(side="right", anchor="center")

        self.theme_btn = ctk.CTkButton(
            header,
            text="☀️ 淺色",
            width=82,
            height=34,
            corner_radius=10,
            font=self._font(12, "bold"),
            fg_color=BG_CARD,
            hover_color=BG_SECONDARY_HOVER,
            border_width=1,
            border_color=BORDER_CARD,
            text_color=TEXT_PRIMARY,
            command=self._toggle_theme,
        )
        self.theme_btn.pack(side="right", anchor="center", padx=(0, 8))

        # Drop Zone Card
        self.full_drop_card = ctk.CTkFrame(
            self.full_frame,
            height=136,
            corner_radius=14,
            fg_color=BG_DROP,
            border_width=2,
            border_color=BORDER_DROP,
            cursor="hand2",
        )
        self.full_drop_card.pack(fill="x", pady=(0, 12))
        self.full_drop_card.pack_propagate(False)

        drop_inner = ctk.CTkFrame(self.full_drop_card, fg_color="transparent")
        drop_inner.place(relx=0.5, rely=0.5, anchor="center")

        drop_title = ctk.CTkLabel(
            drop_inner,
            text="⬇ 將檔案或資料夾拖曳到此處",
            font=self._font(16, "bold"),
            text_color=TEXT_PRIMARY,
            cursor="hand2",
        )
        drop_title.pack()

        drop_sub = ctk.CTkLabel(
            drop_inner,
            text="或點擊此區域選擇檔案（支援多檔與整個資料夾）",
            font=self._font(12),
            text_color=TEXT_ACCENT,
            cursor="hand2",
        )
        drop_sub.pack(pady=(4, 0))

        self._bind_drop_card(
            self.full_drop_card,
            (drop_inner, drop_title, drop_sub),
            self._set_full_drop_hover,
        )

        # Output Settings Card
        settings_card = ctk.CTkFrame(
            self.full_frame,
            corner_radius=12,
            fg_color=BG_CARD,
            border_width=1,
            border_color=BORDER_CARD,
        )
        settings_card.pack(fill="x", pady=(0, 12))

        mode_row = ctk.CTkFrame(settings_card, fg_color="transparent")
        mode_row.pack(fill="x", padx=14, pady=12)

        ctk.CTkRadioButton(
            mode_row,
            text="輸出至原檔案同資料夾",
            variable=self.output_mode,
            value="same",
            font=self._font(12),
            text_color=TEXT_PRIMARY,
            command=self._on_mode_change,
        ).pack(side="left", padx=(0, 20))

        ctk.CTkRadioButton(
            mode_row,
            text="自訂輸出資料夾",
            variable=self.output_mode,
            value="custom",
            font=self._font(12),
            text_color=TEXT_PRIMARY,
            command=self._on_mode_change,
        ).pack(side="left")

        ctk.CTkSwitch(
            mode_row,
            text="覆寫同名 .md",
            variable=self.overwrite_var,
            font=self._font(12),
            text_color=TEXT_PRIMARY,
        ).pack(side="right")

        self.custom_row = ctk.CTkFrame(settings_card, fg_color="transparent")
        self.custom_entry = ctk.CTkEntry(
            self.custom_row,
            textvariable=self.custom_dir,
            placeholder_text="請選擇輸出資料夾路徑...",
            font=self._font(12),
            height=34,
            fg_color=BG_ROW,
            border_color=BORDER_CARD,
            text_color=TEXT_PRIMARY,
        )
        self.custom_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(
            self.custom_row,
            text="瀏覽...",
            width=84,
            height=34,
            font=self._font(12),
            fg_color=BG_BROWSE,
            hover_color=BG_BROWSE_HOVER,
            text_color=TEXT_PRIMARY,
            command=self._on_browse_output_dir,
        ).pack(side="right")

        # Conversion History Card
        history_card = ctk.CTkFrame(
            self.full_frame,
            corner_radius=12,
            fg_color=BG_CARD,
            border_width=1,
            border_color=BORDER_CARD,
        )
        history_card.pack(fill="both", expand=True, pady=(0, 12))

        history_header = ctk.CTkFrame(history_card, fg_color="transparent")
        history_header.pack(fill="x", padx=14, pady=(10, 4))
        ctk.CTkLabel(
            history_header,
            text="轉換清單",
            font=self._font(12, "bold"),
            text_color=TEXT_MUTED,
        ).pack(side="left")

        self.history_list = ctk.CTkScrollableFrame(
            history_card,
            fg_color="transparent",
            corner_radius=8,
        )
        self.history_list.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        # Progress & Action Bar
        self.progress = ctk.CTkProgressBar(
            self.full_frame,
            height=8,
            corner_radius=4,
            fg_color=BG_CARD,
            progress_color=BORDER_DROP,
        )
        self.progress.set(0)
        self.progress.pack(fill="x", pady=(0, 8))

        footer = ctk.CTkFrame(self.full_frame, fg_color="transparent")
        footer.pack(fill="x")

        ctk.CTkLabel(
            footer,
            textvariable=self.status_var,
            font=self._font(12),
            text_color=TEXT_MUTED,
            anchor="w",
        ).pack(side="left", fill="x", expand=True)

        self.open_dir_btn = ctk.CTkButton(
            footer,
            text="開啟最後輸出資料夾",
            width=148,
            height=34,
            corner_radius=8,
            font=self._font(12, "bold"),
            state="disabled",
            command=self._on_open_last_dir,
        )
        self.open_dir_btn.pack(side="right", padx=(8, 0))

        ctk.CTkButton(
            footer,
            text="清除列表",
            width=90,
            height=34,
            corner_radius=8,
            font=self._font(12),
            fg_color=BG_CARD,
            hover_color=BG_SECONDARY_HOVER,
            border_width=1,
            border_color=BORDER_CARD,
            text_color=TEXT_PRIMARY,
            command=self._on_clear_list,
        ).pack(side="right")

    def _build_mini_ui(self) -> None:
        self.mini_frame = ctk.CTkFrame(self.root, fg_color="transparent")

        top_bar = ctk.CTkFrame(self.mini_frame, fg_color="transparent")
        top_bar.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(
            top_bar,
            text="📌 拖放轉 Markdown",
            font=self._font(13, "bold"),
            text_color=TEXT_PRIMARY,
        ).pack(side="left")

        ctk.CTkButton(
            top_bar,
            text="展開",
            width=54,
            height=26,
            corner_radius=8,
            font=self._font(11, "bold"),
            fg_color=BG_CARD,
            hover_color=BG_SECONDARY_HOVER,
            border_width=1,
            border_color=BORDER_CARD,
            text_color=TEXT_PRIMARY,
            command=self._exit_mini_mode,
        ).pack(side="right")

        self.mini_theme_btn = ctk.CTkButton(
            top_bar,
            text="☀️",
            width=30,
            height=26,
            corner_radius=8,
            font=self._font(11),
            fg_color=BG_CARD,
            hover_color=BG_SECONDARY_HOVER,
            border_width=1,
            border_color=BORDER_CARD,
            text_color=TEXT_PRIMARY,
            command=self._toggle_theme,
        )
        self.mini_theme_btn.pack(side="right", padx=(0, 6))

        self.mini_drop_card = ctk.CTkFrame(
            self.mini_frame,
            corner_radius=12,
            fg_color=BG_DROP,
            border_width=2,
            border_color=BORDER_DROP,
            cursor="hand2",
        )
        self.mini_drop_card.pack(fill="both", expand=True, pady=(0, 8))

        mini_inner = ctk.CTkFrame(self.mini_drop_card, fg_color="transparent")
        mini_inner.place(relx=0.5, rely=0.5, anchor="center")

        mini_drop_title = ctk.CTkLabel(
            mini_inner,
            text="⬇ 拖曳檔案到此處",
            font=self._font(13, "bold"),
            text_color=TEXT_PRIMARY,
            cursor="hand2",
        )
        mini_drop_title.pack()

        mini_drop_sub = ctk.CTkLabel(
            mini_inner,
            text="或點擊選擇檔案",
            font=self._font(11),
            text_color=TEXT_ACCENT,
            cursor="hand2",
        )
        mini_drop_sub.pack(pady=(2, 0))

        self._bind_drop_card(
            self.mini_drop_card,
            (mini_inner, mini_drop_title, mini_drop_sub),
            self._set_mini_drop_hover,
        )

        self.mini_progress = ctk.CTkProgressBar(
            self.mini_frame,
            height=6,
            corner_radius=3,
            fg_color=BG_CARD,
            progress_color=BORDER_DROP,
        )
        self.mini_progress.set(0)
        self.mini_progress.pack(fill="x", pady=(0, 6))

        bottom_bar = ctk.CTkFrame(self.mini_frame, fg_color="transparent")
        bottom_bar.pack(fill="x")

        ctk.CTkLabel(
            bottom_bar,
            textvariable=self.mini_status_var,
            font=self._font(11),
            text_color=TEXT_MUTED,
            anchor="w",
        ).pack(side="left", fill="x", expand=True)

        self.mini_open_dir_btn = ctk.CTkButton(
            bottom_bar,
            text="📂",
            width=34,
            height=26,
            corner_radius=8,
            font=self._font(12),
            fg_color=BG_CARD,
            hover_color=BG_SECONDARY_HOVER,
            border_width=1,
            border_color=BORDER_CARD,
            text_color=TEXT_PRIMARY,
            state="disabled",
            command=self._on_open_last_dir,
        )
        self.mini_open_dir_btn.pack(side="right")

    def _toggle_theme(self) -> None:
        self.appearance_mode = "light" if self.appearance_mode == "dark" else "dark"
        ctk.set_appearance_mode(self.appearance_mode)
        if self.appearance_mode == "dark":
            self.theme_btn.configure(text="☀️ 淺色")
            self.mini_theme_btn.configure(text="☀️")
        else:
            self.theme_btn.configure(text="🌙 深色")
            self.mini_theme_btn.configure(text="🌙")

    def _set_full_drop_hover(self, hover: bool) -> None:
        self.full_drop_card.configure(
            fg_color=BG_DROP_HOVER if hover else BG_DROP,
            border_color=BORDER_DROP_HOVER if hover else BORDER_DROP,
        )

    def _set_mini_drop_hover(self, hover: bool) -> None:
        self.mini_drop_card.configure(
            fg_color=BG_DROP_HOVER if hover else BG_DROP,
            border_color=BORDER_DROP_HOVER if hover else BORDER_DROP,
        )

    def _enter_mini_mode(self) -> None:
        if self.is_mini_mode:
            return
        self._full_geometry = self.root.geometry()
        self.full_frame.pack_forget()
        self.mini_frame.pack(fill="both", expand=True, padx=10, pady=10)
        self.root.attributes("-topmost", True)
        self.root.minsize(230, 170)

        if self._mini_geometry:
            self.root.geometry(self._mini_geometry)
        else:
            mini_w, mini_h = 270, 195
            scaled_w = self.root._apply_window_scaling(mini_w)
            scaled_h = self.root._apply_window_scaling(mini_h)
            x = max(0, self.root.winfo_screenwidth() - scaled_w - 24)
            y = max(0, self.root.winfo_screenheight() - scaled_h - 64)
            self.root.geometry(f"{mini_w}x{mini_h}+{x}+{y}")

        self.is_mini_mode = True

    def _exit_mini_mode(self) -> None:
        if not self.is_mini_mode:
            return
        self._mini_geometry = self.root.geometry()
        self.mini_frame.pack_forget()
        self.full_frame.pack(fill="both", expand=True, padx=18, pady=16)
        self.root.attributes("-topmost", False)
        self.root.minsize(600, 520)
        self.root.geometry(self._full_geometry)
        self.is_mini_mode = False

    def _on_mode_change(self) -> None:
        if self.output_mode.get() == "custom":
            self.custom_row.pack(fill="x", padx=14, pady=(0, 12))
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
        for row_frame, _n, _d, _s in self._rows.values():
            row_frame.destroy()
        self._rows.clear()
        if self.completed_tasks >= self.total_tasks:
            self.total_tasks = 0
            self.completed_tasks = 0
            self.success_count = 0
            self.fail_count = 0
            self.progress.set(0)
            self.mini_progress.set(0)
            self.status_var.set("就緒 — 拖曳檔案或資料夾到上方區域即可開始轉換")
            self.mini_status_var.set("就緒")

    def _add_history_row(self, iid: str, file_path: Path) -> None:
        row_frame = ctk.CTkFrame(self.history_list, fg_color=BG_ROW, corner_radius=8)
        row_frame.pack(fill="x", padx=4, pady=3)

        left_col = ctk.CTkFrame(row_frame, fg_color="transparent")
        left_col.pack(side="left", fill="both", expand=True, padx=(10, 8), pady=6)

        name_lbl = ctk.CTkLabel(
            left_col,
            text=file_path.name,
            font=self._font(12, "bold"),
            text_color=TEXT_PRIMARY,
            anchor="w",
        )
        name_lbl.pack(anchor="w")

        detail_lbl = ctk.CTkLabel(
            left_col,
            text=str(file_path),
            font=self._font(11),
            text_color=TEXT_MUTED,
            anchor="w",
            wraplength=460,
            justify="left",
        )
        detail_lbl.pack(anchor="w")

        status_lbl = ctk.CTkLabel(
            row_frame,
            text="等待中",
            font=self._font(12, "bold"),
            text_color=COLOR_PENDING,
            width=78,
            anchor="e",
        )
        status_lbl.pack(side="right", padx=(0, 12), pady=6)

        self._rows[iid] = (row_frame, name_lbl, detail_lbl, status_lbl)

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
            self.mini_status_var.set("未找到檔案")
            return

        overwrite = self.overwrite_var.get()
        for file_path in files:
            self._item_counter += 1
            iid = f"item-{self._item_counter}"
            self._add_history_row(iid, file_path)
            self.total_tasks += 1
            self.task_queue.put((iid, file_path, output_dir, overwrite))

        self._update_progress_ui()

    def _update_progress_ui(self) -> None:
        if self.total_tasks <= 0:
            self.progress.set(0)
            self.mini_progress.set(0)
            return
        ratio = min(1.0, max(0.0, self.completed_tasks / self.total_tasks))
        self.progress.set(ratio)
        self.mini_progress.set(ratio)
        if self.completed_tasks >= self.total_tasks:
            self.status_var.set(f"轉換完成：成功 {self.success_count}，失敗 {self.fail_count}")
            if self.fail_count == 0:
                self.mini_status_var.set(f"✓ 完成 {self.success_count} 個")
            else:
                self.mini_status_var.set(f"完成 {self.success_count} / 失敗 {self.fail_count}")
        else:
            self.status_var.set(
                f"處理中 ({self.completed_tasks}/{self.total_tasks}) — 成功 {self.success_count}，失敗 {self.fail_count}"
            )
            self.mini_status_var.set(f"處理中 {self.completed_tasks}/{self.total_tasks}")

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
                    self.mini_status_var.set("初始化引擎...")
                elif kind == "engine_ready":
                    self._update_progress_ui()
                elif kind == "started":
                    iid = event[1]
                    row = self._rows.get(iid)
                    if row is not None:
                        _rf, _nl, _dl, status_lbl = row
                        status_lbl.configure(text="轉換中...", text_color=COLOR_WORKING)
                elif kind == "finished":
                    iid, result = event[1], event[2]
                    self.completed_tasks += 1
                    row = self._rows.get(iid)
                    if result.success and result.output_path is not None:
                        self.success_count += 1
                        self.last_output_dir = result.output_path.parent
                        self.open_dir_btn.configure(state="normal")
                        self.mini_open_dir_btn.configure(state="normal")
                        if row is not None:
                            _rf, _nl, detail_lbl, status_lbl = row
                            detail_lbl.configure(text=str(result.output_path))
                            status_lbl.configure(text="✓ 完成", text_color=COLOR_DONE)
                    else:
                        self.fail_count += 1
                        if row is not None:
                            _rf, _nl, detail_lbl, status_lbl = row
                            detail_lbl.configure(text=result.error or "轉換失敗")
                            status_lbl.configure(text="✕ 失敗", text_color=COLOR_FAIL)
                    self._update_progress_ui()
        except queue.Empty:
            pass
        except tk.TclError:
            return

        try:
            if self.root.winfo_exists():
                self.root.after(50, self._poll_events)
        except tk.TclError:
            pass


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

    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")

    initial_paths = [arg for arg in raw_args if not arg.startswith("-")]

    root = ctk.CTk()
    AnythingToMarkdownApp(root, initial_paths=initial_paths)
    root.mainloop()
    return 0
