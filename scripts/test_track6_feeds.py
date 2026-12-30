#!/usr/bin/env python3
"""Automated Track 6 verification — safe XML parser, wire guard, blocklist/privacy & Portal UI."""

from __future__ import annotations

import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, "/opt/agora/viewer")

from portal import agora_feeds as af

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


class _MockUnixServer:
    def __init__(self, path: Path, handler):
        self.path = path
        self.handler = handler
        self.hits: list[bytes] = []
        self._stop = threading.Event()
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.bind(str(path))
        self._sock.listen(8)
        self._sock.settimeout(0.2)
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                conn.settimeout(2.0)
                self.handler(conn, self.hits)
            except Exception:
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

    def close(self) -> None:
        self._stop.set()
        try:
            self._sock.close()
        except OSError:
            pass
        self._thread.join(timeout=2.0)


def main() -> int:
    print("=== Track 6: Portal Atom/RSS Feed Subscriptions Verification ===\n")

    # 1. agora_blog.py Atom namespace bug fixed
    blog_src = Path("/opt/agora/services/agora_blog.py").read_text(encoding="utf-8")
    check(
        "agora_blog.py uses valid RFC 4287 Atom xmlns",
        "<feed xmlns='http://www.w3.org/2005/Atom'>" in blog_src and "[http://www.w3.org/2005/Atom]" not in blog_src,
    )

    # 2. Valid Atom 1.0 & RSS 2.0 parsing (incl. HTML sanitization & safe link check)
    atom_sample = (
        b"<?xml version='1.0' encoding='utf-8'?>"
        b"<feed xmlns='http://www.w3.org/2005/Atom'>"
        b"<title>Node B Blog</title><id>agora:blog:feed</id>"
        b"<entry><title>Hello Peer</title><id>agora:blog:hello</id>"
        b"<link href='/post/hello'/><updated>2026-12-29T10:00:00Z</updated>"
        b"<summary type='html'>&lt;script&gt;alert(1)&lt;/script&gt;"
        b"&lt;img src='https://evil.example/track.png' onerror='fetch(1)'&gt;"
        b"&lt;p&gt;Safe &lt;b&gt;body&lt;/b&gt; text.&lt;/p&gt;</summary></entry>"
        b"<entry><title>Evil Links</title><id>agora:blog:evil</id>"
        b"<link href='https://evil.example/x'/>"
        b"<summary><![CDATA[<iframe src='https://x'></iframe>Clean text <!DOCTYPE html>]]></summary></entry>"
        b"</feed>"
    )
    pa = af.parse_feed_xml(atom_sample)
    check(
        "Valid Atom 1.0 parsed & HTML scripts/img/iframe stripped to plain text",
        pa.fmt == "atom"
        and pa.title == "Node B Blog"
        and len(pa.entries) == 2
        and "alert(1)" not in pa.entries[0].summary
        and "evil.example" not in pa.entries[0].summary
        and "Safe body text." in pa.entries[0].summary
        and "Clean text" in pa.entries[1].summary,
        repr(pa.entries[0].summary),
    )

    rss_sample = (
        b"<?xml version='1.0' encoding='UTF-8'?>"
        b"<rss version='2.0'><channel><title>RSS Node</title>"
        b"<item><title>RSS Item</title><guid>r1</guid><link>/post/r1</link>"
        b"<pubDate>Tue, 29 Dec 2026 12:00:00 GMT</pubDate>"
        b"<description><![CDATA[<style>body{display:none}</style><p>Hello RSS</p>]]></description>"
        b"</item></channel></rss>"
    )
    pr = af.parse_feed_xml(rss_sample)
    check(
        "Valid RSS 2.0 parsed & style tag stripped",
        pr.fmt == "rss" and pr.title == "RSS Node" and len(pr.entries) == 1 and pr.entries[0].summary == "Hello RSS",
    )

    # 3. Safe link validation
    check(
        "Safe link resolver allows relative /post/... & blocks https/js/ui/protocol-relative",
        af.resolve_safe_post_url("nodeb", "blog", "/post/hello") == "agora://service/nodeb/blog/post/hello"
        and af.resolve_safe_post_url("nodeb", "blog", "https://evil.example/") is None
        and af.resolve_safe_post_url("nodeb", "blog", "javascript:alert(1)") is None
        and af.resolve_safe_post_url("nodeb", "blog", "//evil.example/a") is None
        and af.resolve_safe_post_url("nodeb", "blog", "agora://ui/tok/download") is None,
    )

    # 4. Malicious XML payloads rejected (XXE, Billion Laughs, param entity, encoding, size, depth, non-feed root)
    bad_xml_cases = {
        "xxe": b'<?xml version="1.0"?><!DOCTYPE feed [<!ENTITY x SYSTEM "file:///etc/passwd">]><feed><title>&x;</title></feed>',
        "billion_laughs": (
            b'<?xml version="1.0"?><!DOCTYPE lolz ['
            b'<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;">'
            b'<!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;">]><feed><title>&lol3;</title></feed>'
        ),
        "param_entity": b'<?xml version="1.0"?><!DOCTYPE feed [<!ENTITY % p SYSTEM "http://evil.example/dtd">%p;]><feed/>',
        "utf16_nulls": "<feed/>".encode("utf-16"),
        "utf7_decl": b'<?xml version="1.0" encoding="UTF-7"?><feed/>',
        "oversized": b"<feed>" + (b"a" * (af.MAX_FEED_BYTES + 10)) + b"</feed>",
        "deep_nest": (b"<feed>" + b"<a>" * 30 + b"</a>" * 30 + b"</feed>"),
        "html_root": b"<html><body><script>alert(1)</script></body></html>",
    }
    accepted = []
    for label, blob in bad_xml_cases.items():
        try:
            af.parse_feed_xml(blob)
            accepted.append(label)
        except af.FeedSecurityError:
            pass
    check("All 8 malicious XML payloads rejected with FeedSecurityError", not accepted, f"accepted={accepted}")

    # 5. Mock daemon.sock + svc-bridge.sock tests (wire, chunked, redirect, blocklist, offline, Private Client)
    tmp_dir = Path(tempfile.mkdtemp(prefix="agora-t6-"))
    try:
        db_path = tmp_dir / "feeds.db"
        daemon_sock = tmp_dir / "daemon.sock"
        bridge_sock = tmp_dir / "bridge.sock"

        daemon_state = {"blocked": [], "alias_map": {"nodeb": "eid_b", "nodec": "eid_c", "noded": "eid_d"}}

        def handle_daemon(conn: socket.socket, _hits: list[bytes]) -> None:
            line = conn.recv(4096)
            req = json.loads(line.decode("utf-8"))
            cmd = req.get("cmd")
            if cmd == "block_list":
                resp = {"ok": True, "blocked": daemon_state["blocked"]}
            elif cmd == "resolve_peer":
                q = str(req.get("query") or "")
                eid = daemon_state["alias_map"].get(q, "")
                resp = {"ok": True, "endpoint_id": eid} if eid else {"ok": False}
            else:
                resp = {"ok": True, "contacts": [], "peers": []}
            conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))

        bridge_mode = {"mode": "chunked"}

        def handle_bridge(conn: socket.socket, hits: list[bytes]) -> None:
            line = b""
            while b"\n" not in line:
                line += conn.recv(4096)
            hits.append(line)
            conn.sendall(b'{"ok":true}\n')
            req_buf = b""
            while b"\r\n\r\n" not in req_buf and len(req_buf) < 8192:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                req_buf += chunk
            m = bridge_mode["mode"]
            if m == "chunked":
                body = atom_sample
                mid = len(body) // 2
                c1, c2 = body[:mid], body[mid:]
                resp = (
                    b"HTTP/1.1 200 OK\r\n"
                    b"Content-Type: application/atom+xml\r\n"
                    b"Transfer-Encoding: chunked\r\n\r\n"
                    + f"{len(c1):x}\r\n".encode("ascii") + c1 + b"\r\n"
                    + f"{len(c2):x}\r\n".encode("ascii") + c2 + b"\r\n"
                    + b"0\r\n\r\n"
                )
            elif m == "redirect":
                resp = b"HTTP/1.1 302 Found\r\nLocation: https://evil.example/\r\nContent-Length: 0\r\n\r\n"
            else:
                big = b"A" * (af.MAX_FEED_BYTES + 2048)
                resp = f"HTTP/1.0 200 OK\r\nContent-Length: {len(big)}\r\n\r\n".encode("ascii") + big
            conn.sendall(resp)

        d_srv = _MockUnixServer(daemon_sock, handle_daemon)
        b_srv = _MockUnixServer(bridge_sock, handle_bridge)
        try:
            store = af.FeedStore(db_path)
            sub_b = store.add_subscription(label="Node B", target="nodeb", slug="blog", poll_interval_sec=60)
            sub_c = store.add_subscription(label="Node C", target="nodec", slug="blog", poll_interval_sec=60)
            sub_d = store.add_subscription(label="Node D", target="noded", slug="blog", poll_interval_sec=60)

            # Chunked 200 OK
            res_ok = af.poll_subscription(store, sub_b, daemon_sock=str(daemon_sock), bridge_sock=str(bridge_sock))
            check("Chunked HTTP/1.1 Atom poll succeeds & inserts 2 unread items", res_ok["ok"] and res_ok["new_items"] == 2 and store.unread_total() == 2, str(res_ok))

            # Repeat poll inserts 0 duplicates
            res_dup = af.poll_subscription(store, sub_b, daemon_sock=str(daemon_sock), bridge_sock=str(bridge_sock))
            check("Duplicate entry IDs are deduplicated on re-poll", res_dup["ok"] and res_dup["new_items"] == 0)

            # Redirect rejected
            bridge_mode["mode"] = "redirect"
            res_redir = af.poll_subscription(store, sub_b, daemon_sock=str(daemon_sock), bridge_sock=str(bridge_sock))
            check("302 redirect to clearnet is rejected", (not res_redir["ok"]) and "302" in res_redir["error"], res_redir.get("error", ""))

            # Oversized body rejected
            bridge_mode["mode"] = "oversized"
            res_big = af.poll_subscription(store, sub_b, daemon_sock=str(daemon_sock), bridge_sock=str(bridge_sock))
            check(
                "Oversized >512 KiB HTTP response fails closed",
                (not res_big["ok"]) and ("exceeds" in res_big.get("error", "").lower()),
                res_big.get("error", ""),
            )

            # Blocklist ('all' and 'comms') causes ZERO bridge dials
            bridge_mode["mode"] = "chunked"
            daemon_state["blocked"] = [
                {"endpoint_id": "eid_c", "scope": "all"},
                {"endpoint_id": "eid_d", "scope": "comms"},
            ]
            hits_before = len(b_srv.hits)
            rc = af.poll_subscription(store, sub_c, daemon_sock=str(daemon_sock), bridge_sock=str(bridge_sock))
            rd = af.poll_subscription(store, sub_d, daemon_sock=str(daemon_sock), bridge_sock=str(bridge_sock))
            check(
                "Blocklist tiers 'all' and 'comms' block polling with zero bridge dials",
                (not rc["ok"]) and (not rd["ok"]) and rc.get("skipped") == "blocked" and rd.get("skipped") == "blocked" and len(b_srv.hits) == hits_before,
            )

            # Private Client pauses auto & manual remote polls by default
            hits_before = len(b_srv.hits)
            rp_auto = af.poll_subscription(store, sub_b, is_auto=True, private_client=True, daemon_sock=str(daemon_sock), bridge_sock=str(bridge_sock))
            rp_man = af.poll_subscription(store, sub_b, is_auto=False, private_client=True, daemon_sock=str(daemon_sock), bridge_sock=str(bridge_sock))
            check(
                "Private Client pauses auto & default manual remote polls (zero dials)",
                rp_auto.get("skipped") == "private_client" and rp_man.get("skipped") == "private_client" and len(b_srv.hits) == hits_before,
            )

            # Offline mode blocks all remote polls
            store.set_setting("offline_mode", "1")
            hits_before = len(b_srv.hits)
            roff = af.poll_subscription(store, sub_b, daemon_sock=str(daemon_sock), bridge_sock=str(bridge_sock))
            check("Offline mode pauses remote polls (zero dials)", roff.get("skipped") == "offline" and len(b_srv.hits) == hits_before)
            store.set_setting("offline_mode", "0")

            # 6. Offscreen PyQt6 FeedsTab + AgoraPortal wiring & badge check
            from PyQt6.QtWidgets import QApplication
            from portal.feeds_tab import FeedsTab

            app = QApplication.instance() or QApplication([sys.argv[0]])
            badges: list[int] = []
            tab = FeedsTab(is_private_client=False, db_path=db_path)
            tab.unread_count_changed.connect(badges.append)
            tab.refresh_feeds(silent=True)
            it0 = tab.items_tree.topLevelItem(0)
            if it0 is not None:
                tab._on_item_selected(it0, 0)
            reader_txt = tab.reader.toPlainText()
            check(
                "FeedsTab renders plain text (no script/img) & decrements unread badge on read",
                it0 is not None
                and tab.items_tree.topLevelItemCount() == 2
                and "<script>" not in reader_txt
                and "<img" not in reader_txt
                and badges and badges[-1] == 1,
                f"items={tab.items_tree.topLevelItemCount()}, badges={badges}",
            )
            tab.stop_polling()
            tab.close()

            # Check main_window.py tab placement right beside P2P Mail
            mw_src = Path("/opt/agora/viewer/portal/main_window.py").read_text(encoding="utf-8")
            mail_pos = mw_src.find('addTab(self.mail_tab, "P2P Mail")')
            feeds_pos = mw_src.find('addTab(self.feeds_tab, "Feeds")')
            chat_pos = mw_src.find('addTab(self.chat_tab, "Live Chat")')
            check(
                "AgoraPortal places Feeds tab directly beside P2P Mail with #3b82f6 badge hook",
                0 < mail_pos < feeds_pos < chat_pos and "_update_feeds_tab_badge" in mw_src and "self._unread_dot_icon" in mw_src,
            )
        finally:
            d_srv.close()
            b_srv.close()
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    print(f"\n=== Result: {passed}/{passed + failed} passed, {failed} failed ===")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
