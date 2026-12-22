#!/usr/bin/env bash
set -uo pipefail

PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
NS="${AGORA_NETNS:-agora-ns}"
IP_BIN="$(command -v ip || echo /usr/sbin/ip)"
IW_BIN="$(command -v iw || true)"

log() {
    echo "[agora-sweep-nics] $*" >&2
}

ns_ready=0
if "$IP_BIN" netns list | awk '{print $1}' | grep -qx "$NS"; then
    ns_ready=1
fi

for net_path in /sys/class/net/*; do
    [ -e "$net_path" ] || continue
    iface="$(basename "$net_path")"

    # Never touch loopback or software/virtual netdevs (veth, tun, bridge, dummy, etc.)
    [ "$iface" = "lo" ] && continue
    real_dev="$(readlink -f "$net_path" 2>/dev/null || true)"
    case "$real_dev" in
        /sys/devices/virtual/mac80211_hwsim/*) ;;
        /sys/devices/virtual/*|"") continue ;;
    esac
    [ -e "${net_path}/device" ] || continue

    # Re-check in case moving a previous phy80211 radio already removed a sibling vif
    [ -e "/sys/class/net/${iface}" ] || continue

    # Wi-Fi interfaces must move by wiphy radio so no secondary vifs stay behind
    if [ -d "/sys/class/net/${iface}/phy80211" ]; then
        phy="$(basename "$(readlink -f "/sys/class/net/${iface}/phy80211")")"
        "$IP_BIN" link set "$iface" down 2>/dev/null || true
        if [ "$ns_ready" -eq 1 ] && [ -n "$IW_BIN" ] && [ -x "$IW_BIN" ]; then
            if "$IW_BIN" phy "$phy" set netns name "$NS"; then
                log "Moved Wi-Fi radio ${phy} (via ${iface}) into ${NS} (kept down)."
            if [ -f /var/lib/agora/wifi/networks.json ] && [ -x /usr/local/sbin/agora-wifi ]; then
                systemctl --no-block start agora-wifi-autoconnect.service 2>/dev/null || true
            fi
            else
                log "WARN: Failed to move ${phy}; keeping ${iface} DOWN in root netns."
                "$IP_BIN" link set "$iface" down 2>/dev/null || true
            fi
        else
            log "FAIL-CLOSED: ${NS} missing or iw not installed; keeping ${iface} (${phy}) DOWN in root netns."
        fi
        continue
    fi

    # Wired / USB-Ethernet / PCI / virtio NICs
    "$IP_BIN" link set "$iface" down 2>/dev/null || true
    if [ "$ns_ready" -eq 1 ]; then
        if "$IP_BIN" link set "$iface" netns "$NS"; then
            "$IP_BIN" netns exec "$NS" "$IP_BIN" link set "$iface" down 2>/dev/null || true
            log "Moved ${iface} into ${NS} (kept down)."
        else
            log "WARN: Failed to move ${iface}; keeping DOWN in root netns."
            "$IP_BIN" link set "$iface" down 2>/dev/null || true
        fi
    else
        log "FAIL-CLOSED: ${NS} missing; keeping ${iface} DOWN in root netns."
    fi
done

exit 0