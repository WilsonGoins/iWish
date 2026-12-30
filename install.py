"""Draws the icon and puts iWish on the Desktop and in the Start menu. Safe to run again."""
import subprocess
from pathlib import Path

import win
from common import HERE


def shortcut(path, args=""):
    def q(s):
        return "'" + str(s).replace("'", "''") + "'"
    script = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut({q(path)});"
              f"$s.TargetPath={q(HERE / '.venv/Scripts/pythonw.exe')};"
              f"$s.Arguments={q(chr(34) + str(HERE / 'iwish.pyw') + chr(34) + ' ' + args)};"
              f"$s.WorkingDirectory={q(HERE)};$s.IconLocation={q(HERE / 'iwish.ico')};$s.Save()")
    subprocess.run(["powershell.exe", "-NoProfile", "-Command", script], check=True, creationflags=0x08000000)


def icon():
    import math

    from PIL import Image, ImageDraw
    n = 1024
    img = Image.new("RGBA", (n, n))
    d = ImageDraw.Draw(img)
    d.ellipse((60, 90, 964, 850), fill="#1f6f5c")
    d.polygon([(200, 700), (150, 950), (430, 820)], fill="#1f6f5c")
    pts = []
    for i in range(8):
        r, a = (290 if i % 2 == 0 else 85), math.pi * i / 4 - math.pi / 2
        pts.append((512 + r * math.cos(a), 470 + r * math.sin(a)))
    d.polygon(pts, fill="#ffd166")
    img.resize((256, 256), Image.LANCZOS).save(HERE / "iwish.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])


if __name__ == "__main__":
    icon()
    ps = "[Environment]::GetFolderPath('Desktop');[Environment]::GetFolderPath('Programs')"
    out = subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps], capture_output=True, text=True, check=True).stdout
    for folder in out.split("\n")[:2]:
        shortcut(Path(folder.strip()) / "iWish.lnk")
        win.tag_shortcut(Path(folder.strip()) / "iWish.lnk", "iWish")  # same id as the window, so pins keep the icon
        print("added", Path(folder.strip()) / "iWish.lnk")
