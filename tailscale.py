"""Connects the receiver to the user's Tailscale network, so the phone can reach it from anywhere.

`tailscale serve` gives the receiver an https:// address that only the user's own devices can open.
It hands requests to 127.0.0.1, so Windows Firewall isn't involved, and it survives restarts.
"""
import json
import os
import re
import subprocess
import threading
from pathlib import Path

EXE = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tailscale" / "tailscale.exe"
LINK = re.compile(r"https://(?:login|console)\.tailscale\.com/\S+")
last_error = ""


def run(*args):
    r = subprocess.run([str(EXE), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=8, stdin=subprocess.DEVNULL, creationflags=0x08000000)
    return r.stdout


def status(port):
    """Which setup step the PC is at: missing, signin, off, link or ready."""
    if not EXE.exists():
        return {"step": "missing"}
    try:
        s = json.loads(run("status", "--json"))
    except (ValueError, OSError, subprocess.SubprocessError):
        return {"step": "off"}
    state = s.get("BackendState")
    if state in ("NeedsLogin", "NeedsMachineAuth"):
        return {"step": "signin"}
    if state != "Running":
        return {"step": "off"}
    name = (s.get("Self") or {}).get("DNSName", "").rstrip(".")
    phone = any(p.get("OS") == "iOS" for p in (s.get("Peer") or {}).values())
    try:
        web = json.loads(run("serve", "status", "--json") or "{}").get("Web") or {}
    except (ValueError, OSError, subprocess.SubprocessError):
        web = {}
    proxy = (((web.get(f"{name}:443") or {}).get("Handlers") or {}).get("/") or {}).get("Proxy", "")
    ready = bool(name) and proxy.rstrip("/").endswith(f":{port}")
    return {"step": "ready" if ready else "link", "host": name, "phone": phone, "error": "" if ready else last_error}


def connect(port, open_url):
    """Turn the link on. The first time, Tailscale may give a web page where the user allows HTTPS."""
    def work():
        global last_error
        last_error, opened, line = "", False, ""
        try:
            p = subprocess.Popen([str(EXE), "serve", "--bg", str(port)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", creationflags=0x08000000)
            for text in p.stdout:
                line = text.strip() or line
                m = LINK.search(text)
                if m and not opened:
                    opened = True
                    open_url(m[0])
            if p.wait() and not opened:
                last_error = line or "Tailscale couldn't turn the link on."
        except OSError as e:
            last_error = str(e)
    threading.Thread(target=work, daemon=True).start()
