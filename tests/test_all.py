import http.client, io, json, os, sys, tempfile, threading, time, unittest, urllib.parse, uuid
from pathlib import Path
ROOT = Path(tempfile.mkdtemp(prefix="iwish-test-"))
os.environ["IWISH_DATA"], os.environ["IWISH_DOWNLOADS"] = str(ROOT / "data"), str(ROOT / "dl")
sys.path.insert(0, str(Path(__file__).parent.parent))
import common, receiver, server, tailscale, win
from PIL import Image
clip = []; receiver.to_clipboard = clip.append  # never touch the user's clipboard here

class Net(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        common.config(); c.app = server.App(); c.ui, _ = server.start(c.app)
        c.rx = receiver.Server(("::", 0), receiver.Handler); c.rx.token = "tok"; threading.Thread(target=c.rx.serve_forever, daemon=True).start()
    def req(self, srv, method, path, body=None, headers={}):
        h = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=20); h.request(method, path, body, headers); r = h.getresponse(); return r.status, r.read()
    def api(self, path, **q): return self.req(self.ui, "GET", f"/{path}?" + urllib.parse.urlencode({"key": self.app.key, **q}))
    def act(self, name, **b): s, r = self.req(self.ui, "POST", "/" + name, json.dumps(b), {"X-Key": self.app.key}); return s, json.loads(r)
    def send(self, data, kind=""): return self.req(self.rx, "POST", "/tok/send", data, {"Content-Type": kind})
    def form(self, parts):
        b = uuid.uuid4().hex; out = b""
        for k, fn, data in parts: out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"'.encode() + (f'; filename="{fn}"'.encode() if fn else b"") + b"\r\n\r\n" + data + b"\r\n"
        return out + f"--{b}--\r\n".encode(), {"Content-Type": f"multipart/form-data; boundary={b}"}
    def test_ui_is_locked(self):
        self.assertEqual(self.req(self.ui, "GET", "/state")[0], 403); self.assertEqual(self.req(self.ui, "GET", "/state?key=" + self.app.key, headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.req(self.ui, "POST", "/copy", "{}", {"X-Key": "x"})[0], 403); self.assertEqual(self.api("state")[0], 200)
        self.assertEqual(self.act("open", url="file:///C:/x.exe")[0], 500); self.assertIn(b"<svg", self.api("qr")[1])
    def test_text_goes_to_clipboard_files_do_not(self):
        clip.clear(); self.send(b"see https://a.example/x.", "text/plain"); g = self.app.inbox()[0]
        self.assertEqual(clip, ["see https://a.example/x."]); self.assertTrue(g["copied"]); self.assertEqual(g["links"], ["https://a.example/x"])
        self.send(b"%PDF-1", "application/pdf"); self.assertEqual(len(clip), 1)
        def busy(t): raise OSError
        receiver.to_clipboard = busy
        try: self.send(b"still listed", "text/plain")
        finally: receiver.to_clipboard = clip.append
        self.assertEqual((self.app.inbox()[0]["text"], self.app.inbox()[0]["copied"]), ("still listed", False))
    def test_photo_views(self):
        b = io.BytesIO(); Image.new("RGB", (1200, 900), "teal").save(b, "HEIF"); self.send(b.getvalue(), "image/heic"); g = self.app.inbox()[0]
        self.assertEqual((g["type"], Path(g["path"]).suffix), ("photo", ".heic"))
        s, d = self.api("image", id=g["id"]); self.assertEqual(s, 200); self.assertEqual(Image.open(io.BytesIO(d)).size, (480, 360))
        shown = []; real, win.reveal = win.reveal, shown.append
        try: self.assertEqual(self.act("jpg", id=g["id"])[0], 200)
        finally: win.reveal = real
        self.assertEqual(Image.open(shown[0]).format, "JPEG")
        Path(g["path"]).unlink(); self.assertFalse(self.app.inbox()[0]["available"]); self.assertEqual(self.act("copy", id=g["id"])[0], 404)
    def test_tailscale_steps(self):
        real = tailscale.EXE, tailscale.run
        try:
            tailscale.EXE = ROOT / "none.exe"; self.assertEqual(json.loads(self.api("tailscale")[1]), {"step": "missing"})
            tailscale.EXE = Path(sys.executable); out = {}
            tailscale.run = lambda *a: json.dumps(out[a[0]]) if a[0] in out else "failed to connect"
            step = lambda: json.loads(self.api("tailscale")[1])
            self.assertEqual(step()["step"], "off")
            out["status"] = {"BackendState": "NeedsLogin"}; self.assertEqual(step()["step"], "signin")
            out["status"] = {"BackendState": "Stopped"}; self.assertEqual(step()["step"], "off")
            out["status"] = {"BackendState": "Running", "Self": {"DNSName": "pc.tail1.ts.net."}, "Peer": {"k": {"OS": "iOS"}}}; out["serve"] = {}
            self.assertEqual((step()["step"], step()["phone"]), ("link", True))
            out["serve"] = {"Web": {"pc.tail1.ts.net:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:9999"}}}}}; self.assertEqual(step()["step"], "link")
            out["serve"]["Web"]["pc.tail1.ts.net:443"]["Handlers"]["/"]["Proxy"] = "http://127.0.0.1:8737"; self.assertEqual(step()["step"], "ready")
            self.assertIn(b"<svg", self.api("qr", ts=1)[1])
            self.assertEqual(tailscale.LINK.search("visit:\n\thttps://login.tailscale.com/f/serve?node=abc\n")[0], "https://login.tailscale.com/f/serve?node=abc")
        finally: tailscale.EXE, tailscale.run = real
    def test_many_at_once(self):
        n = len(self.app.inbox()); ts = [threading.Thread(target=self.send, args=(b"\xff\xd8\xff" + bytes([i]) * 9999, "image/jpeg")) for i in range(12)]
        [t.start() for t in ts]; [t.join() for t in ts]; new = self.app.inbox()[:-n or None]
        self.assertEqual(len(new), 12); self.assertEqual(len({Path(x["path"]).read_bytes() for x in new}), 12)
    def test_phone_sends(self):
        def send(parts): b, h = self.form(parts); return self.req(self.rx, "POST", "/tok/send", b, h)
        self.assertEqual(self.req(self.rx, "GET", "/bad/")[0], 404); self.assertEqual(self.req(self.rx, "POST", "/bad/send", b"x")[0], 404); self.assertEqual(self.req(self.rx, "GET", "/tok/")[0], 200)
        n = len(self.app.inbox())
        self.assertEqual(send([("text", None, b"https://a.example/p?q=1"), ("file", "page.html", b"<html>")])[0], 200)
        send([("text", None, b"IMG_7"), ("file", "IMG_7.png", b"\x89PNGdata")]); send([("text", None, "caf\u00e9 note".encode()), ("file", "note.txt", b"cafe")])
        send([("file", "..\\..\\evil.pdf", b"1"), ("file", "b.pdf", b"2")])
        self.req(self.rx, "POST", "/tok/send", iter([b"4\r\nchun\r\n", b"3\r\nked\r\n0\r\n\r\n"]), {"Content-Type": "text/plain", "Transfer-Encoding": "chunked"})
        got = self.app.inbox()[:-n or None][::-1]
        self.assertEqual([g.get("text") or g["name"] for g in got], ["https://a.example/p?q=1", "IMG_7.png", "caf\u00e9 note", "evil.pdf", "b.pdf", "chunked"])
        self.assertEqual((common.DOWNLOADS / "IMG_7.png").read_bytes(), b"\x89PNGdata"); self.assertFalse((ROOT / "evil.pdf").exists())
    def test_simple_shortcut(self):
        pics = [(b"\xff\xd8\xff\xe0" + bytes(5000), "image/jpeg", ".jpg"), (b"\0\0\0\x18ftypheic" + bytes(99), "", ".heic"), (b"%PDF-1.7 x", "application/octet-stream", ".pdf"), (b"PK\x03\x04zz", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx")]
        for data, kind, ext in pics:
            self.assertEqual(self.req(self.rx, "POST", "/tok/send", data, {"Content-Type": kind})[0], 200); g = self.app.inbox()[0]
            self.assertEqual((g["kind"], Path(g["path"]).suffix, Path(g["path"]).read_bytes() == data), ("file", ext, True))
        for kind in ("text/plain", "application/x-www-form-urlencoded"):
            self.req(self.rx, "POST", "/tok/send", b"https://a.example/x", {"Content-Type": kind}); self.assertEqual(self.app.inbox()[0]["text"], "https://a.example/x")
        self.assertIn(b"nothing", self.req(self.rx, "POST", "/tok/send", b"")[1])
    def test_rich_text(self):
        rtf = (b"{\\rtf1\\ansi\\ansicpg1252\\cocoartf2822\n{\\fonttbl\\f0\\fnil Helvetica;}\n{\\colortbl;\\red255\\green0\\blue0;}\n{\\*\\expandedcolortbl;;}\n\\pard\\tx560\\pardirnatural\n\n"
               b"\\f0\\fs34 \\cf0 Caf\\'e9 \\{5\\} \\uc0\\u55357 \\u56395  ok\\\nline 2 {\\field{\\*\\fldinst{HYPERLINK \"https://a.example\"}}{\\fldrslt https://a.example/x}}\\uc1\\u8217?s}")
        want = "Caf\u00e9 {5} \U0001f44b ok\nline 2 https://a.example/x\u2019s"
        for data, kind in ((rtf, "text/rtf"), (b"rtfd\0\0\0\0\x03\0\0\0" + rtf + b"\0\x01TXT.rtf", "")):
            self.req(self.rx, "POST", "/tok/send", data, {"Content-Type": kind}); self.assertEqual(self.app.inbox()[0].get("text"), want)
    def test_link_with_preview(self):
        import plistlib; U = plistlib.UID
        def arc(orig, title="A page", base=None):
            o = ["$null", {"$class": U(9), "originalURL": U(2), "URL": U(4), "title": U(6), "image": U(7)}, {"NS.base": U(8) if base else U(0), "NS.relative": U(3)}, orig, {"NS.base": U(0), "NS.relative": U(5)}, "https://a.example/final", title, b"\x89PNG" * 99, {"NS.base": U(0), "NS.relative": U(10)}, {"$classname": "LPLinkMetadata"}, base or ""]
            return plistlib.dumps({"$version": 100000, "$archiver": "NSKeyedArchiver", "$top": {"root": U(1)}, "$objects": o}, fmt=plistlib.FMT_BINARY)
        clip.clear()
        for data, want in ((arc("https://a.example/x?q=1"), "https://a.example/x?q=1"), (arc("y/z", base="https://b.example/d/"), "https://b.example/d/y/z"), (arc("tel:123"), "https://a.example/final")):
            self.send(data); g = self.app.inbox()[0]; self.assertEqual((g["kind"], g["text"], g["title"], g["links"]), ("text", want, "A page", [want]))
        self.assertEqual(len(clip), 3)
        self.send(plistlib.dumps({"just": "settings"}, fmt=plistlib.FMT_BINARY)); self.assertEqual(self.app.inbox()[0]["kind"], "file")
    def test_local_only(self):
        t = [("::1", "::1"), ("::ffff:10.0.0.9", "::ffff:10.0.0.34"), ("fe80::1%5", "fe80::2"), ("2601:5:5:5::9", "2601:5:5:5::1")]; f = [("2601:5:5:6::9", "2601:5:5:5::1"), ("::ffff:8.8.8.8", "::ffff:10.0.0.34")]
        self.assertEqual([receiver.is_local(*x) for x in t + f], [True] * 4 + [False] * 2)
    def test_names(self): self.assertEqual([common.safe_name(x) for x in ("con.txt", "a:b?.pdf", "", "../x")], ["_con.txt", "a_b_.pdf", "file", "x"])
if __name__ == "__main__": unittest.main()
