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

## Keep it working

Tailscale asks each device to sign in again after about 180 days. To prevent that, open the [Machines page](https://login.tailscale.com/admin/machines), then the **...** menu for each device, and choose **Disable key expiry**.

## If nothing arrives

- Check that the PC is awake.
- Check that Tailscale says Connected on both devices and that both use the same account.
- Run `tailscale serve status` on the PC. It should list port 8737. If it doesn't, run `tailscale serve --bg 8737`.
- If you replaced the address in the shortcut, check that it is plain text and that the **File** row still says **Repeat Item**.

## Privacy

Turning on HTTPS publishes the PC's Tailscale name in a public certificate log. The name alone gives no access. To keep it generic, rename the PC in Tailscale before step 3.
