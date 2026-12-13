"""OpenVerb dispatch and session window identities."""

from threading import Lock
from uuid import uuid4

from openverb import create_executor, load_library

from . import load_manifest
from .win32 import Win32Desktop


def _bounds(rect):
    return dict(zip(("x", "y", "width", "height"), rect, strict=True))


class DesktopSession:
    """Manage windows on the current desktop, optionally scoped to one process."""

    def __init__(self, *, process_id=None):
        if process_id is not None and (type(process_id) is not int or process_id <= 0):
            raise ValueError("process_id must be a positive integer")
        self._desktop = Win32Desktop()
        self._process_id = process_id
        self._windows = {}
        self._lock = Lock()
        self._executor = create_executor(load_library(load_manifest()))
        for name, handler in {
            "window.list": self._list,
            "window.focus": self._focus,
            "window.arrange": self._arrange,
        }.items():
            self._executor.register(name, self._wrap(name, handler))

    @staticmethod
    def _wrap(name, handler):
        def run(params):
            return {"verb": name, "status": "success", "data": handler(**params)}
        return run

    def execute(self, action):
        if not isinstance(action, dict) or not isinstance(action.get("verb"), str):
            return {"status": "error", "error_message": "expected an action with a verb"}
        if not isinstance(action.get("params", {}), dict):
            return {"status": "error", "error_message": "expected a parameter object"}
        with self._lock:
            return self._executor.execute(action)

    def _list(self):
        previous = {identity: window_id for window_id, identity in self._windows.items()}
        windows = {}
        items = []
        for window in self._desktop.list():
            if self._process_id is not None and window.process_id != self._process_id:
                continue
            window_id = previous.get(window.identity) or uuid4().hex
            windows[window_id] = window.identity
            items.append({"window_id": window_id, "title": window.title, "process_id": window.process_id,
                          "bounds": _bounds(window.bounds), "state": window.state})
        self._windows = windows
        return {"windows": items}

    def _current(self, window_id):
        identity = self._windows.get(window_id) if isinstance(window_id, str) else None
        if identity is None:
            raise ValueError("unknown window ID; list windows first")
        window = self._desktop.get(identity[0])
        if window is None or window.identity != identity:
            del self._windows[window_id]
            raise ValueError("the selected window is no longer available")
        return window

    def _focus(self, window_id):
        window = self._current(window_id)
        if window.state == "minimized":
            raise ValueError("restore the window before focusing it")
        self._desktop.focus(window.handle)
        return {"window_id": window_id}

    def _arrange(self, window_id, x, y, width, height):
        values = (x, y, width, height)
        if not all(type(value) is int and -(1 << 31) <= value < 1 << 31 for value in values):
            raise ValueError("bounds must use signed 32-bit integers")
        if width <= 0 or height <= 0 or max(x + width, y + height) >= 1 << 31:
            raise ValueError("window size must be positive and fit the coordinate range")
        window = self._current(window_id)
        if window.state != "normal":
            raise ValueError("restore the window to normal size before arranging it")
        self._desktop.arrange(window.handle, values)
        return {"window_id": window_id, "bounds": _bounds(self._current(window_id).bounds)}
