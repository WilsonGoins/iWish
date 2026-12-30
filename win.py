"""Small Windows helpers: password protection, clipboard, Explorer."""
import ctypes
import io
import os
import struct
import subprocess
import time
from ctypes import wintypes as w
from pathlib import Path

k32, u32, c32 = ctypes.windll.kernel32, ctypes.windll.user32, ctypes.windll.crypt32
k32.GlobalAlloc.restype = k32.GlobalLock.restype = ctypes.c_void_p
k32.GlobalAlloc.argtypes = [w.UINT, ctypes.c_size_t]
k32.GlobalLock.argtypes = k32.GlobalUnlock.argtypes = k32.GlobalFree.argtypes = k32.LocalFree.argtypes = [ctypes.c_void_p]
u32.SetClipboardData.argtypes = [w.UINT, ctypes.c_void_p]
u32.SetClipboardData.restype = ctypes.c_void_p
u32.OpenClipboard.argtypes = [w.HWND]
CF_DIB, CF_UNICODETEXT, CF_HDROP = 8, 13, 15


class BLOB(ctypes.Structure):
    _fields_ = [("n", w.DWORD), ("p", ctypes.POINTER(ctypes.c_char))]


def _dpapi(fn, data):
    buf, out = ctypes.create_string_buffer(data, len(data)), BLOB()
    if not fn(ctypes.byref(BLOB(len(data), buf)), None, None, None, None, 1, ctypes.byref(out)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out.p, out.n)
    finally:
        k32.LocalFree(out.p)


def protect(data):
    """Encrypt so only this Windows account can read it back."""
    return _dpapi(c32.CryptProtectData, data)


def unprotect(data):
    return _dpapi(c32.CryptUnprotectData, data)


def set_clipboard(formats):
    for _ in range(20):
        if u32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        raise OSError("Another program is using the clipboard. Try again.")
    try:
        u32.EmptyClipboard()
        for fmt, data in formats:
            h = k32.GlobalAlloc(0x42, len(data))
            p = k32.GlobalLock(h)
            ctypes.memmove(p, data, len(data))
            k32.GlobalUnlock(h)
            if not u32.SetClipboardData(fmt, h):
                k32.GlobalFree(h)
                raise ctypes.WinError()
    finally:
        u32.CloseClipboard()


def copy_text(text):
    text = text.replace("\r\n", "\n").replace("\n", "\r\n")
    set_clipboard([(CF_UNICODETEXT, (text + "\0").encode("utf-16-le", "surrogatepass"))])


def copy_file(path, image=None):
    """Paste gives the file in Explorer or email, and the picture itself in documents."""
    drop = struct.pack("<IiiII", 20, 0, 0, 0, 1) + (str(path) + "\0\0").encode("utf-16-le")
    formats = [(CF_HDROP, drop)]
    if image is not None:
        b = io.BytesIO()
        image.convert("RGB").save(b, "BMP")
        formats.append((CF_DIB, b.getvalue()[14:]))
    set_clipboard(formats)


def clipboard_files():
    """Paths of files copied in File Explorer, or an empty list."""
    if not u32.IsClipboardFormatAvailable(CF_HDROP) or not u32.OpenClipboard(None):
        return []
    try:
        u32.GetClipboardData.restype = ctypes.c_void_p
        query = ctypes.windll.shell32.DragQueryFileW
        query.argtypes = [ctypes.c_void_p, w.UINT, ctypes.c_wchar_p, w.UINT]
        drop, paths = u32.GetClipboardData(CF_HDROP), []
        for i in range(query(drop, 0xFFFFFFFF, None, 0) if drop else 0):
            name = ctypes.create_unicode_buffer(query(drop, i, None, 0) + 1)
            query(drop, i, name, len(name))
            paths.append(name.value)
        return paths
    finally:
        u32.CloseClipboard()


def notify(text):
    """Show a Windows notification from iWish. The Start menu shortcut gives it the name and icon."""
    script = ("$m=[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime];"
              "$x=$m::GetTemplateContent(0);$x.GetElementsByTagName('text')[0].AppendChild($x.CreateTextNode($env:IWISH_NOTE))>$null;"
              "$m::CreateToastNotifier('iWish').Show([Windows.UI.Notifications.ToastNotification,Windows.UI.Notifications,ContentType=WindowsRuntime]::new($x))")
    subprocess.run(["powershell.exe", "-NoProfile", "-Command", script], env={**os.environ, "IWISH_NOTE": text}, creationflags=0x08000000, check=False)


def mark_downloaded(path):
    """Tag as 'from the internet', as a browser does, so Windows and Office apply their usual checks."""
    try:
        with open(f"{path}:Zone.Identifier", "w") as f:
            f.write("[ZoneTransfer]\r\nZoneId=3\r\n")
    except OSError:
        pass


def reveal(path):
    subprocess.Popen(f'explorer.exe /select,"{Path(path)}"')


class SHFILEOPSTRUCT(ctypes.Structure):
    _fields_ = [("hwnd", w.HWND), ("func", w.UINT), ("src", ctypes.c_wchar_p), ("dst", ctypes.c_wchar_p), ("flags", w.WORD),
                ("aborted", w.BOOL), ("maps", ctypes.c_void_p), ("title", ctypes.c_wchar_p)]


def recycle(path):
    """Move a file to the Recycle Bin, without prompts."""
    names = ctypes.create_unicode_buffer(str(path) + "\0")  # must end in two NULs
    op = SHFILEOPSTRUCT(func=3, src=ctypes.cast(names, ctypes.c_wchar_p), flags=0x40 | 0x10 | 0x4 | 0x400)
    if ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) or op.aborted:
        raise OSError(f"Windows couldn't move {Path(path).name} to the Recycle Bin")


def open_web(url):
    """Open a link in Chrome, which the user prefers, or in the default browser if Chrome isn't there."""
    import winreg
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            chrome = winreg.QueryValue(root, r"Software\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe")
            subprocess.Popen([chrome, url])
            return
        except OSError:
            continue
    os.startfile(url)


def open_path(path):
    os.startfile(str(path))


# ---- taskbar identity --------------------------------------------------
# The app runs inside pythonw.exe, so without these Windows pins "Python" instead of iWish.
class GUID(ctypes.Structure):
    _fields_ = [("a", w.DWORD), ("b", w.WORD), ("c", w.WORD), ("d", ctypes.c_ubyte * 8)]

    def __init__(self, text):
        super().__init__()
        ctypes.oledll.ole32.CLSIDFromString(text, ctypes.byref(self))


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", w.DWORD)]


class PROPVARIANT(ctypes.Structure):
    _fields_ = [("vt", w.WORD), ("r", w.WORD * 3), ("p", ctypes.c_wchar_p), ("pad", ctypes.c_void_p)]


def _set_properties(store, values):
    """values: {property id: text} in the AppUserModel set (2 command, 3 icon, 4 name, 5 app id)."""
    table = ctypes.cast(store, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    call = lambda i, *types: ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *types)(table[i])
    try:
        for pid, text in values.items():
            key = PROPERTYKEY(GUID("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"), pid)
            value = PROPVARIANT(vt=31, p=text)
            call(6, ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT))(store, ctypes.byref(key), ctypes.byref(value))
        call(7)(store)
    finally:
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(store)


IID_STORE = "{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"


def tag_shortcut(path, app_id):
    ctypes.oledll.ole32.CoInitialize(None)
    store = ctypes.c_void_p()
    ctypes.oledll.shell32.SHGetPropertyStoreFromParsingName(str(path), None, 2, ctypes.byref(GUID(IID_STORE)), ctypes.byref(store))
    _set_properties(store, {5: app_id})
    ctypes.windll.shell32.SHChangeNotify(0x2000, 5, ctypes.c_wchar_p(str(path)), None)


def tag_window(hwnd, app_id, name, command, icon):
    store = ctypes.c_void_p()
    ctypes.oledll.shell32.SHGetPropertyStoreForWindow(w.HWND(hwnd), ctypes.byref(GUID(IID_STORE)), ctypes.byref(store))
    _set_properties(store, {2: command, 4: name, 3: icon, 5: app_id})
