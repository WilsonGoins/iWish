"""Waits until message files arrive, the sync ends, or it stalls for 10 minutes. Sizes and counts only."""
import os, sys, time
from pathlib import Path
from progress import scan, root
stop_kept = int(sys.argv[1]); log = root.parent / "iwish.log"
start_log = log.stat().st_size if log.exists() else 0; last, moved = None, time.time()
while True:
    k = scan(); done = any(root.glob("*/Manifest.db"))
    if k[:3] != last: last, moved = k[:3], time.time()
    why = ("finished" if done else "messages arriving" if k[0] >= stop_kept else "new log entry" if log.stat().st_size != start_log
           else "stalled" if time.time() - moved > 600 else "")
    if why: print(why, f"kept {k[0]} files, {k[2]/1e9:.2f} GB, discarded {k[1]}"); break
    time.sleep(45)
