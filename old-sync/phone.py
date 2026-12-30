"""Copies Messages off the iPhone over Apple's own backup protocol."""
import asyncio
import ctypes
import hashlib
import logging
import socket
import subprocess
import threading
import time

from pymobiledevice3.exceptions import (ConnectionFailedToUsbmuxdError, ConnectionTerminatedError,
                                        NoDeviceConnectedError, NotEnoughDiskSpaceError, NotTrustedError,
                                        PairingDialogResponsePendingError, PasswordRequiredError,
                                        PyMobileDevice3Exception, UserDeniedPairingError)
from pymobiledevice3.lockdown import create_using_usbmux
from pymobiledevice3.services import mobilebackup2 as mb2
from pymobiledevice3.services.device_link import DeviceLink
from pymobiledevice3.usbmux import list_devices

log = logging.getLogger("iwish.phone")
KEEP_PATHS = ("/Library/SMS/", "/Library/AddressBook/")
KEEP_IDS = {hashlib.sha1(p.encode()).hexdigest() for p in (
    "HomeDomain-Library/SMS/sms.db", "HomeDomain-Library/AddressBook/AddressBook.sqlitedb")}
APPLE_DEVICES = r"shell:AppsFolder\AppleInc.AppleDevices_nzyj5cx40ttqa!App"
# Windows starts this helper at sign-in; this starts it on demand, inside the Store app's package.
START_HELPER = ("$p=Get-AppxPackage AppleInc.AppleDevices; Invoke-CommandInDesktopPackage -PackageFamilyName "
                "$p.PackageFamilyName -AppId App -Command ($p.InstallLocation+'\\AppleMobileDeviceLauncher.exe')")


def keep(f):
    """Store Messages and contact names; everything else the phone sends is thrown away."""
    name = "/" + (f.device_name or "").replace("\\", "/").replace("HomeDomain-", "HomeDomain/").replace("MediaDomain-", "MediaDomain/")
    return any(p in name for p in KEEP_PATHS) or (f.file_name or "").rsplit("/", 1)[-1] in KEEP_IDS


class PlaceholderLink(DeviceLink):
    # The phone checks that every file it listed is present before it agrees to send only what
    # changed. Leaving the empty stand-ins in place makes every later sync a short one.
    def cleanup_discarded_files(self):
        self._discarded_files.clear()


mb2.DeviceLink = PlaceholderLink


class Backup(mb2.Mobilebackup2Service):
    on_auth = staticmethod(lambda shown: None)

    def _log_backup_notification(self, event):
        name = event.get("Name")
        if name == mb2.NP_LOCAL_AUTH_PRESENTED:
            self.on_auth(True)
        elif name == mb2.NP_LOCAL_AUTH_DISMISSED:
            self.on_auth(False)


def driver_running():
    try:
        socket.create_connection(("127.0.0.1", 27015), 0.5).close()
        return True
    except OSError:
        return False


def start_driver():
    if driver_running():
        return True
    subprocess.Popen(["powershell.exe", "-NoProfile", "-Command", START_HELPER], creationflags=0x08000000)
    for i in range(180):
        time.sleep(0.5)
        if driver_running():
            return True
        if i == 40:
            subprocess.Popen(["explorer.exe", APPLE_DEVICES])
    return False


def explain(e):
    text = str(e)
    if isinstance(e, NotEnoughDiskSpaceError):
        return "This PC doesn't have enough free space for the sync. " + text
    if isinstance(e, (NoDeviceConnectedError, IndexError)):
        return "No iPhone found. Plug it in with a USB cable, unlock it, and try again."
    if isinstance(e, ConnectionFailedToUsbmuxdError):
        return "Apple's USB driver isn't running. Plug in your iPhone, open the Apple Devices app, finish its welcome screen, then try again."
    if isinstance(e, UserDeniedPairingError):
        return "The iPhone was told not to trust this computer. Unplug it, plug it back in, and tap Trust."
    if isinstance(e, (PairingDialogResponsePendingError, NotTrustedError, PasswordRequiredError)):
        return "Unlock the iPhone and tap Trust, then try again."
    if isinstance(e, (ConnectionTerminatedError, ConnectionError, asyncio.IncompleteReadError)):
        return "The iPhone disconnected before the sync finished. Check the cable and try again."
    if "'ErrorCode': 207" in text:
        return "The iPhone says that isn't its backup password."
    if "'ErrorCode': 208" in text:
        return "The iPhone is locked. Unlock it and try again."
    return f"The sync stopped: {text or type(e).__name__}"


class Syncer:
    """Runs one sync at a time in a background thread; `state` is what the window shows."""

    def __init__(self, root, get_password, set_password, on_done):
        self.root, self.get_password, self.set_password, self.on_done = root, get_password, set_password, on_done
        self.state = {"phase": "idle", "percent": 0, "message": "", "error": "", "started": 0}
        self._lock, self._task, self._loop = threading.Lock(), None, None

    def set(self, **kw):
        self.state = {**self.state, **kw}

    def running(self):
        return self.state["phase"] not in ("idle", "error", "need_password")

    def start(self, password=None):
        with self._lock:
            if self.running():
                return
            self.set(phase="connecting", percent=0, error="", message="Looking for your iPhone", started=time.time())
        threading.Thread(target=self._run, args=(password,), daemon=True).start()

    def cancel(self):
        if self._loop and self._task:
            self._loop.call_soon_threadsafe(self._task.cancel)

    def _run(self, password):
        # Keep Windows awake for the length of the sync (ES_CONTINUOUS | ES_SYSTEM_REQUIRED).
        awake = getattr(getattr(ctypes, "windll", None), "kernel32", None)
        if awake:
            awake.SetThreadExecutionState(0x80000001)
        try:
            asyncio.run(self._main(password))
        except asyncio.CancelledError:
            self.set(phase="idle", message="Sync cancelled")
        except Exception as e:
            log.exception("sync failed")
            self.set(phase="error", error=explain(e), message="")
        finally:
            self._task = self._loop = None
            if awake:
                awake.SetThreadExecutionState(0x80000000)

    async def _main(self, password):
        self._loop, self._task = asyncio.get_running_loop(), asyncio.current_task()
        if not driver_running():
            self.set(message="Starting Apple Devices. If it shows a welcome screen, finish that, and plug in your iPhone")
        if not await asyncio.to_thread(start_driver):
            raise ConnectionFailedToUsbmuxdError()
        for _ in range(20):
            if await list_devices():
                break
            await asyncio.sleep(0.5)
        else:
            raise NoDeviceConnectedError()
        self.set(phase="connecting", message="Unlock your iPhone. If it asks, tap Trust and enter your passcode")
        async with await create_using_usbmux(pair_timeout=120) as lockdown:
            await self._sync(lockdown, password)

    async def _sync(self, lockdown, password):
        self.root.mkdir(parents=True, exist_ok=True)
        encrypts = await Backup(lockdown).get_will_encrypt()
        saved = self.get_password()
        password = password or saved
        if not password:
            self.set(phase="need_password", message="existing" if encrypts else "new")
            return
        if not encrypts:
            self.set(phase="passcode", message="Enter your passcode on the iPhone to turn on backup encryption")
            async with Backup(lockdown) as b:
                await b.change_password(self.root, new=password)
        self.set_password(password)
        self.set(phase="passcode", message="Enter your passcode on the iPhone to start the sync")

        def progress(p):
            if isinstance(p, (int, float)) and p > 0:
                self.set(phase="copying", percent=round(float(p), 1), message="Copying from your iPhone")

        def auth(shown):
            if shown:
                self.set(phase="passcode", message="Enter your passcode on the iPhone")
            else:
                self.set(phase="copying", message="Getting ready to copy")

        async with Backup(lockdown) as b:
            b.on_auth = auth
            await b.backup(full=False, backup_directory=self.root, progress_callback=progress, filter_callback=keep)
        self.set(phase="reading", percent=100, message="Opening your messages")
        await asyncio.to_thread(self.on_done)
        self.set(phase="idle", message="Synced")
