from __future__ import annotations

import ctypes
from ctypes import wintypes
import struct
import sys
import tkinter as tk
import unittest

from src.win_dnd import WM_DROPFILES, enable_file_drop


@unittest.skipUnless(sys.platform == "win32", "Windows-only WM_DROPFILES test")
class WinDndTests(unittest.TestCase):
    def test_wm_dropfiles_delivers_unicode_paths_without_crash(self) -> None:
        root = tk.Tk()
        root.withdraw()
        received: list[str] = []

        def _on_drop(paths: list[str]) -> None:
            received.extend(paths)
            root.after(20, root.destroy)

        enable_file_drop(root, _on_drop)
        root.update()

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        user32.GetParent.argtypes = [wintypes.HWND]
        user32.GetParent.restype = wintypes.HWND
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
        user32.PostMessageW.restype = wintypes.BOOL

        kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.restype = wintypes.BOOL

        hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()

        expected_path = r"C:\測試檔案.pdf"
        # DROPFILES struct: pFiles=20, pt=(0, 0), fNC=0, fWide=1
        header = struct.pack("<IiiII", 20, 0, 0, 0, 1)
        payload = header + f"{expected_path}\0\0".encode("utf-16-le")

        hdrop = kernel32.GlobalAlloc(0x0042, len(payload))
        self.assertTrue(hdrop)
        ptr = kernel32.GlobalLock(hdrop)
        self.assertTrue(ptr)
        ctypes.memmove(ptr, payload, len(payload))
        kernel32.GlobalUnlock(hdrop)

        posted = user32.PostMessageW(hwnd, WM_DROPFILES, hdrop, 0)
        self.assertTrue(posted)

        root.after(2000, root.destroy)
        root.mainloop()

        self.assertEqual(received, [expected_path])


if __name__ == "__main__":
    unittest.main()
