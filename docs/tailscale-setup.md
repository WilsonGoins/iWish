# Tailscale setup for iWish

Lets the iPhone send to the laptop from any network, encrypted. About 10-15 minutes, once. (Written 2026-12-30; done and confirmed on the real devices the same day.)

## On the laptop
1. Open iWish > **Phone setup** > **Anywhere** > **Get Tailscale**. Download and run the installer; approve the Windows prompt.
2. Click the Tailscale icon near the clock (maybe behind the **^** arrow) and choose **Log in**. Sign in with Google, Apple or Microsoft. Remember which one.
3. Back in **Phone setup**, click **Turn on the link**. If a web page opens, allow HTTPS. A QR code appears when it's ready.

## On the iPhone
4. Install **Tailscale** from the App Store. Open it, tap **Get Started**, allow the VPN configuration, and log in with the **same account**.
5. With Tailscale on, scan the QR code in iWish. Tap **Copy address** on the page. It starts with `https://` and contains `.ts.net`.
6. Shortcuts > iWish > edit. In **Get Contents of URL**, delete the old address and paste the new one as plain text. Change nothing else.
7. Share a photo. If asked, allow access to the new address. The first try can take several seconds.

## The real test
8. Turn off Wi-Fi on the iPhone so it uses cellular, then share a text and a photo.

## Recommended afterwards
- At https://login.tailscale.com/admin/machines, open the **...** menu for each device and choose **Disable Key Expiry**. Otherwise each one needs a new sign-in about every 180 days.
- The laptop must still be awake.

## If it doesn't work
- Check that Tailscale says Connected on both devices and that both use the same account.
- "Turn on the link" does this: `tailscale serve --bg 8737`. See its state with `tailscale serve status`; undo it with `tailscale serve reset`.
- To go back, use the address from **Phone setup > Home Wi-Fi only** in the shortcut.
- Certificates make the laptop's Tailscale name (such as `wilson-laptop.<random>.ts.net`) publicly listed. The name alone gives no access. To hide it, rename the machine in Tailscale before step 3.
