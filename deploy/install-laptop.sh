#!/bin/bash
# Turns a laptop/PC running a minimal Debian (12 or newer) into an author clock:
# it boots straight to the clock, full screen, with no desktop.
# Safe to run again to upgrade; config.toml is kept.
#
#   sudo bash author-clock/deploy/install-laptop.sh
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "Run as root: sudo bash $0   (or: su -c 'bash $0')" >&2
    exit 1
fi

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST=/opt/author-clock
RUN_USER="${SUDO_USER:-}"
if [ -z "$RUN_USER" ] || [ "$RUN_USER" = root ]; then
    RUN_USER="$(getent passwd 1000 | cut -d: -f1)"
fi
if [ -z "$RUN_USER" ]; then
    echo "Could not work out which user should run the clock." >&2
    exit 1
fi

echo "==> Installing packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends python3 python3-pil systemd-timesyncd

if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
    echo "Python 3.11+ is required (Debian 12 or newer)." >&2
    exit 1
fi
if [ ! -e /dev/fb0 ]; then
    echo "Warning: /dev/fb0 not found. The clock draws on the console framebuffer;" >&2
    echo "without one (unusual graphics driver?) it will not start." >&2
fi

echo "==> Copying files to $DEST"
mkdir -p "$DEST/run"
rm -rf "$DEST/authorclock"
cp -r "$SRC/authorclock" "$DEST/authorclock"
find "$DEST/authorclock" -name __pycache__ -type d -prune -exec rm -rf {} +
if [ -f "$DEST/config.toml" ]; then
    echo "    keeping existing $DEST/config.toml"
else
    # Same settings as the e-paper clock, switched to this computer's screen:
    # smooth text, white on black, and no lead time (an LCD redraws instantly).
    sed -e 's/^driver = .*/driver = "framebuffer"/' \
        -e 's/^lead_seconds = .*/lead_seconds = 0.3/' \
        -e 's/^\[layout\]$/[layout]\nantialias = true\ndark = true/' \
        "$SRC/config.toml" >"$DEST/config.toml"
fi
chown -R root:root "$DEST"
find "$DEST" -type f -exec chmod 644 {} +
find "$DEST" -type d -exec chmod 755 {} +
chown "$RUN_USER" "$DEST/run"
usermod -aG video "$RUN_USER"

echo "==> Keeping the machine awake"
# Closing the lid must not suspend it, and it should never sleep on its own.
mkdir -p /etc/systemd/logind.conf.d
cat >/etc/systemd/logind.conf.d/author-clock.conf <<'LOGIND'
[Login]
HandleLidSwitch=ignore
HandleLidSwitchExternalPower=ignore
HandleLidSwitchDocked=ignore
IdleAction=ignore
LOGIND
systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target >/dev/null

# Boot without the menu delay, and quietly so kernel messages don't scribble on the clock.
if [ -f /etc/default/grub ]; then
    sed -i -e 's/^GRUB_TIMEOUT=.*/GRUB_TIMEOUT=0/' \
           -e 's/^GRUB_CMDLINE_LINUX_DEFAULT=.*/GRUB_CMDLINE_LINUX_DEFAULT="quiet loglevel=3 consoleblank=0 vt.global_cursor_default=0"/' \
        /etc/default/grub
    update-grub
fi

echo "==> Installing the service (runs as $RUN_USER)"
sed "s/@USER@/$RUN_USER/" "$SRC/deploy/author-clock-laptop.service" \
    >/etc/systemd/system/author-clock.service
systemctl daemon-reload
systemctl enable author-clock.service
systemctl enable systemd-timesyncd.service >/dev/null 2>&1 || true

echo
echo "Timezone: $(timedatectl show --property=Timezone --value)"
echo "  (change with: timedatectl set-timezone America/New_York)"
echo
echo "Done. Reboot and the clock takes over the screen:  reboot"
echo "To get a login prompt afterwards press Ctrl+Alt+F2, or use ssh."
