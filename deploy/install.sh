#!/bin/bash
# Installs the author clock on a Raspberry Pi running Raspberry Pi OS
# (Bookworm or newer). Safe to run again to upgrade; config.toml is kept.
#
#   sudo bash /boot/firmware/author-clock/deploy/install.sh
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "Run with sudo: sudo bash $0" >&2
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

echo "==> Installing packages (needs internet; slow on a Pi Zero)"
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends \
    python3 python3-pil python3-spidev python3-gpiozero python3-lgpio

if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
    echo "Python 3.11+ is required (Raspberry Pi OS Bookworm or newer)." >&2
    exit 1
fi

echo "==> Enabling SPI"
SPI_WAS_ON=0
[ -e /dev/spidev0.0 ] && SPI_WAS_ON=1
if command -v raspi-config >/dev/null; then
    raspi-config nonint do_spi 0
else
    CONFIG=/boot/firmware/config.txt
    [ -f "$CONFIG" ] || CONFIG=/boot/config.txt
    grep -q '^dtparam=spi=on' "$CONFIG" || echo 'dtparam=spi=on' >>"$CONFIG"
fi

echo "==> Copying files to $DEST"
mkdir -p "$DEST/run"
rm -rf "$DEST/authorclock"
cp -r "$SRC/authorclock" "$DEST/authorclock"
find "$DEST/authorclock" -name __pycache__ -type d -prune -exec rm -rf {} +
if [ -f "$DEST/config.toml" ]; then
    echo "    keeping existing $DEST/config.toml"
else
    cp "$SRC/config.toml" "$DEST/config.toml"
fi
# Files copied from the FAT boot partition arrive root-owned and executable.
chown -R root:root "$DEST"
find "$DEST" -type f -exec chmod 644 {} +
find "$DEST" -type d -exec chmod 755 {} +
chown "$RUN_USER" "$DEST/run"

usermod -aG spi,gpio "$RUN_USER"

# `authorclock show|clear|...` for testing by hand. It runs from the writable
# run/ directory because the GPIO library drops scratch files in the cwd.
cat >/usr/local/bin/authorclock <<'WRAPPER'
#!/bin/sh
cd /opt/author-clock/run || exit 1
export PYTHONPATH=/opt/author-clock AUTHORCLOCK_CONFIG=/opt/author-clock/config.toml
exec python3 -m authorclock "$@"
WRAPPER
chmod 755 /usr/local/bin/authorclock

echo "==> Installing the service (runs as $RUN_USER)"
sed "s/@USER@/$RUN_USER/" "$SRC/deploy/author-clock.service" \
    >/etc/systemd/system/author-clock.service
systemctl daemon-reload
systemctl enable author-clock.service

echo
echo "Timezone: $(timedatectl show --property=Timezone --value 2>/dev/null || cat /etc/timezone)"
echo "  (change with: sudo timedatectl set-timezone America/New_York)"
echo
if [ "$SPI_WAS_ON" -eq 1 ]; then
    systemctl restart author-clock.service
    echo "Done. The clock is starting; the panel should draw within a minute."
    echo "Watch it with: journalctl -u author-clock -f"
else
    echo "Done. SPI was just switched on, so reboot to start the clock:"
    echo "    sudo reboot"
fi
