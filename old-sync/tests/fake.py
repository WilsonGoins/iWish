"""Builds a made-up encrypted iPhone backup in Apple's on-disk format."""
import datetime, hashlib, io, os, plistlib, sqlite3, struct, sys, tempfile, time
from pathlib import Path
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.keywrap import aes_key_wrap
from PIL import Image, ImageDraw
import pillow_heif
pillow_heif.register_heif_opener()
U = plistlib.UID
CLASS_KEY = os.urandom(32)

def enc(data):
    key = os.urandom(32); n = 16 - len(data) % 16
    e = Cipher(algorithms.AES(key), modes.CBC(b"\0" * 16)).encryptor()
    return e.update(data + bytes([n]) * n) + e.finalize(), struct.pack("<I", 3) + aes_key_wrap(CLASS_KEY, key)

def keybag(pw):
    s1, s2 = os.urandom(20), os.urandom(20)
    k = hashlib.pbkdf2_hmac("sha1", hashlib.pbkdf2_hmac("sha256", pw.encode(), s1, 1000, 32), s2, 1000, 32)
    t = lambda tag, v: tag + (struct.pack(">II", 4, v) if isinstance(v, int) else struct.pack(">I", len(v)) + v)
    return (t(b"VERS", 5) + t(b"TYPE", 1) + t(b"UUID", os.urandom(16)) + t(b"HMCK", os.urandom(40)) + t(b"WRAP", 1) + t(b"SALT", s2)
            + t(b"ITER", 1000) + t(b"DPWT", 1) + t(b"DPIC", 1000) + t(b"DPSL", s1) + t(b"UUID", os.urandom(16)) + t(b"CLAS", 3)
            + t(b"WRAP", 2) + t(b"KTYP", 0) + t(b"WPKY", aes_key_wrap(k, CLASS_KEY)))

def typed(s):
    b = s.encode(); n = bytes([len(b)]) if len(b) < 128 else b"\x81" + struct.pack("<H", len(b))
    return b"\x04\x0bstreamtyped\x81\xe8\x03\x84\x01@\x84\x84\x84\x12NSAttributedString\x00\x84\x84\x08NSObject\x00\x85\x92\x84\x84\x84\x08NSString\x01\x94\x84\x01+" + n + b + b"\x86\x84\x02iI"

def db_bytes(sql, rows, wal=False):
    p = tempfile.mktemp(); c = sqlite3.connect(p); c.executescript(sql)
    for q, a in rows: c.execute(q, a)
    c.commit()
    if wal: c.execute("PRAGMA journal_mode=WAL")
    c.close(); d = Path(p).read_bytes(); os.unlink(p); return d

def picture(fmt, color, label):
    i = Image.new("RGB", (1200, 900), color); d = ImageDraw.Draw(i); d.rectangle((90, 90, 1110, 810), outline="white", width=12)
    d.text((420, 400), label, fill="white", font_size=90); b = io.BytesIO(); i.save(b, fmt); return b.getvalue()

LONG = "Address for Saturday: 118 Example St, Apt 4\nDoor code 0451, buzz twice \U0001f44b " + "x" * 200
BIG = os.urandom(9_000_001)
def contents():
    now = time.time(); T = lambda h: int((now - h * 3600 - 978307200) * 1e9)
    M = "INSERT INTO message(ROWID,text,attributedBody,handle_id,date,is_from_me,associated_message_type) VALUES(?,?,?,?,?,?,?)"
    rows = [("INSERT INTO handle VALUES(?,?)", x) for x in [(1, "+15550100001"), (2, "sam@example.com"), (3, "+15550100003")]]
    rows += [("INSERT INTO chat VALUES(?,?,?)", x) for x in [(1, "+15550100001", ""), (2, "chat99", "Lake trip"), (3, "+15550100001", ""), (4, "+15550100003", "")]]
    rows += [("INSERT INTO chat_handle_join VALUES(?,?)", x) for x in [(1, 1), (2, 1), (2, 2), (3, 1), (4, 3)]]
    ms = [(1, "Lease is attached, sign page 3", None, 1, T(1), 0, 0, 1), (2, None, typed("Tickets: https://example.com/t?id=7&x=1. Grab them!"), 2, T(2), 0, 0, 2),
          (3, None, typed(LONG), 1, T(3), 0, 0, 3), (4, "\ufffc", None, 2, T(4), 0, 0, 2), (5, "Got it, thanks", None, 0, T(.5), 1, 0, 1),
          (6, "Loved an image", None, 1, T(.2), 0, 2000, 1), (7, "100% old_note", None, 3, T(24 * 40), 0, 0, 4), (8, "\ufffc", None, 3, T(5), 0, 0, 4)]
    for m in ms: rows += [(M, m[:7]), ("INSERT INTO chat_message_join VALUES(?,?)", (m[7], m[0]))]
    A = "~/Library/SMS/Attachments/"
    files = {"aa/01/G1/Lease.pdf": (1, "application/pdf", b"%PDF-1.4 lease"), "aa/02/G2/IMG_1.HEIC": (4, "image/heic", picture("HEIF", "#2b6b8f", "Lake")),
             "aa/03/G3/IMG_2.png": (4, "image/png", picture("PNG", "#8f5a2b", "Cabin")), "aa/04/G4/x.pluginPayloadAttachment": (2, None, b"zz"),
             "aa/05/G5/big.zip": (8, "application/zip", BIG), "aa/06/G6/gone.mov": (8, "video/quicktime", None)}
    out = {}
    for i, (p, (mid, mime, data)) in enumerate(files.items(), 1):
        rows += [("INSERT INTO attachment VALUES(?,?,?,?,?,0)", (i, A + p, mime, p.split("/")[-1], len(data or b""))), ("INSERT INTO message_attachment_join VALUES(?,?)", (mid, i))]
        if data is not None: out[("MediaDomain", "Library/SMS/Attachments/" + p)] = data
    out[("HomeDomain", "Library/SMS/sms.db")] = db_bytes("""CREATE TABLE message(ROWID INTEGER PRIMARY KEY,text,attributedBody BLOB,handle_id,date INTEGER,is_from_me,associated_message_type);
      CREATE TABLE handle(ROWID INTEGER PRIMARY KEY,id);CREATE TABLE chat(ROWID INTEGER PRIMARY KEY,chat_identifier,display_name);CREATE TABLE chat_handle_join(chat_id,handle_id);
      CREATE TABLE chat_message_join(chat_id,message_id);CREATE TABLE attachment(ROWID INTEGER PRIMARY KEY,filename,mime_type,transfer_name,total_bytes,hide_attachment);CREATE TABLE message_attachment_join(message_id,attachment_id);""", rows, wal=True)
    out[("HomeDomain", "Library/AddressBook/AddressBook.sqlitedb")] = db_bytes("CREATE TABLE ABPerson(ROWID INTEGER PRIMARY KEY,First,Last,Organization);CREATE TABLE ABMultiValue(record_id,property,value);",
      [("INSERT INTO ABPerson VALUES(?,?,?,?)", x) for x in [(1, "Dana", "Reyes", None), (2, "Sam", None, None)]] + [("INSERT INTO ABMultiValue VALUES(?,?,?)", x) for x in [(1, 3, "(555) 010-0001"), (2, 4, "Sam@example.com")]])
    return out

def meta(path, size, key):
    o = ["$null", {"$class": U(4), "RelativePath": U(2), "EncryptionKey": U(3), "Size": size, "Mode": 0o100644, "GroupID": 501, "UserID": 501, "LastModified": 1, "LastStatusChange": 1, "Birth": 1},
         path, {"$class": U(5), "NS.data": key}, {"$classname": "MBFile", "$classes": ["MBFile", "NSObject"]}, {"$classname": "NSMutableData", "$classes": ["NSMutableData", "NSData", "NSObject"]}]
    return plistlib.dumps({"$version": 100000, "$archiver": "NSKeyedArchiver", "$top": {"root": U(1)}, "$objects": o}, fmt=plistlib.FMT_BINARY)

def backup(pw):
    """Returns {backup path: bytes} plus {fileID: device path} for the payload files."""
    out, names, rows = {}, {}, []
    extra = {("CameraRollDomain", "Media/DCIM/100APPLE/IMG_9.HEIC"): b"private photo" * 999}
    for (d, p), data in {**contents(), **extra}.items():
        i = hashlib.sha1(f"{d}-{p}".encode()).hexdigest(); blob, key = enc(data)
        out[f"{i[:2]}/{i}"] = blob; names[f"{i[:2]}/{i}"] = f"{d}/{p}"
        rows.append(("INSERT INTO Files VALUES(?,?,?,1,?)", (i, d, p, meta(p, len(data), key))))
    man, mkey = enc(db_bytes("CREATE TABLE Files(fileID TEXT PRIMARY KEY,domain,relativePath,flags INTEGER,file BLOB);", rows))
    # Manifest.db is a whole number of blocks and carries no padding of its own
    e = Cipher(algorithms.AES(k := os.urandom(32)), modes.CBC(b"\0" * 16)).encryptor(); raw = db_bytes("CREATE TABLE Files(fileID TEXT PRIMARY KEY,domain,relativePath,flags INTEGER,file BLOB);", rows)
    out["Manifest.db"] = e.update(raw) + e.finalize(); mkey = struct.pack("<I", 3) + aes_key_wrap(CLASS_KEY, k)
    out["Manifest.plist"] = plistlib.dumps({"IsEncrypted": True, "BackupKeyBag": keybag(pw), "ManifestKey": mkey, "Lockdown": {"ProductVersion": "26.2"}}, fmt=plistlib.FMT_BINARY)
    out["Status.plist"] = plistlib.dumps({"SnapshotState": "finished", "Date": datetime.datetime.now()}); out["Info.plist"] = plistlib.dumps({"Target Identifier": "FAKE"})
    return out, names

def write(folder, pw):
    out, _ = backup(pw)
    for p, d in out.items(): f = Path(folder) / p; f.parent.mkdir(parents=True, exist_ok=True); f.write_bytes(d)
