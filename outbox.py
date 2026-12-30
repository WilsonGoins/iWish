"""Things sent from this PC to the iPhone.

iWish has no iPhone app, so the phone collects items with a shortcut: it reads /outbox, downloads the files,
then opens the `done` address, which marks them delivered. A notification through ntfy.sh starts that shortcut.
The notification never says what was sent.
"""
import json
import logging
import secrets
import shutil
import time
import urllib.request
from pathlib import Path

import common

WAIT = 180  # seconds the phone has to start collecting
STALL = 180  # seconds without progress before a started transfer counts as failed
LEASE = 10  # seconds a second collection leaves a running one alone, so nothing is saved twice
ALERTS = "https://ntfy.sh/"
SHORTCUT = "iWish Get"
HELD, PREVIEWS = common.DATA / "outbox", common.DATA / "previews"
log = logging.getLogger("iwish")


def from_pc(item):
    return item.get("from") == "pc"


def state_of(item, now=None):
    """waiting, sending, delivered or failed. Failing is worked out from the time, so nothing has to run to record it."""
    state = item.get("state", "")
    if state in ("waiting", "sending") and (now or time.time()) > deadline(item):
        return "failed"
    return state


def deadline(item):
    return item.get("touched", 0) + (WAIT if item.get("state") == "waiting" else STALL)


def held(item):
    return HELD / item["id"] / item["name"]


# ---- sending -------------------------------------------------------------
def preview(item):
    """A small picture for the list, which outlives both the copy and the original."""
    try:
        import pillow_heif
        from PIL import Image, ImageOps
        pillow_heif.register_heif_opener()
        with Image.open(held(item)) as img:
            img = ImageOps.exif_transpose(img)
            img.thumbnail((960, 960))
            PREVIEWS.mkdir(parents=True, exist_ok=True)
            img.convert("RGBA" if "A" in img.getbands() else "RGB").save(PREVIEWS / (item["id"] + ".webp"), "WEBP", quality=82)
    except Exception:  # not a picture Pillow can read; the list shows only its name
        log.info("no preview for an item")


def hold(item, source):
    """Copy the file, so that it can still be collected if the original is moved."""
    held(item).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, held(item))


def send(text="", files=()):
    """files: (path to read, path of the original or None). Returns the new ids and whether the phone was alerted."""
    now, items = time.time(), []
    base = {"from": "pc", "state": "waiting"}
    try:
        for source, original in files:
            source = Path(source)
            item = {**base, "id": secrets.token_hex(6), "kind": "file", "name": common.safe_name(source.name),
                    "path": str(original or ""), "size": source.stat().st_size}
            items.append(item)
            hold(item, source)
            if common.kind_of(item["name"]) == "photo":
                preview(item)
    except OSError:
        forget(items)
        raise
    if text.strip():
        items.append({**base, "id": secrets.token_hex(6), "kind": "text", "text": text})
    if not items:
        raise ValueError("There's nothing to send")
    now = time.time()
    common.add_items([{**i, "time": now, "touched": now} for i in items])
    return [i["id"] for i in items], alert(len(items))


def resend(ids):
    def change(items):
        chosen = [i for i in items if i["id"] in ids and from_pc(i) and state_of(i) == "failed"]
        for i in chosen:
            if i["kind"] == "file" and not held(i).exists():
                if not i["path"] or not Path(i["path"]).exists():
                    raise FileNotFoundError(i["name"])
                hold(i, i["path"])
            i.update(state="waiting", touched=time.time(), sent=False)
        return len(chosen)
    count = common.change_items(change)
    return alert(count) if count else True


def alert(count):
    """Tell the phone that something is waiting, not what it is."""
    body = {"topic": common.config()["topic"], "title": "iWish", "message": f"{count} item{'s' * (count != 1)} waiting",
            "priority": 4, "click": "shortcuts://run-shortcut?name=" + SHORTCUT.replace(" ", "%20")}
    try:
        request = urllib.request.Request(ALERTS, json.dumps(body).encode(), {"Content-Type": "application/json", "User-Agent": "iWish"})
        urllib.request.urlopen(request, timeout=8).close()
        return True
    except OSError as e:
        log.warning("could not alert the phone: %s", type(e).__name__)
        return False


# ---- collecting ----------------------------------------------------------
def collect():
    """Hand over everything that's waiting. Returns (batch id, items, whether another collection is still running)."""
    batch, now, taken, busy = secrets.token_hex(6), time.time(), [], []

    def change(items):
        for i in items:
            if not from_pc(i) or state_of(i, now) not in ("waiting", "sending"):
                continue
            if i["state"] == "sending" and now - i["touched"] < LEASE:
                busy.append(i)
                continue
            i.update(state="sending", touched=now, batch=batch, sent=False)
            taken.append(dict(i))
        return taken
    common.change_items(change)
    return batch, taken, bool(busy)


def find(item_id):
    return next((i for i in common.load_items() if i["id"] == item_id and from_pc(i) and i["kind"] == "file"), None)


def touch(item_id, **more):
    def change(items):
        for i in items:
            if i["id"] == item_id:
                i.update(touched=time.time(), **more)
                return True
    common.change_items(change)


def finish(batch):
    """The phone has saved this batch. Returns a summary for it to show, without any of the content."""
    good, bad = [], []

    def change(items):
        for i in items:
            if i.get("batch") == batch and i.get("state") == "sending":
                ok = i["kind"] == "text" or i.get("sent")
                (good if ok else bad).append(dict(i))
                i.update(state="delivered" if ok else "failed")
        return good or bad
    common.change_items(change)
    for i in good:
        shutil.rmtree(HELD / i["id"], ignore_errors=True)
    kinds = ["text" if i["kind"] == "text" else common.kind_of(i["name"]) for i in good]
    parts = ["Text copied"] if "text" in kinds else []
    for kind in ("photo", "video", "file"):
        if n := kinds.count(kind):
            parts.append(f"{n} {kind}{'s' * (n != 1)} saved")
    if bad:
        parts.append(f"{len(bad)} didn't arrive")
    return ", ".join(parts) or "Nothing new from your PC"


# ---- tidying -------------------------------------------------------------
def forget(items):
    for i in items:
        shutil.rmtree(HELD / i["id"], ignore_errors=True)
        (PREVIEWS / (i["id"] + ".webp")).unlink(missing_ok=True)


def tidy():
    """Remove copies that no undelivered item needs, such as files added to the Send box but never sent."""
    keep = {i["id"] for i in common.load_items() if from_pc(i) and i.get("state") != "delivered"}
    for folder in HELD.iterdir() if HELD.exists() else []:
        if folder.name not in keep and folder.stat().st_mtime < time.time() - 86400:
            shutil.rmtree(folder, ignore_errors=True)
