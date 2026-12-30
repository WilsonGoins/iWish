# iWish

Send photos, files, links and text from an iPhone to a Windows PC through the Share menu.

![The iWish window, listing a link, a video, photos and a message, each with Copy and Remove buttons](docs/screenshot.png)

- Text and links are copied to the Windows clipboard as they arrive.
- Photos, videos and files are saved in `Downloads\iWish`.
- Transfers go through [Tailscale](https://tailscale.com), a private encrypted network between your own devices, so the phone and PC can be on different networks.

iWish receives only what you share. It does not read or sync your message history.

## Requirements

- Windows 11 and [Python 3.11](https://www.python.org/downloads/)
- An iPhone with Apple's Shortcuts app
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

To send something, tap **Share**, then **iWish**. The [setup guide](docs/tailscale-setup.md) has more detail and troubleshooting.

## Limits

- The PC must be awake, and Tailscale must be on at both ends.
- Photos are usually named by date and time, because the shortcut does not send the original name.
- The QR code contains a secret address. Keep it private: any device on your Tailscale network that has it can send to your PC.

## Run the tests

After installing, run this from the project folder:

```powershell
& "$env:LOCALAPPDATA\Programs\iWish\.venv\Scripts\python.exe" tests\test_all.py
```

## License

[MIT](LICENSE)
