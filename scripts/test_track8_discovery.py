#!/usr/bin/env python3
"""Automated Track 8 verification — opt-in agora-card discovery, crypto, privacy & Portal UI."""

from __future__ import annotations

import json
import os
import secrets
import shutil
import socket
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, "/opt/agora/daemon")
sys.path.insert(0, "/opt/agora/viewer")

import agora_discovery as ad

DAEMON_SOCK = "/run/agora/daemon.sock"
passed = 0
failed = 0


def check(name: str, cond: bool, detail: str = "") -> bool:
    global passed, failed
    if cond:
        passed += 1
        print(f"PASS [OK]  {name}" + (f" — {detail}" if detail else ""))
        return True
    failed += 1
    print(f"FAIL [ERR] {name}" + (f" — {detail}" if detail else ""))
    return False


def pubhex(seed: bytes) -> str:
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        return Ed25519PrivateKey.from_private_bytes(seed).public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
    except ImportError:
        from nacl.signing import SigningKey
        return bytes(SigningKey(seed).verify_key).hex()


def daemon_ipc(payload: dict) -> dict:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(6.0)
        s.connect(DAEMON_SOCK)
        s.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        buf = bytearray()
        while not buf.endswith(b"\n"):
            ch = s.recv(65536)
            if not ch:
                break
            buf.extend(ch)
    return json.loads(buf.decode("utf-8"))


def main() -> int:
    print("=== Track 8: Opt-In Decentralized agora-card Discovery Verification ===\n")

    tmp = Path(tempfile.mkdtemp(prefix="agora-t8-"))
    try:
        cfg_p = tmp / "config.json"
        dm = ad.DiscoveryManager(config_path=cfg_p)

        # 1. Default OFF & Private Client hard-lock
        check("Default discovery state is OFF (enabled/lan/dht all False)", not dm.is_active() and not dm.is_lan_active() and not dm.is_dht_active())

        dm.set_private_client(True)
        locked_err = False
        try:
            dm.set_config({"enabled": True, "lan_enabled": True, "dht_enabled": True})
        except ad.DiscoveryError:
            locked_err = True
        check("Private Client hard-locks discovery OFF and refuses opt-in", locked_err and not dm.is_active())

        dm.set_private_client(False)
        dm.set_config({"enabled": True, "lan_enabled": True, "dht_enabled": False})

        # 2. Signed announcement round-trip, forged ticket & .onion omission
        sk_a = b"\x11" * 32
        pk_a = pubhex(sk_a)
        sk_b = b"\x22" * 32
        pk_b = pubhex(sk_b)

        fake_ticket_map = {"endpoint_fake_a": pk_a, "endpoint_fake_b": pk_b}
        verify_fn = lambda t: fake_ticket_map.get(t, "")

        pkt_a = ad.sign_card_announcement(
            sk_a, endpoint_id=pk_a, ticket="endpoint_fake_a",
            username="nodeA", bio="Test card", public_services=["blog", "card"],
            seq=100,
        )
        check(
            "Announcement omits .onion metadata and passes Ed25519 verification",
            "onion_address" not in pkt_a["payload"]
            and ad.verify_card_announcement(pkt_a, verify_ticket_fn=verify_fn)["endpoint_id"] == pk_a,
        )

        # Forged ticket pointing to node B signed by node A
        forged_pkt = ad.sign_card_announcement(
            sk_a, endpoint_id=pk_a, ticket="endpoint_fake_b",
            username="spoof", bio="", public_services=[], seq=101,
        )
        forged_rejected = False
        try:
            ad.verify_card_announcement(forged_pkt, verify_ticket_fn=verify_fn)
        except ad.DiscoveryError:
            forged_rejected = True
        check("Forged ticket->endpoint_id mismatch rejected", forged_rejected)

        # Flipped sig & expired/future-skew
        bad_sig = {"payload": pkt_a["payload"], "sig_b64": ad.base64.b64encode(b"\x00" * 64).decode("ascii")}
        old_pkt = ad.sign_card_announcement(
            sk_a, endpoint_id=pk_a, ticket="endpoint_fake_a",
            username="nodeA", bio="", public_services=[], now_ts=int(time.time()) - 5000, seq=102,
        )
        fut_pkt = ad.sign_card_announcement(
            sk_a, endpoint_id=pk_a, ticket="endpoint_fake_a",
            username="nodeA", bio="", public_services=[], now_ts=int(time.time()) + 5000, seq=103,
        )
        bad_ok = True
        for bp in (bad_sig, old_pkt, fut_pkt):
            try:
                ad.verify_card_announcement(bp, verify_ticket_fn=verify_fn)
                bad_ok = False
            except ad.DiscoveryError:
                pass
        check("Invalid signature, expired TTL, and future clock skew rejected", bad_ok)

        # 3. Ingest, replay guard, blocklist filtering & rate limit
        r_in = dm.ingest_announcement(pkt_a, source_key="quic:peerA", verify_ticket_fn=verify_fn)
        r_rep = dm.ingest_announcement(pkt_a, source_key="quic:peerA", verify_ticket_fn=verify_fn)
        check(
            "Ingest stores valid card & rejects replayed seq/ts",
            r_in.get("ok") is True and r_rep.get("ok") is False,
        )

        pkt_b = ad.sign_card_announcement(
            sk_b, endpoint_id=pk_b, ticket="endpoint_fake_b",
            username="nodeB", bio="Blocked", public_services=["card"], seq=200,
        )
        r_blk = dm.ingest_announcement(pkt_b, source_key="quic:peerB", blocked_ids={pk_b}, verify_ticket_fn=verify_fn)
        vis_after_blk = dm.list_entries(blocked_ids={pk_a})
        check(
            "Blocklist drops blocked announcements on ingest AND hides cached blocked entries",
            r_blk.get("ok") is False and len(vis_after_blk) == 0,
        )

        rl_hit = False
        for i in range(15):
            px = ad.sign_card_announcement(
                sk_a, endpoint_id=pk_a, ticket="endpoint_fake_a",
                username="nodeA", bio="", public_services=[], seq=300 + i,
            )
            rr = dm.ingest_announcement(px, source_key="quic:flooder", verify_ticket_fn=verify_fn)
            if not rr.get("ok") and "rate limit" in str(rr.get("error", "")).lower():
                rl_hit = True
                break
        check("Per-sender sliding-window rate limiter throttles flood", rl_hit)

        # 4. Private Client transition wipes cached entries immediately
        dm.set_private_client(True)
        check("Switching to Private Client clears directory cache", len(dm.list_entries()) == 0 and not dm.is_active())

        # 5. Bounded BEP-5 bencode & bogon IP filtering
        enc = ad.bencode_encode({"t": b"\x01\x02", "v": [1, b"abc"]})
        dec = ad.bencode_decode(enc)
        bad_benc = False
        for bad in (b"i01e", b"i-0e", b"4:ab", b"1:atrail"):
            try:
                ad.bencode_decode(bad)
                bad_benc = True
            except ad.DiscoveryError:
                pass
        # 127.0.0.1:6881 (bogon) + 1.1.1.1:6881 (global)
        compact = socket.inet_aton("127.0.0.1") + b"\x1a\xe1" + socket.inet_aton("1.1.1.1") + b"\x1a\xe1"
        peers = ad._unpack_compact_peers([compact[:6], compact[6:]])
        check(
            "BEP-5 bencode rejects malformed frames & filters non-global IPs",
            dec[b"t"] == b"\x01\x02" and not bad_benc and peers == [("1.1.1.1", 6881)],
            f"peers={peers}",
        )

        # 6. Live agora-daemon IPC check (restores original config cleanly)
        orig = daemon_ipc({"cmd": "disc_status"})
        live_ok = False
        detail = ""
        try:
            if orig.get("ok"):
                r_priv = daemon_ipc({"cmd": "disc_set_private", "private_client": True})
                r_deny = daemon_ipc({"cmd": "disc_set", "patch": {"enabled": True}})
                r_sync_deny = daemon_ipc({"cmd": "disc_sync"})
                live_ok = (
                    r_priv.get("private_client") is True
                    and r_priv.get("active") is False
                    and r_deny.get("ok") is False
                    and r_sync_deny.get("ok") is False
                )
                detail = f"deny={r_deny.get('error')}"
            else:
                detail = str(orig.get("error"))
        finally:
            daemon_ipc({"cmd": "disc_set_private", "private_client": bool(orig.get("private_client", False))})
            if not orig.get("private_client", False):
                daemon_ipc({
                    "cmd": "disc_set",
                    "patch": {
                        "enabled": bool(orig.get("enabled", False)),
                        "lan_enabled": bool(orig.get("lan_enabled", False)),
                        "dht_enabled": bool(orig.get("dht_enabled", False)),
                        "announce_interval_sec": int(orig.get("announce_interval_sec") or 60),
                        "bootstrap_peers": orig.get("bootstrap_peers") or [],
                    },
                })
        check("Live daemon enforces disc_set_private lock & restores state", live_ok, detail)

        # 7. Check no agora-svc-* user can read /var/lib/agora/discovery
        disc_dir = Path("/var/lib/agora/discovery")
        mode_ok = False
        if disc_dir.is_dir():
            import grp, pwd, stat
            st_d = os.lstat(disc_dir)
            mode_ok = (
                stat.S_IMODE(st_d.st_mode) == 0o750
                and pwd.getpwuid(st_d.st_uid).pw_name == "agora-net"
                and grp.getgrgid(st_d.st_gid).gr_name == "agora"
            )
        check("/var/lib/agora/discovery is 0750 agora-net:agora (isolated from agora-svc-*)", mode_ok)

        # 8. Offscreen DiscoveryDialog & AgoraPortal wiring
        mw_src = Path("/opt/agora/viewer/portal/main_window.py").read_text(encoding="utf-8")
        from PyQt6.QtWidgets import QApplication
        from portal.discovery_dialog import DiscoveryDialog
        from portal.main_window import AgoraPortal

        app = QApplication.instance() or QApplication([sys.argv[0]])
        d_locked = DiscoveryDialog(private_client=True, auto_load=False)
        ui_ok = (
            d_locked.lock_frame.isHidden() is False
            and not d_locked.chk_enabled.isEnabled()
            and not d_locked.btn_save.isEnabled()
            and callable(getattr(AgoraPortal, "open_discovery_dialog", None))
            and "Node Discovery..." in mw_src
        )
        d_locked.close()
        check("DiscoveryDialog locks UI in Private Client mode & AgoraPortal hooks wired", ui_ok)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n=== Result: {passed}/{passed + failed} passed, {failed} failed ===")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
