# OpenVerb Desktop Windows

OpenVerb actions for listing, focusing, and arranging Windows desktop windows.

This library runs window actions through the Python OpenVerb executor and the Win32 desktop API. Create a `DesktopSession()` in an interactive Windows session. A host can supply `DesktopSession(process_id=...)` to target one process.

| Verb | What it does |
| --- | --- |
| `window.list` | Lists visible, titled desktop windows with session IDs and current bounds. |
| `window.focus` | Asks Windows to activate a listed window. Windows may refuse the request. |
| `window.arrange` | Moves and resizes a normal window and returns its actual bounds. |

List windows before using their session IDs. Use current Win32 screen coordinates, which can include negative positions on secondary monitors and can be virtualized for DPI. Arrange a normal window by supplying integer coordinates and positive width and height. The adapter preserves activation and Z order during placement. Workspace restoration is outside this pilot's scope.

```sh
python -m pip install ./libraries/desktop-windows
python libraries/desktop-windows/examples/demo.py
```

The default demo uses fixtures. Add `--native` on Windows to create, arrange, and close a disposable test window.
