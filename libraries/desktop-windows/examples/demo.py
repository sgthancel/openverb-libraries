"""Check desktop action contracts with fixtures and an optional native window."""

from dataclasses import replace
import os
import sys
from unittest.mock import Mock, patch

from openverb_desktop_windows import load_manifest
from openverb_desktop_windows.desktop import DesktopSession
from openverb_desktop_windows.win32 import Window


def run(session, verb, **params):
    return session.execute({"verb": verb, "params": params})


def fixtures():
    window = Window(100, 50, 60, "Project review", (40, 20, 800, 600), "normal")
    unrelated = Window(101, 51, 61, "Other", (0, 0, 300, 200), "normal")
    backend = Mock()
    backend.list.return_value = [window, unrelated]
    backend.get.return_value = window
    with patch("openverb_desktop_windows.desktop.Win32Desktop", return_value=backend):
        session = DesktopSession(process_id=50)
    manifest = {verb["name"]: set(verb["returns"]) for verb in load_manifest()["verbs"]}
    covered = set()

    def result(verb, response):
        assert response["status"] == "success" and response["verb"] == verb, response
        assert set(response["data"]) == manifest[verb]
        covered.add(verb)
        return response["data"]

    items = result("window.list", run(session, "window.list"))["windows"]
    assert len(items) == 1
    window_id = items[0]["window_id"]
    assert items == [{
        "window_id": window_id, "title": "Project review", "process_id": 50, "state": "normal",
        "bounds": {"x": 40, "y": 20, "width": 800, "height": 600},
    }]
    assert run(session, "window.list")["data"]["windows"][0]["window_id"] == window_id
    selection = {"window_id": window_id}
    assert result("window.focus", run(session, "window.focus", **selection)) == selection
    backend.focus.assert_called_once_with(100)
    backend.focus.side_effect = ValueError("Windows did not allow this window to take focus")
    denied = run(session, "window.focus", **selection)
    assert denied["status"] == "error" and "did not allow" in denied["error_message"]

    bounds = {"x": -30, "y": 50, "width": 400, "height": 300}
    assert run(session, "window.arrange", **selection, **{**bounds, "width": 0})["status"] == "error"
    backend.get.return_value = replace(window, state="maximized")
    assert run(session, "window.arrange", **selection, **bounds)["status"] == "error"
    backend.arrange.assert_not_called()
    actual = {**bounds, "width": 450}
    backend.get.side_effect = [window, replace(window, bounds=(-30, 50, 450, 300))]
    assert result("window.arrange", run(session, "window.arrange", **selection, **bounds)) == {
        **selection, "bounds": actual,
    }
    backend.arrange.assert_called_once_with(100, (-30, 50, 400, 300))
    backend.get.side_effect = None
    backend.get.return_value = replace(window, process_id=99)
    assert run(session, "window.focus", **selection)["status"] == "error"
    assert run(session, "window.close", **selection)["status"] == "error"
    assert covered == set(manifest)
    print("Verified discovery, process scope, focus denial, placement, and stale window IDs.")


def native():
    import tkinter

    root = tkinter.Tk()
    try:
        root.title("OpenVerb disposable conformance window")
        root.geometry("360x220+120+100")
        root.update()
        session = DesktopSession(process_id=os.getpid())
        listing = run(session, "window.list")
        assert listing["status"] == "success", listing
        window, = [item for item in listing["data"]["windows"] if item["title"] == root.title()]
        result = run(session, "window.arrange", window_id=window["window_id"], x=60, y=70, width=480, height=300)
        assert result["status"] == "success", result
        assert result["data"]["bounds"] == {"x": 60, "y": 70, "width": 480, "height": 300}
        print("Verified native Win32 enumeration and placement on a disposable window.")
    finally:
        root.destroy()


if __name__ == "__main__":
    if sys.argv[1:] == ["--native"]:
        native()
    else:
        fixtures()
