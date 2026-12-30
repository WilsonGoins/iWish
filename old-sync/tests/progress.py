"""Counts what a sync has stored so far (sizes only, never content)."""
import os, shutil, sys, time
from pathlib import Path
root = Path(os.environ["LOCALAPPDATA"]) / "iWish" / "backup"
def scan():
    kept = empty = size = 0; top = {}
    for d, _, fs in os.walk(root):
        for f in fs:
            try: n = os.stat(os.path.join(d, f)).st_size
            except OSError: continue
            if n: kept += 1; size += n
            else: empty += 1
            k = "Snapshot" if "Snapshot" in d else "final"; top[k] = top.get(k, 0) + 1
    return kept, empty, size, top
if __name__ == "__main__":
    a = scan(); t = time.time(); time.sleep(25); b = scan(); s = time.time() - t
    print(f"kept {b[0]} files, {b[2]/1e9:.2f} GB; discarded {b[1]} (stand-ins); where {b[3]}")
    print(f"in {s:.0f}s: +{b[0]-a[0]} kept, +{b[1]-a[1]} discarded, +{(b[2]-a[2])/1e6:.0f} MB; free {shutil.disk_usage(root).free/1e9:.0f} GB")
