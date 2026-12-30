"""Installs iWish on Windows from this folder, or updates it, and restarts it. Safe to run again.

From WSL:  cd ~/dev/repos/iWish && py.exe -3.11 "$(wslpath -w install.py)"

Windows runs the installed copy, not this folder, so iWish keeps working when WSL isn't running.
"""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import win

SOURCE = Path(__file__).resolve().parent
APP = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "iWish"
FILES = ["common.py", "install.py", "iwish.ico", "iwish.pyw", "outbox.py", "receiver.py", "requirements.txt", "server.py", "tailscale.py", "win.py",
         "ui/index.html", "ui/phone.html"]
ROAMING = Path(os.environ["APPDATA"])
STARTUP = ROAMING / "Microsoft/Windows/Start Menu/Programs/Startup/iWish receiver.lnk"
SEND_TO = ROAMING / "Microsoft/Windows/SendTo/iPhone (iWish).lnk"  # right-click a file > Send to
PIN = ROAMING / "Microsoft/Internet Explorer/Quick Launch/User Pinned/TaskBar/iWish.lnk"


def powershell(script):
    return subprocess.run(["powershell.exe", "-NoProfile", "-Command", script], check=True, capture_output=True, text=True,
                          cwd=os.environ["SystemRoot"], creationflags=0x08000000).stdout


def shortcut(path, args=""):
    def q(s):
        return "'" + str(s).replace("'", "''") + "'"
    powershell(f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut({q(path)});"
               f"$s.TargetPath={q(APP / '.venv/Scripts/pythonw.exe')};"
               f"$s.Arguments={q(chr(34) + str(APP / 'iwish.pyw') + chr(34) + ' ' + args)};"
               f"$s.WorkingDirectory={q(APP)};$s.IconLocation={q(APP / 'iwish.ico')};$s.Save()")


def main():
    python = APP / ".venv/Scripts/python.exe"
    wanted = (SOURCE / "requirements.txt").read_text()
    stamp = APP / ".venv/installed.txt"
    if not stamp.exists() or stamp.read_text() != wanted:  # slow part first, while the old copy keeps running
        print("installing libraries")
        APP.mkdir(parents=True, exist_ok=True)
        subprocess.run([sys.executable, "-m", "venv", str(APP / ".venv")], check=True, cwd=APP)
        subprocess.run([str(python), "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", str(SOURCE / "requirements.txt")], check=True, cwd=APP)
        stamp.write_text(wanted)
    powershell("Get-CimInstance Win32_Process | ? {$_.Name -like 'python*' -and $_.CommandLine -match 'iWish\\\\(iwish\\.pyw|receiver\\.py)'} | "
               "% {Stop-Process -Id $_.ProcessId -Force -EA 0}")
    time.sleep(1)
    for name in FILES:
        (APP / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(SOURCE / name, APP / name)
    desktop, programs = powershell("[Environment]::GetFolderPath('Desktop');[Environment]::GetFolderPath('Programs')").split("\n")[:2]
    links = [Path(desktop.strip()) / "iWish.lnk", Path(programs.strip()) / "iWish.lnk"] + ([PIN] if PIN.exists() else [])
    for link in links:
        shortcut(link)
        win.tag_shortcut(link, "iWish")  # same id as the window, so pins keep the icon
    shortcut(SEND_TO, "--send")
    if STARTUP.exists():
        shortcut(STARTUP, "--receiver")
    os.startfile(str(links[1]))
    print("installed in", APP)


if __name__ == "__main__":
    main()
