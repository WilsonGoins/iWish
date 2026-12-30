# iWish

Send photos, files, links and text between an iPhone and a Windows PC.

![The iWish window, listing links, messages, photos and files, each labelled From iPhone or From PC](docs/screenshot.png)

| | To the PC | To the iPhone |
|---|---|---|
| How to send | **Share > iWish** | **Send to iPhone** in iWish, or right-click a file, then **Send to > iPhone (iWish)** |
| Text and links | Windows clipboard | iPhone clipboard |
| Photos and videos | `Downloads\iWish` | Photos |
| Other files | `Downloads\iWish` | iCloud Drive |

Transfers go through [Tailscale](https://tailscale.com), a private encrypted network between your own devices, so the phone and PC can be on different networks.

iWish transfers only what you send. It does not read or sync your message history.

## Requirements

- Windows 11 and [Python 3.11](https://www.python.org/downloads/)
- An iPhone with Apple's Shortcuts app. For items to arrive on the iPhone by themselves, it needs iOS 27 and the free [ntfy](https://ntfy.sh) app
- Tailscale on both devices, signed in to the same account

## Install

In PowerShell:

```powershell
git clone https://github.com/WilsonGoins/iWish.git
cd iWish
py -3.11 install.py
```

This installs iWish in `%LOCALAPPDATA%\Programs\iWish`, adds it to the Desktop and Start menu, and opens it. To update, run `git pull`, then `py -3.11 install.py` again.

## Connect your iPhone

1. In iWish, open **Phone setup** and follow the steps until a QR code appears.
2. Turn on Tailscale on the iPhone and scan the code.
3. Follow the steps on the page to create the **iWish** shortcut.
4. Back in **Phone setup**, tick **Always be ready to receive** so iWish starts when you sign in.

5. To send from the PC to the iPhone as well, follow **Get things from your PC** on the same page. It creates a second shortcut, **iWish Get**.

The [setup guide](docs/tailscale-setup.md) has more detail and troubleshooting.

## Limits

- The iPhone has three minutes to collect an item. After that, iWish shows **Not delivered** and a **Send again** button.
- ntfy allows about 10 alerts to an iPhone in a burst, then 10 an hour, and skips the rest. iWish tells you when that happens, and you run **iWish Get** yourself.
- The PC must be awake, and Tailscale must be on at both ends.
- Photos sent to the PC are usually named by date and time, because the shortcut does not send the original name.
- The QR code contains a secret address, and so do both shortcuts. Keep them private: any device on your Tailscale network that has the address can send to your PC and collect what you send from it.
- Alerts go through ntfy.sh, a public service. They say how many items are waiting, not what they are.

## Run the tests

After installing, run this from the project folder:

```powershell
& "$env:LOCALAPPDATA\Programs\iWish\.venv\Scripts\python.exe" tests\test_all.py
```

## License

[MIT](LICENSE)
