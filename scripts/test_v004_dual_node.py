#!/usr/bin/env python3
"""Unified Dual-Node End-to-End Smoke Test for Agora OS v0.04 Golden Images."""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "/opt/agora/viewer")
from portal import agora_feeds as af

DAEMON_SOCK = "/run/agora/daemon.sock"
SVC_BRIDGE_SOCK = "/run/agora/svc-bridge.sock"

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


def run(cmd: list[str], timeout: float = 30.0) -> subprocess.CompletedProcess[str]:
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
    return json.loads(buf.decode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Dual-node v0.04 verification across cloned golden VMs.")
    parser.add_argument("--peer", required=True, help="Node B EndpointTicket.")
    parser.add_argument("--send-mail", action="store_true", help="Send one signed Ed25519 test mail.")
    parser.add_argument("--check-feeds", action="store_true", help="Poll Node B agora-blog /feed.xml into a temp DB.")
    parser.add_argument("--check-discovery", action="store_true", help="Verify Node B appears in disc_list after sync.")
    parser.add_argument("--expect-private", action="store_true", help="Verify Node B (Private Client) is NOT listed.")
    parser.add_argument("--verify-bundle", default="", help="Optional .agorapkg exported on Node B to verify/import.")
    args = parser.parse_args()

    print("=== Agora OS v0.04 Dual-Node End-to-End Verification ===\n")

    # 1. Local baseline & distinct identity check (proves golden-wipe worked)
    st = daemon_ipc({"cmd": "status"})
    my_eid = str(st.get("endpoint_id") or "")
    check("Local daemon online with fresh endpoint_id", bool(st.get("ok") and my_eid), f"me={my_eid[:12]}...")

    ar = run(["/usr/local/bin/agora-audit", "--json"])
    adata = json.loads(ar.stdout) if ar.stdout.strip().startswith("{") else {}
    iroh_chk = next((c for c in (adata.get("checks") or []) if c.get("id") == "iroh_version"), {})
    check("Local agora-audit reports 0 fail & iroh 2.0.0", ar.returncode == 0 and "2.0.0" in str(iroh_chk.get("detail", "")), iroh_chk.get("detail", ""))

    # 2. Peer identity distinctness & agora/1 QUIC RPCs
    prof = daemon_ipc({"cmd": "peer_profile", "ticket": args.peer})
    peer_eid = str(prof.get("endpoint_id") or "")
    check(
        "Node B reachable over agora/1 (distinct identity from Node A)",
        bool(prof.get("ok") and peer_eid and peer_eid != my_eid),
        f"peer={peer_eid[:12]}... user={prof.get('username')}" if prof.get("ok") else str(prof.get("error")),
    )

    plist = daemon_ipc({"cmd": "peer_list", "ticket": args.peer})
    files = plist.get("files") or []
    check("peer_list over agora/1", bool(plist.get("ok")), f"{len(files)} file(s)" if plist.get("ok") else str(plist.get("error")))
    if files:
        sample = next((f for f in files if not f.endswith(".json")), files[0])
        rng = daemon_ipc({"cmd": "peer_get_range", "ticket": args.peer, "path": sample, "offset": 0, "length": 512})
        raw_ok = bool(rng.get("ok")) and len(base64.b64decode(rng.get("data_b64", ""))) == int(rng.get("length", -1))
        check(f"peer_get_range ({sample})", raw_ok)
    else:
        warn("peer_get_range skipped", "Node B ~/Agora has 0 files")

    psearch = daemon_ipc({"cmd": "peer_search", "ticket": args.peer, "query": "agora", "limit": 5})
    check("peer_search over agora/1", bool(psearch.get("ok")), f"count={psearch.get('count')}")

    cdisc = daemon_ipc({"cmd": "chat_discover", "target": args.peer})
    chat_ok = bool(cdisc.get("ok")) or ("DND" in str(cdisc.get("error", ""))) or ("Comms offline" in str(cdisc.get("error", "")))
    check("chat_discover over agora/1", chat_ok, str(cdisc.get("error") or f"rooms={len(cdisc.get('rooms') or [])}"))

    # 3. agora/svc/1 raw stream splice (card)
    psvcs = daemon_ipc({"cmd": "peer_services_list", "ticket": args.peer})
    svcs = psvcs.get("services") or []
    live_slugs = [s["slug"] for s in svcs if s.get("live") and s.get("enabled", True) and s.get("quic_enabled", True)]
    check("peer_services_list over agora/1", bool(psvcs.get("ok")), f"live={live_slugs}")

    if "card" in live_slugs:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(15.0)
            s.connect(SVC_BRIDGE_SOCK)
            s.sendall((json.dumps({"ticket": args.peer, "service": "card"}) + "\n").encode("utf-8"))
            ack = json.loads(s.makefile("rb").readline().decode("utf-8"))
            s.sendall(b"GET / HTTP/1.1\r\nHost: card.agora.local\r\nConnection: close\r\n\r\n")
            resp = s.recv(65536)
        check("agora/svc/1 splice to Node B agora-card returns HTTP 200", bool(ack.get("ok")) and b"200 OK" in resp and b"Agora Node Card" in resp)
    else:
        warn("agora-card splice skipped", "start agora-card on Node B (agora-store-ctl install agora-card)")

    # 4. Track 6 Feeds live poll against Node B agora-blog
    if args.check_feeds:
        tmp = Path(tempfile.mkdtemp(prefix="agora-dn-feed-"))
        try:
            store = af.FeedStore(tmp / "feeds.db")
            sid = store.add_subscription(label="Node B Blog", target=args.peer, slug="blog", poll_interval_sec=60)
            res = af.poll_subscription(store, sid)
            check("Track 6 live feed poll of Node B agora-blog /feed.xml", bool(res.get("ok")), str(res))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # 5. Optional signed mail
    if args.send_mail:
        ms = daemon_ipc({
            "cmd": "mail_send", "to": args.peer, "mailbox": "general",
            "subject": "Agora OS v0.04 golden dual-node check",
            "body": "Verified end-to-end over iroh 2.0.0 (Rust 1.7.0) QUIC.",
        })
        check("Signed Ed25519 mail_send to Node B", bool(ms.get("ok") and ms.get("status") == "sent"), str(ms))

    # 6. Track 7 cross-node sneakernet bundle pinned to Node B pubkey
    if args.verify_bundle:
        bp = Path(args.verify_bundle).expanduser()
        tmp = Path(tempfile.mkdtemp(prefix="agora-dn-pkg-"))
        try:
            rv = run(["/usr/local/bin/agora-bundle", "verify", str(bp), "--expect-pubkey", peer_eid, "--json"])
            ri = run(["/usr/local/bin/agora-bundle", "import", str(bp), "--dest", str(tmp / "imp"), "--expect-pubkey", peer_eid, "--json"])
            check(
                "Track 7 cross-node .agorapkg verify + import pinned to Node B key",
                rv.returncode == 0 and ri.returncode == 0,
                (rv.stderr or ri.stderr or rv.stdout).strip()[:160],
            )
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # 7. Track 8 opt-in discovery vs Private Client isolation
    if args.check_discovery or args.expect_private:
        ds = daemon_ipc({"cmd": "disc_sync"})
        dl = daemon_ipc({"cmd": "disc_list"})
        eids = {e.get("endpoint_id") for e in (dl.get("entries") or [])}
        if args.expect_private:
            check("Track 8 Private Client Node B is NOT listed in discovery", peer_eid not in eids, f"cached={len(eids)}")
        else:
            check("Track 8 opted-in Node B discovered via agora-card directory", bool(ds.get("ok")) and peer_eid in eids, f"cached={len(eids)}")

    # 8. Track 1 & 5 local launcher sanity checks
    w_r = run(["/usr/local/bin/agora-wine", "--list-recipes", "--json"])
    w_data = json.loads(w_r.stdout) if w_r.stdout.strip().startswith("{") else {}
    check("Track 1/5 Wine launcher & 8 recipes intact on golden image", w_r.returncode == 0 and len(w_data.get("recipes") or {}) == 8)

    print(f"\n=== Result: {passed}/{passed + failed} passed, {failed} failed, {warned} warning(s) ===")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
