"""The window's own API, reachable only from this PC and only with a per-launch key."""
import hmac
import io
import json
import logging
import mimetypes
import secrets
import shutil
import socket
import threading
import time
import urllib.parse
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pillow_heif
import qrcode
import qrcode.image.svg
from PIL import Image, ImageOps

import common
import install
import outbox
import tailscale
import win
from common import find_urls, kind_of

pillow_heif.register_heif_opener()
log = logging.getLogger("iwish")
# Opening these runs a viewer. Anything else (programs, scripts, unknown types) is only shown in its folder.
OPENABLE = {".pdf", ".jpg", ".jpeg", ".png", ".gif", ".heic", ".webp", ".tif", ".tiff", ".bmp", ".mov", ".mp4", ".m4v",
            ".mp3", ".m4a", ".wav", ".caf", ".txt", ".csv", ".docx", ".xlsx", ".pptx", ".doc", ".xls", ".ppt", ".rtf", ".vcf", ".ics"}


class App:
    def __init__(self):
        self.key = secrets.token_urlsafe(24)
        self.thumbs, self.thumb_lock = OrderedDict(), threading.Lock()
        self.window = None  # set by iwish.pyw; needed for the file picker
        self.draft, self.draft_lock = OrderedDict(), threading.Lock()  # files added to the Send box
        self.expires = 0

    # ---- state and lists ---------------------------------------------------
    def state(self):
        info = common.INBOX.stat() if common.INBOX.exists() else None
        c, late = common.config(), bool(self.expires and time.time() > self.expires)
        return {"inbox": f"{info.st_mtime_ns}-{info.st_size}-{late}" if info else "", "linked": bool(c.get("linked")),
                "receiver": receiver_up(c["port"]), "autostart": install.STARTUP.exists()}

    def inbox(self):
        items = common.load_items()
        for item in items:
            if outbox.from_pc(item):
                item["state"] = outbox.state_of(item)
            if item["kind"] == "file":
                item["available"] = bool(self.source(item))
                item["preview"] = item["available"] or (outbox.PREVIEWS / (item["id"] + ".webp")).exists()
                item["size"] = item.get("size", 0)
                item["type"] = kind_of(item["name"])
            else:
                item["links"] = find_urls(item["text"])
        self.expires = min((outbox.deadline(i) for i in items if i.get("state") in ("waiting", "sending")), default=0)
        return items[::-1]

    # ---- files -------------------------------------------------------------
    @staticmethod
    def source(item):
        """Where the file is now: the original, or for something being sent, iWish's copy."""
        paths = [Path(item["path"])] if item["path"] else []
        if outbox.from_pc(item):
            paths.append(outbox.held(item))
        return next((p for p in paths if p.is_file()), None)

    def path(self, b, preview=False):
        item = next(x for x in common.load_items() if x["id"] == b["id"] and x["kind"] == "file")
        path = self.source(item)
        if not path and preview:
            path = outbox.PREVIEWS / (item["id"] + ".webp")
        if not path or not path.exists():
            raise FileNotFoundError(item["name"])
        return path

    def image(self, item, size):
        cache = (item, size)
        with self.thumb_lock:
            if cache in self.thumbs:
                self.thumbs.move_to_end(cache)
                return self.thumbs[cache]
        img = ImageOps.exif_transpose(Image.open(self.draft[item]["path"] if item in self.draft else self.path({"id": item}, True)))
        img.thumbnail((size, size))
        flat = Image.new("RGB", img.size, "white")
        flat.paste(img, mask=img.convert("RGBA").getchannel("A"))
        out = io.BytesIO()
        flat.save(out, "JPEG", quality=85)
        with self.thumb_lock:
            self.thumbs[cache] = out.getvalue()
            while len(self.thumbs) > 200:
                self.thumbs.popitem(last=False)
        return out.getvalue()

    # ---- actions -----------------------------------------------------------
    def do_copy(self, b):
        if "text" in b:
            win.copy_text(b["text"])
            return {"message": "Copied"}
        path = self.path(b)
        image = None
        if kind_of(path.name) == "photo":
            try:
                image = ImageOps.exif_transpose(Image.open(path))
                if path.suffix.lower() in (".heic", ".heif"):  # few Windows programs accept HEIC
                    folder = common.TEMP / secrets.token_hex(4)
                    folder.mkdir(parents=True)
                    path = folder / (path.stem + ".jpg")
                    image.convert("RGB").save(path, "JPEG", quality=92)
            except OSError:
                image = None
        win.copy_file(path, image)
        return {"message": "Copied" if image else "Copied as a file. Paste it into a folder or an email"}

    def do_open(self, b):
        if "url" in b:
            url = b["url"] if "://" in b["url"] else "https://" + b["url"]
            if not url.lower().startswith(("http://", "https://")):
                raise ValueError("Not a web link")
            win.open_web(url)
            return {"message": "Opened in Chrome"}
        path = self.path(b)
        if path.suffix.lower() not in OPENABLE:
            win.reveal(path)
            return {"message": "iWish doesn't open this type of file. Here it is in its folder"}
        win.open_path(path)
        return {"message": "Opening"}

    def do_delete(self, b):
        gone, failed = common.remove_items(b["ids"]), 0
        outbox.forget([i for i in gone if outbox.from_pc(i)])
        with self.thumb_lock:
            for k in [k for k in self.thumbs if k[0] in b["ids"]]:
                del self.thumbs[k]
        for item in gone if b.get("files") else []:
            path = Path(item.get("path", ""))
            # Only ever touch files iWish saved itself.
            if item["kind"] == "file" and not outbox.from_pc(item) and path.parent == common.DOWNLOADS and path.exists():
                try:
                    win.recycle(path)
                except OSError:
                    failed += 1
        if failed:
            return {"message": f"Removed, but {failed} file(s) couldn't be moved to the Recycle Bin"}
        return {"message": "Removed" if len(gone) == 1 else f"Removed {len(gone)} items"}

    # ---- sending to the phone ----------------------------------------------
    def drafted(self):
        with self.draft_lock:
            return [{"id": k, "name": d["path"].name, "size": d["path"].stat().st_size if d["path"].exists() else 0, "type": kind_of(d["path"].name)}
                    for k, d in self.draft.items()]

    def add_files(self, paths):
        """Put files in the Send box. Returns a message if some can't be sent."""
        skipped = False
        with self.draft_lock:
            for path in map(Path, paths):
                if not path.is_file():
                    skipped = True
                elif path not in [d["original"] for d in self.draft.values()]:
                    self.draft[secrets.token_hex(6)] = {"path": path, "original": path}
        return "Folders can't be sent. Zip the folder first" if skipped else ""

    def add_upload(self, name, stream, size):
        """A pasted picture, which has no file of its own yet."""
        key = secrets.token_hex(6)
        path = outbox.HELD / key / common.safe_name(name)
        path.parent.mkdir(parents=True)
        with open(path, "wb") as f:
            while size and (block := stream.read(min(size, 1 << 20))):
                f.write(block)
                size -= len(block)
        with self.draft_lock:
            self.draft[key] = {"path": path, "original": None}
        return {"files": self.drafted()}

    def drop_draft(self, keys):
        with self.draft_lock:
            for d in [(k, self.draft.pop(k)) for k in keys if k in self.draft]:
                if d[1]["original"] is None:
                    shutil.rmtree(outbox.HELD / d[0], ignore_errors=True)

    def do_draft(self, b):
        self.drop_draft(b.get("remove", []))
        return {"files": self.drafted()}

    def do_pick(self, b):
        import webview
        picked = self.window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True) if self.window else None
        return {"message": self.add_files(picked or []), "files": self.drafted()}

    def do_paste(self, b):
        """Files copied in File Explorer. The page can't see where they are, but Windows can say."""
        paths = win.clipboard_files()
        return {"found": bool(paths), "message": self.add_files(paths), "files": self.drafted()}

    def do_send(self, b):
        with self.draft_lock:
            chosen = {k: self.draft[k] for k in b.get("files", []) if k in self.draft}
        _, alerted = outbox.send(b.get("text", ""), [(d["path"], d["original"]) for d in chosen.values()])
        self.drop_draft(chosen)
        return {"message": self.sent_message(alerted)}

    def do_resend(self, b):
        return {"message": self.sent_message(outbox.resend(b["ids"]))}

    @staticmethod
    def sent_message(alerted):
        return "Sending to your iPhone" if alerted else "Couldn't alert your iPhone. Run the iWish Get shortcut on it now"

    def do_connect(self, b):
        tailscale.connect(common.config()["port"], win.open_path)
        return {"message": "Turning on the link. If a web page opens, allow HTTPS there"}

    def do_folder(self, b):
        common.DOWNLOADS.mkdir(parents=True, exist_ok=True)
        win.open_path(common.DOWNLOADS)
        return {}

    def do_autostart(self, b):
        set_autostart(bool(b["on"]))
        return {"message": "iWish will receive from your phone whenever you're signed in" if b["on"]
                else "iWish won't start at sign-in"}


def receiver_up(port):
    try:
        socket.create_connection(("127.0.0.1", port), 0.3).close()
        return True
    except OSError:
        return False


def set_autostart(on):
    if not on:
        install.STARTUP.unlink(missing_ok=True)
        return
    install.shortcut(install.STARTUP, "--receiver")


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "iWish", ""
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def reply(self, code, data, kind="application/json", cache="no-store"):
        if not isinstance(data, bytes):
            data = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def route(self, body=None):
        app = self.server.app
        url = urllib.parse.urlsplit(self.path)
        q = {k: v[-1] for k, v in urllib.parse.parse_qs(url.query).items()}
        key = q.get("key") or self.headers.get("X-Key", "")
        if (self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}"
                or not hmac.compare_digest(key.encode(), app.key.encode())):
            return self.reply(403, {"error": "Forbidden"})
        try:
            path = url.path.strip("/")
            if body is not None:
                fn = getattr(app, "do_" + path, None)
                return self.reply(200, fn(body)) if fn else self.reply(404, {"error": "Not found"})
            if path == "":
                page = (common.HERE / "ui" / "index.html").read_text("utf-8")
                return self.reply(200, page.encode(), "text/html; charset=utf-8")
            if path == "state":
                return self.reply(200, app.state())
            if path == "inbox":
                return self.reply(200, app.inbox())
            if path == "tailscale":
                return self.reply(200, tailscale.status(common.config()["port"]))
            if path == "qr":
                b, c = io.BytesIO(), common.config()
                target = f"https://{tailscale.status(c['port'])['host']}/{c['token']}/"
                qrcode.make(target,
                            image_factory=qrcode.image.svg.SvgPathImage, border=2).save(b)
                return self.reply(200, b.getvalue(), "image/svg+xml")
            if path == "image":
                return self.reply(200, app.image(q["id"], min(int(q.get("size", 480)), 2400)), "image/jpeg", "private, max-age=3600")
            self.reply(404, {"error": "Not found"})
        except (ConnectionError, TimeoutError):
            pass
        except (KeyError, StopIteration, FileNotFoundError):
            self.reply(404, {"error": "That file has been moved or deleted."})
        except Exception as e:
            log.exception("request failed: %s", url.path)
            self.reply(500, {"error": str(e) or type(e).__name__})

    def do_GET(self):
        self.route()

    def do_POST(self):
        if self.path == "/upload":
            if not hmac.compare_digest(self.headers.get("X-Key", "").encode(), self.server.app.key.encode()) or self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                self.close_connection = True
                return self.reply(403, {"error": "Forbidden"})
            name = urllib.parse.unquote(self.headers.get("X-Name", "")) or "Pasted.png"
            return self.reply(200, self.server.app.add_upload(name, self.rfile, int(self.headers.get("Content-Length") or 0)))
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except ValueError:
            return self.reply(400, {"error": "Bad request"})
        self.route(body)


def start(app):
    s = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    s.daemon_threads = True
    s.app = app
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, f"http://127.0.0.1:{s.server_port}/?key={app.key}"


def clean_temp():
    """JPG versions made for Copy are only needed until they're pasted."""
    outbox.tidy()
    if common.TEMP.exists():
        for p in common.TEMP.iterdir():
            if p.stat().st_mtime < time.time() - 86400:
                shutil.rmtree(p, ignore_errors=True)
