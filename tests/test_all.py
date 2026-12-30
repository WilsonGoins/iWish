import http.client, io, json, os, sys, tempfile, threading, time, unittest, urllib.parse, uuid
from pathlib import Path
ROOT = Path(tempfile.mkdtemp(prefix="iwish-test-"))
os.environ["IWISH_DATA"], os.environ["IWISH_DOWNLOADS"] = str(ROOT / "data"), str(ROOT / "dl")
sys.path.insert(0, str(Path(__file__).parent.parent))
import atexit, shutil; atexit.register(shutil.rmtree, ROOT, True)
import common, outbox, receiver, server, tailscale, win
from PIL import Image
clip = []; receiver.to_clipboard = clip.append  # never touch the user's clipboard here
alerts = []; outbox.alert = lambda n: alerts.append(n) or ""  # or their phone

class Net(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        common.config(); c.app = server.App(); c.ui, _ = server.start(c.app)
        c.rx = receiver.Server(("127.0.0.1", 0), receiver.Handler); c.rx.token = "tok"; threading.Thread(target=c.rx.serve_forever, daemon=True).start()
    def req(self, srv, method, path, body=None, headers={}):
        h = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=20); h.request(method, path, body, headers); r = h.getresponse(); return r.status, r.read()
    def api(self, path, **q): return self.req(self.ui, "GET", f"/{path}?" + urllib.parse.urlencode({"key": self.app.key, **q}))
    def act(self, name, **b): s, r = self.req(self.ui, "POST", "/" + name, json.dumps(b), {"X-Key": self.app.key}); return s, json.loads(r)
    def send(self, data, kind=""): return self.req(self.rx, "POST", "/tok/send", data, {"Content-Type": kind})
    def test_ui_is_locked(self):
        self.assertEqual(self.req(self.ui, "GET", "/state")[0], 403); self.assertEqual(self.req(self.ui, "GET", "/state?key=" + self.app.key, headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.req(self.ui, "POST", "/copy", "{}", {"X-Key": "x"})[0], 403); self.assertEqual(self.api("state")[0], 200)
        self.assertEqual(self.act("open", url="file:///C:/x.exe")[0], 500)
    def test_text_goes_to_clipboard_files_do_not(self):
        clip.clear(); self.send(b"see https://a.example/x.", "text/plain"); g = self.app.inbox()[0]
        self.assertEqual(clip, ["see https://a.example/x."]); self.assertTrue(g["copied"]); self.assertEqual(g["links"], ["https://a.example/x"])
        self.send(b"%PDF-1", "application/pdf"); self.assertEqual(len(clip), 1)
        def busy(t): raise OSError
        receiver.to_clipboard = busy
        try: self.send(b"still listed", "text/plain")
        finally: receiver.to_clipboard = clip.append
        self.assertEqual((self.app.inbox()[0]["text"], self.app.inbox()[0]["copied"]), ("still listed", False))
    def test_links_open_in_chrome(self):
        opened = []; real, win.open_web = win.open_web, opened.append
        try: self.assertEqual(self.act("open", url="www.a.example/x")[0], 200); self.act("open", url="https://b.example"); self.act("open", url="javascript:alert(1)")
        finally: win.open_web = real
        self.assertEqual(opened, ["https://www.a.example/x", "https://b.example", "https://javascript:alert(1)"])  # never anything but a web address
    def test_opening_files(self):
        opened, shown = [], []; real, win.open_path, win.reveal = (win.open_path, win.reveal), opened.append, shown.append
        try:
            for name in ("a.pdf", "setup.exe"): self.req(self.rx, "POST", "/tok/send", b"x", {"X-Name": name}); self.assertEqual(self.act("open", id=self.app.inbox()[0]["id"])[0], 200)
        finally: win.open_path, win.reveal = real
        self.assertEqual(([p.name for p in opened], [p.name for p in shown]), (["a.pdf"], ["setup.exe"]))  # programs are never run
    def test_photo_views(self):
        b = io.BytesIO(); Image.new("RGB", (1200, 900), "teal").save(b, "HEIF"); self.send(b.getvalue(), "image/heic"); g = self.app.inbox()[0]
        self.assertEqual((g["type"], Path(g["path"]).suffix), ("photo", ".heic"))
        s, d = self.api("image", id=g["id"]); self.assertEqual(s, 200); self.assertEqual(Image.open(io.BytesIO(d)).size, (480, 360))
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
            self.assertIn(b"<svg", self.api("qr")[1])
            self.assertEqual(tailscale.LINK.search("visit:\n\thttps://login.tailscale.com/f/serve?node=abc\n")[0], "https://login.tailscale.com/f/serve?node=abc")
        finally: tailscale.EXE, tailscale.run = real
    def test_phone_page(self):
        self.assertEqual(self.req(self.rx, "GET", "/bad/")[0], 404); self.assertEqual(self.req(self.rx, "POST", "/bad/send", b"x")[0], 404); self.assertEqual(self.req(self.rx, "GET", "/tok/")[0], 200)
        for name, want in (("caf\u00e9 notes.txt", "caf\u00e9 notes.txt"), ("..\\..\\evil.pdf", "evil.pdf")):
            self.req(self.rx, "POST", "/tok/send", b"hello", {"X-Name": urllib.parse.quote(name)}); g = self.app.inbox()[0]
            self.assertEqual((g["kind"], g["name"], Path(g["path"]).parent), ("file", want, common.DOWNLOADS))
        self.req(self.rx, "POST", "/tok/send", iter([b"4\r\nchun\r\n", b"3\r\nked\r\n0\r\n\r\n"]), {"Content-Type": "text/plain", "Transfer-Encoding": "chunked"}); self.assertEqual(self.app.inbox()[0]["text"], "chunked")
    def test_only_this_pc_can_connect(self):
        import inspect; self.assertIn('"127.0.0.1", c["port"]', inspect.getsource(receiver.serve))
    def test_delete(self):
        binned = []; real, win.recycle = win.recycle, binned.append
        try:
            self.send(b"door code", "text/plain"); t = self.app.inbox()[0]; self.assertEqual(self.act("delete", ids=[t["id"]])[0], 200)
            self.assertNotIn("door code", common.INBOX.read_text("utf-8"))
            self.send(b"%PDF-a"); a = self.app.inbox()[0]; self.act("delete", ids=[a["id"]]); self.assertEqual(binned, []); self.assertTrue(Path(a["path"]).exists())
            self.send(b"%PDF-b"); b = self.app.inbox()[0]; common.add_item({"kind": "file", "name": "x", "path": sys.executable, "size": 1}); x = self.app.inbox()[0]
            self.act("delete", ids=[b["id"], x["id"]], files=True); self.assertEqual(binned, [Path(b["path"])])  # never a file outside iWish's folder
            self.assertFalse({a["id"], b["id"], x["id"]} & {i["id"] for i in self.app.inbox()})
        finally: win.recycle = real
    def test_recycle_bin(self):
        f = ROOT / "iwish test caf\u00e9.txt"; f.write_text("x"); win.recycle(f); self.assertFalse(f.exists())
    def test_delete_while_receiving(self):
        for i in range(10): common.add_item({"kind": "text", "text": f"old{i}"})
        old = [i["id"] for i in self.app.inbox() if i.get("text", "").startswith("old")]
        ts = [threading.Thread(target=common.add_item, args=({"kind": "text", "text": f"new{i}"},)) for i in range(15)] + [threading.Thread(target=common.remove_items, args=([o],)) for o in old]
        [t.start() for t in ts]; [t.join() for t in ts]; left = [i.get("text", "") for i in self.app.inbox()]
        self.assertEqual((sum(x.startswith("old") for x in left), sum(x.startswith("new") for x in left)), (0, 15))
    def test_old_items_get_ids(self):
        with open(common.INBOX, "a") as f: f.write('{"kind": "text", "text": "legacy", "time": 1}\n')
        a = next(i for i in self.app.inbox() if i.get("text") == "legacy"); self.assertEqual(a["from"], "iphone"); self.assertEqual(a["id"], next(i for i in self.app.inbox() if i.get("text") == "legacy")["id"])
    def test_many_at_once(self):
        n = len(self.app.inbox()); ts = [threading.Thread(target=self.send, args=(b"\xff\xd8\xff" + bytes([i]) * 9999, "image/jpeg")) for i in range(12)]
        [t.start() for t in ts]; [t.join() for t in ts]; new = self.app.inbox()[:-n or None]
        self.assertEqual(len(new), 12); self.assertEqual(len({Path(x["path"]).read_bytes() for x in new}), 12)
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
    def collect(self): return json.loads(self.req(self.rx, "GET", "/tok/outbox")[1])
    def fetch(self, url): u = urllib.parse.urlsplit(url); return self.req(self.rx, "GET", u.path)
    def item(self, i): return next(x for x in self.app.inbox() if x["id"] == i)
    def newest(self, n=1): return [x["id"] for x in self.app.inbox()[:n]]
    def age(self, ids, seconds): common.change_items(lambda items: [i.update(touched=i["touched"] - seconds) for i in items if i["id"] in ids])
    def test_send_everything(self):
        d = ROOT / "mine"; d.mkdir(exist_ok=True); pic, doc = d / "caf\u00e9 pic.png", d / "a b#1.pdf"; Image.new("RGB", (1200, 900), "teal").save(pic); doc.write_bytes(b"%PDF" + bytes(3 << 20))
        self.app.add_files([pic, doc, doc]); self.assertIn("Folders", self.app.add_files([d])); draft = json.loads(self.req(self.ui, "POST", "/draft", "{}", {"X-Key": self.app.key})[1])["files"]
        self.assertEqual([f["name"] for f in draft], [pic.name, doc.name]); self.assertEqual(self.api("image", id=draft[0]["id"])[0], 200)
        alerts.clear(); self.assertEqual(self.act("send", text="hi \U0001f44b", files=[f["id"] for f in draft])[0], 200); self.assertEqual(alerts, [3]); ids = self.newest(3); self.assertEqual(self.app.drafted(), [])
        self.assertEqual({self.item(i)["state"] for i in ids}, {"waiting"}); self.assertEqual({self.item(i)["from"] for i in ids}, {"pc"})
        pic_id = next(i for i in ids if self.item(i).get("name") == pic.name); pic_bytes = pic.read_bytes(); pic.unlink()  # moved before the phone collects it
        c = self.collect(); self.assertEqual((c["text"], len(c["photos"]), len(c["files"])), ("hi \U0001f44b", 1, 1)); self.assertEqual(self.item(ids[0])["state"], "sending")
        again = self.collect(); self.assertEqual((again["photos"], again["files"], "text" in again), ([], [], False)); self.assertEqual(self.fetch(again["done"])[1], b"Still arriving")
        self.assertEqual(self.fetch(c["photos"][0])[1], pic_bytes); self.assertEqual(self.fetch(c["files"][0])[1], doc.read_bytes())
        self.assertEqual(self.fetch(c["done"])[1].decode(), "Text copied, 1 photo saved, 1 file saved"); self.assertEqual({self.item(i)["state"] for i in ids}, {"delivered"})
        self.assertFalse(any((outbox.HELD / i).exists() for i in ids)); self.assertEqual(self.fetch(c["files"][0])[0], 404)
        p = self.item(pic_id); self.assertEqual((p["available"], p["preview"]), (False, True)); self.assertEqual(self.api("image", id=pic_id)[0], 200); self.assertEqual(self.act("copy", id=pic_id)[0], 404)
        self.assertEqual(self.fetch(self.collect()["done"])[1], b"Nothing new from your PC"); self.act("delete", ids=ids, files=True); self.assertTrue(doc.exists()); self.assertFalse((outbox.PREVIEWS / f"{pic_id}.webp").exists())
    def test_not_collected(self):
        before = json.loads(self.api("state")[1])["inbox"]; self.act("send", text="late"); i, = self.newest(); self.assertNotEqual(before, json.loads(self.api("state")[1])["inbox"]); self.age([i], outbox.WAIT + 1)
        self.assertEqual(self.item(i)["state"], "failed"); self.assertNotIn("text", self.collect()); self.act("resend", ids=[i]); self.assertEqual(self.item(i)["state"], "waiting")
        c = self.collect(); self.age([i], 30); c = self.collect(); self.assertEqual(c["text"], "late")  # a run that died is picked up by the next one
        self.age([i], outbox.STALL + 1); self.assertEqual(self.item(i)["state"], "failed"); self.fetch(c["done"]); self.assertEqual(self.item(i)["state"], "delivered")
    def test_incomplete_download_is_not_delivered(self):
        f = ROOT / "x.zip"; f.write_bytes(b"PK"); (i,), _ = outbox.send(files=[(f, f)]); c = self.collect(); self.assertEqual(self.fetch(c["done"])[1], b"1 didn't arrive"); self.assertEqual(self.item(i)["state"], "failed")
        self.act("resend", ids=[i]); self.act("delete", ids=[i]); self.assertEqual(self.collect()["files"], []); self.assertFalse((outbox.HELD / i).exists())
    def test_expiry_reaches_the_window(self):
        self.act("send", text="tick"); i, = self.newest(); self.app.inbox(); a = self.app.state()["inbox"]; self.app.expires = time.time() - 1; self.assertNotEqual(a, self.app.state()["inbox"]); common.remove_items([i])
    def test_pasted_picture(self):
        b = io.BytesIO(); Image.new("RGB", (50, 40), "red").save(b, "PNG"); self.assertEqual(self.req(self.ui, "POST", "/upload", b.getvalue(), {"X-Key": "no"})[0], 403)
        s, r = self.req(self.ui, "POST", "/upload", b.getvalue(), {"X-Key": self.app.key, "X-Name": "..%5CShot.png"}); f, = json.loads(r)["files"]; self.assertEqual(f["name"], "Shot.png")
        self.act("send", files=[f["id"]]); self.assertFalse((outbox.HELD / f["id"]).exists()); c = self.collect(); self.assertEqual(self.fetch(c["photos"][0])[1], b.getvalue()); self.fetch(c["done"])
    def test_phone_log_has_no_content(self):
        f = ROOT / "secret plan.txt"; f.write_text("s")
        with self.assertLogs("iwish.phone") as logs: outbox.send("door code", [(f, f)]); c = self.collect(); self.fetch(c["files"][0]); self.fetch(c["done"])
        out = "\n".join(logs.output); self.assertEqual(len(logs.output), 4); self.assertIn("given file, text", out); self.assertIn("1 file saved", out)
        for private in ("secret", "door", "tok"): self.assertNotIn(private, out)
    def test_alert_limit(self):
        (common.DATA / "alerts.json").unlink(missing_ok=True); t = 1e9; ok = lambda s: outbox.allowance(t + s) == 0
        self.assertEqual([ok(i) for i in range(6)], [True] * 5 + [False]); self.assertTrue(ok(66))  # five at once, then one a minute
        self.assertEqual([ok(130 + 61 * i) for i in range(7)], [True] * 5 + [False] * 2)  # ten in all, then one every six minutes
        self.assertTrue(0 < outbox.allowance(t + 500) <= 360); self.assertTrue(ok(9999)); (common.DATA / "alerts.json").unlink()
    def test_outbox_is_private(self):
        f = ROOT / "s.txt"; f.write_text("s"); (i,), _ = outbox.send(files=[(f, f)])
        for path in ("/bad/outbox", f"/bad/get/{i}/s.txt", "/bad/done/x"): self.assertEqual(self.req(self.rx, "GET", path)[0], 404)
        self.assertEqual(self.req(self.rx, "GET", f"/tok/get/{i}/s.txt")[0], 404); common.remove_items([i])  # only what a collection has handed out
        self.send(b"%PDF-z"); got = self.app.inbox()[0]["id"]; self.assertEqual(self.req(self.rx, "GET", f"/tok/get/{got}/x")[0], 404); self.assertIn(common.config()["topic"].encode(), self.req(self.rx, "GET", "/tok/")[1])
    def test_alert_says_nothing_private(self):
        import inspect; seen = []; code = {}; exec(inspect.getsource(outbox).split("# ---- collecting")[0], code)
        class R:
            def close(self): pass
        code["urllib"].request, real = type("U", (), {"Request": staticmethod(lambda *a: a), "urlopen": staticmethod(lambda r, timeout: seen.append(json.loads(r[1])) or R())}), code["urllib"].request
        try: self.assertEqual(code["alert"](1), "")
        finally: urllib.request = real
        self.assertEqual({k: v for k, v in seen[0].items() if k != "topic"}, {"title": "iWish", "message": "1 item waiting", "priority": 4, "click": "shortcuts://run-shortcut?name=iWish%20Get"}); self.assertNotIn(common.config()["token"], json.dumps(seen))
    def test_names(self): self.assertEqual([common.safe_name(x) for x in ("con.txt", "a:b?.pdf", "", "../x")], ["_con.txt", "a_b_.pdf", "file", "x"])
if __name__ == "__main__": unittest.main()
