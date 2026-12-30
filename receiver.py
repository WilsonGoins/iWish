"""Listens on the local network for things shared from the iPhone."""
import cgi
import hmac
import ipaddress
import json
import mimetypes
import plistlib
import re
import shutil
import socket
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from common import DATA, DOWNLOADS, HERE, INBOX, config, new_file

MAX_BYTES = 8 << 30
MAX_TEXT = 2 << 20


record_lock = threading.Lock()


def to_clipboard(text):
    import win
    win.copy_text(text)


def record(**item):
    """Add an item to the list. Texts and links also go straight onto the clipboard."""
    with record_lock:
        item["time"] = time.time()
        if item["kind"] == "text":
            try:
                to_clipboard(item["text"])
                item["copied"] = True
            except Exception:  # the clipboard was busy; the text is still in the list
                item["copied"] = False
        with open(INBOX, "a", encoding="utf-8") as f:
            f.write(json.dumps(item) + "\n")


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


def accept_form(form):
    """The Shortcut sends each item twice, as text and as a file, since it can't tell which it has."""
    def fields(key):
        v = form[key] if key in form else []
        return v if isinstance(v, list) else [v]

    texts = [t.value for t in fields("text") if not t.filename and t.value and t.value.strip()]
    files = [f for f in fields("file") if f.filename]
    if len(texts) == 1 and len(files) == 1:
        text, f = texts[0].strip(), files[0]
        stem = f.filename.rsplit(".", 1)[0]
        ext = f.filename.lower().rsplit(".", 1)[-1] if "." in f.filename else ""
        if re.fullmatch(r"https?://\S+", text):
            files = []  # a link: the "file" is only a saved copy of the page
        elif text in (f.filename, stem):
            texts = []  # a real file: the "text" is only its name
        elif ext in ("txt", "rtf", ""):
            files = []  # plain text, wrapped up as a file
        else:
            texts = []
    for t in texts:
        record(kind="text", text=t[:MAX_TEXT])
    for f in files:
        save_stream(f.file, f.filename)
    return len(texts) + len(files)


MAGIC = ((b"\xff\xd8\xff", ".jpg"), (b"\x89PNG", ".png"), (b"GIF8", ".gif"), (b"%PDF", ".pdf"), (b"PK\x03\x04", ".zip"))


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


def accept_raw(body, kind, disposition=""):
    """One item sent as the whole request, with no form around it (the simple Shortcut)."""
    head = body.read(4096)
    body.seek(0)
    if not head.strip():
        return 0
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
    m = re.search(r'filename="?([^";]+)', disposition or "")
    save_stream(body, m[1] if m else time.strftime("iPhone %Y-%m-%d %H%M%S") + (ext or known or ".bin").lower())
    return 1


def is_local(peer, own):
    """True for this PC and devices on the same network, never for the wider internet."""
    def parse(a):
        ip = ipaddress.ip_address(a.split("%")[0])
        return getattr(ip, "ipv4_mapped", None) or ip
    peer, own = parse(peer), parse(own)
    if peer.version == 6 and not peer.is_link_local and not peer.is_loopback:
        return own.version == 6 and int(peer) >> 64 == int(own) >> 64
    return peer.is_private or peer.is_link_local or peer.is_loopback


class Server(ThreadingHTTPServer):
    """Listens on IPv4 and IPv6, because an iPhone may look the PC's name up as either."""
    address_family = socket.AF_INET6
    allow_reuse_address = False  # on Windows, reuse would let two copies share the port
    daemon_threads = True

    def server_bind(self):
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()

    def verify_request(self, request, client_address):
        return is_local(client_address[0], request.getsockname()[0])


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
        if self.allowed():
            self.reply(200, (HERE / "ui" / "phone.html").read_text("utf-8"), "text/html")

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
        return out, total

    def do_POST(self):
        if not self.allowed():
            return
        self.close_connection = True
        try:
            body, size = self.spool_body()
            with body:
                kind = self.headers.get("Content-Type", "")
                if kind.lower().startswith("multipart/form-data"):
                    env = {"REQUEST_METHOD": "POST", "CONTENT_TYPE": kind, "CONTENT_LENGTH": str(size)}
                    count = accept_form(cgi.FieldStorage(fp=body, environ=env, keep_blank_values=True))
                else:
                    count = accept_raw(body, kind, self.headers.get("Content-Disposition"))
        except (EOFError, ConnectionError, TimeoutError):
            return
        except ValueError:
            return self.reply(400, "iWish couldn't read that")
        self.reply(200, "Sent to your PC" if count else "There was nothing to send")


def serve():
    c = config()
    s = Server(("::", c["port"]), Handler)
    s.token = c["token"]
    s.serve_forever()


if __name__ == "__main__":
    serve()
