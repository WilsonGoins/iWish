"""Receives things shared from the iPhone, and hands over what this PC sends to it. Only this PC can connect; Tailscale passes the phone's requests on."""
import hmac
import json
import logging
import logging.handlers
import mimetypes
import plistlib
import re
import shutil
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import outbox
from common import DATA, DOWNLOADS, HERE, add_item, config, kind_of, new_file, save_config

MAX_BYTES = 8 << 30
MAX_TEXT = 2 << 20
MAGIC = ((b"\xff\xd8\xff", ".jpg"), (b"\x89PNG", ".png"), (b"GIF8", ".gif"), (b"%PDF", ".pdf"), (b"PK\x03\x04", ".zip"))

for ext, kind in ((".heic", "image/heic"), (".heif", "image/heif"), (".webp", "image/webp"), (".m4v", "video/x-m4v")):
    mimetypes.add_type(kind, ext)  # Windows may not know these

record_lock = threading.Lock()
log = logging.getLogger("iwish.phone")  # what the phone's shortcut did, step by step; never names or contents


def to_clipboard(text):
    import win
    win.copy_text(text)


def record(**item):
    """Add an item to the list. Texts and links also go straight onto the clipboard."""
    with record_lock:
        if item["kind"] == "text":
            try:
                to_clipboard(item["text"])
                item["copied"] = True
            except Exception:  # the clipboard was busy; the text is still in the list
                item["copied"] = False
        add_item(item)


def save_stream(src, name):
    path, f = new_file(DOWNLOADS, name)
    with f:
        shutil.copyfileobj(src, f, 1 << 20)
    try:
        import win
        win.mark_downloaded(path)
    except (ImportError, AttributeError):
        pass
    record(kind="file", name=path.name, path=str(path), size=path.stat().st_size)


RTF_TOKEN = re.compile(r"\\([a-z]{1,32})(-?\d+)? ?|\\'([0-9a-f]{2})|\\([^a-z])|([{}])|[\r\n]+|([^\\{}\r\n]+)", re.I)
RTF_HIDDEN = {"fonttbl", "colortbl", "stylesheet", "info", "pict", "expandedcolortbl", "listtable", "listoverridetable", "fldinst", "header", "footer"}


def rtf_text(data):
    """Plain text of the RTF inside `data`. iPhones share a selected message as RTF, or RTFD wrapped around it."""
    start = data.find(b"{\\rtf")
    if start < 0:
        return ""
    out, stack, hidden, skip, uc = [], [], False, 0, 1
    for m in RTF_TOKEN.finditer(data[start:].decode("latin-1")):
        word, num, hexa, symbol, brace, plain = m.groups()
        piece = ""
        if brace == "{":
            stack.append((hidden, uc))
            skip = 0
        elif brace:
            hidden, uc = stack.pop() if stack else (False, 1)
            skip = 0
            if not stack:
                break
        elif word:
            if word in RTF_HIDDEN:
                hidden = True
            elif word == "uc":
                uc = int(num or 1)
            elif word == "u" and num:
                if not hidden:
                    out.append((int(num) & 0xFFFF).to_bytes(2, "little"))
                skip = uc
            else:
                piece = {"par": "\n", "line": "\n", "tab": "\t", "emdash": "\u2014", "endash": "\u2013", "bullet": "\u2022",
                         "lquote": "\u2018", "rquote": "\u2019", "ldblquote": "\u201c", "rdblquote": "\u201d"}.get(word, "")
        elif hexa:
            if skip:
                skip -= 1
            else:
                piece = bytes([int(hexa, 16)]).decode("cp1252", "replace")
        elif symbol:
            if symbol == "*":
                hidden = True
            else:
                piece = "\n" if symbol in "\r\n" else {"~": "\u00a0", "_": "-", "-": ""}.get(symbol, symbol)
        elif plain:
            used = min(skip, len(plain))
            skip -= used
            piece = plain[used:]
        if piece and not hidden:
            out.append(piece.encode("utf-16-le"))
    return b"".join(out).decode("utf-16-le", "replace").replace("\ufffc", "").strip()


def shared_link(data):
    """(link, page title) from an archived link preview. Messages shares a link that shows a preview this way."""
    try:
        archive = plistlib.loads(data)
        objects = archive["$objects"]
        get = lambda ref: objects[ref.data] if isinstance(ref, plistlib.UID) else ref

        def url(node):
            if not isinstance(node, dict) or "NS.relative" not in node:
                return ""
            base = get(node.get("NS.base"))
            return urllib.parse.urljoin(url(base), get(node["NS.relative"]))

        root = get(archive["$top"]["root"])
        # originalURL is what was sent; URL is where it led after redirects.
        links = [url(root)] + [url(get(root.get(k))) for k in ("originalURL", "URL")]
        link = next((u for u in links if u.lower().startswith(("http://", "https://"))), "")
        title = get(root.get("title"))
        return link, title.strip()[:300] if isinstance(title, str) and title != "$null" else ""
    except Exception:  # not an archive, or not one that holds a link
        return "", ""


def accept(body, kind, name=""):
    """Save one item. The Shortcut sends no name; the phone page does when it sends a file."""
    head = body.read(4096)
    body.seek(0)
    if not head.strip():
        return 0
    if name:
        save_stream(body, name)
        return 1
    kind = kind.split(";")[0].strip().lower()
    if head.startswith((b"{\\rtf", b"rtfd")) or "rtf" in kind:
        text = rtf_text(body.read(64 << 20))
        body.seek(0)
        if text:
            record(kind="text", text=text[:MAX_TEXT])
            return 1
    if head.startswith(b"bplist00"):
        link, title = shared_link(body.read(64 << 20))
        body.seek(0)
        if link:
            record(kind="text", text=link, title=title)
            return 1
    ext = next((e for m, e in MAGIC if head.startswith(m)), "")
    if head[4:8] == b"ftyp":
        ext = (".heic" if head[8:12] in (b"heic", b"heix", b"mif1", b"msf1", b"hevc") else ".mov" if head[8:12] == b"qt  " else ".mp4")
    known = mimetypes.guess_extension(kind) if kind not in ("", "application/octet-stream", "application/x-www-form-urlencoded") else ""
    if ext == ".zip" and known:
        ext = known  # Word, Excel and PowerPoint files are zip files inside
    if not ext and kind in ("", "text/plain", "text/uri-list", "application/octet-stream", "application/x-www-form-urlencoded"):
        data = body.read(MAX_TEXT + 1)
        body.seek(0)
        if len(data) <= MAX_TEXT and b"\0" not in data:
            try:
                record(kind="text", text=data.decode("utf-8").strip())
                return 1
            except UnicodeDecodeError:
                pass
    save_stream(body, time.strftime("iPhone %Y-%m-%d %H%M%S") + (ext or known or ".bin").lower())
    return 1


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # on Windows, reuse would let two copies share the port
    daemon_threads = True


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "iWish", ""
    timeout = 120

    def log_message(self, *a):
        pass

    def reply(self, code, text, kind="text/plain"):
        data = text.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(data)

    def allowed(self):
        parts = urllib.parse.urlsplit(self.path).path.strip("/").split("/")
        ok = hmac.compare_digest(parts[0].encode(), self.server.token.encode())
        self.action = parts[1] if ok and len(parts) > 1 else ""
        if not ok:
            self.close_connection = True
            size = self.headers.get("Content-Length") or "0"
            if self.command == "POST" and size.isdigit():
                self.rfile.read(min(int(size), 65536))  # closing with data unread would reset the connection
            self.reply(404, "Not found")
        return ok

    def do_GET(self):
        if self.path == "/ping":
            return self.reply(200, "iWish")
        if not self.allowed():
            return
        rest = urllib.parse.urlsplit(self.path).path.strip("/").split("/")[2:]
        if self.action == "outbox":
            return self.outbox()
        if self.action == "get" and rest:
            return self.download(rest[0])
        if self.action == "done" and rest:
            summary = "Still arriving" if rest[0] == "busy" else outbox.finish(rest[0])
            log.info("%s: phone finished: %s", rest[0][:4], summary)
            return self.reply(200, summary)
        self.reply(200, (HERE / "ui" / "phone.html").read_text("utf-8").replace("%TOPIC%", config()["topic"]), "text/html")

    def outbox(self):
        """What's waiting for the phone, as addresses its shortcut can open one by one."""
        c = config()
        if not c.get("linked"):
            save_config({**c, "linked": True})  # the window then stops suggesting setup
        batch, items, busy = outbox.collect()
        scheme = self.headers.get("X-Forwarded-Proto", "http")
        base = f"{scheme}://{self.headers.get('X-Forwarded-Host') or self.headers.get('Host')}/{self.server.token}"
        kinds = ["text" if i["kind"] == "text" else kind_of(i["name"]) for i in items]
        log.info("%s: phone asked, given %s%s", batch[:4], ", ".join(kinds) or "nothing", " (another run is busy)" if busy else "")
        texts = list(dict.fromkeys(i["text"] for i in items if i["kind"] == "text"))
        out = {"photos": [], "files": [], "done": f"{base}/done/{batch if items or not busy else 'busy'}"}
        if texts:
            out["text"] = "\n\n".join(texts)
        for i in items:
            if i["kind"] == "file":
                media = kind_of(i["name"]) in ("photo", "video")
                out["photos" if media else "files"].append(f"{base}/get/{i['id']}/{urllib.parse.quote(i['name'], safe='')}")
        self.reply(200, json.dumps(out), "application/json")

    def download(self, item_id):
        item = outbox.find(item_id)
        if not item or outbox.state_of(item) != "sending" or not outbox.held(item).exists():
            return self.reply(404, "Not found")
        path, touched, label = outbox.held(item), time.time(), (item["batch"][:4], kind_of(item["name"]), outbox.held(item).suffix)
        log.info("%s: %s %s download started", *label)
        try:
            with open(path, "rb") as f:
                size = path.stat().st_size
                self.send_response(200)
                self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
                self.send_header("Content-Length", str(size))
                self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + urllib.parse.quote(path.name, safe=""))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                while block := f.read(1 << 20):
                    self.wfile.write(block)
                    if time.time() - touched > 4:
                        touched = time.time()
                        outbox.touch(item_id)
        except (ConnectionError, TimeoutError):
            self.close_connection = True
            log.info("%s: %s %s download cut off", *label)
            return
        outbox.touch(item_id, sent=True)
        log.info("%s: %s %s downloaded", *label)

    def spool_body(self):
        """Read the whole request to a temporary file, whether or not it gave a length."""
        out, total = tempfile.SpooledTemporaryFile(8 << 20, dir=DATA), 0
        if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
            while size := int(self.rfile.readline(64).split(b";")[0], 16):
                total += size
                if total > MAX_BYTES:
                    raise ValueError("too big")
                while size:
                    block = self.rfile.read(min(size, 1 << 20))
                    if not block:
                        raise EOFError
                    out.write(block)
                    size -= len(block)
                self.rfile.readline(64)
            self.rfile.readline(64)
        else:
            left = total = int(self.headers.get("Content-Length") or 0)
            if total > MAX_BYTES:
                raise ValueError("too big")
            while left:
                block = self.rfile.read(min(left, 1 << 20))
                if not block:
                    raise EOFError
                out.write(block)
                left -= len(block)
        out.seek(0)
        return out

    def do_POST(self):
        if not self.allowed():
            return
        self.close_connection = True
        try:
            body = self.spool_body()
            with body:
                name = urllib.parse.unquote(self.headers.get("X-Name", ""))
                count = accept(body, self.headers.get("Content-Type", ""), name)
        except (EOFError, ConnectionError, TimeoutError):
            return
        except ValueError:
            return self.reply(400, "iWish couldn't read that")
        self.reply(200, "Sent to your PC" if count else "There was nothing to send")


def serve():
    c = config()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", handlers=[
        logging.handlers.RotatingFileHandler(DATA / "phone.log", maxBytes=1 << 18, backupCount=1, encoding="utf-8")])
    s = Server(("127.0.0.1", c["port"]), Handler)
    s.token = c["token"]
    s.serve_forever()


if __name__ == "__main__":
    serve()
