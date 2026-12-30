import asyncio, http.client, io, json, os, socket, struct, sys, tempfile, threading, time, unittest, urllib.parse, uuid
from http.server import ThreadingHTTPServer
from pathlib import Path
ROOT = Path(tempfile.mkdtemp(prefix="iwish-test-"))
os.environ["IWISH_DATA"], os.environ["IWISH_DOWNLOADS"] = str(ROOT / "data"), str(ROOT / "dl")
sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parent.parent)]
import fake, common, phone, receiver, server, win
from store import Store, WrongPassword, find_urls
from PIL import Image
PW = "corr\u00e9ct horse"

class StoreTest(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.dir = ROOT / "store"; fake.write(c.dir, PW); c.s = Store(c.dir, PW)
    def test_wrong_password(self):
        with self.assertRaises(WrongPassword): Store(self.dir, "nope")
    def test_agrees_with_independent_reader(self):
        from pyiosbackup import Backup
        b = Backup.from_path(self.dir, PW)
        for (d, p) in self.s.files: self.assertEqual(b.get_entry_by_domain_and_path(d, p).read_bytes(), self.s.read(d, p))
    def test_last_day(self):
        ms = self.s.messages(24)["messages"]
        self.assertEqual([m["id"] for m in ms], [5, 1, 2, 3, 4, 8])
        by = {m["id"]: m for m in ms}
        self.assertEqual(by[1]["from"], "Dana Reyes"); self.assertEqual(by[2]["chat"], "Lake trip"); self.assertEqual(by[2]["from"], "Sam")
        self.assertEqual(by[2]["links"], ["https://example.com/t?id=7&x=1"]); self.assertEqual(by[2]["files"], [])
        self.assertEqual(by[3]["text"], fake.LONG); self.assertTrue(by[5]["me"])
        self.assertAlmostEqual(by[1]["time"], time.time() - 3600, delta=60)
        self.assertEqual([f["available"] for f in by[8]["files"]], [True, False])
    def test_kinds_and_search(self):
        ids = lambda **k: [m["id"] for m in self.s.messages(**k)["messages"]]
        self.assertEqual(ids(hours=24, kind="links"), [2]); self.assertEqual(ids(hours=24, kind="files"), [1, 8])
        self.assertEqual(ids(hours=24, kind="photos"), [4, 8]); self.assertEqual(ids(q="100%"), [7]); self.assertEqual(ids(q="d_n"), [7])
        self.assertEqual(ids(q="lease.PDF"), [1]); self.assertEqual(ids(q="door CODE"), [3]); self.assertEqual(ids(q="lake"), [2, 4])
    def test_chats_merge_and_paging(self):
        cs = {c["name"]: c for c in self.s.list_chats(24)}
        self.assertEqual(cs["Dana Reyes"]["count"], 3); self.assertEqual(len(self.s.messages(24, cs["Dana Reyes"]["id"])["messages"]), 3)
        seen, before = [], None
        while True:
            r = self.s.messages(limit=2, before=before); seen += [m["id"] for m in r["messages"]]; before = r["next"]
            if not before: break
        self.assertEqual(seen, [5, 1, 2, 3, 4, 8, 7])
    def test_big_file(self):
        self.assertEqual(self.s.read("MediaDomain", "Library/SMS/Attachments/aa/05/G5/big.zip"), fake.BIG)
    def test_urls(self):
        self.assertEqual(find_urls("see (www.a.com/x), and HTTPS://b.co/y!"), ["www.a.com/x", "HTTPS://b.co/y"])

class FakePhone:
    """The phone's half of Apple's DeviceLink conversation."""
    def __init__(self, files, names, moves=True):
        self.script, self.buf, self.sent, self.names, self.files = [], b"", [], names, files
        frames = b""
        for p, data in files.items():
            for s in (names.get(p, "/var/" + p), "FAKE/Snapshot/" + p): frames += struct.pack(">I", len(s.encode())) + s.encode()
            for i in range(0, len(data), 1 << 20):
                c = data[i:i + (1 << 20)]; frames += struct.pack(">IB", len(c) + 1, 0xC) + c
            frames += struct.pack(">IB", 1, 0)
        self.plists = [["DLMessageCreateDirectory", f"FAKE/Snapshot/{p.rsplit('/', 1)[0]}"] for p in files if "/" in p] + [["DLMessageGetFreeDiskSpace"], ["DLMessageUploadFiles", [], 50.0],
            ["DLMessageMoveItems", {f"FAKE/Snapshot/{p}": f"FAKE/{p}" for p in files}, {}, 100.0], ["DLMessageProcessMessage", {"ErrorCode": 0}]]
        self.buf = frames + struct.pack(">I", 0)
    async def recv_plist(self): return self.plists.pop(0)
    async def send_plist(self, m): self.sent.append(m)
    async def recvall(self, n): d, self.buf = self.buf[:n], self.buf[n:]; assert len(d) == n; return d
    async def sendall(self, d): pass

def run_sync(files, names, root):
    p = FakePhone(files, names); root.mkdir(parents=True, exist_ok=True)
    f = lambda a, b: phone.Backup.should_preserve_backup_file(a, b, phone.keep)
    async def go():
        dl = phone.mb2.DeviceLink(p, root, preserve_file=f); await dl.dl_loop(); dl.cleanup_discarded_files()
    asyncio.run(go()); return p

class SyncTest(unittest.TestCase):
    def test_keeps_only_messages_then_updates(self):
        root = ROOT / "sync"; files, names = fake.backup(PW); run_sync(files, names, root); s = Store(root / "FAKE", PW)
        self.assertEqual(len(s.messages(24)["messages"]), 6)
        cam = next(p for p, n in names.items() if "DCIM" in n); f = root / "FAKE" / cam
        self.assertTrue(f.exists()); self.assertEqual(f.stat().st_size, 0)          # stand-in present, content not kept
        self.assertTrue(all((root / "FAKE" / p).exists() for p in files))
        files2, names2 = fake.backup(PW); run_sync(files2, names2, root)            # second sync over the first
        self.assertEqual(len(Store(root / "FAKE", PW).messages(24)["messages"]), 6); self.assertEqual(f.stat().st_size, 0)
    def test_library_uses_our_link(self):
        import inspect; self.assertIs(phone.mb2.DeviceLink, phone.PlaceholderLink)
        self.assertIn("DeviceLink(", inspect.getsource(phone.mb2.Mobilebackup2Service.device_link))
        self.assertIn("self._log_backup_notification(", inspect.getsource(phone.mb2.Mobilebackup2Service))
    def test_phases(self):
        class LD: pass
        calls = []
        class B:
            def __init__(s, l): pass
            async def __aenter__(s): return s
            async def __aexit__(s, *a): pass
            async def get_will_encrypt(s): return False
            async def change_password(s, r, old="", new=""): calls.append(("pw", new))
            async def backup(s, **k): calls.append(("backup", k["full"])); s.on_auth(True); k["progress_callback"](40)
        real, phone.Backup = phone.Backup, B
        try:
            pw = [""]; sy = phone.Syncer(ROOT / "p", lambda: pw[0], lambda v: pw.__setitem__(0, v), lambda: calls.append("done"))
            asyncio.run(sy._sync(LD(), None)); self.assertEqual((sy.state["phase"], sy.state["message"]), ("need_password", "new")); self.assertEqual(calls, [])
            asyncio.run(sy._sync(LD(), "abc")); self.assertEqual(calls, [("pw", "abc"), ("backup", False), "done"]); self.assertEqual(sy.state["phase"], "idle"); self.assertEqual(pw, ["abc"])
        finally: phone.Backup = real

class Net(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        common.config(); fake.write(common.BACKUPS / "FAKE", PW); c.app = server.App(); c.app.set_password(PW); c.app.syncer = phone.Syncer(common.BACKUPS, c.app.password, c.app.set_password, c.app.after_sync)
        c.app.load(); c.ui, _ = server.start(c.app)
        c.rx = receiver.Server(("::", 0), receiver.Handler); c.rx.token = "tok"; threading.Thread(target=c.rx.serve_forever, daemon=True).start()
    def req(self, srv, method, path, body=None, headers={}):
        h = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=20); h.request(method, path, body, headers); r = h.getresponse(); return r.status, r.read()
    def api(self, path, **q): s, b = self.req(self.ui, "GET", f"/{path}?" + urllib.parse.urlencode({"key": self.app.key, **q})); return s, b
    def act(self, name, **b): s, r = self.req(self.ui, "POST", "/" + name, json.dumps(b), {"X-Key": self.app.key}); return s, json.loads(r)
    def form(self, parts):
        b = uuid.uuid4().hex; out = b""
        for k, fn, data in parts: out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"'.encode() + (f'; filename="{fn}"'.encode() if fn else b"") + b"\r\n\r\n" + data + b"\r\n"
        return out + f"--{b}--\r\n".encode(), {"Content-Type": f"multipart/form-data; boundary={b}"}
    def test_ui_is_locked(self):
        self.assertEqual(self.req(self.ui, "GET", "/state")[0], 403); self.assertEqual(self.req(self.ui, "GET", "/state?key=" + self.app.key, headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.req(self.ui, "POST", "/copy", "{}", {"X-Key": "x"})[0], 403)
    def test_password_file_is_protected(self): self.assertNotIn(PW.encode(), (common.DATA / "password.bin").read_bytes()); self.assertEqual(self.app.password(), PW)
    def test_lists_and_images(self):
        self.assertTrue(json.loads(self.api("state")[1])["ready"]); self.assertEqual(len(json.loads(self.api("messages", hours=24)[1])["messages"]), 6)
        for ref in ("m2", "m3"): s, b = self.api("image", ref=ref); self.assertEqual(s, 200); self.assertEqual(Image.open(io.BytesIO(b)).size, (480, 360))
        self.assertEqual(self.api("image", ref="m999")[0], 404); self.assertIn(b"<svg", self.api("qr")[1])
    def test_download(self):
        self.assertEqual(self.act("save", ref="m1")[0], 200); self.assertEqual(self.act("save", ref="m1")[0], 200)
        self.assertEqual((common.DOWNLOADS / "Lease.pdf").read_bytes(), b"%PDF-1.4 lease"); self.assertTrue((common.DOWNLOADS / "Lease (2).pdf").exists())
        self.act("save", ref="m2", jpg=True); self.assertEqual(Image.open(common.DOWNLOADS / "IMG_1.jpg").format, "JPEG")
        self.assertIn("ZoneId=3", open(f"{common.DOWNLOADS / 'Lease.pdf'}:Zone.Identifier").read())
    def test_open_rejects_non_web(self): self.assertEqual(self.act("open", url="file:///C:/x.exe")[0], 500)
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
    def test_local_only(self):
        t = [("::1", "::1"), ("::ffff:10.0.0.9", "::ffff:10.0.0.34"), ("fe80::1%5", "fe80::2"), ("2601:5:5:5::9", "2601:5:5:5::1")]; f = [("2601:5:5:6::9", "2601:5:5:5::1"), ("::ffff:8.8.8.8", "::ffff:10.0.0.34")]
        self.assertEqual([receiver.is_local(*x) for x in t + f], [True] * 4 + [False] * 2)
    def test_names(self): self.assertEqual([common.safe_name(x) for x in ("con.txt", "a:b?.pdf", "", "../x")], ["_con.txt", "a_b_.pdf", "file", "x"])
if __name__ == "__main__": unittest.main()
