#!/usr/bin/env bash
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
    echo "Run this script with sudo."
    exit 1
fi

[ -r /etc/default/agora-cage ] && source /etc/default/agora-cage

DESKTOP_USER="${SUDO_USER:-$(id -nu 1000)}"
DESKTOP_HOME="$(getent passwd "$DESKTOP_USER" | cut -d: -f6)"
NS_NAME="agora-ns"
SOCKET_DIR="/run/agora"
SANDBOX_PUBLIC="/var/lib/agora/public"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "[1/5] Ensuring agora-net user and agora group..."
getent group agora >/dev/null || groupadd --system agora
id -u agora-net >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin -g agora agora-net
usermod -aG agora "$DESKTOP_USER"

echo "[2/5] Preparing Unix socket bridge directory ($SOCKET_DIR)..."
mkdir -p "$SOCKET_DIR"
chown agora-net:agora "$SOCKET_DIR"
chmod 0770 "$SOCKET_DIR"

echo "[3/5] Ensuring read-only bind mount for $DESKTOP_HOME/Agora..."
mkdir -p "$SANDBOX_PUBLIC"
if [[ ! -d "$DESKTOP_HOME/Agora" ]]; then
    mkdir -p "$DESKTOP_HOME/Agora"
    chown "$DESKTOP_USER:$DESKTOP_USER" "$DESKTOP_HOME/Agora"
fi
for sub in My-Sites Videos Pictures Documents Music Software; do
    if [[ ! -d "$DESKTOP_HOME/Agora/$sub" ]]; then
        mkdir -p "$DESKTOP_HOME/Agora/$sub"
        chown "$DESKTOP_USER:$DESKTOP_USER" "$DESKTOP_HOME/Agora/$sub"
    fi
done

if ! mountpoint -q "$SANDBOX_PUBLIC"; then
    mount --bind "$DESKTOP_HOME/Agora" "$SANDBOX_PUBLIC"
    mount -o remount,ro,bind,nosuid,nodev,noexec "$SANDBOX_PUBLIC"
fi

echo "[4/5] Preparing namespace ($NS_NAME) and firewall before bringing NIC up..."
ip netns list | awk '{print $1}' | grep -qx "$NS_NAME" || ip netns add "$NS_NAME"
ip netns exec "$NS_NAME" ip link set lo up
mkdir -p "/etc/netns/$NS_NAME"
touch "/etc/netns/$NS_NAME/resolv.conf"
chmod 0644 "/etc/netns/$NS_NAME/resolv.conf"
NFT_NS_FILE=""
for cand in "$SCRIPT_DIR/agora-ns.nft" /opt/agora/sandbox/agora-ns.nft /etc/nftables.d/agora-ns.nft; do
    if [[ -f "$cand" ]]; then
        NFT_NS_FILE="$cand"
        break
    fi
done
if [[ -z "$NFT_NS_FILE" ]]; then
    echo "Error: agora-ns.nft not found."
    exit 1
fi
ip netns exec "$NS_NAME" nft -f "$NFT_NS_FILE"

# Idempotency: if agora-ns already holds a non-loopback NIC, leave it intact.
EXISTING_NS_NIC="$(ip netns exec "$NS_NAME" ip -o link show | awk -F': ' '$2 != "lo" {print $2; exit}' | cut -d@ -f1)"
if [[ -n "$EXISTING_NS_NIC" ]]; then
    echo "[5/5] Namespace $NS_NAME already holds $EXISTING_NS_NIC; firewall reloaded."
    exit 0
fi

find_primary_iface() {
    if [[ -n "${AGORA_PRIMARY_IFACE:-}" && -e "/sys/class/net/${AGORA_PRIMARY_IFACE}" ]]; then
        echo "$AGORA_PRIMARY_IFACE"
        return 0
    fi
    local candidates=()
    for net_path in /sys/class/net/*; do
        [[ -e "$net_path" ]] || continue
        local name real_dev
        name="$(basename "$net_path")"
        [[ "$name" = "lo" ]] && continue
        real_dev="$(readlink -f "$net_path" 2>/dev/null || true)"
        case "$real_dev" in
            /sys/devices/virtual/*|"") continue ;;
        esac
        [[ -e "${net_path}/device" ]] || continue
        # Prefer wired NICs; Wi-Fi radios require iw + wpa_supplicant inside agora-ns
        [[ -d "${net_path}/phy80211" ]] && continue
        candidates+=("$name")
    done
    if [[ ${#candidates[@]} -gt 0 ]]; then
        printf '%s\n' "${candidates[@]}" | LC_ALL=C sort | head -n 1
        return 0
    fi
    return 1
}

IFACE=""
for _ in {1..5}; do
    if IFACE="$(find_primary_iface)"; then
        break
    fi
    sleep 1
done
if [[ -z "$IFACE" ]]; then
    echo "[5/5] No wired primary NIC found; cage ready for Wi-Fi via agora-sweep-nics / agora-wifi."
    exit 0
fi

echo "[5/5] Moving $IFACE directly into $NS_NAME and starting DHCP inside cage..."
command -v dhcpcd >/dev/null 2>&1 && dhcpcd -x "$IFACE" 2>/dev/null || true
ip link set "$IFACE" down 2>/dev/null || true
ip link set "$IFACE" netns "$NS_NAME"
ip netns exec "$NS_NAME" ip link set "$IFACE" up

if command -v dhcpcd >/dev/null 2>&1; then
    ip netns exec "$NS_NAME" dhcpcd -4 --nohook resolv.conf "$IFACE"
    DNS_RAW=""
    for _ in {1..10}; do
        DNS_RAW="$(
            {
                ip netns exec "$NS_NAME" dhcpcd -4 -U "$IFACE" 2>/dev/null || \
                ip netns exec "$NS_NAME" dhcpcd -U "$IFACE" 2>/dev/null || \
                true
            } | awk -F= '/^(new_)?domain_name_servers=/{print $2; exit}' | tr -d "'\""
        )"
        [[ -n "$DNS_RAW" ]] && break
        sleep 0.5
    done
    if [[ -n "$DNS_RAW" ]]; then
        {
            for dns_ip in $DNS_RAW; do
                echo "nameserver $dns_ip"
            done
        } > "/etc/netns/$NS_NAME/resolv.conf"
        chmod 0644 "/etc/netns/$NS_NAME/resolv.conf"
    fi
elif command -v dhclient >/dev/null 2>&1; then
    ip netns exec "$NS_NAME" dhclient -4 "$IFACE"
else
    echo "Error: No DHCP client found. Install dhcpcd-base."
    exit 1
fi

echo "Done! Firewall loaded prior to DHCP; host desktop remains isolated."
