#!/usr/bin/python3 -I
"""Agora OS caged Wi-Fi manager — runs iw, wpa_supplicant, and dhcpcd strictly inside agora-ns."""
import argparse
import getpass
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

os.environ["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

NS_NAME = os.environ.get("AGORA_NETNS", "agora-ns")
WIFI_DIR = Path("/var/lib/agora/wifi")
NETWORKS_PATH = WIFI_DIR / "networks.json"
RUN_DIR = Path("/run/agora-wifi")
CTRL_DIR = RUN_DIR / "ctrl"
NS_RESOLV_DIR = Path(f"/etc/netns/{NS_NAME}")
NS_RESOLV_FILE = NS_RESOLV_DIR / "resolv.conf"
SWEEP_SCRIPT = Path("/opt/agora/sandbox/agora-sweep-nics.sh")

_IFACE_RE = re.compile(r"^[A-Za-z0-9_.-]{1,15}$")
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_IPV4_RE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")
_MAC_RE = re.compile(r"^([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$")
_COUNTRY_RE = re.compile(r"^[A-Z]{2}$")


def _bin(name: str) -> str | None:
    return shutil.which(name)


def _run(cmd: list[str], timeout: int = 15, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=check,
    )


def _ns(cmd: list[str], timeout: int = 15, check: bool = False) -> subprocess.CompletedProcess:
    ip_bin = _bin("ip") or "/usr/sbin/ip"
    return _run([ip_bin, "netns", "exec", NS_NAME, *cmd], timeout=timeout, check=check)


def _ensure_dirs() -> None:
    WIFI_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(WIFI_DIR, 0o700)
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(RUN_DIR, 0o700)
    CTRL_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(CTRL_DIR, 0o700)
    NS_RESOLV_DIR.mkdir(parents=True, exist_ok=True)
    if not NS_RESOLV_FILE.exists():
        NS_RESOLV_FILE.write_text("", encoding="utf-8")
        os.chmod(NS_RESOLV_FILE, 0o644)


def _missing_tools() -> list[str]:
    return [t for t in ("ip", "iw", "wpa_supplicant", "wpa_cli", "dhcpcd", "rfkill") if not _bin(t)]


def _ns_exists() -> bool:
    ip_bin = _bin("ip") or "/usr/sbin/ip"
    r = _run([ip_bin, "netns", "list"])
    return r.returncode == 0 and any(line.split()[0] == NS_NAME for line in r.stdout.splitlines() if line.strip())


def _list_wifi_ifaces_in_ns() -> list[str]:
    if not _ns_exists():
        return []
    py = (
        "import json, pathlib; "
        "out = sorted(p.name for p in pathlib.Path('/sys/class/net').iterdir() "
        "if (p / 'phy80211').exists()); "
        "print(json.dumps(out))"
    )
    r = _ns(["/usr/bin/python3", "-I", "-c", py])
    if r.returncode != 0:
        return []
    try:
        items = json.loads(r.stdout.strip() or "[]")
        return [x for x in items if isinstance(x, str) and _IFACE_RE.match(x)]
    except Exception:
        return []


def _list_wifi_ifaces_in_root() -> list[str]:
    out = []
    net_dir = Path("/sys/class/net")
    if not net_dir.is_dir():
        return out
    for p in sorted(net_dir.iterdir()):
        if p.name == "lo" or not (p / "phy80211").exists():
            continue
        if (p / "device").exists():
            out.append(p.name)
    return out


def _pick_iface(requested: str = "") -> str:
    ifaces = _list_wifi_ifaces_in_ns()
    if requested:
        if not _IFACE_RE.match(requested):
            raise ValueError(f"Invalid interface name: {requested}")
        if requested not in ifaces:
            raise RuntimeError(f"Wi-Fi interface '{requested}' not found inside {NS_NAME}.")
        return requested
    if not ifaces:
        raise RuntimeError(f"No Wi-Fi adapter found inside {NS_NAME}.")
    return ifaces[0]


def _get_rfkill_wifi() -> dict:
    rf = _bin("rfkill")
    if not rf:
        return {"soft_blocked": False, "hard_blocked": False}
    r = _run([rf, "-J", "list", "wifi"])
    if r.returncode != 0:
        return {"soft_blocked": False, "hard_blocked": False}
    try:
        data = json.loads(r.stdout)
        devs = data.get("", []) if isinstance(data, dict) else []
        if not devs and isinstance(data, dict):
            devs = next(iter(data.values()), [])
        soft = any(str(d.get("soft", "")).lower() == "blocked" for d in devs)
        hard = any(str(d.get("hard", "")).lower() == "blocked" for d in devs)
        return {"soft_blocked": soft, "hard_blocked": hard}
    except Exception:
        return {"soft_blocked": False, "hard_blocked": False}


def _load_saved_store() -> dict:
    if not NETWORKS_PATH.is_file():
        return {"country": "", "networks": {}}
    try:
        raw = json.loads(NETWORKS_PATH.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {
                "country": str(raw.get("country", "")).upper(),
                "networks": raw.get("networks", {}) if isinstance(raw.get("networks"), dict) else {},
            }
    except Exception:
        pass
    return {"country": "", "networks": {}}


def _save_store(store: dict) -> None:
    _ensure_dirs()
    tmp = NETWORKS_PATH.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(store, f, indent=2)
    os.replace(tmp, NETWORKS_PATH)
    os.chmod(NETWORKS_PATH, 0o600)


def _decode_iw_ssid(raw: str) -> str:
    out = bytearray()
    i = 0
    n = len(raw)
    while i < n:
        if raw[i] == "\\" and i + 3 < n and raw[i + 1] == "x":
            try:
                out.append(int(raw[i + 2 : i + 4], 16))
                i += 4
                continue
            except ValueError:
                pass
        out.extend(raw[i].encode("utf-8"))
        i += 1
    return out.decode("utf-8", errors="replace")


def _compute_wpa2_psk_hex(ssid: str, passphrase: str) -> str:
    if _HEX64_RE.match(passphrase):
        return passphrase.lower()
    if len(passphrase) < 8 or len(passphrase) > 63:
        raise ValueError("WPA2 passphrase must be 8-63 characters (or 64 hex chars).")
    return hashlib.pbkdf2_hmac(
        "sha1",
        passphrase.encode("utf-8"),
        ssid.encode("utf-8"),
        4096,
        32,
    ).hex()


def _build_wpa_conf(
    ssid: str,
    psk: str,
    security: str = "auto",
    hidden: bool = False,
    country: str = "",
) -> str:
    ssid_bytes = ssid.encode("utf-8")
    if not ssid_bytes or len(ssid_bytes) > 32 or b"\x00" in ssid_bytes:
        raise ValueError("SSID must be 1-32 UTF-8 bytes without NUL characters.")
    if any(ch in psk for ch in ("\n", "\r", "\x00")):
        raise ValueError("Passphrase contains unsupported control characters.")

    sec = (security or "auto").strip().lower()
    if not psk:
        sec = "open"
    elif sec in ("auto", "wpa", "wpa2/wpa3"):
        sec = "wpa2"

    lines = [
        f"ctrl_interface=DIR={CTRL_DIR} GROUP=root",
        "update_config=0",
        "ap_scan=1",
    ]
    if country and _COUNTRY_RE.match(country.upper()):
        lines.append(f"country={country.upper()}")

    lines.append("")
    lines.append("network={")
    lines.append(f"    ssid={ssid_bytes.hex()}")
    if hidden:
        lines.append("    scan_ssid=1")

    if sec == "open":
        lines.append("    key_mgmt=NONE")
    elif sec == "wpa3":
        if len(psk) < 8 or len(psk) > 63:
            raise ValueError("WPA3 passphrase must be 8-63 characters.")
        if '"' in psk or "\\" in psk:
            raise ValueError("WPA3 sae_password cannot contain quotes or backslashes.")
        lines.append("    key_mgmt=SAE")
        lines.append("    ieee80211w=2")
        lines.append(f'    sae_password="{psk}"')
    else:
        psk_hex = _compute_wpa2_psk_hex(ssid, psk)
        lines.append("    key_mgmt=WPA-PSK")
        lines.append(f"    psk={psk_hex}")

    lines.append("}")
    return "\n".join(lines) + "\n"


def _random_local_mac() -> str:
    b = bytearray(secrets.token_bytes(6))
    b[0] = (b[0] & 0xFE) | 0x02  # Unicast, locally administered
    return ":".join(f"{x:02x}" for x in b)


def _get_iface_link_info(iface: str) -> dict:
    info = {"mac": "", "perm_mac": "", "state": "DOWN", "driver": ""}
    r = _ns(["ip", "-j", "link", "show", "dev", iface])
    if r.returncode == 0:
        try:
            arr = json.loads(r.stdout)
            if arr:
                info["mac"] = str(arr[0].get("address", ""))
                info["perm_mac"] = str(arr[0].get("permaddr", "")) or info["mac"]
                info["state"] = str(arr[0].get("operstate", "UNKNOWN"))
        except Exception:
            pass
    drv_r = _ns([
        "/usr/bin/python3", "-I", "-c",
        f"import pathlib; p=pathlib.Path('/sys/class/net/{iface}/device/driver'); "
        "print(p.resolve().name if p.exists() else '')",
    ])
    if drv_r.returncode == 0:
        info["driver"] = drv_r.stdout.strip()
    return info


def _get_iface_ipv4(iface: str) -> str:
    r = _ns(["ip", "-j", "-4", "addr", "show", "dev", iface])
    if r.returncode != 0:
        return ""
    try:
        arr = json.loads(r.stdout)
        for entry in arr:
            for ai in entry.get("addr_info", []):
                if ai.get("family") == "inet" and ai.get("local"):
                    return f"{ai['local']}/{ai.get('prefixlen', 24)}"
    except Exception:
        pass
    return ""


def _get_default_routes() -> list[dict]:
    r = _ns(["ip", "-j", "-4", "route", "show", "default"])
    if r.returncode != 0:
        return []
    try:
        return json.loads(r.stdout) or []
    except Exception:
        return []


def _get_ns_dns() -> list[str]:
    if not NS_RESOLV_FILE.is_file():
        return []
    out = []
    for line in NS_RESOLV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and parts[0] == "nameserver" and _IPV4_RE.match(parts[1]):
            out.append(parts[1])
    return out


def _write_ns_resolv(nameservers: list[str]) -> None:
    _ensure_dirs()
    clean = [ip for ip in nameservers if _IPV4_RE.match(ip)]
    body = "".join(f"nameserver {ip}\n" for ip in clean)
    # Keep DHCP DNS stash fresh for agora-vpn restore
    try:
        stash = Path("/run/agora/dhcp-resolv.conf")
        stash.parent.mkdir(parents=True, exist_ok=True)
        stash.write_text(body, encoding="utf-8")
        os.chmod(stash, 0o644)
    except Exception:
        pass
    # Never overwrite tunnel DNS while agora-vpn holds the lock
    if Path("/run/agora/vpn-active").exists():
        return
    # Write in-place so existing bind-mounted /etc/resolv.conf inodes inside agora-ns update live
    with NS_RESOLV_FILE.open("w", encoding="utf-8") as f:
        f.write(body)

def _get_iw_link(iface: str) -> dict:
    info = {"connected": False, "ssid": "", "bssid": "", "freq_mhz": 0, "signal_dbm": None, "signal_pct": 0}
    iw = _bin("iw")
    if not iw:
        return info
    r = _ns([iw, "dev", iface, "link"])
    if r.returncode != 0 or "Not connected." in r.stdout:
        return info
    info["connected"] = True
    for line in r.stdout.splitlines():
        s = line.strip()
        if s.startswith("Connected to "):
            parts = s.split()
            if len(parts) >= 3 and _MAC_RE.match(parts[2]):
                info["bssid"] = parts[2].lower()
        elif s.startswith("SSID: "):
            info["ssid"] = _decode_iw_ssid(s[6:])
        elif s.startswith("freq: "):
            try:
                info["freq_mhz"] = int(float(s[6:].split()[0]))
            except ValueError:
                pass
        elif s.startswith("signal: "):
            try:
                dbm = float(s[8:].split()[0])
                info["signal_dbm"] = int(round(dbm))
                info["signal_pct"] = max(0, min(100, int(round((dbm + 100.0) * 2.0))))
            except ValueError:
                pass
    return info


def _stop_iface_daemons(iface: str) -> None:
    dhcpcd = _bin("dhcpcd")
    if dhcpcd:
        _ns([dhcpcd, "-x", iface], timeout=8)
    pid_path = RUN_DIR / f"wpa_{iface}.pid"
    if pid_path.is_file():
        try:
            pid = int(pid_path.read_text(encoding="utf-8").strip())
            os.kill(pid, 15)
            for _ in range(10):
                try:
                    os.kill(pid, 0)
                    time.sleep(0.1)
                except ProcessLookupError:
                    break
            else:
                os.kill(pid, 9)
        except Exception:
            pass
        pid_path.unlink(missing_ok=True)
    conf_path = RUN_DIR / f"wpa_{iface}.conf"
    conf_path.unlink(missing_ok=True)
    ctrl_sock = CTRL_DIR / iface
    ctrl_sock.unlink(missing_ok=True)


def _apply_mac_policy(iface: str, rand_mac: bool) -> bool:
    link = _get_iface_link_info(iface)
    _ns(["ip", "link", "set", "dev", iface, "down"])
    target_mac = _random_local_mac() if rand_mac else link.get("perm_mac", "")
    if not target_mac or not _MAC_RE.match(target_mac):
        return False
    r = _ns(["ip", "link", "set", "dev", iface, "address", target_mac])
    return r.returncode == 0


def _parse_iw_scan(text: str, saved_ssids: set[str]) -> list[dict]:
    cells: list[dict] = []
    cur: dict | None = None
    section = ""
    for raw in text.splitlines():
        if raw.startswith("BSS "):
            if cur and cur.get("ssid"):
                cells.append(cur)
            parts = raw.split()
            bssid = parts[1].split("(")[0].lower() if len(parts) >= 2 else ""
            cur = {
                "bssid": bssid,
                "ssid": "",
                "freq_mhz": 0,
                "band": "",
                "signal_dbm": -100,
                "signal_pct": 0,
                "has_privacy": False,
                "has_wpa": False,
                "has_rsn": False,
                "has_psk": False,
                "has_sae": False,
                "has_eap": False,
            }
            section = ""
            continue
        if cur is None:
            continue
        s = raw.strip()
        if s.startswith("freq: "):
            try:
                fm = int(float(s[6:].split()[0]))
                cur["freq_mhz"] = fm
                cur["band"] = "2.4 GHz" if fm < 3000 else ("5 GHz" if fm < 5925 else "6 GHz")
            except ValueError:
                pass
        elif s.startswith("signal: "):
            try:
                dbm = float(s[8:].split()[0])
                cur["signal_dbm"] = int(round(dbm))
                cur["signal_pct"] = max(0, min(100, int(round((dbm + 100.0) * 2.0))))
            except ValueError:
                pass
        elif s.startswith("capability:"):
            if "Privacy" in s:
                cur["has_privacy"] = True
        elif s.startswith("SSID: "):
            cur["ssid"] = _decode_iw_ssid(s[6:])
        elif s.startswith("RSN:"):
            cur["has_rsn"] = True
            section = "rsn"
        elif s.startswith("WPA:"):
            cur["has_wpa"] = True
            section = "wpa"
        elif section in ("rsn", "wpa") and "Authentication suites:" in s:
            if "SAE" in s:
                cur["has_sae"] = True
            if "PSK" in s:
                cur["has_psk"] = True
            if "IEEE 802.1X" in s or "802.1X" in s:
                cur["has_eap"] = True
    if cur and cur.get("ssid"):
        cells.append(cur)

    # Deduplicate by SSID keeping strongest signal
    best: dict[str, dict] = {}
    for c in cells:
        if c["has_eap"] and not (c["has_psk"] or c["has_sae"]):
            sec = "Enterprise"
        elif c["has_sae"] and c["has_psk"]:
            sec = "WPA2/WPA3"
        elif c["has_sae"]:
            sec = "WPA3"
        elif c["has_psk"] or c["has_rsn"]:
            sec = "WPA2"
        elif c["has_wpa"]:
            sec = "WPA"
        elif c["has_privacy"]:
            sec = "WEP"
        else:
            sec = "Open"
        entry = {
            "ssid": c["ssid"],
            "bssid": c["bssid"],
            "freq_mhz": c["freq_mhz"],
            "band": c["band"],
            "signal_dbm": c["signal_dbm"],
            "signal_pct": c["signal_pct"],
            "security": sec,
            "saved": c["ssid"] in saved_ssids,
        }
        prev = best.get(c["ssid"])
        if prev is None or entry["signal_dbm"] > prev["signal_dbm"]:
            best[c["ssid"]] = entry

    return sorted(best.values(), key=lambda x: (-x["signal_dbm"], x["ssid"].lower()))


def _scan_iface(iface: str, unblock: bool = False) -> list[dict]:
    iw = _bin("iw")
    if not iw:
        raise RuntimeError("iw is not installed.")
    if unblock and _bin("rfkill"):
        _run([_bin("rfkill"), "unblock", "wifi"])
    rf = _get_rfkill_wifi()
    if rf["hard_blocked"]:
        raise RuntimeError("Wi-Fi radio is hardware-blocked (check physical switch or Fn key).")
    if rf["soft_blocked"]:
        raise RuntimeError("Wi-Fi radio is soft-blocked (click 'Enable Radio' to unblock).")

    _ns(["ip", "link", "set", "dev", iface, "up"])
    r = _ns([iw, "dev", iface, "scan"], timeout=20)
    if r.returncode != 0:
        # Busy during association/scan -> retry once after brief pause, or read cached scan dump
        time.sleep(1.0)
        r = _ns([iw, "dev", iface, "scan"], timeout=20)
        if r.returncode != 0:
            r = _ns([iw, "dev", iface, "scan", "dump"], timeout=10)
            if r.returncode != 0:
                raise RuntimeError((r.stderr or r.stdout or "iw scan failed").strip())

    saved = set(_load_saved_store()["networks"].keys())
    return _parse_iw_scan(r.stdout, saved)


def _extract_dhcp_dns(iface: str) -> list[str]:
    dhcpcd = _bin("dhcpcd")
    if not dhcpcd:
        return []
    r = _ns([dhcpcd, "-U", iface], timeout=5)
    if r.returncode != 0:
        return []
    dns: list[str] = []
    for line in r.stdout.splitlines():
        if line.startswith(("domain_name_servers=", "new_domain_name_servers=")):
            val = line.split("=", 1)[1].strip().strip("'\"")
            for tok in val.split():
                if _IPV4_RE.match(tok) and tok not in dns:
                    dns.append(tok)
    return dns


def cmd_status(_args) -> dict:
    missing = _missing_tools()
    ns_ok = _ns_exists()
    ns_ifaces = _list_wifi_ifaces_in_ns() if ns_ok else []
    root_ifaces = _list_wifi_ifaces_in_root()
    rf = _get_rfkill_wifi()
    routes = _get_default_routes() if ns_ok else []
    wired_connected = any(
        rt.get("dev") and rt.get("dev") not in ns_ifaces for rt in routes
    )
    active_iface = ns_ifaces[0] if ns_ifaces else ""
    link = _get_iface_link_info(active_iface) if active_iface else {}
    iw_link = _get_iw_link(active_iface) if active_iface else {}
    ipv4 = _get_iface_ipv4(active_iface) if active_iface else ""
    mac_rand = bool(
        link.get("mac") and link.get("perm_mac") and link["mac"].lower() != link["perm_mac"].lower()
    )
    store = _load_saved_store()
    return {
        "ok": True,
        "netns": NS_NAME,
        "netns_ready": ns_ok,
        "missing_tools": missing,
        "ifaces": ns_ifaces,
        "root_wifi_ifaces": root_ifaces,
        "active_iface": active_iface,
        "driver": link.get("driver", ""),
        "link_state": link.get("state", ""),
        "mac": link.get("mac", ""),
        "perm_mac": link.get("perm_mac", ""),
        "mac_randomized": mac_rand,
        "connected": bool(iw_link.get("connected")),
        "ssid": iw_link.get("ssid", ""),
        "bssid": iw_link.get("bssid", ""),
        "freq_mhz": iw_link.get("freq_mhz", 0),
        "signal_dbm": iw_link.get("signal_dbm"),
        "signal_pct": iw_link.get("signal_pct", 0),
        "ipv4": ipv4,
        "dns": _get_ns_dns(),
        "wired_connected": wired_connected,
        "rfkill": rf,
        "country": store.get("country", ""),
        "saved_count": len(store.get("networks", {})),
    }


def cmd_scan(args) -> dict:
    missing = _missing_tools()
    if missing:
        return {"ok": False, "error": f"Missing required packages: {', '.join(missing)}"}
    iface = _pick_iface(args.iface or "")
    nets = _scan_iface(iface, unblock=bool(args.unblock))
    return {"ok": True, "iface": iface, "networks": nets}


def _do_connect(payload: dict) -> dict:
    missing = _missing_tools()
    if missing:
        return {"ok": False, "error": f"Missing required packages: {', '.join(missing)}"}
    _ensure_dirs()
    store = _load_saved_store()

    ssid = str(payload.get("ssid", "")).strip()
    if not ssid:
        return {"ok": False, "error": "SSID is required."}
    saved_entry = store["networks"].get(ssid) or {}

    psk = payload.get("psk")
    if psk is None or psk == "":
        psk = saved_entry.get("psk", "")
    psk = str(psk)

    security = str(payload.get("security") or saved_entry.get("security") or ("wpa2" if psk else "open"))
    hidden = bool(payload.get("hidden", saved_entry.get("hidden", False)))
    rand_mac = bool(payload.get("rand_mac", saved_entry.get("rand_mac", True)))
    save_net = bool(payload.get("save", True))
    autoconnect = bool(payload.get("autoconnect", saved_entry.get("autoconnect", True)))
    country = str(payload.get("country") or store.get("country") or "").upper()
    if country and not _COUNTRY_RE.match(country):
        country = ""

    if payload.get("unblock", True) and _bin("rfkill"):
        _run([_bin("rfkill"), "unblock", "wifi"])
    rf = _get_rfkill_wifi()
    if rf["hard_blocked"]:
        return {"ok": False, "error": "Wi-Fi radio is hardware-blocked (check physical switch or Fn key)."}

    iface = _pick_iface(str(payload.get("iface") or ""))
    conf_text = _build_wpa_conf(ssid, psk, security=security, hidden=hidden, country=country)

    _stop_iface_daemons(iface)
    mac_ok = _apply_mac_policy(iface, rand_mac=rand_mac)
    _ns(["ip", "link", "set", "dev", iface, "up"])

    conf_path = RUN_DIR / f"wpa_{iface}.conf"
    pid_path = RUN_DIR / f"wpa_{iface}.pid"
    fd = os.open(conf_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(conf_text)

    wpa_bin = _bin("wpa_supplicant")
    cli_bin = _bin("wpa_cli")
    dhcp_bin = _bin("dhcpcd")

    start_r = _ns([wpa_bin, "-B", "-i", iface, "-c", str(conf_path), "-P", str(pid_path)], timeout=15)
    if start_r.returncode != 0:
        _stop_iface_daemons(iface)
        return {"ok": False, "error": (start_r.stderr or start_r.stdout or "wpa_supplicant failed").strip()}

    connected = False
    last_state = ""
    deadline = time.monotonic() + 22.0
    while time.monotonic() < deadline:
        st_r = _ns([cli_bin, "-p", str(CTRL_DIR), "-i", iface, "status"], timeout=5)
        if st_r.returncode == 0:
            kv = {}
            for line in st_r.stdout.splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    kv[k.strip()] = v.strip()
            last_state = kv.get("wpa_state", "")
            if last_state == "COMPLETED":
                connected = True
                break
            if last_state == "DISCONNECTED" and (time.monotonic() + 14.0 < deadline) is False:
                # Give slow drivers time, bail once obvious retries fail
                pass
        time.sleep(0.5)

    if not connected:
        _stop_iface_daemons(iface)
        return {
            "ok": False,
            "error": f"Could not associate with '{ssid}' (last state: {last_state or 'unknown'}). Check password and signal.",
        }

    # Acquire IPv4 via DHCP inside agora-ns (metric 300 keeps Ethernet preferred when plugged in)
    _ns([dhcp_bin, "-4", "-m", "300", "--nohook", "resolv.conf", "-t", "15", iface], timeout=25)
    ipv4 = ""
    ip_deadline = time.monotonic() + 15.0
    while time.monotonic() < ip_deadline:
        ipv4 = _get_iface_ipv4(iface)
        if ipv4:
            break
        time.sleep(0.5)

    dns_servers = _extract_dhcp_dns(iface)
    if dns_servers:
        _write_ns_resolv(dns_servers)

    if save_net:
        store["networks"][ssid] = {
            "ssid": ssid,
            "security": security.lower(),
            "psk": psk,
            "hidden": hidden,
            "rand_mac": rand_mac,
            "autoconnect": autoconnect,
            "last_used": int(time.time()),
        }
        if country:
            store["country"] = country
        _save_store(store)

    return {
        "ok": True,
        "iface": iface,
        "ssid": ssid,
        "ipv4": ipv4,
        "dns": dns_servers or _get_ns_dns(),
        "mac_randomized": rand_mac and mac_ok,
        "dhcp_ok": bool(ipv4),
        "warning": "" if ipv4 else "Associated with AP, but DHCP lease timed out.",
    }


def cmd_disconnect(args) -> dict:
    ifaces = [_pick_iface(args.iface)] if args.iface else _list_wifi_ifaces_in_ns()
    for iface in ifaces:
        _stop_iface_daemons(iface)
        _ns(["ip", "link", "set", "dev", iface, "down"])
    if not _get_default_routes():
        _write_ns_resolv([])
    return {"ok": True, "disconnected": ifaces}


def cmd_saved(_args) -> dict:
    store = _load_saved_store()
    out = []
    for ssid, meta in sorted(store["networks"].items(), key=lambda kv: -int(kv[1].get("last_used", 0))):
        out.append({
            "ssid": ssid,
            "security": str(meta.get("security", "wpa2")),
            "hidden": bool(meta.get("hidden", False)),
            "rand_mac": bool(meta.get("rand_mac", True)),
            "autoconnect": bool(meta.get("autoconnect", True)),
            "last_used": int(meta.get("last_used", 0)),
        })
    return {"ok": True, "country": store.get("country", ""), "networks": out}


def cmd_forget(payload: dict) -> dict:
    ssid = str(payload.get("ssid", "")).strip()
    store = _load_saved_store()
    removed = store["networks"].pop(ssid, None) is not None
    _save_store(store)
    return {"ok": True, "ssid": ssid, "removed": removed}


def cmd_set_policy(payload: dict) -> dict:
    store = _load_saved_store()
    if "country" in payload:
        cc = str(payload["country"] or "").strip().upper()
        if cc and not _COUNTRY_RE.match(cc):
            return {"ok": False, "error": "Country code must be 2 uppercase letters (e.g. AU, US, GB)."}
        store["country"] = cc
    ssid = str(payload.get("ssid", "")).strip()
    if ssid:
        if ssid not in store["networks"]:
            return {"ok": False, "error": f"Network '{ssid}' is not saved."}
        entry = store["networks"][ssid]
        if "autoconnect" in payload:
            entry["autoconnect"] = bool(payload["autoconnect"])
        if "rand_mac" in payload:
            entry["rand_mac"] = bool(payload["rand_mac"])
    _save_store(store)
    return {"ok": True}


def cmd_autoconnect(args) -> dict:
    if _missing_tools() or not _ns_exists():
        return {"ok": True, "skipped": "tools or netns unavailable"}
    ifaces = _list_wifi_ifaces_in_ns()
    if not ifaces:
        return {"ok": True, "skipped": "no wifi iface in agora-ns"}
    iface = args.iface if (args.iface and args.iface in ifaces) else ifaces[0]
    if _get_iw_link(iface).get("connected"):
        return {"ok": True, "skipped": "already connected"}
    routes = _get_default_routes()
    if any(rt.get("dev") and rt.get("dev") not in ifaces for rt in routes):
        return {"ok": True, "skipped": "wired route active"}
    store = _load_saved_store()
    candidates = {k: v for k, v in store["networks"].items() if v.get("autoconnect", True)}
    if not candidates:
        return {"ok": True, "skipped": "no saved autoconnect networks"}
    try:
        scanned = _scan_iface(iface, unblock=False)
    except Exception as e:
        return {"ok": True, "skipped": str(e)}
    visible = [n for n in scanned if n["ssid"] in candidates]
    for net in visible:
        res = _do_connect({"ssid": net["ssid"], "iface": iface, "save": True, "unblock": False})
        if res.get("ok"):
            return res
    return {"ok": True, "skipped": "no matching saved network connected"}


def _read_stdin_json() -> dict:
    raw = sys.stdin.read().strip()
    if not raw:
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Expected JSON object on stdin")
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
    parser = argparse.ArgumentParser(prog="agora-wifi", description="Agora OS caged Wi-Fi manager")
    sub = parser.add_subparsers(dest="cmd", required=True)

    for name in ("status", "saved", "rfkill-unblock", "sweep"):
        sp = sub.add_parser(name)
        sp.add_argument("--json", action="store_true")

    p_scan = sub.add_parser("scan")
    p_scan.add_argument("--iface", default="")
    p_scan.add_argument("--unblock", action="store_true")
    p_scan.add_argument("--json", action="store_true")

    p_conn = sub.add_parser("connect")
    p_conn.add_argument("--json", action="store_true")
    p_conn.add_argument("--stdin-json", action="store_true")

    p_disc = sub.add_parser("disconnect")
    p_disc.add_argument("--iface", default="")
    p_disc.add_argument("--json", action="store_true")

    for name in ("forget", "set-policy"):
        sp = sub.add_parser(name)
        sp.add_argument("--stdin-json", action="store_true")
        sp.add_argument("--json", action="store_true")

    p_auto = sub.add_parser("autoconnect")
    p_auto.add_argument("--iface", default="")
    p_auto.add_argument("--json", action="store_true")

    args = parser.parse_args()
    as_json = bool(getattr(args, "json", False))

    try:
        if args.cmd == "status":
            return _emit(cmd_status(args), as_json)
        if args.cmd == "scan":
            return _emit(cmd_scan(args), as_json)
        if args.cmd == "saved":
            return _emit(cmd_saved(args), as_json)
        if args.cmd == "disconnect":
            return _emit(cmd_disconnect(args), as_json)
        if args.cmd == "autoconnect":
            return _emit(cmd_autoconnect(args), as_json)
        if args.cmd == "rfkill-unblock":
            rf = _bin("rfkill")
            if not rf:
                return _emit({"ok": False, "error": "rfkill not installed"}, as_json)
            _run([rf, "unblock", "wifi"])
            return _emit({"ok": True, "rfkill": _get_rfkill_wifi()}, as_json)
        if args.cmd == "sweep":
            if SWEEP_SCRIPT.is_file():
                r = _run([str(SWEEP_SCRIPT)], timeout=20)
                return _emit({"ok": r.returncode == 0, "stderr": r.stderr.strip()}, as_json)
            return _emit({"ok": False, "error": f"{SWEEP_SCRIPT} not found"}, as_json)
        if args.cmd == "connect":
            if args.stdin_json or not sys.stdin.isatty():
                payload = _read_stdin_json()
            else:
                ssid = input("SSID: ").strip()
                psk = getpass.getpass("Passphrase (blank for Open/saved): ")
                payload = {"ssid": ssid, "psk": psk, "save": True, "rand_mac": True}
            return _emit(_do_connect(payload), as_json)
        if args.cmd == "forget":
            return _emit(cmd_forget(_read_stdin_json()), as_json)
        if args.cmd == "set-policy":
            return _emit(cmd_set_policy(_read_stdin_json()), as_json)
        return _emit({"ok": False, "error": f"Unknown command: {args.cmd}"}, as_json)
    except Exception as e:
        return _emit({"ok": False, "error": str(e)}, as_json)


if __name__ == "__main__":
    raise SystemExit(main())
