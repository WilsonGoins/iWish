# iWish

Windows app that receives one-off items from the user's iPhone over Tailscale: the user taps Share > iWish, and it lands on this PC.
Real folder: `C:\Users\HP\iWish`; `~/dev/iWish` is a symlink. Runs on Windows Python 3.11 in `.venv`, not in WSL.

## What the user wants (decided 2026-12-30)

- Everything starts from the phone, wirelessly. No cable, no syncing of the message history. That was built, then removed at the user's request; the code is in the first git commit, under `old-sync/`.
- Tabs: All, Messages (texts and links), Photos (with videos), Files.
- Texts and links always go on the Windows clipboard as they arrive, even with the window closed. Photos and files are saved in `Downloads\iWish`; texts are not.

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

- `.venv/Scripts/python.exe -W ignore tests/test_all.py` (never touches the clipboard); `tests/check_pc.py clipboard` (does, then restores text); `tests/demo.py <url file>` for screenshots.
- After changing `receiver.py`, end the process on port 8737 and reopen iWish.
- Never print the user's real messages or the token into a session or a note.

## Git

- Local repository, branch `main` (started 2026-12-30). The user publishes it to a private GitHub repository from VS Code; don't push it yourself.
- `config.json` and `inbox.jsonl` hold private data. They live outside this folder and are git-ignored; keep it that way.
