"""Serves the window with made-up data for a minute, writing its address to a file."""
import os, sys, tempfile, time
from pathlib import Path
R = Path(tempfile.mkdtemp(prefix="iwish-demo-")); os.environ["IWISH_DATA"], os.environ["IWISH_DOWNLOADS"] = str(R / "d"), str(R / "dl")
sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parent.parent)]
import fake, common, server, phone, receiver
c = common.config(); app = server.App(); app.syncer = phone.Syncer(common.BACKUPS, app.password, app.set_password, app.after_sync)
if "empty" not in sys.argv:
    fake.write(common.BACKUPS / "FAKE", "pw"); app.set_password("pw"); app.load()
    receiver.record(kind="text", text="https://example.com/menu"); receiver.save_stream(__import__("io").BytesIO(fake.picture("PNG", "#444", "Hi")), "Photo.png")
_, url = server.start(app); Path(sys.argv[1]).write_text(url); time.sleep(50)
