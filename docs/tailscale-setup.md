# Set up iWish with Tailscale

Tailscale lets the iPhone reach the PC from any network over an encrypted connection. You do this once.

## On the PC

1. Open iWish and choose **Phone setup** > **Get Tailscale**. Download and run the installer.
2. Click the Tailscale icon near the clock (it may be behind the **^** arrow), choose **Log in**, and sign in.
3. Return to **Phone setup** and click **Turn on the link**. If a web page opens, allow HTTPS. A QR code appears when the link is ready.

## On the iPhone

4. Install **Tailscale** from the App Store. Open it, allow the VPN configuration, and log in with the same account.
5. With Tailscale on, scan the QR code in iWish.
6. Tap **Copy address**, then follow the steps on the page to create the shortcut. Paste the address as plain text, not as a variable.
7. Share a photo to iWish. If the iPhone asks, allow access to the address. The first try can take several seconds.

To check that it works away from home, turn off Wi-Fi on the iPhone and share something over cellular.

## Send from the PC to the iPhone

8. On the phone page, open **Get things from your PC**. Follow Part 1 to create the **iWish Get** shortcut.
9. Send some text, a photo and a PDF from the PC, then run the shortcut. Allow each permission it asks for.
10. When all three arrive, follow Part 2 so that the shortcut runs by itself. This needs iOS 27 and the ntfy app.

## Keep it working

Tailscale asks each device to sign in again after about 180 days. To prevent that, open the [Machines page](https://login.tailscale.com/admin/machines), then the **...** menu for each device, and choose **Disable key expiry**.

## If nothing arrives

- Check that the PC is awake.
- Check that Tailscale says Connected on both devices and that both use the same account.
- Run `tailscale serve status` on the PC. It should list port 8737. If it doesn't, run `tailscale serve --bg 8737`.
- If you replaced the address in the shortcut, check that it is plain text and that the **File** row still says **Repeat Item**.

## If something sent to the iPhone doesn't arrive

- Run **iWish Get** yourself. If that works, you may have reached ntfy's limit of about 10 alerts an hour. Otherwise, check the topic in ntfy and the trigger in Part 2.
- If the item stays on **Sending**, check that the last steps get the value for `done` and then open it.
- If photos arrive but files don't, check that the second **Repeat with Each** uses the value for `files`, in lowercase, and that **Save File** uses the **Shortcuts** folder.
- To see which steps the iPhone took, open `%LOCALAPPDATA%\iWish\phone.log`. It contains no names or contents.

## Privacy

Turning on HTTPS publishes the PC's Tailscale name in a public certificate log. The name alone gives no access. To keep it generic, rename the PC in Tailscale before step 3.
