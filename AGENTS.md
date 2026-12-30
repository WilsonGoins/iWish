# iWish

Windows app that passes one-off items between the user's iPhone and this PC over Tailscale: Share > iWish on the phone, or **Send to iPhone** in the window.
The project is here, in `~/dev/repos/iWish` (the user wants it here, not under `C:\Users\HP`). Windows runs an **installed copy** in `%LOCALAPPDATA%\Programs\iWish`,
so iWish keeps working when WSL isn't running. Edit here, never there, then install:

`cd ~/dev/repos/iWish && py.exe -3.11 "$(wslpath -w install.py)"` (copies the files, updates libraries and shortcuts, taskbar pin included, and restarts iWish)

## What the user wants (decided 2026-12-30)

- Everything is wireless. No cable, no syncing of the message history. That was built, then removed at the user's request; the code is in the first git commit, under `old-sync/`.
- Tabs: All, Messages (texts and links), Photos (with videos), Files.
- Texts and links always go on the Windows clipboard as they arrive, even with the window closed. Photos and files are saved in `Downloads\iWish`; texts are not.
- Keep the window uncluttered (2026-12-30): each item has only **Copy** and **Remove**. Links in messages are clickable and open in Chrome; clicking a photo enlarges it; clicking a video plays it; clicking a file's name opens it (programs and unknown types are only shown in their folder).
  Clearing a whole tab is a red button at the very bottom of its list, with a confirmation.

- **Sending to the phone** (2026-12-30): a button beside Open folder, not a tab, opens a card in the centre of the window. One Send can mix text, photos and files. Text goes to the phone's clipboard, photos and
  videos to the camera roll, other files to iCloud Drive > Shortcuts (an automatic run couldn't save to an iWish folder). Not collected within 3 minutes (the user's choice) = "Not delivered", with **Send again**. iWish keeps a copy only until delivery, then a small preview.
  Every item says From iPhone or From PC, with a filter above the list. File Explorer also has Send to > iPhone (iWish). The phone shows a short summary, never the content.

## How it works

- **Sending** (`outbox.py`): items wait in the list with `from: pc` and a `state`. The phone's shortcut **iWish Get** reads `/<token>/outbox`, downloads each file from `/get/`, then opens `/done/<batch>`, which marks them delivered.
  Failing is worked out from the time (`state_of`), not recorded. An alert through ntfy.sh (the user agreed to a free service) says only "1 item waiting"; on iOS 27 that notification starts the shortcut.
  Confirmed on the user's iPhone (2026-12-30): text arrives by itself locked or unlocked, photos and files unlocked. Locked photos and files were only tested with alerts that ntfy had skipped, so that is still unknown: test one photo and one PDF in a single Send, phone locked, with the allowance full (an hour without sends).
  ntfy skips iPhone alerts over its limits (`LIMITS`; they explained 18 of 18 logged results). iWish counts and warns; the user chose this over the Bark app or paying. Don't send test alerts freely, they use up the user's allowance.
  Sent items point to the user's own files, so removing one must never recycle its file.
- `%LOCALAPPDATA%\iWish\phone.log` shows each step the phone's shortcut took (asked, downloaded, finished), without names or contents. Read it first when something doesn't arrive.
- Dropped files: only pywebview can tell their paths, so `iwish.pyw` handles drops and the page doesn't.

- `receiver.py`: separate process on 127.0.0.1:8737, with a secret token in the URL. Only Tailscale Serve reaches it from outside; the old direct Wi-Fi address was closed at the user's
  request (2026-12-30). Starts at sign-in through `iWish receiver.lnk` in the Startup folder, or when the window opens.
- `iwish.pyw`, `server.py`, `ui/index.html`: pywebview window showing a local server on 127.0.0.1 with a per-launch key.
- Data: `%LOCALAPPDATA%\iWish` (`inbox.jsonl` list, `config.json` with the token, `iwish.log`). The receiver adds to the list while the window
  deletes from it, so always go through `add_item`, `load_items` and `remove_items` in `common.py`, which take a lock.
- Removing an item erases it from the list. Its file stays unless the user ticks the box; then it goes to the Recycle Bin.
- The Shortcut (steps in `ui/phone.html`): Repeat with Each > Get Contents of URL (POST, Request Body: File = Repeat Item). Without the repeat only the first of several items
  arrives. The address must be plain text, not a variable. iOS sends selected text as flat RTFD, which `rtf_text()` converts,
  and a link shown with a preview as an archived `LPLinkMetadata`, which `shared_link()` converts.
- **Tailscale** (`tailscale.py`, added 2026-12-30): `tailscale serve --bg 8737` gives the receiver an `https://<pc>.<tailnet>.ts.net` address, so it works from any network, encrypted.
  Phone setup > Anywhere walks through it (missing, signin, off, link, ready). User steps and troubleshooting: `docs/tailscale-setup.md`. Confirmed by the user on
  Wi-Fi and cellular (2026-12-30).
- **Taskbar identity:** the app runs in `pythonw.exe`, so the shortcuts (`install.py`) and the window both carry the app id `iWish`. Without it, a pin shows the Python icon.
- Limits: the PC must be awake. Tailscale must be on, on both devices. An idea for a sleeping PC, not built: a OneDrive drop folder.

## Testing

- From this folder: `/mnt/c/Users/HP/AppData/Local/Programs/iWish/.venv/Scripts/python.exe -W ignore tests/test_all.py` tests this folder's code (never touches the clipboard or alerts the phone); `tests/check_pc.py clipboard` (does, then restores text); `tests/demo.py <url file>` for screenshots.
- Never print the user's real messages or the token into a session or a note.

## Git

- Branch `main`, on a **public** GitHub repository (since 2026-12-30). The user pushes from VS Code; don't push it yourself. Keep personal details, device names and addresses out of every file and commit message.
- `README.md` and `docs/` are for other people: keep them brief and free of the user's own setup.
- `config.json` and `inbox.jsonl` hold private data. They live outside this folder and are git-ignored; keep it that way.
