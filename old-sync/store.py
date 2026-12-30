"""Reads Messages out of an (encrypted) iPhone backup, entirely in memory."""
import datetime as dt
import plistlib
import re
import sqlite3
import struct
import threading
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.keywrap import InvalidUnwrap, aes_key_unwrap
from pyiosbackup.keybag import Keybag
from pyiosbackup.manifest_plist import ManifestPlist

APPLE_EPOCH = 978307200
URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"'\ufffc]+", re.I)
PHOTO_EXT = {".jpg", ".jpeg", ".png", ".gif", ".heic", ".heif", ".webp", ".tif", ".tiff", ".bmp"}
VIDEO_EXT = {".mov", ".mp4", ".m4v", ".3gp"}


class WrongPassword(Exception):
    pass


def find_urls(text):
    return [u.rstrip(".,;:!?)]}'\"") for u in URL_RE.findall(text or "")]


def decode_attributed_body(blob):
    """Pull the plain string out of an NSAttributedString typedstream."""
    if not blob:
        return ""
    i = blob.find(b"NSString")
    if i < 0:
        return ""
    i = blob.find(b"+", i + 8)
    if i < 0 or i + 2 > len(blob):
        return ""
    n, i = blob[i + 1], i + 2
    if n == 0x81:
        n, i = struct.unpack_from("<H", blob, i)[0], i + 2
    elif n == 0x82:
        n, i = struct.unpack_from("<I", blob, i)[0], i + 4
    return blob[i:i + n].decode("utf-8", "replace")


def body(text, attributed):
    t = text or decode_attributed_body(attributed)
    return t.replace("\ufffc", "").strip()


def contact_key(value):
    value = (value or "").strip().lower()
    if "@" in value:
        return value
    digits = re.sub(r"\D", "", value)
    return digits[-10:] if len(digits) >= 7 else value


def kind_of(name, mime=""):
    ext, mime = Path(name or "").suffix.lower(), mime or ""
    if ext in PHOTO_EXT or mime.startswith("image/"):
        return "photo"
    if ext in VIDEO_EXT or mime.startswith("video/"):
        return "video"
    return "file"


def memory_db(data):
    # A database saved in WAL mode can't be opened from memory; mark it as rollback-journal.
    if data[18:20] == b"\x02\x02":
        data = data[:18] + b"\x01\x01" + data[20:]
    db = sqlite3.connect(":memory:", check_same_thread=False)
    db.deserialize(data)
    db.row_factory = sqlite3.Row
    return db


class Store:
    def __init__(self, backup_dir, password):
        self.dir = Path(backup_dir)
        self.lock = threading.RLock()
        manifest = ManifestPlist.from_path(self.dir / "Manifest.plist")
        self.encrypted = manifest.is_encrypted
        self.keybag = None
        if self.encrypted:
            try:
                self.keybag = Keybag.from_manifest(manifest, password or "")
            except InvalidUnwrap:
                raise WrongPassword("That backup password doesn't match this backup.")
        raw = (self.dir / "Manifest.db").read_bytes()
        if self.encrypted:
            raw = self.keybag.decrypt(raw, manifest.manifest_key)
        mdb = memory_db(raw)
        del raw
        self.files = {}
        for r in mdb.execute(
            "SELECT fileID, domain, relativePath, file FROM Files WHERE flags=1 AND ("
            "relativePath LIKE 'Library/SMS/%' OR relativePath LIKE 'Library/AddressBook/%')"):
            self.files[(r["domain"], r["relativePath"])] = (r["fileID"], r["file"])
        mdb.close()
        self.db = memory_db(self.read("HomeDomain", "Library/SMS/sms.db"))
        self.db.create_function("body", 2, body, deterministic=True)
        self.db.create_function("has_url", 1, lambda t: 1 if URL_RE.search(t or "") else 0)
        self.db.execute("CREATE INDEX IF NOT EXISTS iwish_date ON message(date)")
        self.names = self._load_contacts()
        self.chats = self._load_chats()
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(message)")}
        att = {r[1] for r in self.db.execute("PRAGMA table_info(attachment)")}
        # Reactions ("Loved an image") are stored as messages; leave them out.
        self.base = ("COALESCE(m.associated_message_type,0) NOT BETWEEN 2000 AND 3999"
                     if "associated_message_type" in cols else "1")
        self.att_ok = ("COALESCE(a.hide_attachment,0)=0 AND " if "hide_attachment" in att else "") + \
            "COALESCE(a.filename,'')<>'' AND a.filename NOT LIKE '%.pluginPayloadAttachment'"

    # ---- files -------------------------------------------------------------
    def _meta(self, domain, path):
        file_id, blob = self.files[(domain, path)]
        objects = plistlib.loads(blob)
        objs = objects["$objects"]
        root = objs[objects["$top"]["root"].data]
        key = None
        if "EncryptionKey" in root:
            key = objs[root["EncryptionKey"].data]["NS.data"]
        return self.dir / file_id[:2] / file_id, root["Size"], key

    def available(self, domain, path):
        if (domain, path) not in self.files:
            return False
        file_id = self.files[(domain, path)][0]
        try:
            return (self.dir / file_id[:2] / file_id).stat().st_size > 0
        except OSError:
            return False

    def chunks(self, domain, path, block=4 << 20):
        real, size, key = self._meta(domain, path)
        dec = None
        if key:
            aes = aes_key_unwrap(self.keybag.get_key(struct.unpack("<I", key[:4])[0]), key[4:])
            dec = Cipher(algorithms.AES(aes), modes.CBC(b"\0" * 16)).decryptor()
        held = b""  # keep the last block back, so its padding can be removed
        with open(real, "rb") as f:
            while chunk := f.read(block):
                if not dec:
                    yield chunk
                    continue
                if held:
                    yield held
                held = dec.update(chunk)
        if held:
            pad = held[-1]
            good = 1 <= pad <= 16 and held.endswith(bytes([pad]) * pad)
            yield held[:-pad] if good else held

    def read(self, domain, path):
        return b"".join(self.chunks(domain, path))

    # ---- people and chats --------------------------------------------------
    def _load_contacts(self):
        path = ("HomeDomain", "Library/AddressBook/AddressBook.sqlitedb")
        names = {}
        if not self.available(*path):
            return names
        try:
            db = memory_db(self.read(*path))
            for r in db.execute("SELECT p.First f, p.Last l, p.Organization o, v.value v FROM ABPerson p "
                                "JOIN ABMultiValue v ON v.record_id=p.ROWID WHERE v.property IN (3,4)"):
                name = " ".join(x for x in (r["f"], r["l"]) if x) or r["o"]
                if name and r["v"]:
                    names[contact_key(r["v"])] = name
            db.close()
        except sqlite3.Error:
            pass  # names are a nicety; numbers still show
        return names

    def name(self, handle):
        return self.names.get(contact_key(handle), handle or "Unknown")

    def _load_chats(self):
        people = {}
        for r in self.db.execute("SELECT j.chat_id c, h.id h FROM chat_handle_join j JOIN handle h ON h.ROWID=j.handle_id"):
            people.setdefault(r["c"], []).append(self.name(r["h"]))
        out = {}
        for r in self.db.execute("SELECT ROWID id, display_name d, chat_identifier i FROM chat"):
            who = list(dict.fromkeys(people.get(r["id"], [])))
            out[r["id"]] = r["d"] or ", ".join(who) or self.name(r["i"])
        return out

    # ---- queries -----------------------------------------------------------
    def _where(self, hours=0, chat=None, kind="all", q=""):
        where, args = [self.base], []
        if hours:
            since = dt.datetime.now(dt.timezone.utc).timestamp() - hours * 3600 - APPLE_EPOCH
            where.append("m.date>=?")
            args.append(int(since * 1e9))
        if chat:
            # iMessage and SMS threads with the same person are separate rows; treat them as one.
            same = [i for i, n in self.chats.items() if n == self.chats.get(chat)] or [chat]
            where.append(f"j.chat_id IN ({','.join('?' * len(same))})")
            args += same
        exists = ("EXISTS(SELECT 1 FROM message_attachment_join x JOIN attachment a ON a.ROWID=x.attachment_id "
                  f"WHERE x.message_id=m.ROWID AND {self.att_ok}")
        if kind == "links":
            where.append("has_url(body(m.text,m.attributedBody))")
        elif kind in ("photos", "files"):
            media = "(a.mime_type LIKE 'image/%' OR a.mime_type LIKE 'video/%')"
            media = f"COALESCE({media},0)"
            where.append(f"{exists} AND {media if kind == 'photos' else 'NOT ' + media})")
        if q:
            like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            hits = [i for i, n in self.chats.items() if q.lower() in n.lower()]
            in_chats = f" OR j.chat_id IN ({','.join('?' * len(hits))})" if hits else ""
            where.append(f"(body(m.text,m.attributedBody) LIKE ? ESCAPE '\\' OR {exists} AND "
                         f"a.transfer_name LIKE ? ESCAPE '\\'){in_chats})")
            args += [like, like, *hits]
        return " AND ".join(where), args

    def list_chats(self, hours=0, kind="all", q=""):
        where, args = self._where(hours, None, kind, q)
        merged = {}
        with self.lock:
            rows = self.db.execute(
                "SELECT j.chat_id c, COUNT(*) n, MAX(m.date) d FROM message m "
                f"JOIN chat_message_join j ON j.message_id=m.ROWID WHERE {where} GROUP BY j.chat_id ORDER BY d DESC", args)
            for r in rows:
                name = self.chats.get(r["c"], "Unknown")
                if name in merged:
                    merged[name]["count"] += r["n"]
                else:
                    merged[name] = {"id": r["c"], "name": name, "count": r["n"], "time": unix(r["d"])}
        return list(merged.values())

    def messages(self, hours=0, chat=None, kind="all", q="", limit=100, before=None):
        where, args = self._where(hours, chat, kind, q)
        if before:
            t, _, rowid = str(before).partition("-")
            where += " AND (m.date<? OR (m.date=? AND m.ROWID<?))"
            args += [int(t), int(t), int(rowid)]
        with self.lock:
            rows = self.db.execute(
                "SELECT m.ROWID id, body(m.text,m.attributedBody) t, m.date d, m.is_from_me me, h.id h, j.chat_id c "
                "FROM message m LEFT JOIN chat_message_join j ON j.message_id=m.ROWID "
                f"LEFT JOIN handle h ON h.ROWID=m.handle_id WHERE {where} "
                "GROUP BY m.ROWID ORDER BY m.date DESC, m.ROWID DESC LIMIT ?", [*args, limit + 1]).fetchall()
            out = []
            for r in rows[:limit]:
                atts = [self._att(a) for a in self.db.execute(
                    "SELECT a.ROWID id, a.filename f, a.transfer_name n, a.mime_type m, a.total_bytes b "
                    "FROM message_attachment_join x JOIN attachment a ON a.ROWID=x.attachment_id "
                    f"WHERE x.message_id=? AND {self.att_ok}", (r["id"],))]
                if not r["t"] and not atts:
                    continue
                out.append({"id": r["id"], "text": r["t"], "time": unix(r["d"]), "me": bool(r["me"]),
                            "from": "You" if r["me"] else self.name(r["h"]),
                            "chat": self.chats.get(r["c"], ""), "links": list(dict.fromkeys(find_urls(r["t"]))),
                            "files": atts})
        more = len(rows) > limit
        return {"messages": out, "next": f"{rows[limit - 1]['d']}-{rows[limit - 1]['id']}" if more else None}

    @staticmethod
    def _locate(filename):
        i = (filename or "").find("Library/SMS/")
        return ("MediaDomain", filename[i:]) if i >= 0 else ("MediaDomain", "")

    def _att(self, r):
        name = r["n"] or Path(r["f"]).name
        return {"id": r["id"], "name": name, "size": r["b"] or 0, "kind": kind_of(name, r["m"]),
                "available": self.available(*self._locate(r["f"]))}

    def attachment(self, att_id):
        with self.lock:
            r = self.db.execute("SELECT ROWID id, filename f, transfer_name n, mime_type m, total_bytes b "
                                "FROM attachment WHERE ROWID=?", (att_id,)).fetchone()
        if not r:
            raise KeyError(att_id)
        return self._att(r), self._locate(r["f"])


def unix(apple):
    apple = apple or 0
    return (apple / 1e9 if apple > 1e11 else apple) + APPLE_EPOCH
