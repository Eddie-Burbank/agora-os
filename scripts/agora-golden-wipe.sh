#!/usr/bin/env bash
# Agora OS Golden-Image Wipe & Zero-Fill Script
# Run inside the guest VM as root right before host-side VDI compaction and OVA export.
# Usage: sudo /path/to/agora-golden-wipe.sh [--yes] [--no-poweroff]
set -euo pipefail

AGORA_USER="agora"
AGORA_HOME="/home/${AGORA_USER}"
AUTO_YES=0
DO_POWEROFF=1

for arg in "$@"; do
    case "$arg" in
        --yes) AUTO_YES=1 ;;
        --no-poweroff) DO_POWEROFF=0 ;;
        -h|--help)
            echo "Usage: sudo $0 [--yes] [--no-poweroff]"
            exit 0
            ;;
        *)
            echo "Unknown option: $arg" >&2
            exit 1
            ;;
    esac
done

if [ "$(id -u)" -ne 0 ]; then
    echo "ERROR: Must be run as root." >&2
    exit 1
fi

# Safety guard: refuse to run outside an Agora OS guest
if [ ! -d /opt/agora ] || [ ! -d "$AGORA_HOME" ]; then
    echo "ABORT: /opt/agora or ${AGORA_HOME} not found. Do not run this on a host machine." >&2
    exit 1
fi

if [ "$AUTO_YES" -ne 1 ]; then
    echo "WARNING: This will PERMANENTLY wipe node keys, Tor .onion keys, identity backups,"
    echo "WireGuard/Wi-Fi profiles, published services, SQLite databases, Tor Browser bundle,"
    echo "user caches, logs, swap, and free disk space on this VM."
    read -r -p "Type 'WIPE AGORA' to proceed: " confirm
    if [ "$confirm" != "WIPE AGORA" ]; then
        echo "Aborted."
        exit 1
    fi
fi

echo "[1/7] Stopping VPN, Portal, Tor Browser, agora-onion, and agora-daemon..."
if [ -x /usr/local/sbin/agora-vpn ]; then
    /usr/local/sbin/agora-vpn disconnect --json >/dev/null 2>&1 || true
fi
if [ -x /opt/agora/viewer/agora_portal.py ]; then
    su - "$AGORA_USER" -c '/opt/agora/viewer/agora_portal.py --quit' >/dev/null 2>&1 || true
fi
pkill -u "$AGORA_USER" -f 'agora_portal\.py|agora-tor-session|torbrowser/tbb' 2>/dev/null || true
sleep 0.5
systemctl disable --now agora-onion.service 2>/dev/null || true
systemctl disable --now nginx.service 2>/dev/null || true
pkill -x tor 2>/dev/null || true
systemctl stop agora-daemon.service 2>/dev/null || true

echo "[2/7] Scrubbing WireGuard profiles, Wi-Fi credentials, node/.onion keys, services, and SQLite DBs..."
rm -rf /var/lib/agora/vpn/profiles/* /var/lib/agora/vpn/state.json
rm -f /run/agora/vpn-active /run/agora/dhcp-resolv.conf /run/agora/svc-bridge.sock /run/agora/onions.json
rm -rf /var/lib/agora/wifi/networks.json /run/agora-wifi/*
rm -rf /var/lib/agora/node/*
rm -rf /var/lib/agora/sites/* 2>/dev/null || true
rm -rf /var/lib/agora/services/* /var/lib/agora/services.json /var/lib/agora/onions.json 2>/dev/null || true
rm -rf /var/lib/agora/onion/* /var/lib/agora-onion/* /run/agora-onion/* 2>/dev/null || true
rm -rf /var/lib/agora/backups/* 2>/dev/null || true
rm -f /run/agora-services/*.sock 2>/dev/null || true
find /var/lib/agora -maxdepth 2 \
    \( -name "*.db" -o -name "*.db-wal" -o -name "*.db-shm" -o -name "*.sqlite*" \) -delete

echo "[3/7] Scrubbing ${AGORA_HOME} user state, backups, browser profiles, Tor bundle, caches, and stray .conf files..."
rm -rf \
    "${AGORA_HOME}/.config/agora" \
    "${AGORA_HOME}/.local/share/agora" \
    "${AGORA_HOME}/.local/share/torbrowser" \
    "${AGORA_HOME}/.config/torbrowser" \
    "${AGORA_HOME}/Tor Browser" \
    "${AGORA_HOME}/.cache/"* \
    "${AGORA_HOME}/.mozilla" \
    "${AGORA_HOME}/.librewolf" \
    "${AGORA_HOME}/.agora-firefox" \
    "${AGORA_HOME}/.thumbnails" \
    "${AGORA_HOME}/.local/share/Trash/"* \
    "${AGORA_HOME}/.local/share/recently-used.xbel"* \
    "${AGORA_HOME}/Downloads/"*
rm -f "${AGORA_HOME}"/*.conf "${AGORA_HOME}/.bash_history" "${AGORA_HOME}/.python_history"
find "${AGORA_HOME}" -maxdepth 2 -type f \
    \( -name 'agora-backup-*' -o -name 'agora-identity-*' -o -name '*.agora-backup*' -o -name '*.agbak' \) \
    -delete 2>/dev/null || true

echo "[4/7] Resetting machine-id, DHCP DUIDs, SSH host keys, apt caches, temp dirs, and logs..."
truncate -s 0 /etc/machine-id
rm -f /var/lib/dbus/machine-id
ln -sf /etc/machine-id /var/lib/dbus/machine-id

rm -rf /var/lib/dhcpcd/* /etc/dhcpcd.duid /var/lib/dhcp/*
rm -f /etc/ssh/ssh_host_*
truncate -s 0 /etc/netns/agora-ns/resolv.conf 2>/dev/null || true

apt-get autoremove --purge -y >/dev/null 2>&1 || true
apt-get clean
rm -rf /var/lib/apt/lists/*

journalctl --rotate >/dev/null 2>&1 || true
journalctl --vacuum-time=1s >/dev/null 2>&1 || true
find /var/log -type f -exec truncate -s 0 {} +
find /tmp /var/tmp -mindepth 1 -maxdepth 1 -exec rm -rf {} + 2>/dev/null || true

echo "[5/7] Zeroing active swap (preserving UUIDs)..."
for dev in $(awk 'NR>1 {print $1}' /proc/swaps); do
    uuid="$(blkid -s UUID -o value "$dev" 2>/dev/null || true)"
    swapoff "$dev"
    if [ -b "$dev" ]; then
        dd if=/dev/zero of="$dev" bs=4M status=progress || true
    elif [ -f "$dev" ]; then
        size_kb=$(( $(stat -c%s "$dev") / 1024 ))
        dd if=/dev/zero of="$dev" bs=1K count="$size_kb" status=progress || true
        chmod 600 "$dev"
    fi
    if [ -n "$uuid" ]; then
        mkswap -U "$uuid" "$dev" >/dev/null
    else
        mkswap "$dev" >/dev/null
    fi
done

echo "[6/7] Zeroing free ext4 space for VDI compaction..."
dd if=/dev/zero of=/zero.fill bs=4M status=progress || true
sync
rm -f /zero.fill
sync

echo "[7/7] Wiping root shell history..."
rm -f /root/.bash_history /root/.python_history

if [ "$DO_POWEROFF" -eq 1 ]; then
    echo "Golden wipe complete. Powering off now (do not reboot before compact/export)..."
    exec poweroff
else
    echo "Golden wipe complete (--no-poweroff set). Run 'poweroff' before compacting."
fi
