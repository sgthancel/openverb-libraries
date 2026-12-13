"""Minimal Win32 calls for window discovery and placement."""

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import sys


@dataclass(frozen=True)
class Window:
    handle: int
    process_id: int
    thread_id: int
    title: str
    bounds: tuple[int, int, int, int]
    state: str

    @property
    def identity(self):
        return self.handle, self.process_id, self.thread_id


class Win32Desktop:
    def __init__(self):
        if sys.platform != "win32":
            raise RuntimeError("the Win32 desktop adapter requires Windows")
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        hwnd, boolean = wintypes.HWND, wintypes.BOOL
        self._callback = ctypes.WINFUNCTYPE(boolean, hwnd, wintypes.LPARAM)
        signatures = {
            "EnumWindows": ([self._callback, wintypes.LPARAM], boolean),
            "GetWindowTextLengthW": ([hwnd], ctypes.c_int),
            "GetWindowTextW": ([hwnd, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int),
            "GetWindowThreadProcessId": ([hwnd, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD),
            "GetWindowRect": ([hwnd, ctypes.POINTER(wintypes.RECT)], boolean),
            "IsWindowVisible": ([hwnd], boolean),
            "IsIconic": ([hwnd], boolean),
            "IsZoomed": ([hwnd], boolean),
            "GetForegroundWindow": ([], hwnd),
            "SetForegroundWindow": ([hwnd], boolean),
            "SetWindowPos": ([hwnd, hwnd, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                              ctypes.c_int, wintypes.UINT], boolean),
        }
        for name, (argtypes, restype) in signatures.items():
            function = getattr(user32, name)
            function.argtypes = argtypes
            function.restype = restype
        self._user32 = user32

    def get(self, handle):
        api = self._user32
        if not api.IsWindowVisible(handle):
            return None
        length = api.GetWindowTextLengthW(handle)
        if not length:
            return None
        title = ctypes.create_unicode_buffer(length + 1)
        if not api.GetWindowTextW(handle, title, len(title)):
            return None
        process = wintypes.DWORD()
        thread = api.GetWindowThreadProcessId(handle, ctypes.byref(process))
        rect = wintypes.RECT()
        if not thread or not api.GetWindowRect(handle, ctypes.byref(rect)):
            return None
        state = "minimized" if api.IsIconic(handle) else "maximized" if api.IsZoomed(handle) else "normal"
        return Window(handle, process.value, thread, title.value,
                      (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top), state)

    def list(self):
        handles = []

        @self._callback
        def collect(handle, _):
            handles.append(handle)
            return True

        if not self._user32.EnumWindows(collect, 0):
            raise ctypes.WinError(ctypes.get_last_error())
        return [window for handle in handles if (window := self.get(handle)) is not None]

    def focus(self, handle):
        api = self._user32
        if api.GetForegroundWindow() == handle:
            return
        if not api.SetForegroundWindow(handle):
            raise ValueError("Windows did not allow this window to take focus")

    def arrange(self, handle, bounds):
        no_z_order, no_activate, no_owner_z_order = 0x0004, 0x0010, 0x0200
        if not self._user32.SetWindowPos(handle, None, *bounds, no_z_order | no_activate | no_owner_z_order):
            raise ctypes.WinError(ctypes.get_last_error())
