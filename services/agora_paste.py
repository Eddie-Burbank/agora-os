#!/usr/bin/env python3
"""
agora-paste — Zero-JS, RAM-only Pastebin Published Service for Agora OS.
Binds strictly to /run/agora-services/paste.sock (zero TCP).
"""

from __future__ import annotations

import html
import os
import secrets
import signal
import socketserver
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path

SOCK_PATH = Path(os.environ.get("AGORA_PASTE_SOCK", "/run/agora-services/paste.sock"))
MAX_PASTES = 200
MAX_PASTE_BYTES = 256 * 1024  # 256 KB per paste
MAX_TITLE_LEN = 80
TTL_OPTIONS = {
    "10m": ("10 minutes", 600),
    "1h": ("1 hour", 3600),
    "24h": ("24 hours", 86400),
    "7d": ("7 days", 604800),
}

_LOCK = threading.Lock()
_PASTES: dict[str, dict] = {}


def _prune_expired(now: float | None = None) -> None:
    now = now or time.time()
    expired = [pid for pid, p in _PASTES.items() if p["expires_at"] <= now]
    for pid in expired:
        _PASTES.pop(pid, None)
    while len(_PASTES) > MAX_PASTES:
        oldest = min(_PASTES.items(), key=lambda kv: kv[1]["created_at"])[0]
        _PASTES.pop(oldest, None)


def _fmt_remaining(expires_at: float) -> str:
    rem = max(0, int(expires_at - time.time()))
    if rem < 60:
        return f"{rem}s"
    if rem < 3600:
        return f"{rem // 60}m"
    if rem < 86400:
        return f"{rem // 3600}h {(rem % 3600) // 60}m"
    return f"{rem // 86400}d {(rem % 86400) // 3600}h"


CSS = """
body { background:#121212; color:#e0e0e0; font-family:'Liberation Sans',sans-serif; margin:0; padding:24px; }
.wrap { max-width:860px; margin:0 auto; }
header { display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid #2e2e2e; padding-bottom:12px; margin-bottom:20px; }
h1 { margin:0; font-size:20px; color:#35a854; }
a { color:#4ade80; text-decoration:none; }
a:hover { text-decoration:underline; }
.badge { font-family:monospace; font-size:11px; padding:3px 7px; border-radius:3px; border:1px solid #166534; background:#0f291a; color:#4ade80; }
.warn { border:1px solid #92400e; background:#271e0f; color:#fbbf24; padding:10px 12px; margin-bottom:14px; font-size:13px; }
.card { background:#1a1a1a; border:1px solid #2e2e2e; padding:16px; margin-bottom:16px; }
label { display:block; font-size:12px; color:#b0b0b0; margin:10px 0 4px; }
input[type=text], select, textarea { width:100%; box-sizing:border-box; background:#121212; color:#e0e0e0; border:1px solid #3a3a3a; padding:8px; font-family:monospace; font-size:13px; }
textarea { min-height:240px; resize:vertical; }
.row { display:flex; gap:12px; align-items:center; flex-wrap:wrap; margin-top:12px; }
.row > div { flex:1; min-width:160px; }
button { background:#2b593f; color:#ffffff; border:1px solid #35a854; padding:8px 16px; font-weight:bold; cursor:pointer; }
button:hover { background:#35a854; color:#0d1610; }
pre { background:#0e0e0e; border:1px solid #2e2e2e; padding:14px; overflow-x:auto; font-family:monospace; font-size:13px; white-space:pre-wrap; word-break:break-word; }
.meta { color:#9ca3af; font-family:monospace; font-size:12px; margin-bottom:10px; }
"""


def _page(title: str, body: str) -> bytes:
    doc = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)} — Agora Paste</title>"
        f"<style>{CSS}</style></head><body><div class='wrap'>"
        "<header><h1><a href='/'>Agora Paste</a></h1>"
        "<span class='badge'>RAM-ONLY • ZERO-JS • UNIX SOCKET</span></header>"
        f"{body}</div></body></html>"
    )
    return doc.encode("utf-8")


class UnixHTTPServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def get_request(self):
        req, _addr = self.socket.accept()
        return req, ("unix", 0)


class PasteHandler(BaseHTTPRequestHandler):
    server_version = "AgoraPaste/1.0"
    sys_version = ""

    def log_message(self, fmt: str, *args) -> None:
        # Keep logs minimal (no paste content or client identifiers)
        sys.stderr.write(f"[agora-paste] {fmt % args}\n")

    def _send_bytes(self, code: int, body: bytes, content_type: str = "text/html; charset=utf-8") -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, location: str) -> None:
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path

        if path == "/" or path == "":
            with _LOCK:
                _prune_expired()
                active = len(_PASTES)
            opts = "".join(
                f"<option value='{k}'{' selected' if k == '24h' else ''}>{label}</option>"
                for k, (label, _) in TTL_OPTIONS.items()
            )
            body = f"""
            <div class='card'>
              <form method='POST' action='/create'>
                <label for='title'>Title (optional)</label>
                <input id='title' name='title' type='text' maxlength='{MAX_TITLE_LEN}' placeholder='Untitled snippet'>
                <label for='content'>Paste Content (max {MAX_PASTE_BYTES // 1024} KB, stored in RAM only)</label>
                <textarea id='content' name='content' required placeholder='Paste text, logs, or code here...'></textarea>
                <div class='row'>
                  <div>
                    <label for='ttl'>Expires In</label>
                    <select id='ttl' name='ttl'>{opts}</select>
                  </div>
                  <div style='padding-top:18px;'>
                    <label style='display:inline;cursor:pointer;'>
                      <input type='checkbox' name='burn' value='1'> Burn after reading (one-time view)
                    </label>
                  </div>
                  <div style='flex:0;padding-top:14px;'>
                    <button type='submit'>Create Paste</button>
                  </div>
                </div>
              </form>
            </div>
            <div class='meta'>Active pastes in RAM: {active}/{MAX_PASTES} • All pastes vanish on service stop/reboot.</div>
            """
            self._send_bytes(200, _page("New Paste", body))
            return

        if path.startswith("/raw/"):
            pid = path[len("/raw/"):].strip("/")
            with _LOCK:
                _prune_expired()
                paste = _PASTES.get(pid)
                if paste and paste["burn"]:
                    self._send_bytes(403, b"Burn-after-read pastes must be revealed via the web view.\n", "text/plain; charset=utf-8")
                    return
                content = paste["content"] if paste else None
            if content is None:
                self._send_bytes(404, b"Paste not found or expired.\n", "text/plain; charset=utf-8")
                return
            self._send_bytes(200, content.encode("utf-8"), "text/plain; charset=utf-8")
            return

        if path.startswith("/p/"):
            pid = path[len("/p/"):].strip("/")
            with _LOCK:
                _prune_expired()
                paste = _PASTES.get(pid)
            if not paste:
                self._send_bytes(404, _page("Not Found", "<div class='card'><b>404</b> — Paste not found, expired, or already burned.</div>"))
                return

            if paste["burn"]:
                body = f"""
                <div class='warn'><b>Burn-After-Reading Paste:</b> Revealing this paste will permanently delete it from RAM.</div>
                <div class='card'>
                  <div class='meta'>ID: {html.escape(pid)} • Title: {html.escape(paste['title'])} • Expires in {_fmt_remaining(paste['expires_at'])}</div>
                  <form method='POST' action='/burn/{html.escape(pid)}'>
                    <button type='submit'>Reveal &amp; Burn Paste</button>
                  </form>
                </div>
                """
                self._send_bytes(200, _page(paste["title"], body))
                return

            body = f"""
            <div class='card'>
              <div class='meta'>
                <b>{html.escape(paste['title'])}</b> • ID: {html.escape(pid)} •
                Expires in {_fmt_remaining(paste['expires_at'])} •
                <a href='/raw/{html.escape(pid)}'>Raw Text</a>
              </div>
              <pre>{html.escape(paste['content'])}</pre>
            </div>
            """
            self._send_bytes(200, _page(paste["title"], body))
            return

        self._send_bytes(404, _page("Not Found", "<div class='card'><b>404</b> — Unknown path.</div>"))

    def do_POST(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_bytes(400, _page("Bad Request", "<div class='card'>Invalid Content-Length.</div>"))
            return

        if length < 0 or length > MAX_PASTE_BYTES + 4096:
            self._send_bytes(413, _page("Too Large", f"<div class='card'>Paste exceeds {MAX_PASTE_BYTES // 1024} KB limit.</div>"))
            return

        raw_body = self.rfile.read(length)

        if path == "/create":
            form = urllib.parse.parse_qs(raw_body.decode("utf-8", errors="replace"), keep_blank_values=True)
            content = (form.get("content") or [""])[0]
            if not content or len(content.encode("utf-8")) > MAX_PASTE_BYTES:
                self._send_bytes(400, _page("Invalid Paste", "<div class='card'>Paste is empty or exceeds size limit.</div>"))
                return
            title = ((form.get("title") or [""])[0].strip() or "Untitled")[:MAX_TITLE_LEN]
            ttl_key = (form.get("ttl") or ["24h"])[0]
            _, ttl_sec = TTL_OPTIONS.get(ttl_key, TTL_OPTIONS["24h"])
            burn = (form.get("burn") or ["0"])[0] == "1"

            pid = secrets.token_urlsafe(8)
            now = time.time()
            with _LOCK:
                _prune_expired(now)
                _PASTES[pid] = {
                    "title": title,
                    "content": content,
                    "created_at": now,
                    "expires_at": now + ttl_sec,
                    "burn": burn,
                }
            self._redirect(f"/p/{pid}")
            return

        if path.startswith("/burn/"):
            pid = path[len("/burn/"):].strip("/")
            with _LOCK:
                _prune_expired()
                paste = _PASTES.pop(pid, None)
            if not paste:
                self._send_bytes(404, _page("Not Found", "<div class='card'>Paste already burned or expired.</div>"))
                return
            body = f"""
            <div class='warn'>This paste has now been permanently deleted from RAM.</div>
            <div class='card'>
              <div class='meta'><b>{html.escape(paste['title'])}</b> • ID: {html.escape(pid)} (BURNED)</div>
              <pre>{html.escape(paste['content'])}</pre>
            </div>
            """
            self._send_bytes(200, _page(paste["title"], body))
            return

        self._send_bytes(404, _page("Not Found", "<div class='card'>Unknown endpoint.</div>"))


def main() -> None:
    SOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    if SOCK_PATH.exists():
        SOCK_PATH.unlink()

    httpd = UnixHTTPServer(str(SOCK_PATH), PasteHandler)
    os.chmod(SOCK_PATH, 0o660)

    def _shutdown(_signum, _frame):
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    sys.stderr.write(f"[agora-paste] Listening on {SOCK_PATH} (RAM-only, max {MAX_PASTES} pastes)\n")
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
        if SOCK_PATH.exists():
            SOCK_PATH.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
