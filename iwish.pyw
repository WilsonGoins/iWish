"""iWish: things you share from your iPhone, on this PC. Run with --receiver for only the phone listener, or --send <files> to send files to the phone."""
import ctypes
import json
import logging
import logging.handlers
import subprocess
import sys
import threading
import time
from pathlib import Path

import common


def start_receiver():
    # python.exe, not pythonw.exe: that's the one Windows Firewall already allows here.
    subprocess.Popen([str(common.HERE / ".venv/Scripts/python.exe"), str(common.HERE / "receiver.py")],
                     creationflags=0x08000000 | 0x00000200, cwd=common.HERE)


def send(paths):
    """From File Explorer: right-click > Send to > iPhone. No window, only a notification with the result."""
    import outbox
    import win
    files = [p for p in paths if Path(p).is_file()]
    if not files:
        return win.notify("Folders can't be sent. Zip the folder first.")
    try:
        ids, alerted = outbox.send(files=[(p, p) for p in files])
    except OSError:
        return win.notify("iWish couldn't read that file.")
    if not alerted:
        win.notify("Couldn't alert your iPhone. Run the iWish Get shortcut on it now.")
    while True:
        time.sleep(1)
        states = [outbox.state_of(i) for i in common.load_items() if i["id"] in ids]
        if not {"waiting", "sending"} & set(states):
            break
    if "failed" in states:
        win.notify("Your iPhone didn't collect it. Open iWish to send it again.")
    elif states:
        win.notify("Delivered to your iPhone.")


def dropped(app, window):
    """Only pywebview can say where a dropped file is, so it handles drops instead of the page."""
    from webview.dom import DOMEventHandler

    def drop(event):
        paths = [f["pywebviewFullPath"] for f in event["dataTransfer"].get("files", []) if f.get("pywebviewFullPath")]
        note = app.add_files(paths) if paths else ""
        window.evaluate_js(f"dropDone({json.dumps(note)})")
    window.dom.get_element("#send").events.drop += DOMEventHandler(drop, prevent_default=True)


def main():
    common.config()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s",
                        handlers=[logging.handlers.RotatingFileHandler(common.DATA / "iwish.log", maxBytes=1 << 20, backupCount=1, encoding="utf-8")])
    import server
    if not server.receiver_up(common.config()["port"]):
        start_receiver()
    if "--receiver" in sys.argv:
        return
    if "--send" in sys.argv:
        return send(sys.argv[sys.argv.index("--send") + 1:])
    k32, u32 = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.windll.user32
    mutex = k32.CreateMutexW(None, False, "iWish-window")  # noqa: F841 (held until exit)
    if ctypes.get_last_error() == 183:
        hwnd = u32.FindWindowW(None, "iWish")
        if hwnd:
            u32.ShowWindow(hwnd, 9)
            u32.SetForegroundWindow(hwnd)
        return
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("iWish")
    import webview

    import win
    app = server.App()
    server.clean_temp()
    _, url = server.start(app)
    window = webview.create_window("iWish", url, width=900, height=760, min_size=(560, 460), text_select=True)

    def tag():
        try:
            win.tag_window(window.native.Handle.ToInt64(), "iWish", "iWish",
                           f'"{common.HERE / ".venv/Scripts/pythonw.exe"}" "{common.HERE / "iwish.pyw"}"', f"{common.HERE / 'iwish.ico'},0")
        except Exception:
            logging.exception("could not set the taskbar identity")

    app.window = window
    window.events.before_show += tag
    window.events.loaded += lambda: dropped(app, window)
    webview.start(icon=str(common.HERE / "iwish.ico"))


if __name__ == "__main__":
    main()
