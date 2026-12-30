# iWish

Windows app that receives one-off items from the user's iPhone over Tailscale: the user taps Share > iWish, and it lands on this PC.
The project is here, in `~/dev/repos/iWish` (the user wants it here, not under `C:\Users\HP`). Windows runs an **installed copy** in `%LOCALAPPDATA%\Programs\iWish`,
so iWish keeps working when WSL isn't running. Edit here, never there, then install:

`cd ~/dev/repos/iWish && py.exe -3.11 "$(wslpath -w install.py)"` (copies the files, updates libraries and shortcuts, taskbar pin included, and restarts iWish)

## What the user wants (decided 2026-12-30)

- Everything starts from the phone, wirelessly. No cable, no syncing of the message history. That was built, then removed at the user's request; the code is in the first git commit, under `old-sync/`.
- Tabs: All, Messages (texts and links), Photos (with videos), Files.
- Texts and links always go on the Windows clipboard as they arrive, even with the window closed. Photos and files are saved in `Downloads\iWish`; texts are not.
- Keep the window uncluttered (2026-12-30): each item has only **Copy** and **Remove**. Links in messages are clickable and open in Chrome; clicking a photo enlarges it; clicking a video plays it; clicking a file's name opens it (programs and unknown types are only shown in their folder).
  Clearing a whole tab is a red button at the very bottom of its list, with a confirmation.

## How it works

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

- From this folder: `/mnt/c/Users/HP/AppData/Local/Programs/iWish/.venv/Scripts/python.exe -W ignore tests/test_all.py` tests this folder's code (never touches the clipboard); `tests/check_pc.py clipboard` (does, then restores text); `tests/demo.py <url file>` for screenshots.
- Never print the user's real messages or the token into a session or a note.

## Git

- Branch `main`, on a **public** GitHub repository (since 2026-12-30). The user pushes from VS Code; don't push it yourself. Keep personal details, device names and addresses out of every file and commit message.
- `README.md` and `docs/` are for other people: keep them brief and free of the user's own setup.
- `config.json` and `inbox.jsonl` hold private data. They live outside this folder and are git-ignored; keep it that way.
