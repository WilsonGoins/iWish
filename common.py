"""Paths, settings and file naming shared by the window and the receiver."""
import contextlib
import json
import os
import re
import secrets
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("IWISH_DATA") or Path(os.environ["LOCALAPPDATA"]) / "iWish")
DOWNLOADS = Path(os.environ.get("IWISH_DOWNLOADS") or Path.home() / "Downloads" / "iWish")
TEMP, INBOX = DATA / "open", DATA / "inbox.jsonl"
CONFIG = DATA / "config.json"
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"{d}{i}" for d in ("COM", "LPT") for i in range(1, 10))}


def config():
    DATA.mkdir(parents=True, exist_ok=True)
    def read():
        return json.loads(CONFIG.read_text("utf-8")) if CONFIG.exists() else {}
    c = read()
    if "token" not in c or "topic" not in c:
        with inbox_lock():  # the window and the receiver may both start for the first time
            c = {"token": secrets.token_urlsafe(16), "port": 8737, "topic": "iwish-" + secrets.token_urlsafe(18), **read()}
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


@contextlib.contextmanager
def inbox_lock():
    """The receiver adds to the list while the window deletes from it, so only one may write at a time."""
    import msvcrt
    DATA.mkdir(parents=True, exist_ok=True)
    with open(DATA / "inbox.lock", "a+b") as f:
        for _ in range(200):
            f.seek(0)
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                time.sleep(0.05)
        else:
            raise TimeoutError("The list is busy. Try again.")
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def _read():
    items = []
    for line in INBOX.read_text("utf-8").splitlines() if INBOX.exists() else []:
        with contextlib.suppress(ValueError):
            items.append(json.loads(line))
    return items


def _write(items):
    tmp = INBOX.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(i) + "\n" for i in items), "utf-8")
    tmp.replace(INBOX)


def add_items(items):
    items = [{"id": secrets.token_hex(6), "time": time.time(), "from": "iphone", **i} for i in items]
    with inbox_lock(), open(INBOX, "a", encoding="utf-8") as f:
        f.write("".join(json.dumps(i) + "\n" for i in items))


def add_item(item):
    add_items([item])


def change_items(change):
    """Run change(items) while nobody else can write, and save the list if it returns something true."""
    with inbox_lock():
        items = _read()
        result = change(items)
        if result:
            _write(items)
    return result


def load_items():
    with inbox_lock():
        items = _read()
        if any("id" not in i or "from" not in i for i in items):  # saved by an older version, which only received
            for i in items:
                i.setdefault("id", secrets.token_hex(6))
                i.setdefault("from", "iphone")
            _write(items)
    return items


def remove_items(ids):
    """Take items off the list for good and return them."""
    ids = set(ids)
    with inbox_lock():
        items = _read()
        _write([i for i in items if i.get("id") not in ids])
    return [i for i in items if i.get("id") in ids]


PHOTO_EXT = {".jpg", ".jpeg", ".png", ".gif", ".heic", ".heif", ".webp", ".tif", ".tiff", ".bmp"}
VIDEO_EXT = {".mov", ".mp4", ".m4v", ".3gp"}
URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"'\ufffc]+", re.I)


def find_urls(text):
    return [u.rstrip(".,;:!?)]}'\"") for u in URL_RE.findall(text or "")]


def kind_of(name):
    ext = Path(name or "").suffix.lower()
    return "photo" if ext in PHOTO_EXT else "video" if ext in VIDEO_EXT else "file"
