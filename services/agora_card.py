#!/usr/bin/env python3
"""
agora-card — Zero-JS public node landing page & service directory for Agora OS.
Binds strictly to /run/agora-services/card.sock (zero TCP).
"""

from __future__ import annotations

import html
import json
import os
import signal
import socketserver
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, "/opt/agora/daemon")
try:
    import agora_services as svc
except Exception:
    svc = None

SOCK_PATH = Path(os.environ.get("AGORA_CARD_SOCK", "/run/agora-services/card.sock"))
PROFILE_PATH = Path("/var/lib/agora/node/profile.json")

CSS = """
body { background:#121212; color:#e0e0e0; font-family:'Liberation Sans',sans-serif; margin:0; padding:24px; }
.wrap { max-width:860px; margin:0 auto; }
header { display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid #2e2e2e; padding-bottom:12px; margin-bottom:20px; }
h1 { margin:0; font-size:22px; color:#35a854; }
h2 { margin:0 0 12px; font-size:15px; color:#35a854; }
a { color:#4ade80; text-decoration:none; }
a:hover { text-decoration:underline; }
.badge { font-family:monospace; font-size:11px; padding:3px 7px; border-radius:3px; border:1px solid #166534; background:#0f291a; color:#4ade80; }
.badge-off { font-family:monospace; font-size:11px; padding:3px 7px; border-radius:3px; border:1px solid #374151; background:#1f2937; color:#9ca3af; }
.badge-warn { font-family:monospace; font-size:11px; padding:3px 7px; border-radius:3px; border:1px solid #92400e; background:#271e0f; color:#fbbf24; }
.card { background:#1a1a1a; border:1px solid #2e2e2e; padding:16px; margin-bottom:16px; }
.bio { white-space:pre-wrap; line-height:1.5; color:#d0d0d0; margin-top:8px; font-size:14px; }
.svc-item { border-top:1px solid #262626; padding:12px 0; }
.svc-item:first-child { border-top:none; padding-top:0; }
.svc-row { display:flex; justify-content:space-between; align-items:center; gap:10px; flex-wrap:wrap; }
.svc-title { font-weight:bold; font-size:15px; color:#f0f0f0; }
.meta { color:#9ca3af; font-family:monospace; font-size:12px; margin-top:4px; }
"""


def _load_profile() -> dict:
    defaults = {"username": "agora", "bio": "Independent Agora OS peer node.", "node_online": True}
    try:
        if PROFILE_PATH.is_file():
            raw = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                defaults["username"] = str(raw.get("username") or "agora").strip() or "agora"
                defaults["bio"] = str(raw.get("bio") or "").strip() or defaults["bio"]
                defaults["node_online"] = bool(raw.get("node_online", True))
    except Exception:
        pass
    return defaults


def _load_public_services() -> list[dict]:
    if svc is None:
        return []
    try:
        return svc.list_services(public_only=True)
    except Exception:
        return []


def _page(title: str, body: str) -> bytes:
    doc = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)} — Agora Node Card</title>"
        f"<style>{CSS}</style></head><body><div class='wrap'>"
        f"{body}</div></body></html>"
    )
    return doc.encode("utf-8")


class UnixHTTPServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def get_request(self):
        req, _addr = self.socket.accept()
        return req, ("unix", 0)


class CardHandler(BaseHTTPRequestHandler):
    server_version = "AgoraCard/1.0"
    sys_version = ""

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write(f"[agora-card] {fmt % args}\n")

    def _send_bytes(self, code: int, body: bytes, content_type: str = "text/html; charset=utf-8") -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = urllib.parse.urlsplit(self.path).path
        if path not in ("", "/"):
            self._send_bytes(404, _page("Not Found", "<div class='card'><b>404</b> — Unknown path.</div>"))
            return

        prof = _load_profile()
        services = _load_public_services()
        username = prof["username"]

        if services:
            rows = []
            for item in services:
                slug = str(item.get("slug", ""))
                title = str(item.get("title") or slug)
                desc = str(item.get("description") or "")
                live = bool(item.get("live"))
                quic_on = bool(item.get("quic_enabled", True))
                onion_on = bool(item.get("onion_enabled", False))
                onion_addr = str(item.get("onion_address") or "")

                badges = []
                badges.append("<span class='badge'>LIVE</span>" if live else "<span class='badge-off'>OFFLINE</span>")
                if quic_on:
                    badges.append("<span class='badge'>QUIC</span>")
                if onion_on:
                    badges.append("<span class='badge-warn'>.ONION</span>")

                extra = []
                if desc:
                    extra.append(f"<div style='color:#c0c0c0;margin-top:4px;font-size:13px;'>{html.escape(desc)}</div>")
                extra.append(f"<div class='meta'>Slug: <code>{html.escape(slug)}</code></div>")
                if onion_on and onion_addr:
                    extra.append(f"<div class='meta'>Tor v3: <code>http://{html.escape(onion_addr)}</code></div>")

                rows.append(
                    f"<div class='svc-item'>"
                    f"<div class='svc-row'><span class='svc-title'>{html.escape(title)}</span>"
                    f"<div style='display:flex;gap:6px;'>{''.join(badges)}</div></div>"
                    f"{''.join(extra)}</div>"
                )
            svc_html = "".join(rows)
        else:
            svc_html = "<div class='meta'>No public services are currently advertised on this node.</div>"

        body = f"""
        <header>
          <h1>@{html.escape(username)}</h1>
          <span class='badge'>AGORA NODE CARD • ZERO-JS</span>
        </header>
        <div class='card'>
          <h2>About This Node</h2>
          <div class='bio'>{html.escape(prof['bio'])}</div>
        </div>
        <div class='card'>
          <h2>Published Services ({len(services)})</h2>
          {svc_html}
        </div>
        <div class='meta'>Served over Unix domain socket • Zero TCP host exposure.</div>
        """
        self._send_bytes(200, _page(f"@{username}", body))


def main() -> None:
    SOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    if SOCK_PATH.exists():
        SOCK_PATH.unlink()

    httpd = UnixHTTPServer(str(SOCK_PATH), CardHandler)
    os.chmod(SOCK_PATH, 0o660)

    def _shutdown(_signum, _frame):
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    sys.stderr.write(f"[agora-card] Listening on {SOCK_PATH}\n")
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
        if SOCK_PATH.exists():
            SOCK_PATH.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
