#!/usr/bin/python3 -I
"""Agora OS caged WireGuard VPN manager — runs strictly inside agora-ns.

Security boundaries:
- Never shells out to wg-quick (blocks PreUp/PostUp/PreDown/PostDown execution).
- Strict key allowlist parser for WireGuard .conf payloads.
- Reads .conf/JSON payloads exclusively from stdin (never accepts arbitrary file paths as root).
- Feeds private/preshared keys directly to `wg setconf wg0 /dev/stdin` with no temp files.
- Enforces a fail-closed sibling nftables table (`inet agora_vpn_killswitch`) inside agora-ns.
"""
import argparse
import base64
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

os.environ["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

_IFACE_RE = re.compile(r"^[A-Za-z0-9_.-]{1,15}$")
_PROFILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\.?$")
_IPV4_RE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")

_RAW_NS = os.environ.get("AGORA_NETNS", "agora-ns")
NS_NAME = _RAW_NS if _IFACE_RE.match(_RAW_NS) else "agora-ns"

VPN_DIR = Path("/var/lib/agora/vpn")
PROFILES_DIR = VPN_DIR / "profiles"
STATE_PATH = VPN_DIR / "state.json"
RUN_DIR = Path("/run/agora")
VPN_ACTIVE_FILE = RUN_DIR / "vpn-active"
DHCP_RESOLV_STASH = RUN_DIR / "dhcp-resolv.conf"
NS_RESOLV_DIR = Path(f"/etc/netns/{NS_NAME}")
NS_RESOLV_FILE = NS_RESOLV_DIR / "resolv.conf"

WG_IFACE = "wg0"
WG_FWMARK = 0xCA6E
WG_FWMARK_HEX = f"0x{WG_FWMARK:x}"
WG_TABLE = 51820
WG_RULE_PRIO_SUPPRESS = 990
WG_RULE_PRIO_MARK = 1000
NFT_KS_TABLE = "agora_vpn_killswitch"

_INTERFACE_KEYS = {"privatekey", "address", "dns", "mtu"}
_PEER_KEYS = {"publickey", "presharedkey", "endpoint", "allowedips", "persistentkeepalive"}
_FORBIDDEN_HOOK_KEYS = {"preup", "postup", "predown", "postdown", "saveconfig", "table"}


def _bin(name: str) -> str | None:
    return shutil.which(name)


def _run(
    cmd: list[str],
    timeout: int = 15,
    check: bool = False,
    stdin_text: str | None = None,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        input=stdin_text,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=check,
    )


def _ns(
    cmd: list[str],
    timeout: int = 15,
    check: bool = False,
    stdin_text: str | None = None,
) -> subprocess.CompletedProcess:
    ip_bin = _bin("ip") or "/usr/sbin/ip"
    return _run(
        [ip_bin, "netns", "exec", NS_NAME, *cmd],
        timeout=timeout,
        check=check,
        stdin_text=stdin_text,
    )


def _ensure_dirs() -> None:
    VPN_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(VPN_DIR, 0o700)
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(PROFILES_DIR, 0o700)
    # Do not chmod RUN_DIR if it already exists (shared with agora-daemon's daemon.sock)
    if not RUN_DIR.exists():
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        os.chmod(RUN_DIR, 0o755)
    NS_RESOLV_DIR.mkdir(parents=True, exist_ok=True)
    if not NS_RESOLV_FILE.exists():
        NS_RESOLV_FILE.write_text("", encoding="utf-8")
        os.chmod(NS_RESOLV_FILE, 0o644)


def _missing_tools() -> list[str]:
    return [t for t in ("ip", "wg", "nft", "sysctl") if not _bin(t)]


def _ns_exists() -> bool:
    ip_bin = _bin("ip") or "/usr/sbin/ip"
    r = _run([ip_bin, "netns", "list"])
    return r.returncode == 0 and any(
        line.split()[0] == NS_NAME for line in r.stdout.splitlines() if line.strip()
    )


def _validate_profile_name(name: str) -> str:
    clean = (name or "").strip()
    if not _PROFILE_RE.match(clean):
        raise ValueError(
            "Profile name must be 1-64 chars (letters, digits, '.', '_', '-') starting with a letter or digit."
        )
    return clean


def _profile_path(name: str) -> Path:
    return PROFILES_DIR / f"{_validate_profile_name(name)}.json"


def _write_json_atomic(path: Path, data: dict, mode: int = 0o600) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)
    os.chmod(path, mode)


def _load_state() -> dict:
    default = {
        "active_profile": "",
        "kill_switch": True,
        "autoconnect": False,
        "autoconnect_profile": "",
    }
    if not STATE_PATH.is_file():
        return default
    try:
        raw = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {
                "active_profile": str(raw.get("active_profile", "")),
                "kill_switch": bool(raw.get("kill_switch", True)),
                "autoconnect": bool(raw.get("autoconnect", False)),
                "autoconnect_profile": str(raw.get("autoconnect_profile", "")),
            }
    except Exception:
        pass
    return default


def _save_state(state: dict) -> None:
    _ensure_dirs()
    _write_json_atomic(STATE_PATH, state, mode=0o600)


def _load_profile(name: str) -> dict:
    p = _profile_path(name)
    if not p.is_file():
        raise FileNotFoundError(f"VPN profile '{name}' not found.")
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Corrupt VPN profile '{name}'.")
    return data


def _public_profile_view(data: dict, active_name: str = "") -> dict:
    return {
        "name": str(data.get("name", "")),
        "endpoint_host": str(data.get("endpoint_host", "")),
        "endpoint_port": int(data.get("endpoint_port", 0)),
        "ipv4_addresses": list(data.get("ipv4_addresses", [])),
        "ipv6_addresses": list(data.get("ipv6_addresses", [])),
        "dns": list(data.get("dns", [])),
        "mtu": int(data.get("mtu", 1420)),
        "allowed_ips": list(data.get("allowed_ips", [])),
        "persistent_keepalive": int(data.get("persistent_keepalive", 25)),
        "has_preshared_key": bool(data.get("preshared_key")),
        "public_key": str(data.get("public_key", "")),
        "imported_at": int(data.get("imported_at", 0)),
        "last_used": int(data.get("last_used", 0)),
        "active": bool(active_name and data.get("name") == active_name),
    }


def _validate_wg_key(label: str, val: str) -> str:
    key = val.strip()
    try:
        raw = base64.b64decode(key, validate=True)
    except Exception as exc:
        raise ValueError(f"{label} is not valid base64.") from exc
    if len(raw) != 32:
        raise ValueError(f"{label} must decode to exactly 32 bytes.")
    return key


def _parse_endpoint(raw: str) -> tuple[str, int]:
    ep = raw.strip()
    if not ep:
        raise ValueError("Peer Endpoint is required.")
    if ep.startswith("["):
        m = re.match(r"^\[([^\]]+)\]:(\d{1,5})$", ep)
        if not m:
            raise ValueError(f"Invalid IPv6 Endpoint format: {ep}")
        host, port_s = m.group(1), m.group(2)
        ipaddress.IPv6Address(host)
    else:
        if ":" not in ep:
            raise ValueError(f"Endpoint must include :port (got '{ep}').")
        host, port_s = ep.rsplit(":", 1)
        host = host.strip()
        try:
            ipaddress.ip_address(host)
        except ValueError:
            if not _HOST_RE.match(host) or len(host) > 253:
                raise ValueError(f"Invalid Endpoint hostname or IP: {host}")
    port = int(port_s)
    if port < 1 or port > 65535:
        raise ValueError(f"Endpoint port out of range: {port}")
    return host, port


def _parse_wg_conf(conf_text: str, name: str) -> dict:
    clean_name = _validate_profile_name(name)
    if not conf_text or len(conf_text) > 65536:
        raise ValueError("WireGuard config is empty or exceeds 64 KiB limit.")
    if "\x00" in conf_text:
        raise ValueError("WireGuard config contains NUL bytes.")

    section = ""
    iface_kv: dict[str, str] = {}
    peer_kv: dict[str, str] = {}
    peer_blocks = 0
    iface_blocks = 0

    for lineno, raw_line in enumerate(conf_text.splitlines(), start=1):
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            sec_name = line[1:-1].strip().lower()
            if sec_name == "interface":
                iface_blocks += 1
                if iface_blocks > 1:
                    raise ValueError(f"Line {lineno}: multiple [Interface] sections are not allowed.")
                section = "interface"
            elif sec_name == "peer":
                peer_blocks += 1
                if peer_blocks > 1:
                    raise ValueError(f"Line {lineno}: multiple [Peer] sections are not supported.")
                section = "peer"
            else:
                raise ValueError(f"Line {lineno}: unsupported section '[{sec_name}]'.")
            continue

        if "=" not in line or not section:
            raise ValueError(f"Line {lineno}: malformed directive outside a valid section.")

        raw_k, raw_v = line.split("=", 1)
        key = raw_k.strip().lower()
        val = raw_v.strip()

        if key in _FORBIDDEN_HOOK_KEYS:
            raise ValueError(
                f"Line {lineno}: directive '{raw_k.strip()}' is blocked for security (no shell hooks or custom routing tables)."
            )

        if section == "interface":
            if key not in _INTERFACE_KEYS:
                raise ValueError(f"Line {lineno}: unsupported [Interface] directive '{raw_k.strip()}'.")
            if key in ("address", "dns") and key in iface_kv:
                iface_kv[key] = iface_kv[key] + "," + val
            else:
                iface_kv[key] = val
        elif section == "peer":
            if key not in _PEER_KEYS:
                raise ValueError(f"Line {lineno}: unsupported [Peer] directive '{raw_k.strip()}'.")
            if key == "allowedips" and key in peer_kv:
                peer_kv[key] = peer_kv[key] + "," + val
            else:
                peer_kv[key] = val

    if iface_blocks != 1 or peer_blocks != 1:
        raise ValueError("WireGuard config must contain exactly one [Interface] and one [Peer] section.")

    if "privatekey" not in iface_kv:
        raise ValueError("[Interface] PrivateKey is required.")
    private_key = _validate_wg_key("PrivateKey", iface_kv["privatekey"])

    if "address" not in iface_kv:
        raise ValueError("[Interface] Address is required.")
    ipv4_addrs: list[str] = []
    ipv6_addrs: list[str] = []
    for tok in (t.strip() for t in iface_kv["address"].split(",") if t.strip()):
        iface_ip = ipaddress.ip_interface(tok)
        if iface_ip.version == 4:
            ipv4_addrs.append(str(iface_ip))
        else:
            ipv6_addrs.append(str(iface_ip))
    if not ipv4_addrs and not ipv6_addrs:
        raise ValueError("[Interface] Address must include at least one valid CIDR.")

    dns_servers: list[str] = []
    if "dns" in iface_kv:
        for tok in (t.strip() for t in iface_kv["dns"].split(",") if t.strip()):
            ip_obj = ipaddress.ip_address(tok)
            ip_s = str(ip_obj)
            if ip_s not in dns_servers:
                dns_servers.append(ip_s)

    mtu = 1420
    if "mtu" in iface_kv:
        try:
            mtu = int(iface_kv["mtu"])
        except ValueError as exc:
            raise ValueError("MTU must be an integer.") from exc
        if mtu < 1280 or mtu > 1500:
            raise ValueError("MTU must be between 1280 and 1500.")

    if "publickey" not in peer_kv:
        raise ValueError("[Peer] PublicKey is required.")
    public_key = _validate_wg_key("PublicKey", peer_kv["publickey"])

    preshared_key = ""
    if "presharedkey" in peer_kv and peer_kv["presharedkey"]:
        preshared_key = _validate_wg_key("PresharedKey", peer_kv["presharedkey"])

    if "endpoint" not in peer_kv:
        raise ValueError("[Peer] Endpoint is required.")
    ep_host, ep_port = _parse_endpoint(peer_kv["endpoint"])

    if "allowedips" not in peer_kv:
        raise ValueError("[Peer] AllowedIPs is required (e.g. 0.0.0.0/0, ::/0).")
    allowed_ips: list[str] = []
    has_v4_default = False
    has_v6_default = False
    for tok in (t.strip() for t in peer_kv["allowedips"].split(",") if t.strip()):
        net = ipaddress.ip_network(tok, strict=False)
        net_s = str(net)
        if net_s not in allowed_ips:
            allowed_ips.append(net_s)
        if net_s == "0.0.0.0/0":
            has_v4_default = True
        elif net_s == "::/0":
            has_v6_default = True

    if not has_v4_default and not has_v6_default:
        raise ValueError("AllowedIPs must include 0.0.0.0/0 (or ::/0) for full-tunnel VPN routing.")

    keepalive = 25
    if "persistentkeepalive" in peer_kv:
        try:
            keepalive = int(peer_kv["persistentkeepalive"])
        except ValueError as exc:
            raise ValueError("PersistentKeepalive must be an integer.") from exc
        if keepalive < 0 or keepalive > 65535:
            raise ValueError("PersistentKeepalive must be between 0 and 65535.")

    now = int(time.time())
    return {
        "name": clean_name,
        "private_key": private_key,
        "public_key": public_key,
        "preshared_key": preshared_key,
        "endpoint_host": ep_host,
        "endpoint_port": ep_port,
        "ipv4_addresses": ipv4_addrs,
        "ipv6_addresses": ipv6_addrs,
        "dns": dns_servers,
        "mtu": mtu,
        "allowed_ips": allowed_ips,
        "persistent_keepalive": keepalive,
        "imported_at": now,
        "last_used": 0,
    }


def _resolve_endpoint_in_ns(host: str) -> str:
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        pass

    py = (
        "import json, socket, sys; "
        "host = sys.argv[1]; "
        "ips = []; "
        "for fam in (socket.AF_INET, socket.AF_INET6):\n"
        "  try:\n"
        "    res = socket.getaddrinfo(host, None, fam, socket.SOCK_DGRAM)\n"
        "    for item in res:\n"
        "      ip = item[4][0]\n"
        "      if ip not in ips: ips.append(ip)\n"
        "  except OSError:\n"
        "    pass\n"
        "print(json.dumps(ips))"
    )
    r = _ns(["/usr/bin/python3", "-I", "-c", py, host], timeout=10)
    if r.returncode != 0:
        raise RuntimeError(f"Failed to resolve endpoint '{host}' inside {NS_NAME}.")
    try:
        ips = json.loads(r.stdout.strip() or "[]")
    except Exception as exc:
        raise RuntimeError(f"Invalid resolver response for '{host}'.") from exc
    if not ips:
        raise RuntimeError(
            f"Could not resolve '{host}' inside {NS_NAME}. "
            "If the kill switch is armed while disconnected, disarm it or use an IP endpoint."
        )
    # Validate resolved literal strictly before embedding in nftables
    return str(ipaddress.ip_address(ips[0]))


def _get_ns_dns() -> list[str]:
    if not NS_RESOLV_FILE.is_file():
        return []
    out: list[str] = []
    for line in NS_RESOLV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and parts[0] == "nameserver":
            try:
                ip_s = str(ipaddress.ip_address(parts[1]))
                if ip_s not in out:
                    out.append(ip_s)
            except ValueError:
                pass
    return out


def _write_ns_resolv_inplace(nameservers: list[str]) -> None:
    _ensure_dirs()
    body = "".join(f"nameserver {ip}\n" for ip in nameservers)
    with NS_RESOLV_FILE.open("w", encoding="utf-8") as f:
        f.write(body)
    os.chmod(NS_RESOLV_FILE, 0o644)


def _stash_current_dhcp_dns_if_clear() -> None:
    """Preserve current DHCP resolv.conf before VPN overwrites it (for first-run clean restore)."""
    if VPN_ACTIVE_FILE.exists():
        return
    cur = _get_ns_dns()
    if cur:
        _ensure_dirs()
        body = "".join(f"nameserver {ip}\n" for ip in cur)
        DHCP_RESOLV_STASH.write_text(body, encoding="utf-8")
        os.chmod(DHCP_RESOLV_STASH, 0o644)


def _extract_dhcpcd_dns_fallback() -> list[str]:
    dhcpcd = _bin("dhcpcd")
    if not dhcpcd:
        return []
    r = _ns(["ip", "-j", "-4", "route", "show", "default"])
    ifaces: list[str] = []
    if r.returncode == 0:
        try:
            for rt in json.loads(r.stdout) or []:
                dev = str(rt.get("dev", ""))
                if dev and dev != WG_IFACE and _IFACE_RE.match(dev) and dev not in ifaces:
                    ifaces.append(dev)
        except Exception:
            pass
    dns: list[str] = []
    for iface in ifaces:
        u = _ns([dhcpcd, "-U", iface], timeout=5)
        if u.returncode != 0:
            continue
        for line in u.stdout.splitlines():
            if line.startswith(("domain_name_servers=", "new_domain_name_servers=")):
                val = line.split("=", 1)[1].strip().strip("'\"")
                for tok in val.split():
                    if _IPV4_RE.match(tok) and tok not in dns:
                        dns.append(tok)
    return dns


def _restore_dhcp_dns() -> list[str]:
    nameservers: list[str] = []
    if DHCP_RESOLV_STASH.is_file():
        for line in DHCP_RESOLV_STASH.read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = line.strip().split()
            if len(parts) >= 2 and parts[0] == "nameserver":
                try:
                    ip_s = str(ipaddress.ip_address(parts[1]))
                    if ip_s not in nameservers:
                        nameservers.append(ip_s)
                except ValueError:
                    pass
    if not nameservers:
        nameservers = _extract_dhcpcd_dns_fallback()
    if nameservers:
        _write_ns_resolv_inplace(nameservers)
    return nameservers


def _nft_killswitch_active() -> bool:
    nft = _bin("nft")
    if not nft or not _ns_exists():
        return False
    r = _ns([nft, "list", "table", "inet", NFT_KS_TABLE], timeout=5)
    return r.returncode == 0


def _arm_killswitch_tunnel(endpoint_ip: str, endpoint_port: int, allow_wg_ipv6: bool) -> None:
    nft = _bin("nft")
    if not nft:
        raise RuntimeError("nft binary not found.")
    ep_obj = ipaddress.ip_address(endpoint_ip)
    if ep_obj.version == 4:
        out_ep_rule = f"meta mark {WG_FWMARK_HEX} ip daddr {ep_obj} udp dport {endpoint_port} accept"
        in_ep_rule = f"ip saddr {ep_obj} udp sport {endpoint_port} ct state established,related accept"
        extra_out = ""
        extra_in = "icmp type { destination-unreachable, time-exceeded, parameter-problem } limit rate 10/second accept"
    else:
        out_ep_rule = f"meta mark {WG_FWMARK_HEX} ip6 daddr {ep_obj} udp dport {endpoint_port} accept"
        in_ep_rule = f"ip6 saddr {ep_obj} udp sport {endpoint_port} ct state established,related accept"
        extra_out = "icmpv6 type { nd-neighbor-solicit, nd-neighbor-advert, nd-router-solicit } accept"
        extra_in = (
            "icmpv6 type { destination-unreachable, packet-too-big, time-exceeded, parameter-problem, "
            "nd-neighbor-solicit, nd-neighbor-advert, nd-router-advert } limit rate 10/second accept"
        )

    wg_out_rule = (
        f'oifname "{WG_IFACE}" accept'
        if allow_wg_ipv6
        else f'oifname "{WG_IFACE}" meta nfproto ipv4 accept'
    )

    rules = f"""table inet {NFT_KS_TABLE}
delete table inet {NFT_KS_TABLE}

table inet {NFT_KS_TABLE} {{
    chain output {{
        type filter hook output priority filter + 10; policy drop;
        oifname "lo" accept

        # DHCPv4 renewals on physical NIC
        udp sport 68 udp dport 67 accept

        # Outer WireGuard encrypted UDP packets only
        {out_ep_rule}
        {extra_out}

        # Inner tunnel traffic
        {wg_out_rule}

        counter drop comment "agora-vpn-ks-drop-out"
    }}

    chain input {{
        type filter hook input priority filter + 10; policy drop;
        iifname "lo" accept
        iifname "{WG_IFACE}" accept
        udp sport 67 udp dport 68 accept
        {in_ep_rule}
        {extra_in}
        counter drop comment "agora-vpn-ks-drop-in"
    }}
}}
"""
    r = _ns([nft, "-f", "-"], timeout=10, stdin_text=rules)
    if r.returncode != 0:
        raise RuntimeError(f"Failed to load kill-switch nftables rules: {(r.stderr or r.stdout).strip()}")


def _arm_killswitch_lockdown() -> None:
    """Fail-closed kill switch when disconnected: blocks all non-lo egress except DHCPv4."""
    nft = _bin("nft")
    if not nft:
        raise RuntimeError("nft binary not found.")
    rules = f"""table inet {NFT_KS_TABLE}
delete table inet {NFT_KS_TABLE}

table inet {NFT_KS_TABLE} {{
    chain output {{
        type filter hook output priority filter + 10; policy drop;
        oifname "lo" accept
        udp sport 68 udp dport 67 accept
        counter drop comment "agora-vpn-lockdown-drop-out"
    }}

    chain input {{
        type filter hook input priority filter + 10; policy drop;
        iifname "lo" accept
        udp sport 67 udp dport 68 accept
        counter drop comment "agora-vpn-lockdown-drop-in"
    }}
}}
"""
    r = _ns([nft, "-f", "-"], timeout=10, stdin_text=rules)
    if r.returncode != 0:
        raise RuntimeError(f"Failed to load lockdown nftables rules: {(r.stderr or r.stdout).strip()}")


def _disarm_killswitch() -> None:
    nft = _bin("nft")
    if not nft or not _ns_exists():
        return
    if _nft_killswitch_active():
        _ns([nft, "delete", "table", "inet", NFT_KS_TABLE], timeout=10)


def _teardown_wg_and_routes() -> None:
    if not _ns_exists():
        return
    for fam in ("-4", "-6"):
        for _ in range(5):
            r = _ns(["ip", fam, "rule", "del", "not", "fwmark", WG_FWMARK_HEX, "table", str(WG_TABLE)])
            if r.returncode != 0:
                break
        for _ in range(5):
            r = _ns(["ip", fam, "rule", "del", "table", "main", "suppress_prefixlength", "0"])
            if r.returncode != 0:
                break
        _ns(["ip", fam, "route", "flush", "table", str(WG_TABLE)])

    _ns(["ip", "link", "del", "dev", WG_IFACE])


def _wg_runtime_info() -> dict:
    info = {
        "iface_up": False,
        "endpoint": "",
        "public_key": "",
        "latest_handshake": 0,
        "handshake_age_sec": None,
        "handshake_ok": False,
        "rx_bytes": 0,
        "tx_bytes": 0,
        "ipv4": "",
        "ipv6": "",
    }
    if not _ns_exists():
        return info
    r = _ns(["ip", "-j", "addr", "show", "dev", WG_IFACE])
    if r.returncode != 0:
        return info
    info["iface_up"] = True
    try:
        arr = json.loads(r.stdout)
        for entry in arr:
            for ai in entry.get("addr_info", []):
                if ai.get("family") == "inet" and not info["ipv4"]:
                    info["ipv4"] = f"{ai['local']}/{ai.get('prefixlen', 32)}"
                elif ai.get("family") == "inet6" and ai.get("scope") != "link" and not info["ipv6"]:
                    info["ipv6"] = f"{ai['local']}/{ai.get('prefixlen', 128)}"
    except Exception:
        pass

    wg = _bin("wg")
    if wg:
        dump = _ns([wg, "show", WG_IFACE, "dump"], timeout=5)
        if dump.returncode == 0:
            lines = [ln for ln in dump.stdout.splitlines() if ln.strip()]
            # Line 0 is interface (contains private key — never expose); line 1+ is peer
            if len(lines) >= 2:
                cols = lines[1].split("\t")
                if len(cols) >= 7:
                    info["public_key"] = cols[0]
                    info["endpoint"] = "" if cols[2] == "(none)" else cols[2]
                    try:
                        hs = int(cols[4])
                        info["latest_handshake"] = hs
                        if hs > 0:
                            info["handshake_age_sec"] = max(0, int(time.time()) - hs)
                            info["handshake_ok"] = True
                    except ValueError:
                        pass
                    try:
                        info["rx_bytes"] = int(cols[5])
                        info["tx_bytes"] = int(cols[6])
                    except ValueError:
                        pass
    return info


def _read_vpn_active() -> dict:
    if not VPN_ACTIVE_FILE.is_file():
        return {}
    try:
        raw = json.loads(VPN_ACTIVE_FILE.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _write_vpn_active(meta: dict) -> None:
    _ensure_dirs()
    _write_json_atomic(VPN_ACTIVE_FILE, meta, mode=0o644)


def _has_default_route_in_ns() -> bool:
    r = _ns(["ip", "-j", "-4", "route", "show", "default"])
    if r.returncode != 0:
        return False
    try:
        routes = json.loads(r.stdout) or []
        return any(rt.get("dev") and rt.get("dev") != WG_IFACE for rt in routes)
    except Exception:
        return False


def _format_wg_setconf(profile: dict, resolved_ip: str) -> str:
    ep_obj = ipaddress.ip_address(resolved_ip)
    ep_fmt = f"[{ep_obj}]:{profile['endpoint_port']}" if ep_obj.version == 6 else f"{ep_obj}:{profile['endpoint_port']}"
    lines = [
        "[Interface]",
        f"PrivateKey = {profile['private_key']}",
        f"FwMark = {WG_FWMARK_HEX}",
        "",
        "[Peer]",
        f"PublicKey = {profile['public_key']}",
    ]
    if profile.get("preshared_key"):
        lines.append(f"PresharedKey = {profile['preshared_key']}")
    lines.append(f"Endpoint = {ep_fmt}")
    lines.append(f"AllowedIPs = {', '.join(profile['allowed_ips'])}")
    ka = int(profile.get("persistent_keepalive", 25))
    if ka > 0:
        lines.append(f"PersistentKeepalive = {ka}")
    return "\n".join(lines) + "\n"


def cmd_status(_args) -> dict:
    missing = _missing_tools()
    ns_ok = _ns_exists()
    state = _load_state()
    wg_info = _wg_runtime_info() if ns_ok else {"iface_up": False}
    ks_armed = _nft_killswitch_active() if ns_ok else False
    active_meta = _read_vpn_active()
    profiles = sorted(p.stem for p in PROFILES_DIR.glob("*.json")) if PROFILES_DIR.is_dir() else []

    return {
        "ok": True,
        "netns": NS_NAME,
        "netns_ready": ns_ok,
        "missing_tools": missing,
        "connected": bool(wg_info.get("iface_up")),
        "active_profile": str(active_meta.get("profile") or state.get("active_profile") or "")
        if (wg_info.get("iface_up") or ks_armed)
        else "",
        "state": "connected"
        if wg_info.get("iface_up")
        else ("killswitch_lockdown" if ks_armed else "disconnected"),
        "iface": WG_IFACE if wg_info.get("iface_up") else "",
        "kill_switch_armed": ks_armed,
        "kill_switch_enabled": bool(state.get("kill_switch", True)),
        "autoconnect": bool(state.get("autoconnect", False)),
        "autoconnect_profile": str(state.get("autoconnect_profile", "")),
        "endpoint_host": str(active_meta.get("endpoint_host", "")),
        "endpoint_ip": str(active_meta.get("endpoint_ip", "")),
        "endpoint_port": int(active_meta.get("endpoint_port", 0)),
        "ipv6_tunnel": bool(active_meta.get("ipv6_tunnel", False)),
        "ipv4": wg_info.get("ipv4", ""),
        "ipv6": wg_info.get("ipv6", ""),
        "latest_handshake": wg_info.get("latest_handshake", 0),
        "handshake_age_sec": wg_info.get("handshake_age_sec"),
        "handshake_ok": bool(wg_info.get("handshake_ok", False)),
        "rx_bytes": wg_info.get("rx_bytes", 0),
        "tx_bytes": wg_info.get("tx_bytes", 0),
        "dns": _get_ns_dns(),
        "saved_count": len(profiles),
    }


def cmd_list(_args) -> dict:
    _ensure_dirs()
    state = _load_state()
    active_meta = _read_vpn_active()
    active_name = str(active_meta.get("profile", "")) if _wg_runtime_info().get("iface_up") else ""
    items: list[dict] = []
    for p in sorted(PROFILES_DIR.glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                items.append(_public_profile_view(data, active_name=active_name))
        except Exception:
            continue
    items.sort(key=lambda x: (-x["last_used"], x["name"].lower()))
    return {
        "ok": True,
        "profiles": items,
        "kill_switch_enabled": bool(state.get("kill_switch", True)),
        "autoconnect": bool(state.get("autoconnect", False)),
        "autoconnect_profile": str(state.get("autoconnect_profile", "")),
    }


def cmd_import(name: str, conf_text: str) -> dict:
    _ensure_dirs()
    profile = _parse_wg_conf(conf_text, name)
    _write_json_atomic(_profile_path(profile["name"]), profile, mode=0o600)
    return {"ok": True, "profile": _public_profile_view(profile)}


def _do_connect(name: str, wait_handshake_sec: float = 6.0) -> dict:
    missing = _missing_tools()
    if missing:
        return {"ok": False, "error": f"Missing required packages: {', '.join(missing)}"}
    if not _ns_exists():
        return {"ok": False, "error": f"Network namespace '{NS_NAME}' does not exist."}

    _ensure_dirs()
    state = _load_state()
    target_name = (name or state.get("autoconnect_profile") or state.get("active_profile") or "").strip()
    if not target_name:
        return {"ok": False, "error": "Specify a profile name (no default profile set)."}

    profile = _load_profile(target_name)
    use_ks = bool(state.get("kill_switch", True))

    # Snapshot DHCP DNS before any VPN overwrite
    _stash_current_dhcp_dns_if_clear()

    # Resolve hostname endpoint BEFORE tearing down any existing tunnel or arming lockdown
    resolved_ip = _resolve_endpoint_in_ns(profile["endpoint_host"])
    ep_port = int(profile["endpoint_port"])

    allow_v4 = bool(profile["ipv4_addresses"]) and "0.0.0.0/0" in profile["allowed_ips"]
    allow_v6 = bool(profile["ipv6_addresses"]) and "::/0" in profile["allowed_ips"]

    # Lock down first if switching profiles or kill switch enabled (eliminates leak window during swap)
    if use_ks:
        _arm_killswitch_lockdown()

    _teardown_wg_and_routes()

    try:
        # Ensure kernel module is available
        modprobe = _bin("modprobe")
        if modprobe:
            _run([modprobe, "wireguard"], timeout=5)

        r = _ns(["ip", "link", "add", "dev", WG_IFACE, "type", "wireguard"])
        if r.returncode != 0:
            raise RuntimeError(f"Failed to create {WG_IFACE}: {(r.stderr or r.stdout).strip()}")

        _ns(["sysctl", "-q", "-w", "net.ipv4.conf.all.src_valid_mark=1"])
        _ns(["sysctl", "-q", "-w", "net.ipv4.conf.default.src_valid_mark=1"])
        if not allow_v6:
            _ns(["sysctl", "-q", "-w", f"net.ipv6.conf.{WG_IFACE}.disable_ipv6=1"])
        else:
            _ns(["sysctl", "-q", "-w", f"net.ipv6.conf.{WG_IFACE}.disable_ipv6=0"])

        wg_conf = _format_wg_setconf(profile, resolved_ip)
        wg_bin = _bin("wg")
        r = _ns([wg_bin, "setconf", WG_IFACE, "/dev/stdin"], stdin_text=wg_conf)
        if r.returncode != 0:
            raise RuntimeError(f"wg setconf failed: {(r.stderr or r.stdout).strip()}")

        for addr in profile["ipv4_addresses"]:
            r = _ns(["ip", "-4", "address", "add", addr, "dev", WG_IFACE])
            if r.returncode != 0:
                raise RuntimeError(f"Failed to assign IPv4 {addr}: {(r.stderr or r.stdout).strip()}")

        if allow_v6:
            for addr in profile["ipv6_addresses"]:
                r = _ns(["ip", "-6", "address", "add", addr, "dev", WG_IFACE])
                if r.returncode != 0:
                    raise RuntimeError(f"Failed to assign IPv6 {addr}: {(r.stderr or r.stdout).strip()}")

        r = _ns(["ip", "link", "set", "mtu", str(profile["mtu"]), "up", "dev", WG_IFACE])
        if r.returncode != 0:
            raise RuntimeError(f"Failed to bring up {WG_IFACE}: {(r.stderr or r.stdout).strip()}")

        if allow_v4:
            _ns(["ip", "-4", "route", "replace", "default", "dev", WG_IFACE, "table", str(WG_TABLE)], check=True)
            _ns([
                "ip", "-4", "rule", "add", "table", "main",
                "suppress_prefixlength", "0", "priority", str(WG_RULE_PRIO_SUPPRESS),
            ], check=True)
            _ns([
                "ip", "-4", "rule", "add", "not", "fwmark", WG_FWMARK_HEX,
                "table", str(WG_TABLE), "priority", str(WG_RULE_PRIO_MARK),
            ], check=True)

        if allow_v6:
            _ns(["ip", "-6", "route", "replace", "default", "dev", WG_IFACE, "table", str(WG_TABLE)], check=True)
            _ns([
                "ip", "-6", "rule", "add", "table", "main",
                "suppress_prefixlength", "0", "priority", str(WG_RULE_PRIO_SUPPRESS),
            ], check=True)
            _ns([
                "ip", "-6", "rule", "add", "not", "fwmark", WG_FWMARK_HEX,
                "table", str(WG_TABLE), "priority", str(WG_RULE_PRIO_MARK),
            ], check=True)

        # Arm tunnel kill switch atomically (replaces lockdown table with zero gap)
        if use_ks:
            _arm_killswitch_tunnel(resolved_ip, ep_port, allow_wg_ipv6=allow_v6)
        else:
            _disarm_killswitch()

        # Select DNS servers matching active tunnel address families
        usable_dns: list[str] = []
        for ip_s in profile.get("dns", []):
            ver = ipaddress.ip_address(ip_s).version
            if (ver == 4 and allow_v4) or (ver == 6 and allow_v6):
                usable_dns.append(ip_s)

        active_meta = {
            "state": "connected",
            "profile": profile["name"],
            "iface": WG_IFACE,
            "endpoint_host": profile["endpoint_host"],
            "endpoint_ip": resolved_ip,
            "endpoint_port": ep_port,
            "ipv6_tunnel": allow_v6,
            "kill_switch": use_ks,
            "dns": usable_dns,
            "connected_at": int(time.time()),
        }
        # Write vpn-active BEFORE resolv.conf so dhcpcd.exit-hook is already guarded
        _write_vpn_active(active_meta)
        if usable_dns:
            _write_ns_resolv_inplace(usable_dns)

    except Exception as exc:
        _teardown_wg_and_routes()
        if use_ks:
            try:
                _arm_killswitch_lockdown()
                _write_vpn_active({"state": "killswitch_lockdown", "profile": "", "kill_switch": True})
            except Exception:
                pass
        return {
            "ok": False,
            "error": str(exc),
            "kill_switch_armed": use_ks and _nft_killswitch_active(),
        }

    # Update last_used & active_profile
    profile["last_used"] = int(time.time())
    _write_json_atomic(_profile_path(profile["name"]), profile, mode=0o600)
    state["active_profile"] = profile["name"]
    _save_state(state)

    # Brief poll for initial WireGuard handshake (PersistentKeepalive triggers immediately)
    deadline = time.monotonic() + max(0.0, wait_handshake_sec)
    wg_info = _wg_runtime_info()
    while not wg_info.get("handshake_ok") and time.monotonic() < deadline:
        time.sleep(0.4)
        wg_info = _wg_runtime_info()

    warnings: list[str] = []
    if not usable_dns:
        warnings.append(
            "Profile has no DNS server; local LAN resolvers are blocked while the kill switch is armed."
        )
    if not wg_info.get("handshake_ok"):
        warnings.append(
            "Tunnel is up and kill switch is armed, but no WireGuard handshake completed yet (verify keys/endpoint/UDP reachability)."
        )

    return {
        "ok": True,
        "profile": profile["name"],
        "iface": WG_IFACE,
        "endpoint_ip": resolved_ip,
        "endpoint_port": ep_port,
        "ipv4": wg_info.get("ipv4", ""),
        "ipv6": wg_info.get("ipv6", ""),
        "dns": usable_dns or _get_ns_dns(),
        "kill_switch_armed": _nft_killswitch_active(),
        "handshake_ok": bool(wg_info.get("handshake_ok", False)),
        "warning": " ".join(warnings),
    }


def cmd_disconnect(keep_killswitch: bool = False) -> dict:
    _teardown_wg_and_routes()
    state = _load_state()
    state["active_profile"] = ""
    _save_state(state)

    if keep_killswitch:
        _arm_killswitch_lockdown()
        _write_vpn_active({"state": "killswitch_lockdown", "profile": "", "kill_switch": True})
        return {
            "ok": True,
            "state": "killswitch_lockdown",
            "kill_switch_armed": True,
            "dns": _get_ns_dns(),
        }

    _disarm_killswitch()
    VPN_ACTIVE_FILE.unlink(missing_ok=True)
    restored = _restore_dhcp_dns()
    return {
        "ok": True,
        "state": "disconnected",
        "kill_switch_armed": False,
        "dns": restored,
    }


def cmd_killswitch(action: str) -> dict:
    if not _ns_exists():
        return {"ok": False, "error": f"Network namespace '{NS_NAME}' does not exist."}
    state = _load_state()
    wg_info = _wg_runtime_info()
    active_meta = _read_vpn_active()

    if action == "status":
        return {
            "ok": True,
            "kill_switch_armed": _nft_killswitch_active(),
            "kill_switch_enabled": bool(state.get("kill_switch", True)),
        }
    if action == "on":
        state["kill_switch"] = True
        _save_state(state)
        if wg_info.get("iface_up") and active_meta.get("endpoint_ip"):
            _arm_killswitch_tunnel(
                str(active_meta["endpoint_ip"]),
                int(active_meta["endpoint_port"]),
                allow_wg_ipv6=bool(active_meta.get("ipv6_tunnel", False)),
            )
            active_meta["kill_switch"] = True
            _write_vpn_active(active_meta)
        else:
            _stash_current_dhcp_dns_if_clear()
            _arm_killswitch_lockdown()
            _write_vpn_active({"state": "killswitch_lockdown", "profile": "", "kill_switch": True})
        return {"ok": True, "kill_switch_armed": True, "kill_switch_enabled": True}

    if action == "off":
        state["kill_switch"] = False
        _save_state(state)
        _disarm_killswitch()
        if wg_info.get("iface_up") and active_meta:
            active_meta["kill_switch"] = False
            _write_vpn_active(active_meta)
        else:
            VPN_ACTIVE_FILE.unlink(missing_ok=True)
            _restore_dhcp_dns()
        return {"ok": True, "kill_switch_armed": False, "kill_switch_enabled": False}

    return {"ok": False, "error": f"Unknown killswitch action: {action}"}


def cmd_delete(name: str) -> dict:
    clean = _validate_profile_name(name)
    active_meta = _read_vpn_active()
    if active_meta.get("profile") == clean:
        cmd_disconnect(keep_killswitch=False)
    p = _profile_path(clean)
    removed = False
    if p.is_file():
        p.unlink()
        removed = True
    state = _load_state()
    if state.get("autoconnect_profile") == clean:
        state["autoconnect_profile"] = ""
        state["autoconnect"] = False
    if state.get("active_profile") == clean:
        state["active_profile"] = ""
    _save_state(state)
    return {"ok": True, "name": clean, "removed": removed}


def cmd_set_policy(payload: dict) -> dict:
    state = _load_state()
    if "kill_switch" in payload:
        ks = bool(payload["kill_switch"])
        state["kill_switch"] = ks
        _save_state(state)
        if _wg_runtime_info().get("iface_up"):
            cmd_killswitch("on" if ks else "off")
    if "autoconnect_profile" in payload:
        prof = str(payload["autoconnect_profile"] or "").strip()
        if prof:
            _load_profile(prof)
        state["autoconnect_profile"] = prof
    if "autoconnect" in payload:
        auto = bool(payload["autoconnect"])
        if auto and not state.get("autoconnect_profile"):
            return {"ok": False, "error": "Select an autoconnect_profile before enabling autoconnect."}
        state["autoconnect"] = auto
    _save_state(state)
    return {"ok": True, "state": state}


def cmd_autoconnect() -> dict:
    if _missing_tools() or not _ns_exists():
        return {"ok": True, "skipped": "tools or netns unavailable"}
    state = _load_state()
    if not state.get("autoconnect") or not state.get("autoconnect_profile"):
        return {"ok": True, "skipped": "autoconnect disabled"}
    if _wg_runtime_info().get("iface_up"):
        return {"ok": True, "skipped": "already connected"}

    # Wait up to 20s for DHCP/Wi-Fi default route inside agora-ns
    deadline = time.monotonic() + 20.0
    while not _has_default_route_in_ns() and time.monotonic() < deadline:
        time.sleep(0.5)
    if not _has_default_route_in_ns():
        if state.get("kill_switch", True):
            _arm_killswitch_lockdown()
            _write_vpn_active({"state": "killswitch_lockdown", "profile": "", "kill_switch": True})
        return {"ok": True, "skipped": "no uplink default route in agora-ns"}

    return _do_connect(str(state["autoconnect_profile"]), wait_handshake_sec=8.0)


def _read_stdin_json() -> dict:
    raw = sys.stdin.read().strip()
    if not raw:
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Expected JSON object on stdin.")
    return data


def _emit(payload: dict, as_json: bool) -> int:
    if as_json:
        print(json.dumps(payload))
    else:
        if payload.get("ok"):
            print(json.dumps(payload, indent=2))
        else:
            print(f"ERROR: {payload.get('error', 'Unknown error')}", file=sys.stderr)
    return 0 if payload.get("ok") else 1


def main() -> int:
    parser = argparse.ArgumentParser(prog="agora-vpn", description="Agora OS caged WireGuard VPN manager")
    sub = parser.add_subparsers(dest="cmd", required=True)

    for name in ("status", "list", "autoconnect"):
        sp = sub.add_parser(name)
        sp.add_argument("--json", action="store_true")

    p_imp = sub.add_parser("import")
    p_imp.add_argument("--name", default="")
    p_imp.add_argument("--stdin-json", action="store_true")
    p_imp.add_argument("--json", action="store_true")

    p_conn = sub.add_parser("connect")
    p_conn.add_argument("name", nargs="?", default="")
    p_conn.add_argument("--stdin-json", action="store_true")
    p_conn.add_argument("--json", action="store_true")

    p_disc = sub.add_parser("disconnect")
    p_disc.add_argument("--keep-killswitch", action="store_true")
    p_disc.add_argument("--json", action="store_true")

    p_ks = sub.add_parser("killswitch")
    p_ks.add_argument("action", choices=("on", "off", "status"))
    p_ks.add_argument("--json", action="store_true")

    p_del = sub.add_parser("delete")
    p_del.add_argument("name", nargs="?", default="")
    p_del.add_argument("--stdin-json", action="store_true")
    p_del.add_argument("--json", action="store_true")

    p_pol = sub.add_parser("set-policy")
    p_pol.add_argument("--stdin-json", action="store_true")
    p_pol.add_argument("--json", action="store_true")

    args = parser.parse_args()
    as_json = bool(getattr(args, "json", False))

    try:
        if args.cmd == "status":
            return _emit(cmd_status(args), as_json)
        if args.cmd == "list":
            return _emit(cmd_list(args), as_json)
        if args.cmd == "autoconnect":
            return _emit(cmd_autoconnect(), as_json)
        if args.cmd == "import":
            if args.stdin_json:
                payload = _read_stdin_json()
                return _emit(cmd_import(str(payload.get("name", "")), str(payload.get("conf", ""))), as_json)
            if not args.name:
                return _emit({"ok": False, "error": "Provide --name <profile> when piping raw .conf on stdin."}, as_json)
            return _emit(cmd_import(args.name, sys.stdin.read()), as_json)
        if args.cmd == "connect":
            target = args.name
            if args.stdin_json:
                target = str(_read_stdin_json().get("name", ""))
            return _emit(_do_connect(target), as_json)
        if args.cmd == "disconnect":
            return _emit(cmd_disconnect(keep_killswitch=bool(args.keep_killswitch)), as_json)
        if args.cmd == "killswitch":
            return _emit(cmd_killswitch(args.action), as_json)
        if args.cmd == "delete":
            target = args.name
            if args.stdin_json:
                target = str(_read_stdin_json().get("name", ""))
            return _emit(cmd_delete(target), as_json)
        if args.cmd == "set-policy":
            return _emit(cmd_set_policy(_read_stdin_json()), as_json)
        return _emit({"ok": False, "error": f"Unknown command: {args.cmd}"}, as_json)
    except Exception as exc:
        return _emit({"ok": False, "error": str(exc)}, as_json)


if __name__ == "__main__":
    raise SystemExit(main())