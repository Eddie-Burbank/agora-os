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
    echo "WireGuard/Wi-Fi profiles, published services, Agora-Store apps & sandboxes,"
    echo "on-demand Wine packages & prefixes, SQLite DBs, Tor Browser bundle, user caches,"
    echo "logs, swap, and free disk space on this VM."
    read -r -p "Type 'WIPE AGORA' to proceed: " confirm
    if [ "$confirm" != "WIPE AGORA" ]; then
        echo "Aborted."
        exit 1
    fi
fi

echo "[1/7] Stopping VPN, Portal, Store, sandboxes, Wine, Tor Browser, agora-onion, and agora-daemon..."
if [ -x /usr/local/sbin/agora-vpn ]; then
    /usr/local/sbin/agora-vpn disconnect --json >/dev/null 2>&1 || true
fi
if [ -x /opt/agora/viewer/agora_portal.py ]; then
    su - "$AGORA_USER" -c '/opt/agora/viewer/agora_portal.py --quit' >/dev/null 2>&1 || true
fi
pkill -u "$AGORA_USER" -f 'agora_portal\.py|agora_store\.py|agora-tor-session|torbrowser/tbb' 2>/dev/null || true
pkill -u "$AGORA_USER" -f 'agora_wine_gui\.py|wineserver|agora-wine-entry' 2>/dev/null || true
pkill -u "$AGORA_USER" -x bwrap 2>/dev/null || true
sleep 0.5
systemctl disable --now agora-onion.service 2>/dev/null || true
systemctl disable --now nginx.service 2>/dev/null || true
pkill -x tor 2>/dev/null || true
systemctl stop agora-daemon.service 2>/dev/null || true
systemctl stop agora-daemon.service.d 2>/dev/null || true
systemctl disable --now \
    agora-paste.service \
    agora-drop.service \
    agora-board.service \
    agora-card.service 2>/dev/null || true
systemctl disable --now \
    agora-blog.service \
    agora-gallery.service \
    agora-wiki.service \
    agora-poll.service \
    agora-git.service \
    agora-bookmarks.service 2>/dev/null || true

# --- Local LLM / Voice Assistant (keep CPU binaries, scripts & tray UI) ---
echo "[*] Scrubbing local LLM weights, voice models, and build caches..."

pkill -f '^/usr/bin/python3 /opt/agora/assistant/agora_tray\.py' 2>/dev/null || true
systemctl disable --now agora-llm.service 2>/dev/null || true

# Remove GPU device-group drop-in if tested on the build VM
if [[ -f /etc/systemd/system/agora-llm.service.d/gpu.conf ]]; then
  rm -f /etc/systemd/system/agora-llm.service.d/gpu.conf
  rmdir --ignore-fail-on-non-empty /etc/systemd/system/agora-llm.service.d 2>/dev/null || true
  systemctl daemon-reload 2>/dev/null || true
fi

# Scrub downloaded weights/voices/configs (keep 2770 root:agora dirs intact)
for d in /var/lib/agora/llm/models \
         /var/lib/agora/llm/whisper \
         /var/lib/agora/llm/voices \
         /var/lib/agora/llm/kokoro; do
  if [[ -d "$d" ]]; then
    find "$d" -mindepth 1 -delete
  fi
done
rm -f /var/lib/agora/llm/config.json \
      /var/lib/agora/llm/config.json.tmp \
      /var/lib/agora/llm/manifest.json \
      /var/lib/agora/llm/manifest.json.tmp
rm -rf /run/agora-llm/* /tmp/agora-stt-* /tmp/agora-tts-* /tmp/stt-*.wav

# Scrub per-user RAG DB and llama.cpp / whisper.cpp build trees
rm -rf /home/*/.cache/agora-assistant \
       /home/*/.cache/agora-llm-build \
       /root/.cache/agora-llm-build \
       /var/cache/agora-llm-build

#Optional: uncomment to strip opt-in Kokoro venv & GPU backends from the lean .ova
rm -rf /opt/agora/llm/kokoro-venv \
        /opt/agora/llm/bin/llama-server-vulkan \
        /opt/agora/llm/bin/llama-server-cuda \
        /etc/apt/sources.list.d/agora-nonfree.sources

# Optional: clear saved WirePlumber state (e.g. build VM USB mic defaults)
rm -rf /home/*/.local/state/wireplumber

echo "[2/7] Scrubbing WireGuard profiles, Wi-Fi credentials, node/.onion keys, services, and SQLite DBs..."
rm -rf /var/lib/agora/vpn/profiles/* /var/lib/agora/vpn/state.json
rm -f /run/agora/vpn-active /run/agora/dhcp-resolv.conf /run/agora/svc-bridge.sock /run/agora/onions.json
rm -rf /var/lib/agora/wifi/networks.json /var/lib/agora-wifi/*
rm -f /var/lib/agora/card/snapshot.json /var/lib/agora/card/.snapshot.*.tmp 2>/dev/null || true
rm -f /run/agora-services/*/*.sock 2>/dev/null || true
rm -rf /var/lib/agora/node/*
rm -rf /var/lib/agora/sites/* 2>/dev/null || true
rm -rf /var/lib/agora/services/* /var/lib/agora/services.json /var/lib/agora/onions.json 2>/dev/null || true
rm -rf /var/lib/agora/onion/* /var/lib/agora-onion/* /run/agora-onion/* 2>/dev/null || true
rm -rf /var/lib/agora/drop/inbox/* /var/lib/agora/drop/outbox/* 2>/dev/null || true
rm -rf /var/lib/agora/blog/* /var/lib/agora/gallery/* /var/lib/agora/wiki/* \
       /var/lib/agora/poll/* /var/lib/agora/git/* /var/lib/agora/bookmarks/* 2>/dev/null || true
rm -rf /var/lib/agora/board/* 2>/dev/null || true
rm -rf /var/lib/agora/backups/* 2>/dev/null || true
rm -f /run/agora-services/*.sock 2>/dev/null || true
find /var/lib/agora -maxdepth 2 \
    \( -name "*.db" -o -name "*.db-wal" -o -name "*.db-shm" -o -name "*.sqlite*" \) -delete
find /var/lib/agora -type f \( -name 'secret.key' -o -name 'secret.key.*' \) -size 0c -delete

echo "[3/7] Scrubbing ${AGORA_HOME} user state, sandboxes, Wine prefixes, backups, browser profiles, Tor bundle, caches, and stray .conf files..."
rm -rf \
    "${AGORA_HOME}/.config/agora" \
    "${AGORA_HOME}/.local/share/agora" \
    "${AGORA_HOME}/.agora-sandboxes" \
    "${AGORA_HOME}/.agora-wine-prefixes" \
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

echo "[4/7] Purging Agora-Store & on-demand Wine apps, resetting machine-id, DHCP DUIDs, SSH host keys, apt caches, temp dirs, and logs..."
if [ -d /usr/local/share/applications ]; then
    while IFS= read -r desktop_file; do
        [ -n "$desktop_file" ] && rm -f "$desktop_file"
    done < <(grep -rl 'X-Agora-Store-Managed=true' /usr/local/share/applications 2>/dev/null || true)
    update-desktop-database /usr/local/share/applications 2>/dev/null || true
fi

if [ -f /opt/agora/store/catalog.json ]; then
    mapfile -t STORE_PKGS < <(python3 - <<'PY'
import json, subprocess
from pathlib import Path

try:
    data = json.loads(Path("/opt/agora/store/catalog.json").read_text(encoding="utf-8"))
except Exception:
    raise SystemExit(0)

pkgs = []
for app in (data.get("apps") or {}).values():
    for pkg in app.get("apt_packages") or []:
        if isinstance(pkg, str) and pkg not in pkgs:
            pkgs.append(pkg)

for pkg in pkgs:
    res = subprocess.run(
        ["/usr/bin/dpkg-query", "-W", "-f=${db:Status-Status}\n", pkg],
        capture_output=True, text=True, check=False,
    )
    if res.returncode == 0 and res.stdout.strip() == "installed":
        print(pkg)
PY
    )
    if [ "${#STORE_PKGS[@]}" -gt 0 ]; then
        echo "  Purging Store packages: ${STORE_PKGS[*]}"
        DEBIAN_FRONTEND=noninteractive apt-get purge -y -- "${STORE_PKGS[@]}" >/dev/null 2>&1 || true
    fi
fi

# Purge on-demand Wine packages if tested on the build VM (keeps agora-wine launcher & GUI in .ova)
WINE_PKGS=()
for wpkg in wine wine64 wine32:i386 libwine libwine:i386; do
    if dpkg-query -W -f='${db:Status-Status}\n' "$wpkg" 2>/dev/null | grep -qx 'installed'; then
        WINE_PKGS+=("$wpkg")
    fi
done
if [ "${#WINE_PKGS[@]}" -gt 0 ]; then
    echo "  Purging on-demand Wine packages: ${WINE_PKGS[*]}"
    DEBIAN_FRONTEND=noninteractive apt-get purge -y -- "${WINE_PKGS[@]}" >/dev/null 2>&1 || true
fi

truncate -s 0 /etc/machine-id
rm -f /var/lib/dbus/machine-id
ln -sf /etc/machine-id /var/lib/dbus/machine-id

rm -rf /var/lib/dhcpcd/* /etc/dhcpcd.duid /var/lib/dhcp/*
rm -f /etc/ssh/ssh_host_*
truncate -s 0 /etc/netns/agora-ns/resolv.conf 2>/dev/null || true

DEBIAN_FRONTEND=noninteractive apt-get autoremove --purge -y >/dev/null 2>&1 || true

# Remove i386 foreign architecture only after autoremove confirms no :i386 packages remain
if dpkg --print-foreign-architectures 2>/dev/null | grep -qx 'i386'; then
    if ! dpkg-query -W -f='${Architecture} ${db:Status-Status}\n' 2>/dev/null | grep -qx 'i386 installed'; then
        echo "  Removing unused i386 foreign architecture..."
        dpkg --remove-architecture i386 >/dev/null 2>&1 || true
    fi
fi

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
