"""Serves the window with made-up items for a minute, writing its address to a file."""
import io, os, sys, tempfile, time
from pathlib import Path
R = Path(tempfile.mkdtemp(prefix="iwish-demo-")); os.environ["IWISH_DATA"], os.environ["IWISH_DOWNLOADS"] = str(R / "d"), str(R / "dl")
import atexit, shutil; atexit.register(shutil.rmtree, R, True)
# IWISH_UI: another folder holding ui/, to try a changed page
sys.path.insert(0, str(Path(__file__).parent.parent))
import common, receiver, server
from PIL import Image
receiver.to_clipboard = lambda t: None
common.config()
if os.environ.get('IWISH_UI'): common.HERE = Path(os.environ['IWISH_UI'])
if "empty" not in sys.argv:
    pic = lambda c, f: (b := io.BytesIO(), Image.linear_gradient("L").resize((1200, 900)).convert("RGB").point([min(255, i * c[k] // 160) for k in range(3) for i in range(256)]).save(b, f), b.seek(0))[0]
    receiver.record(kind="text", text="Dinner is at 7:30, 118 Example St. Door code 0451"); receiver.save_stream(pic((90, 160, 200), "JPEG"), "iPhone 2026-12-30 003524.jpg")
    receiver.save_stream(io.BytesIO(b"%PDF" + bytes(240000)), "Lease agreement.pdf"); receiver.save_stream(pic((210, 140, 90), "HEIF"), "iPhone 2026-12-30 004753.heic")
    receiver.record(kind="text", text="Tickets are here: https://example.com/tickets/8841?ref=share"); receiver.save_stream(pic((120, 190, 120), "PNG"), "Screenshot.png")
    receiver.save_stream(io.BytesIO(bytes(3000000)), "Beach.mov"); receiver.record(kind="text", text="https://example.org/menu", title="Corner Cafe - Dinner menu")
if 'ready' in sys.argv: server.tailscale.status = lambda port: {'step': 'ready', 'host': 'pc.example.ts.net', 'phone': False}
_, url = server.start(server.App()); Path(sys.argv[1]).write_text(url); time.sleep(45)
