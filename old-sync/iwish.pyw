"""iWish: your iPhone's messages on this PC. Run with --receiver for only the phone listener."""
import ctypes
import logging
import logging.handlers
import subprocess
import sys
import threading

import common


def start_receiver():
    # python.exe, not pythonw.exe: that's the one Windows Firewall already allows here.
    subprocess.Popen([str(common.HERE / ".venv/Scripts/python.exe"), str(common.HERE / "receiver.py")],
                     creationflags=0x08000000 | 0x00000200, cwd=common.HERE)


def main():
    common.config()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s",
                        handlers=[logging.handlers.RotatingFileHandler(common.DATA / "iwish.log", maxBytes=1 << 20, backupCount=1, encoding="utf-8")])
    import server
    if not server.receiver_up(common.config()["port"]):
        start_receiver()
    if "--receiver" in sys.argv:
        return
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

    from phone import Syncer
    app = server.App()
    app.syncer = Syncer(common.BACKUPS, app.password, app.set_password, app.after_sync)
    server.clean_temp()
    app.loading = bool(app.backup_dir())
    threading.Thread(target=app.load, daemon=True).start()
    _, url = server.start(app)
    webview.create_window("iWish", url, width=1180, height=800, min_size=(760, 520), text_select=True)
    webview.start(icon=str(common.HERE / "iwish.ico"))


if __name__ == "__main__":
    main()
