from __future__ import annotations

import ctypes
from ctypes import wintypes
import queue
import sys
import tkinter as tk
from typing import Callable

WM_DROPFILES = 0x0233
GWL_WNDPROC = -4

if sys.platform == "win32":
    LONG_PTR = ctypes.c_ssize_t
    WPARAM = ctypes.c_size_t
    LPARAM = ctypes.c_ssize_t
    LRESULT = ctypes.c_ssize_t
    HWND = wintypes.HWND
    UINT = wintypes.UINT
    HDROP = wintypes.HANDLE

    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, HWND, UINT, WPARAM, LPARAM)

    _user32 = ctypes.windll.user32
    _shell32 = ctypes.windll.shell32

    _user32.GetParent.argtypes = [HWND]
    _user32.GetParent.restype = HWND

    _user32.SetWindowLongPtrW.argtypes = [HWND, ctypes.c_int, LONG_PTR]
    _user32.SetWindowLongPtrW.restype = LONG_PTR

    _user32.CallWindowProcW.argtypes = [LONG_PTR, HWND, UINT, WPARAM, LPARAM]
    _user32.CallWindowProcW.restype = LRESULT

    _shell32.DragAcceptFiles.argtypes = [HWND, wintypes.BOOL]
    _shell32.DragAcceptFiles.restype = None

    _shell32.DragQueryFileW.argtypes = [HDROP, UINT, wintypes.LPWSTR, UINT]
    _shell32.DragQueryFileW.restype = UINT

    _shell32.DragFinish.argtypes = [HDROP]
    _shell32.DragFinish.restype = None


def enable_file_drop(widget: tk.Misc, on_drop: Callable[[list[str]], None]) -> None:
    """Hook native Windows WM_DROPFILES onto a Tkinter widget's top-level HWND."""
    if sys.platform != "win32":
        return

    widget.update_idletasks()
    raw_id = widget.winfo_id()
    parent_hwnd = _user32.GetParent(raw_id)
    hwnd = parent_hwnd if parent_hwnd else raw_id

    _shell32.DragAcceptFiles(hwnd, True)

    drop_queue: queue.Queue[list[str]] = queue.Queue()
    old_wndproc = 0

    def _wndproc(h_wnd: int, msg: int, w_param: int, l_param: int) -> int:
        if msg == WM_DROPFILES:
            try:
                hdrop = HDROP(w_param)
                paths: list[str] = []
                try:
                    count = _shell32.DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0)
                    for idx in range(count):
                        length = _shell32.DragQueryFileW(hdrop, idx, None, 0)
                        buf = ctypes.create_unicode_buffer(length + 1)
                        _shell32.DragQueryFileW(hdrop, idx, buf, length + 1)
                        if buf.value:
                            paths.append(buf.value)
                finally:
                    _shell32.DragFinish(hdrop)

                if paths:
                    drop_queue.put(paths)
            except Exception:
                pass
            return 0

        return _user32.CallWindowProcW(old_wndproc, h_wnd, msg, w_param, l_param)

    def _poll_drops() -> None:
        try:
            while True:
                paths = drop_queue.get_nowait()
                on_drop(paths)
        except queue.Empty:
            pass

        try:
            if widget.winfo_exists():
                widget.after(30, _poll_drops)
        except tk.TclError:
            pass

    wndproc_cb = WNDPROC(_wndproc)
    cb_ptr = ctypes.cast(wndproc_cb, ctypes.c_void_p).value or 0
    old_wndproc = _user32.SetWindowLongPtrW(hwnd, GWL_WNDPROC, cb_ptr)

    # Keep references on the widget so Python GC never collects the callback.
    widget._dnd_wndproc_ref = wndproc_cb  # type: ignore[attr-defined]
    widget._dnd_old_wndproc = old_wndproc  # type: ignore[attr-defined]
    widget._dnd_queue = drop_queue  # type: ignore[attr-defined]

    widget.after(30, _poll_drops)
