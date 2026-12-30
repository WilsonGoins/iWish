"""Checks against this PC itself: clipboard. Usage: check_pc.py clipboard"""
import os, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).parent.parent))
def clipboard():
    import win
    ps = lambda c: subprocess.run(["powershell.exe", "-NoProfile", "-STA", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8;Add-Type -A System.Windows.Forms;$c=[Windows.Forms.Clipboard];" + c], capture_output=True, encoding="utf-8").stdout
    kinds = ps("$c::GetDataObject().GetFormats() -join ','").strip()
    if kinds and "UnicodeText" not in kinds: return print("skipped, clipboard holds something other than text:", kinds)
    old = ps("[Console]::Write($c::GetText())")
    try:
        win.copy_text("caf\u00e9 \U0001f44b\nline 2"); print("text:", repr(ps("[Console]::Write($c::GetText())")))
        import http.client; os.environ["IWISH_DATA"] = tempfile.mkdtemp(); import receiver
        r = receiver.Server(("127.0.0.1", 0), receiver.Handler); r.token = "t"; threading.Thread(target=r.serve_forever, daemon=True).start()
        h = http.client.HTTPConnection("127.0.0.1", r.server_port); h.request("POST", "/t/send", b"rtfd\0\0{\\rtf1\\ansi from phone \\'e9}"); h.getresponse().read(); print("sent from phone:", repr(ps("[Console]::Write($c::GetText())")))
        from PIL import Image
        p = Path(tempfile.mkdtemp()) / "\u00e9 pic.png"; i = Image.new("RGB", (30, 20), "red"); i.save(p); win.copy_file(p, i)
        print("file:", ps("$c::GetFileDropList();$c::GetImage().Size;$c::GetImage().GetPixel(5,5).Name").split("\n")[:7])
    finally:
        if old: win.copy_text(old)
globals()[sys.argv[1]]()
