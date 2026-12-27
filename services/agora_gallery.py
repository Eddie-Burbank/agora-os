#!/usr/bin/env python3
"""
agora-gallery — Zero-JS CSS grid image gallery Published Service for Agora OS.
Binds strictly to /run/agora-services/gallery.sock (zero TCP).
"""

from __future__ import annotations

import html
import os
import signal
import socketserver
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path

SOCK_PATH = Path(os.environ.get("AGORA_GALLERY_SOCK", "/run/agora-services/gallery.sock"))
GALLERY_DIR = Path(os.environ.get("AGORA_GALLERY_DIR", "/var/lib/agora/gallery"))
MAX_IMAGE_BYTES = 20 * 1024 * 1024  # 20 MB cap per image
ALLOWED_MIMES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}

CSS = """
body { background:#121212; color:#e0e0e0; font-family:'Liberation Sans',sans-serif; margin:0; padding:24px; }
.wrap { max-width:1040px; margin:0 auto; }
header { display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid #2e2e2e; padding-bottom:12px; margin-bottom:20px; }
h1 { margin:0; font-size:20px; color:#35a854; }
a { color:#4ade80; text-decoration:none; }
a:hover { text-decoration:underline; }
.badge { font-family:monospace; font-size:11px; padding:3px 7px; border-radius:3px; border:1px solid #166534; background:#0f291a; color:#4ade80; }
.grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(220px, 1fr)); gap:14px; }
.tile { background:#1a1a1a; border:1px solid #2e2e2e; padding:10px; display:flex; flex-direction:column; gap:8px; }
.tile:hover { border-color:#35a854; }
.thumb-box { background:#0e0e0e; height:180px; display:flex; align-items:center; justify-content:center; overflow:hidden; }
.thumb-box img { max-width:100%; max-height:100%; object-fit:contain; display:block; }
.caption { font-family:monospace; font-size:12px; color:#d0d0d0; word-break:break-all; }
.meta { color:#9ca3af; font-family:monospace; font-size:11px; }
.card { background:#1a1a1a; border:1px solid #2e2e2e; padding:16px; margin-bottom:16px; }
.viewer { background:#0e0e0e; border:1px solid #2e2e2e; padding:12px; text-align:center; margin:12px 0; }
.viewer img { max-width:100%; max-height:78vh; object-fit:contain; }
.nav { display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap; margin-bottom:12px; font-family:monospace; font-size:13px; }
"""


def _page(title: str, body: str) -> bytes:
    doc = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)} — Agora Gallery</title>"
        f"<style>{CSS}</style></head><body><div class='wrap'>"
        "<header><h1><a href='/'>Agora Gallery</a></h1>"
        "<span class='badge'>MEDIA GRID • ZERO-JS • UNIX SOCKET</span></header>"
        f"{body}</div></body></html>"
    )
    return doc.encode("utf-8")


def _fmt_bytes(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024
    return f"{n} B"


def _list_images() -> list[dict]:
    items: list[dict] = []
    if not GALLERY_DIR.is_dir():
        return items
    for p in GALLERY_DIR.iterdir():
        if not p.is_file() or p.name.startswith("."):
            continue
        ext = p.suffix.lower()
        if ext not in ALLOWED_MIMES:
            continue
        try:
            st = p.stat()
            if 0 < st.st_size <= MAX_IMAGE_BYTES:
                items.append({
                    "name": p.name,
                    "size": st.st_size,
                    "mtime": st.st_mtime,
                    "mime": ALLOWED_MIMES[ext],
                })
        except OSError:
            pass
    items.sort(key=lambda x: (-x["mtime"], x["name"].lower()))
    return items


def _resolve_image(name: str) -> tuple[Path, str] | None:
    if not name or "/" in name or "\\" in name or name.startswith("."):
        return None
    ext = Path(name).suffix.lower()
    mime = ALLOWED_MIMES.get(ext)
    if not mime:
        return None
    try:
        root = GALLERY_DIR.resolve()
        target = (GALLERY_DIR / name).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            return None
        if target.stat().st_size > MAX_IMAGE_BYTES:
            return None
        return target, mime
    except OSError:
        return None


class UnixHTTPServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def get_request(self):
        req, _addr = self.socket.accept()
        return req, ("unix", 0)


class GalleryHandler(BaseHTTPRequestHandler):
    server_version = "AgoraGallery/1.0"
    sys_version = ""

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write(f"[agora-gallery] {fmt % args}\n")

    def _send_bytes(self, code: int, body: bytes, content_type: str = "text/html; charset=utf-8") -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = urllib.parse.urlsplit(self.path).path

        if path in ("", "/"):
            imgs = _list_images()
            if imgs:
                tiles = []
                for im in imgs:
                    qname = urllib.parse.quote(im["name"])
                    tiles.append(
                        f"<a class='tile' href='/view/{qname}'>"
                        f"<div class='thumb-box'><img src='/img/{qname}' alt='{html.escape(im['name'])}' loading='lazy'></div>"
                        f"<div class='caption'>{html.escape(im['name'])}</div>"
                        f"<div class='meta'>{_fmt_bytes(im['size'])}</div>"
                        f"</a>"
                    )
                body = f"<div class='grid'>{''.join(tiles)}</div><div class='meta' style='margin-top:16px;'>{len(imgs)} image(s) in gallery.</div>"
            else:
                body = "<div class='card'><div class='meta'>No images yet. Drop .png, .jpg, .webp, or .gif files into /var/lib/agora/gallery/ to publish.</div></div>"
            self._send_bytes(200, _page("Gallery", body))
            return

        if path.startswith("/view/"):
            name = urllib.parse.unquote(path[len("/view/"):]).strip("/")
            resolved = _resolve_image(name)
            if not resolved:
                self._send_bytes(404, _page("Not Found", "<div class='card'><b>404</b> — Image not found.</div>"))
                return
            target, _ = resolved
            imgs = _list_images()
            names = [i["name"] for i in imgs]
            idx = names.index(name) if name in names else -1
            prev_link = f"<a href='/view/{urllib.parse.quote(names[idx - 1])}'>&larr; Prev</a>" if idx > 0 else "<span class='meta'>&larr; Prev</span>"
            next_link = f"<a href='/view/{urllib.parse.quote(names[idx + 1])}'>Next &rarr;</a>" if 0 <= idx < len(names) - 1 else "<span class='meta'>Next &rarr;</span>"
            qname = urllib.parse.quote(name)
            st = target.stat()
            ts = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(st.st_mtime))
            body = f"""
            <div class='nav'>
              <a href='/'>&larr; Back to Grid</a>
              <div>{prev_link} &nbsp;|&nbsp; {next_link}</div>
              <a href='/img/{qname}'>Direct Image</a>
            </div>
            <div class='viewer'><img src='/img/{qname}' alt='{html.escape(name)}'></div>
            <div class='meta'><b>{html.escape(name)}</b> • {_fmt_bytes(st.st_size)} • {ts}</div>
            """
            self._send_bytes(200, _page(name, body))
            return

        if path.startswith("/img/"):
            name = urllib.parse.unquote(path[len("/img/"):]).strip("/")
            resolved = _resolve_image(name)
            if not resolved:
                self._send_bytes(404, b"Not found\n", "text/plain; charset=utf-8")
                return
            target, mime = resolved
            try:
                data = target.read_bytes()
            except OSError:
                self._send_bytes(404, b"Not accessible\n", "text/plain; charset=utf-8")
                return
            self._send_bytes(200, data, mime)
            return

        self._send_bytes(404, _page("Not Found", "<div class='card'><b>404</b> — Unknown path.</div>"))


def main() -> None:
    SOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    if SOCK_PATH.exists():
        SOCK_PATH.unlink()

    httpd = UnixHTTPServer(str(SOCK_PATH), GalleryHandler)
    os.chmod(SOCK_PATH, 0o660)

    def _shutdown(_signum, _frame):
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    sys.stderr.write(f"[agora-gallery] Listening on {SOCK_PATH} (dir={GALLERY_DIR})\n")
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
        if SOCK_PATH.exists():
            SOCK_PATH.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
