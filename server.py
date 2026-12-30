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

    # ---- state and lists ---------------------------------------------------
    def state(self):
        c = common.config()
        host = socket.gethostname()
        return {"inbox": self.inbox_count(),
                "phoneUrl": f"http://{host}.local:{c['port']}/{c['token']}/",
                "phoneUrlIp": f"http://{lan_ip()}:{c['port']}/{c['token']}/",
                "receiver": receiver_up(c["port"]), "autostart": startup_link().exists()}

    def inbox_count(self):
        return common.INBOX.stat().st_size if common.INBOX.exists() else 0

    def inbox(self):
        if not common.INBOX.exists():
            return []
        out = []
        for i, line in enumerate(common.INBOX.read_text("utf-8").splitlines()):
            try:
                item = json.loads(line)
            except ValueError:
                continue
            item["id"] = i
            if item["kind"] == "file":
                item["available"] = Path(item["path"]).exists()
                item["size"] = item.get("size", 0)
                item["type"] = kind_of(item["name"])
            else:
                item["links"] = find_urls(item["text"])
            out.append(item)
        return out[::-1]

    # ---- files -------------------------------------------------------------
    def path(self, b):
        item = next(x for x in self.inbox() if x["id"] == int(b["id"]) and x["kind"] == "file")
        path = Path(item["path"])
        if not path.exists():
            raise FileNotFoundError(path)
        return path

    def image(self, item, size):
        cache = (item, size)
        with self.thumb_lock:
            if cache in self.thumbs:
                self.thumbs.move_to_end(cache)
                return self.thumbs[cache]
        img = ImageOps.exif_transpose(Image.open(self.path({"id": item})))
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

    def do_show(self, b):
        win.reveal(self.path(b))
        return {}

    def do_jpg(self, b):
        path = self.path(b)
        target, f = common.new_file(common.DOWNLOADS, path.stem + ".jpg")
        with f:
            ImageOps.exif_transpose(Image.open(path)).convert("RGB").save(f, "JPEG", quality=95)
        win.reveal(target)
        return {"message": f"Saved as {target.name}"}

    def do_open(self, b):
        if "url" in b:
            url = b["url"] if "://" in b["url"] else "https://" + b["url"]
            if not url.lower().startswith(("http://", "https://")):
                raise ValueError("Not a web link")
            win.open_path(url)
            return {"message": "Opened in your browser"}
        path = self.path(b)
        if path.suffix.lower() not in OPENABLE:
            win.reveal(path)
            return {"message": "iWish doesn't open this type of file. Here it is in its folder"}
        win.open_path(path)
        return {"message": "Opening"}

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


def lan_ip():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # picks the outgoing address; sends nothing
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def receiver_up(port):
    try:
        socket.create_connection(("127.0.0.1", port), 0.3).close()
        return True
    except OSError:
        return False


def startup_link():
    return Path.home() / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup/iWish receiver.lnk"


def set_autostart(on):
    if not on:
        startup_link().unlink(missing_ok=True)
        return
    from install import shortcut
    shortcut(startup_link(), "--receiver")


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
                if q.get("ts"):
                    target = f"https://{tailscale.status(c['port'])['host']}/{c['token']}/"
                else:
                    target = app.state()["phoneUrlIp" if q.get("ip") else "phoneUrl"]
                qrcode.make(target,
                            image_factory=qrcode.image.svg.SvgPathImage, border=2).save(b)
                return self.reply(200, b.getvalue(), "image/svg+xml")
            if path == "image":
                return self.reply(200, app.image(int(q["id"]), min(int(q.get("size", 480)), 2400)), "image/jpeg", "private, max-age=3600")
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
    if common.TEMP.exists():
        for p in common.TEMP.iterdir():
            if p.stat().st_mtime < time.time() - 86400:
                shutil.rmtree(p, ignore_errors=True)
