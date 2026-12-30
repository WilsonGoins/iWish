# iWish

Windows app that receives one-off items from the user's iPhone over Wi-Fi: the user taps Share > iWish, and it lands on this PC.
Real folder: `C:\Users\HP\iWish`; `~/dev/iWish` is a symlink. Runs on Windows Python 3.11 in `.venv`, not in WSL.

## What the user wants (decided 2026-12-30)

- Everything starts from the phone, wirelessly. No cable, no syncing of the message history. That was built, then removed at the user's request; the code is in `old-sync/` (its libraries, pymobiledevice3 and pyiosbackup, are uninstalled).
- Tabs: All, Messages (texts and links), Photos (with videos), Files.
- Texts and links always go on the Windows clipboard as they arrive, even with the window closed. Photos and files are saved in `Downloads\iWish`; texts are not.

## How it works

- `receiver.py`: separate process on port 8737 (IPv4 and IPv6, local network only, secret token in the URL). Starts at sign-in through `iWish receiver.lnk` in the
  Startup folder, or when the window opens. Runs as `python.exe`, not `pythonw.exe`: Windows Firewall already allows `python.exe` in on Public networks (the home Wi-Fi is Public).
- `iwish.pyw`, `server.py`, `ui/index.html`: pywebview window showing a local server on 127.0.0.1 with a per-launch key.
- Data: `%LOCALAPPDATA%\iWish` (`inbox.jsonl` list, `config.json` with the token, `iwish.log`).
- The Shortcut (steps in `ui/phone.html`): Repeat with Each > Get Contents of URL (POST, Request Body: File = Repeat Item). Without the repeat only the first of several items
  arrives. The address must be plain text, not a variable. iOS sends selected text as flat RTFD, which `rtf_text()` converts,
  and a link shown with a preview as an archived `LPLinkMetadata`, which `shared_link()` converts.
- **Tailscale** (`tailscale.py`, added 2026-12-30): `tailscale serve --bg 8737` gives the receiver an `https://<pc>.<tailnet>.ts.net` address, so it works from any network, encrypted.
  Phone setup > Anywhere walks through it (missing, signin, off, link, ready). User steps and troubleshooting: `docs/tailscale-setup.md`. Confirmed by the user on
  Wi-Fi and cellular (2026-12-30).
- **Taskbar identity:** the app runs in `pythonw.exe`, so the shortcuts (`install.py`) and the window both carry the app id `iWish`. Without it, a pin shows the Python icon.
- Limits: the PC must be awake. The Home Wi-Fi address is plain HTTP and needs the same network. An idea for a sleeping PC, not built: a OneDrive drop folder.

## Testing

- `.venv/Scripts/python.exe -W ignore tests/test_all.py` (never touches the clipboard); `tests/check_pc.py clipboard` (does, then restores text); `tests/demo.py <url file>` for screenshots.
- After changing `receiver.py`, end the process on port 8737 and reopen iWish.
- Never print the user's real messages or the token into a session or a note.
