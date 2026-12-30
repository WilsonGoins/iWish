"""Paths, settings and file naming shared by the window and the receiver."""
import json
import os
import re
import secrets
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("IWISH_DATA") or Path(os.environ["LOCALAPPDATA"]) / "iWish")
DOWNLOADS = Path(os.environ.get("IWISH_DOWNLOADS") or Path.home() / "Downloads" / "iWish")
TEMP, INBOX = DATA / "open", DATA / "inbox.jsonl"
CONFIG = DATA / "config.json"
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"{d}{i}" for d in ("COM", "LPT") for i in range(1, 10))}


def config():
    DATA.mkdir(parents=True, exist_ok=True)
    c = json.loads(CONFIG.read_text("utf-8")) if CONFIG.exists() else {}
    if "token" not in c:
        c.update(token=secrets.token_urlsafe(16), port=8737)
        save_config(c)
    return c


def save_config(c):
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(c, indent=1), "utf-8")
    tmp.replace(CONFIG)


def safe_name(name, fallback="file"):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\u202a-\u202e\u2066-\u2069]', "_", (name or "").replace("\\", "/").rsplit("/", 1)[-1])
    name = name.strip(" .") or fallback
    if name.split(".")[0].strip().upper() in RESERVED:
        name = "_" + name
    stem, dot, ext = name.rpartition(".")
    return f"{stem[:120]}.{ext[:15]}" if dot and stem else name[:120]


def new_file(folder, name):
    """Open a new file under a name that isn't taken yet: a.pdf, a (2).pdf, ..."""
    folder.mkdir(parents=True, exist_ok=True)
    p = Path(safe_name(name))
    n = 1
    while True:
        path = folder / (p.name if n == 1 else f"{p.stem} ({n}){p.suffix}")
        try:
            return path, open(path, "xb")
        except FileExistsError:
            n += 1


PHOTO_EXT = {".jpg", ".jpeg", ".png", ".gif", ".heic", ".heif", ".webp", ".tif", ".tiff", ".bmp"}
VIDEO_EXT = {".mov", ".mp4", ".m4v", ".3gp"}
URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"'\ufffc]+", re.I)


def find_urls(text):
    return [u.rstrip(".,;:!?)]}'\"") for u in URL_RE.findall(text or "")]


def kind_of(name):
    ext = Path(name or "").suffix.lower()
    return "photo" if ext in PHOTO_EXT else "video" if ext in VIDEO_EXT else "file"
