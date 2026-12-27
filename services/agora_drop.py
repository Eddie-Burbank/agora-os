#!/usr/bin/env python3
"""
agora-drop — Zero-JS anonymous file dead-drop Published Service for Agora OS.
Binds strictly to /run/agora-services/drop.sock (zero TCP).
"""

from __future__ import annotations

import email.parser
import email.policy
import hashlib
import html
import mimetypes
import os
import re
import secrets
import signal
import socketserver
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path

SOCK_PATH = Path(os.environ.get("AGORA_DROP_SOCK", "/run/agora-services/drop.sock"))
DROP_ROOT = Path(os.environ.get("AGORA_DROP_DIR", "/var/lib/agora/drop"))
INBOX_DIR = DROP_ROOT / "inbox"
OUTBOX_DIR = DROP_ROOT / "outbox"

MAX_UPLOAD_BYTES = 16 * 1024 * 1024   # 16 MB per file
MAX_INBOX_BYTES = 256 * 1024 * 1024   # 256 MB total inbox quota
MAX_NOTE_LEN = 500
SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")

_LOCK = threading.Lock()

CSS = """
body { background:#121212; color:#e0e0e0; font-family:'Liberation Sans',sans-serif; margin:0; padding:24px; }
.wrap { max-width:860px; margin:0 auto; }
header { display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid #2e2e2e; padding-bottom:12px; margin-bottom:20px; }
h1 { margin:0; font-size:20px; color:#35a854; }
h2 { margin:0 0 12px; font-size:15px; color:#35a854; }
a { color:#4ade80; text-decoration:none; }
a:hover { text-decoration:underline; }
.badge { font-family:monospace; font-size:11px; padding:3px 7px; border-radius:3px; border:1px solid #166534; background:#0f291a; color:#4ade80; }
.ok { border:1px solid #166534; background:#0f291a; color:#4ade80; padding:10px 12px; margin-bottom:14px; font-size:13px; }
.err { border:1px solid #991b1b; background:#2c1315; color:#f87171; padding:10px 12px; margin-bottom:14px; font-size:13px; }
.card { background:#1a1a1a; border:1px solid #2e2e2e; padding:16px; margin-bottom:16px; }
label { display:block; font-size:12px; color:#b0b0b0; margin:10px 0 4px; }
input[type=file], input[type=text] { width:100%; box-sizing:border-box; background:#121212; color:#e0e0e0; border:1px solid #3a3a3a; padding:8px; font-family:monospace; font-size:13px; }
button { background:#2b593f; color:#ffffff; border:1px solid #35a854; padding:8px 16px; font-weight:bold; cursor:pointer; margin-top:12px; }
button:hover { background:#35a854; color:#0d1610; }
table { width:100%; border-collapse:collapse; font-family:monospace; font-size:12px; }
th, td { text-align:left; padding:8px; border-bottom:1px solid #2e2e2e; }
th { color:#9ca3af; }
.meta { color:#9ca3af; font-family:monospace; font-size:12px; }
"""


def _page(title: str, body: str) -> bytes:
    doc = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)} — Agora Drop</title>"
        f"<style>{CSS}</style></head><body><div class='wrap'>"
        "<header><h1><a href='/'>Agora Drop</a></h1>"
        "<span class='badge'>DEAD-DROP • ZERO-JS • UNIX SOCKET</span></header>"
        f"{body}</div></body></html>"
    )
    return doc.encode("utf-8")


def _fmt_bytes(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024
    return f"{n} B"


def _inbox_usage() -> tuple[int, int]:
    total = 0
    count = 0
    if INBOX_DIR.is_dir():
        for p in INBOX_DIR.iterdir():
            if p.is_file():
                try:
                    total += p.stat().st_size
                    count += 1
                except OSError:
                    pass
    return count, total


def _list_outbox() -> list[dict]:
    items = []
    if not OUTBOX_DIR.is_dir():
        return items
    for p in sorted(OUTBOX_DIR.iterdir(), key=lambda x: x.name.lower()):
        if p.is_file() and not p.name.startswith("."):
            try:
                st = p.stat()
                items.append({"name": p.name, "size": st.st_size, "mtime": st.st_mtime})
            except OSError:
                pass
    return items


def _sanitize_filename(raw: str) -> str:
    base = Path(raw or "upload.bin").name
    clean = SAFE_NAME_RE.sub("_", base).strip("._")
    return (clean or "upload.bin")[:80]


class UnixHTTPServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def get_request(self):
        req, _addr = self.socket.accept()
        return req, ("unix", 0)


class DropHandler(BaseHTTPRequestHandler):
    server_version = "AgoraDrop/1.0"
    sys_version = ""

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write(f"[agora-drop] {fmt % args}\n")

    def _send_bytes(self, code: int, body: bytes, content_type: str = "text/html; charset=utf-8", extra_headers: dict[str, str] | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _render_home(self, banner: str = "") -> bytes:
        _, used = _inbox_usage()
        outbox = _list_outbox()

        if outbox:
            rows = "".join(
                f"<tr><td><a href='/outbox/{urllib.parse.quote(item['name'])}'>{html.escape(item['name'])}</a></td>"
                f"<td>{_fmt_bytes(item['size'])}</td></tr>"
                for item in outbox
            )
            outbox_html = f"<table><tr><th>File</th><th>Size</th></tr>{rows}</table>"
        else:
            outbox_html = "<div class='meta'>No public files in outbox.</div>"

        body = f"""
        {banner}
        <div class='card'>
          <h2>Drop a File (Upload-Only Inbox)</h2>
          <div class='meta'>Files go straight to the host's private quarantine inbox and are never listed publicly.</div>
          <form method='POST' action='/upload' enctype='multipart/form-data'>
            <label for='file'>Select File (max {_fmt_bytes(MAX_UPLOAD_BYTES)})</label>
            <input id='file' name='file' type='file' required>
            <label for='note'>Optional Note (saved alongside file)</label>
            <input id='note' name='note' type='text' maxlength='{MAX_NOTE_LEN}' placeholder='Short context or sender handle (optional)'>
            <button type='submit'>Upload to Dead-Drop</button>
          </form>
        </div>
        <div class='card'>
          <h2>Public Outbox</h2>
          {outbox_html}
        </div>
        <div class='meta'>Inbox quota used: {_fmt_bytes(used)} / {_fmt_bytes(MAX_INBOX_BYTES)}</div>
        """
        return _page("Dead-Drop", body)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path

        if path in ("", "/"):
            self._send_bytes(200, self._render_home())
            return

        if path.startswith("/outbox/"):
            rel = urllib.parse.unquote(path[len("/outbox/"):]).strip("/")
            if not rel or "/" in rel or "\\" in rel or rel.startswith("."):
                self._send_bytes(400, _page("Bad Request", "<div class='err'>Invalid filename.</div>"))
                return
            try:
                target = (OUTBOX_DIR / rel).resolve()
                root = OUTBOX_DIR.resolve()
                if not target.is_relative_to(root) or not target.is_file():
                    self._send_bytes(404, _page("Not Found", "<div class='err'>File not found in outbox.</div>"))
                    return
                data = target.read_bytes()
            except OSError:
                self._send_bytes(404, _page("Not Found", "<div class='err'>File not accessible.</div>"))
                return

            mime, _ = mimetypes.guess_type(target.name)
            self._send_bytes(
                200,
                data,
                content_type=mime or "application/octet-stream",
                extra_headers={"Content-Disposition": f'attachment; filename="{target.name}"'},
            )
            return

        self._send_bytes(404, _page("Not Found", "<div class='err'><b>404</b> — Unknown path.</div>"))

    def do_POST(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path != "/upload":
            self._send_bytes(404, _page("Not Found", "<div class='err'>Unknown endpoint.</div>"))
            return

        ctype = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in ctype.lower():
            self._send_bytes(400, self._render_home("<div class='err'>Expected multipart/form-data upload.</div>"))
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_bytes(400, self._render_home("<div class='err'>Invalid Content-Length.</div>"))
            return

        if length <= 0 or length > MAX_UPLOAD_BYTES + 65536:
            self._send_bytes(413, self._render_home(f"<div class='err'>Upload exceeds {_fmt_bytes(MAX_UPLOAD_BYTES)} limit.</div>"))
            return

        raw = self.rfile.read(length)
        msg_bytes = f"Content-Type: {ctype}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8") + raw
        msg = email.parser.BytesParser(policy=email.policy.default).parsebytes(msg_bytes)

        file_bytes = None
        orig_name = "upload.bin"
        note = ""
        if msg.is_multipart():
            for part in msg.iter_parts():
                disp_name = part.get_param("name", header="content-disposition")
                if disp_name == "file":
                    file_bytes = part.get_payload(decode=True)
                    orig_name = part.get_filename() or "upload.bin"
                elif disp_name == "note":
                    payload = part.get_payload(decode=True) or b""
                    note = payload.decode("utf-8", errors="replace").strip()[:MAX_NOTE_LEN]

        if not file_bytes:
            self._send_bytes(400, self._render_home("<div class='err'>No file data received.</div>"))
            return
        if len(file_bytes) > MAX_UPLOAD_BYTES:
            self._send_bytes(413, self._render_home(f"<div class='err'>File exceeds {_fmt_bytes(MAX_UPLOAD_BYTES)} limit.</div>"))
            return

        safe_name = _sanitize_filename(orig_name)
        receipt = secrets.token_hex(4)
        ts = time.strftime("%Y%m%d-%H%M%S")
        sha = hashlib.sha256(file_bytes).hexdigest()

        with _LOCK:
            _, used = _inbox_usage()
            if used + len(file_bytes) > MAX_INBOX_BYTES:
                self._send_bytes(507, self._render_home("<div class='err'>Inbox quota is full. Try again later.</div>"))
                return

            INBOX_DIR.mkdir(parents=True, exist_ok=True)
            dst = INBOX_DIR / f"{ts}_{receipt}_{safe_name}"
            dst.write_bytes(file_bytes)
            os.chmod(dst, 0o640)
            if note:
                note_dst = INBOX_DIR / f"{ts}_{receipt}_{safe_name}.note.txt"
                note_dst.write_text(f"SHA256: {sha}\nNote: {note}\n", encoding="utf-8")
                os.chmod(note_dst, 0o640)

        banner = (
            f"<div class='ok'><b>Received!</b> Stored in host quarantine inbox.<br>"
            f"Receipt ID: <code>{receipt}</code> • Size: {_fmt_bytes(len(file_bytes))} • "
            f"SHA-256: <code>{sha[:16]}...</code></div>"
        )
        self._send_bytes(200, self._render_home(banner))


def main() -> None:
    INBOX_DIR.mkdir(parents=True, exist_ok=True)
    OUTBOX_DIR.mkdir(parents=True, exist_ok=True)
    SOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    if SOCK_PATH.exists():
        SOCK_PATH.unlink()

    httpd = UnixHTTPServer(str(SOCK_PATH), DropHandler)
    os.chmod(SOCK_PATH, 0o660)

    def _shutdown(_signum, _frame):
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    sys.stderr.write(f"[agora-drop] Listening on {SOCK_PATH} (inbox={INBOX_DIR}, outbox={OUTBOX_DIR})\n")
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
        if SOCK_PATH.exists():
            SOCK_PATH.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
