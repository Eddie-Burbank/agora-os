#!/usr/bin/env bash
set -euo pipefail

# Must be run as root (via sudo)
if [[ $EUID -ne 0 ]]; then
   echo "Run this script with sudo."
   exit 1
fi

DESKTOP_USER="${SUDO_USER:-$(id -nu 1000)}"
DESKTOP_HOME=$(getent passwd "$DESKTOP_USER" | cut -d: -f6)
NS_NAME="agora-ns"
SOCKET_DIR="/run/agora"
SANDBOX_PUBLIC="/var/lib/agora/public"

echo "[1/5] Setting up agora-net user and agora group..."
getent group agora >/dev/null || groupadd --system agora
id -u agora-net >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin -g agora agora-net
usermod -aG agora "$DESKTOP_USER"

echo "[2/5] Preparing Unix socket bridge directory ($SOCKET_DIR)..."
mkdir -p "$SOCKET_DIR"
chown agora-net:agora "$SOCKET_DIR"
chmod 0770 "$SOCKET_DIR"

echo "[3/5] Setting up read-only bind mount for $DESKTOP_HOME/Agora..."
mkdir -p "$DESKTOP_HOME/Agora"/{My-Sites,Videos,Pictures,Documents,Music,Software} "$SANDBOX_PUBLIC"
chown -R "$DESKTOP_USER:$DESKTOP_USER" "$DESKTOP_HOME/Agora"

if ! mountpoint -q "$SANDBOX_PUBLIC"; then
    mount --bind "$DESKTOP_HOME/Agora" "$SANDBOX_PUBLIC"
    mount -o remount,ro,bind,nosuid,nodev,noexec "$SANDBOX_PUBLIC"
fi

echo "[4/5] Detecting primary network interface..."
IFACE=""
for i in {1..10}; do
    IFACE=$(ip route show default | awk '/default/ {print $5; exit}')
    [[ -n "$IFACE" ]] && break
    sleep 1
done
if [[ -z "$IFACE" ]]; then
    echo "No default network interface found on host after 10s."
    exit 1
fi

echo "[5/5] Creating network namespace ($NS_NAME) and moving $IFACE inside..."
ip netns list | grep -qw "$NS_NAME" || ip netns add "$NS_NAME"

# Release host DHCP lease if active before moving the NIC
pkill -f "dhcpcd.*$IFACE" 2>/dev/null || true
pkill -f "dhclient.*$IFACE" 2>/dev/null || true

# Move interface into the isolated namespace
ip link set "$IFACE" netns "$NS_NAME"

# Bring up loopback and NIC inside the namespace
ip netns exec "$NS_NAME" ip link set lo up
ip netns exec "$NS_NAME" ip link set "$IFACE" up

# Grab a fresh DHCP lease inside the namespace (Debian 13 defaults to dhcpcd)
if command -v dhcpcd >/dev/null 2>&1; then
    ip netns exec "$NS_NAME" dhcpcd -4 "$IFACE"
elif command -v dhclient >/dev/null 2>&1; then
    ip netns exec "$NS_NAME" dhclient -4 "$IFACE"
else
    echo "Warning: No DHCP client found. Install dhcpcd-base."
    exit 1
fi

# Load nftables firewall inside the isolated namespace
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ip netns exec "$NS_NAME" nft -f "$SCRIPT_DIR/agora-ns.nft"

echo "Done! Host desktop is now isolated from the network."