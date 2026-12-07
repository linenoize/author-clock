# Laptop variant

An old laptop (or any PC) with an empty drive becomes a clock that boots
straight to the quote, full screen, white on black. There is no desktop: the
clock draws directly on the screen, so the install is small and starts fast.

It needs Wi-Fi or a network cable, for the time and the weather.

## 1. Install Debian

1. On your PC download the **Debian netinst** image, "amd64", from
   <https://www.debian.org/distrib/netinst>.
   (A very old 32-bit-only laptop can't run current Debian; it needs the Debian
   12 "i386" netinst from the Debian archive instead.)
2. Write it to a USB stick. Raspberry Pi Imager does this: *Choose OS → Use
   custom*, pick the `.iso`, choose the stick.
3. Boot the laptop from the stick (usually F12, F9, Esc or F2 at power-on) and
   choose **Install**. The answers that matter:
   - Network: pick your Wi-Fi and enter its password (or plug in a cable).
   - Hostname: `authorclock`.
   - **Root password: leave both boxes empty.** Debian then lets your own user
     run `sudo`, which the steps below use.
   - Create your user and password.
   - Time zone: yours.
   - Partitioning: *Guided – use entire disk*, all files in one partition.
   - Software selection: **untick the desktop environment**; tick **SSH server**
     and **standard system utilities**; nothing else.
4. Let it finish and reboot (remove the stick). Log in at the text prompt and
   note the laptop's address:

   ```
   hostname -I
   ```

## 2. Copy the clock over and install it

From PowerShell on your PC, in the project folder (use the address from above):

```powershell
ssh <user>@<address> "mkdir -p author-clock"
scp -r authorclock deploy config.toml <user>@<address>:author-clock/
ssh -t <user>@<address> "sudo bash author-clock/deploy/install-laptop.sh && sudo reboot"
```

After the reboot the screen shows the clock within about a minute.

## What the installer changes

- Installs Python's imaging library and the network time service.
- Runs the clock as a service in place of the text login on the main screen.
- Stops the laptop sleeping, including when the lid is closed.
- Removes the boot menu delay and quiets boot messages.
- Writes `/opt/author-clock/config.toml` from yours with three changes:
  `driver = "framebuffer"`, smooth text, and `dark = true` (set `dark = false`
  for black on white).

## Living with it

- **Start by itself after a power cut:** that is a BIOS/UEFI setting, often
  called "AC power recovery", "Restore on AC power loss" or "Wake on AC". Many
  laptops have it, some don't.
- **Get a login prompt:** Ctrl+Alt+F2 on the laptop, or `ssh` from your PC.
- **Change settings:** edit `/opt/author-clock/config.toml`, then
  `sudo systemctl restart author-clock`.
- **See what it is doing:** `journalctl -u author-clock -f`.
- **Screen brightness** is whatever the laptop's brightness keys were last set to.

This variant has been tested with simulated screens only, not yet on a real laptop.
