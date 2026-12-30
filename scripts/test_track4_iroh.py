#!/usr/bin/env python3
"""Automated Track 4 verification — iroh 2.0.0 (Rust 1.7.0) single-VM & dual-VM interop."""

from __future__ import annotations

import argparse
import base64
import importlib.metadata as md
import json
import re
import socket
import subprocess
import sys
from pathlib import Path

DAEMON_SOCK = "/run/agora/daemon.sock"
SVC_BRIDGE_SOCK = "/run/agora/svc-bridge.sock"
VENV_PY = Path("/opt/agora/venv/bin/python")
AUDIT_BIN = "/usr/local/bin/agora-audit"

passed = 0
failed = 0
warned = 0


def check(name: str, cond: bool, detail: str = "") -> bool:
    global passed, failed
    if cond:
        passed += 1
        print(f"PASS [OK]  {name}" + (f" — {detail}" if detail else ""))
        return True
    failed += 1
    print(f"FAIL [ERR] {name}" + (f" — {detail}" if detail else ""))
    return False


def warn(name: str, detail: str = "") -> None:
    global warned
    warned += 1
    print(f"WARN [!]   {name}" + (f" — {detail}" if detail else ""))


def run_cmd(cmd: list[str], timeout: float = 25.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, shell=False, check=False)


def daemon_ipc(payload: dict, timeout: float = 25.0) -> dict:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(DAEMON_SOCK)
        s.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        buf = bytearray()
        while not buf.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk:
                break
            buf.extend(chunk)
    if not buf:
        raise RuntimeError("Empty response from daemon.sock")
    return json.loads(buf.decode("utf-8"))


def bridge_http_get(ticket: str, slug: str, path: str = "/", timeout: float = 20.0) -> tuple[bool, str]:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(SVC_BRIDGE_SOCK)
        s.sendall((json.dumps({"ticket": ticket, "service": slug}) + "\n").encode("utf-8"))
        f = s.makefile("rwb", buffering=0)
        ack_line = f.readline()
        if not ack_line:
            return False, "bridge closed before handshake ack"
        ack = json.loads(ack_line.decode("utf-8"))
        if not ack.get("ok"):
            return False, f"bridge error: {ack.get('error')}"
        req = f"GET {path} HTTP/1.1\r\nHost: {slug}.agora.local\r\nConnection: close\r\n\r\n".encode("utf-8")
        s.sendall(req)
        resp = bytearray()
        while len(resp) < 262144:
            chunk = s.recv(65536)
            if not chunk:
                break
            resp.extend(chunk)
    head = bytes(resp).split(b"\r\n", 1)[0].decode("utf-8", errors="replace")
    return head.startswith("HTTP/1."), f"{head} ({len(resp)} B)"


def run_local_checks() -> None:
    print("=== Local Node Checks (iroh 2.0.0 / Rust 1.7.0) ===\n")

    # 1. Venv version & native library markers
    ver_r = run_cmd([str(VENV_PY), "-c", (
        "import importlib.metadata as m, iroh, re; from pathlib import Path; "
        "so = Path(iroh.__file__).resolve().parent / 'libiroh_ffi.so'; "
        "if not so.is_file(): cands = list(Path(iroh.__file__).resolve().parent.rglob('*.so')); so = cands[0]; "
        "blob = so.read_bytes(); "
        "markers = [k for k in (b'X25519MLKEM768', b'MLKEM', b'ml-kem', b'noq') if k in blob]; "
        "vers = sorted(set(m.decode('ascii') for m in re.findall(rb'iroh[-_ /](?:v)?([0-2]\\.[0-9]+\\.[0-9]+)', blob))); "
        "import json; print(json.dumps({'pkg': m.version('iroh'), 'so': so.name, 'markers': [x.decode() for x in markers], 'vers': vers}))"
    )])
    info = json.loads(ver_r.stdout) if ver_r.returncode == 0 and ver_r.stdout.strip().startswith("{") else {}
    check(
        "Installed Python package is iroh 2.0.0",
        info.get("pkg") == "2.0.0",
        f"pkg={info.get('pkg')}",
    )
    check(
        "Native library carries Rust 1.7.0 + X25519MLKEM768/ml-kem/noq markers",
        "1.7.0" in (info.get("vers") or []) and "X25519MLKEM768" in (info.get("markers") or []) and "noq" in (info.get("markers") or []),
        f"vers={info.get('vers')}, markers={info.get('markers')}",
    )

    # 2. Daemon unit & clean logs
    active = run_cmd(["systemctl", "is-active", "agora-daemon.service"]).stdout.strip()
    check("agora-daemon.service active", active == "active", f"state={active}")

    j = run_cmd(["journalctl", "-u", "agora-daemon.service", "-n", "60", "--no-pager"]).stdout
    bad_logs = [ln for ln in j.splitlines() if any(tok in ln for tok in ("Traceback", "AttributeError", "ImportError"))]
    check("agora-daemon recent logs free of Python tracebacks/import errors", not bad_logs, f"{len(bad_logs)} hit(s)")

    # 3. Core local daemon IPC commands
    st = daemon_ipc({"cmd": "status"})
    check(
        "Daemon IPC status returns endpoint_id & ticket",
        bool(st.get("ok") and st.get("endpoint_id") and str(st.get("ticket", "")).startswith("endpoint")),
        f"id={str(st.get('endpoint_id', ''))[:12]}..., files={st.get('public_files')}",
    )
    for cmd, key in (
        ({"cmd": "list"}, "files"),
        ({"cmd": "manifest"}, "files"),
        ({"cmd": "services_list"}, "services"),
        ({"cmd": "sites_list"}, "sites"),
        ({"cmd": "mail_inbox"}, "messages"),
        ({"cmd": "chat_state"}, "hosted"),
    ):
        r = daemon_ipc(cmd)
        check(f"Local IPC {cmd['cmd']}", bool(r.get("ok") and key in r), f"error={r.get('error')}" if not r.get("ok") else f"{key}={len(r[key])}")

    # 4. agora-audit reports iroh 2.0.0 & 0 failures
    ar = run_cmd([AUDIT_BIN, "--json"])
    adata = json.loads(ar.stdout) if ar.stdout.strip().startswith("{") else {}
    iroh_chk = next((c for c in (adata.get("checks") or []) if c.get("id") == "iroh_version"), {})
    check(
        "agora-audit reports iroh 2.0.0 with 0 failed checks",
        ar.returncode == 0 and "2.0.0" in str(iroh_chk.get("detail", "")),
        f"rc={ar.returncode}, iroh_chk={iroh_chk.get('detail')}, summary={adata.get('summary')}",
    )


def run_peer_checks(peer_ticket: str, svc_slug: str, send_mail: bool) -> None:
    print(f"\n=== Dual-VM Interop Checks (agora/1 & agora/svc/1 -> {peer_ticket[:18]}...) ===\n")

    # 1. peer_profile
    prof = daemon_ipc({"cmd": "peer_profile", "ticket": peer_ticket})
    check(
        "peer_profile over agora/1 QUIC",
        bool(prof.get("ok") and prof.get("endpoint_id")),
        f"user={prof.get('username')}, id={str(prof.get('endpoint_id', ''))[:12]}..." if prof.get("ok") else str(prof.get("error")),
    )

    # 2. peer_list + byte-range file read (if any file exists)
    plist = daemon_ipc({"cmd": "peer_list", "ticket": peer_ticket})
    files = plist.get("files") or []
    check("peer_list over agora/1 QUIC", bool(plist.get("ok")), f"{len(files)} file(s)" if plist.get("ok") else str(plist.get("error")))

    if files:
        sample = next((f for f in files if not f.endswith(".json")), files[0])
        rng = daemon_ipc({"cmd": "peer_get_range", "ticket": peer_ticket, "path": sample, "offset": 0, "length": 1024})
        raw_ok = False
        if rng.get("ok"):
            try:
                raw_bytes = base64.b64decode(rng.get("data_b64", ""))
                raw_ok = len(raw_bytes) == int(rng.get("length", -1))
            except Exception:
                raw_ok = False
        check(
            f"peer_get_range ({sample})",
            raw_ok,
            f"len={rng.get('length')}/{rng.get('size')}" if rng.get("ok") else str(rng.get("error")),
        )
    else:
        warn("peer_get_range skipped", "remote peer ~/Agora has 0 files")

    # 3. peer_search
    psearch = daemon_ipc({"cmd": "peer_search", "ticket": peer_ticket, "query": "agora", "limit": 5})
    check(
        "peer_search over agora/1 QUIC",
        bool(psearch.get("ok")),
        f"count={psearch.get('count')}" if psearch.get("ok") else str(psearch.get("error")),
    )

    # 4. chat_discover (reachable RPC proof even if peer is in DND)
    cdisc = daemon_ipc({"cmd": "chat_discover", "target": peer_ticket})
    c_err = str(cdisc.get("error") or "")
    chat_reachable = bool(cdisc.get("ok")) or ("DND" in c_err) or ("Comms offline" in c_err)
    check(
        "chat_discover over agora/1 QUIC",
        chat_reachable,
        f"rooms={len(cdisc.get('rooms') or [])}" if cdisc.get("ok") else c_err,
    )

    # 5. peer_site_info if remote exposes a declarative [SITE]
    site_markers = [f for f in files if f.endswith("/.agora-site.json") or f == ".agora-site.json"]
    if site_markers:
        site_dir = str(Path(site_markers[0]).parent)
        if site_dir == ".":
            site_dir = ""
        if site_dir:
            sinfo = daemon_ipc({"cmd": "peer_site_info", "ticket": peer_ticket, "site": site_dir})
            check(
                f"peer_site_info ({site_dir})",
                bool(sinfo.get("ok")),
                str(sinfo.get("name") or sinfo.get("site_id") or sinfo.get("error")),
            )
    else:
        warn("peer_site_info skipped", "remote peer has no .agora-site.json folder")

    # 6. Optional mail_send (off by default to avoid inbox clutter)
    if send_mail:
        ms = daemon_ipc({
            "cmd": "mail_send",
            "to": peer_ticket,
            "mailbox": "general",
            "subject": "Agora Track 4 iroh 2.0.0 interop check",
            "body": "Automated verification message over agora/1 QUIC.",
        })
        check(
            "mail_send over agora/1 QUIC",
            bool(ms.get("ok") and ms.get("status") == "sent"),
            f"status={ms.get('status')}, error={ms.get('error')}",
        )

    # 7. peer_services_list + raw stream splice over agora/svc/1
    psvcs = daemon_ipc({"cmd": "peer_services_list", "ticket": peer_ticket})
    svc_list = psvcs.get("services") or []
    check(
        "peer_services_list over agora/1 QUIC",
        bool(psvcs.get("ok")),
        f"{len(svc_list)} public service(s)" if psvcs.get("ok") else str(psvcs.get("error")),
    )

    chosen = svc_slug
    if not chosen:
        live_svcs = [s["slug"] for s in svc_list if s.get("enabled", True) and s.get("quic_enabled", True) and s.get("live")]
        if live_svcs:
            chosen = "card" if "card" in live_svcs else live_svcs[0]

    if chosen:
        ok, detail = bridge_http_get(peer_ticket, chosen, "/")
        check(f"agora/svc/1 raw stream splice to peer '{chosen}'", ok, detail)
    else:
        warn("agora/svc/1 splice skipped", "no live public QUIC service advertised by peer (start e.g. agora-card or pass --svc <slug>)")


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify iroh 2.0.0 (Rust 1.7.0) upgrade & dual-VM interop.")
    parser.add_argument("--peer", default="", help="Remote node EndpointTicket for dual-VM testing.")
    parser.add_argument("--svc", default="", help="Specific remote service slug to splice via agora/svc/1.")
    parser.add_argument("--send-mail", action="store_true", help="Send a single test mail to --peer.")
    args = parser.parse_args()

    run_local_checks()
    if args.peer.strip():
        run_peer_checks(args.peer.strip(), args.svc.strip(), args.send_mail)

    print(f"\n=== Result: {passed}/{passed + failed} passed, {failed} failed, {warned} warning(s) ===")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
