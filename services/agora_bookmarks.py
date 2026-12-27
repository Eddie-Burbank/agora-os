#!/usr/bin/env python3
"""
agora-bookmarks — Zero-JS curated linkroll & peer directory for Agora OS.
Binds strictly to /run/agora-services/links.sock (zero TCP).
"""

from __future__ import annotations

import html
import os
import re
import signal
import socketserver
import sqlite3
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path

SOCK_PATH = Path(os.environ.get("AGORA_BOOKMARKS_SOCK", "/run/agora-services/links.sock"))
DB_PATH = Path(os.environ.get("AGORA_BOOKMARKS_DB", "/var/lib/agora/bookmarks/bookmarks.db"))

MAX_BOOKMARKS = 500
MAX_TITLE_LEN = 100
MAX_URL_LEN = 512
MAX_DESC_LEN = 240
MAX_TAGS_LEN = 120
MAX_POST_BYTES = 16 * 1024
ALLOWED_SCHEMES = ("agora", "http", "https")

_DB_LOCK = threading.Lock()

CSS = """
body { background:#121212; color:#e0e0e0; font-family:'Liberation Sans',sans-serif; margin:0; padding:24px; }
.wrap { max-width:900px; margin:0 auto; }
header { display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid #2e2e2e; padding-bottom:12px; margin-bottom:18px; }
h1 { margin:0; font-size:20px; color:#35a854; }
h2 { margin:0 0 10px; font-size:16px; color:#35a854; }
a { color:#4ade80; text-decoration:none; }
a:hover { text-decoration:underline; }
.badge { font-family:monospace; font-size:11px; padding:3px 7px; border-radius:3px; border:1px solid #166534; background:#0f291a; color:#4ade80; }
.badge-onion { font-family:monospace; font-size:11px; padding:2px 6px; border-radius:3px; border:1px solid #92400e; background:#271e0f; color:#fbbf24; }
.badge-web { font-family:monospace; font-size:11px; padding:2px 6px; border-radius:3px; border:1px solid #374151; background:#1f2937; color:#9ca3af; }
.card { background:#1a1a1a; border:1px solid #2e2e2e; padding:14px 16px; margin-bottom:12px; }
.link-row { display:flex; justify-content:space-between; align-items:baseline; gap:10px; flex-wrap:wrap; }
.link-title { font-size:15px; font-weight:bold; }
.url-line { font-family:monospace; font-size:12px; color:#9ca3af; word-break:break-all; margin-top:4px; }
.desc { font-size:13px; color:#d0d0d0; margin-top:6px; line-height:1.45; }
.meta { color:#9ca3af; font-family:monospace; font-size:11px; margin-top:6px; }
.tag { display:inline-block; font-family:monospace; font-size:11px; padding:2px 6px; margin-right:5px; border:1px solid #2e2e2e; background:#121212; color:#b0b0b0; }
.tag.active { border-color:#35a854; background:#2b593f; color:#ffffff; }
.search-bar { display:flex; gap:8px; margin-bottom:14px; }
.search-bar input { flex:1; }
label { display:block; font-size:12px; color:#b0b0b0; margin:10px 0 4px; }
input[type=text] { width:100%; box-sizing:border-box; background:#121212; color:#e0e0e0; border:1px solid #3a3a3a; padding:8px; font-family:monospace; font-size:13px; }
.row { display:flex; gap:12px; flex-wrap:wrap; }
.row > div { flex:1; min-width:200px; }
button { background:#2b593f; color:#ffffff; border:1px solid #35a854; padding:8px 16px; font-weight:bold; cursor:pointer; }
button:hover { background:#35a854; color:#0d1610; }
.err { border:1px solid #991b1b; background:#2c1315; color:#f87171; padding:10px 12px; margin-bottom:14px; font-size:13px; }
"""


def _page(title: str, body: str) -> bytes:
    doc = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)} — Agora Bookmarks</title>"
        f"<style>{CSS}</style></head><body><div class='wrap'>"
        "<header><h1><a href='/'>Agora Bookmarks</a></h1>"
        "<span class='badge'>LINKROLL &amp; DIRECTORY • ZERO-JS</span></header>"
        f"{body}</div></body></html>"
    )
    return doc.encode("utf-8")


def _connect_db() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def _init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _DB_LOCK, _connect_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS bookmarks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                description TEXT NOT NULL,
                tags TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_bookmarks_created ON bookmarks(created_at DESC);
            """
        )


def _fmt_ts(ts: int) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(ts))


def _clean_tags(raw: str) -> list[str]:
    tags: list[str] = []
    seen: set[str] = set()
    for part in re.split(r"[,\s]+", raw.lower()):
        t = re.sub(r"[^a-z0-9_-]+", "", part.strip("#"))[:24]
        if t and t not in seen:
            seen.add(t)
            tags.append(t)
        if len(tags) >= 8:
            break
    return tags


def _url_badge(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if scheme == "agora":
        return "<span class='badge'>AGORA</span>"
    if host.endswith(".onion"):
        return "<span class='badge-onion'>.ONION</span>"
    return "<span class='badge-web'>WEB</span>"


class UnixHTTPServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def get_request(self):
        req, _addr = self.socket.accept()
        return req, ("unix", 0)


class BookmarksHandler(BaseHTTPRequestHandler):
    server_version = "AgoraBookmarks/1.0"
    sys_version = ""

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write(f"[agora-bookmarks] {fmt % args}\n")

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
        if parsed.path not in ("", "/"):
            self._send_bytes(404, _page("Not Found", "<div class='err'><b>404</b> — Unknown path.</div>"))
            return

        qs = urllib.parse.parse_qs(parsed.query)
        sel_tag = re.sub(r"[^a-z0-9_-]+", "", (qs.get("tag") or [""])[0].strip().lower())
        query = (qs.get("q") or [""])[0].strip().lower()[:80]

        with _DB_LOCK, _connect_db() as conn:
            rows = conn.execute("SELECT * FROM bookmarks ORDER BY created_at DESC LIMIT 500").fetchall()

        all_tags: dict[str, int] = {}
        filtered = []
        for r in rows:
            r_tags = [t for t in r["tags"].split(",") if t]
            for t in r_tags:
                all_tags[t] = all_tags.get(t, 0) + 1
            if sel_tag and sel_tag not in r_tags:
                continue
            if query:
                hay = f"{r['title']} {r['url']} {r['description']} {r['tags']}".lower()
                if query not in hay:
                    continue
            filtered.append((r, r_tags))

        top_tags = sorted(all_tags.items(), key=lambda kv: (-kv[1], kv[0]))[:20]
        tag_bar = ""
        if top_tags:
            pills = [f"<a class='tag{' active' if not sel_tag else ''}' href='/'>all ({len(rows)})</a>"]
            for t, cnt in top_tags:
                cls = "tag active" if sel_tag == t else "tag"
                pills.append(f"<a class='{cls}' href='/?tag={urllib.parse.quote(t)}'>#{html.escape(t)} ({cnt})</a>")
            tag_bar = f"<div style='margin-bottom:14px;'>{''.join(pills)}</div>"

        search_html = f"""
        <form method='GET' action='/' class='search-bar'>
          <input type='text' name='q' value='{html.escape(query)}' placeholder='Search titles, URLs, descriptions, or tags...'>
          <button type='submit'>Filter</button>
        </form>
        """

        if filtered:
            cards = []
            for r, r_tags in filtered:
                t_html = "".join(
                    f"<a class='tag' href='/?tag={urllib.parse.quote(t)}'>#{html.escape(t)}</a>"
                    for t in r_tags
                )
                desc_html = f"<div class='desc'>{html.escape(r['description'])}</div>" if r["description"] else ""
                cards.append(
                    f"<div class='card'>"
                    f"<div class='link-row'>"
                    f"<a class='link-title' href='{html.escape(r['url'])}'>{html.escape(r['title'])}</a>"
                    f"{_url_badge(r['url'])}"
                    f"</div>"
                    f"<div class='url-line'>{html.escape(r['url'])}</div>"
                    f"{desc_html}"
                    f"<div class='meta'>{t_html} Added {_fmt_ts(r['created_at'])}</div>"
                    f"</div>"
                )
            list_html = "".join(cards)
        else:
            list_html = "<div class='card'><div class='meta'>No matching bookmarks yet. Add one below.</div></div>"

        form_html = f"""
        <div class='card'>
          <h2>Add Bookmark</h2>
          <form method='POST' action='/add'>
            <div class='row'>
              <div>
                <label for='title'>Title</label>
                <input id='title' name='title' type='text' maxlength='{MAX_TITLE_LEN}' required placeholder='Peer node or resource name'>
              </div>
              <div>
                <label for='tags'>Tags (comma-separated)</label>
                <input id='tags' name='tags' type='text' maxlength='{MAX_TAGS_LEN}' placeholder='peer, security, docs, onion'>
              </div>
            </div>
            <label for='url'>URL (agora://, http://, or https://)</label>
            <input id='url' name='url' type='text' maxlength='{MAX_URL_LEN}' required placeholder='agora://service/local/card'>
            <label for='description'>Description (optional)</label>
            <input id='description' name='description' type='text' maxlength='{MAX_DESC_LEN}' placeholder='Short note on what this link hosts'>
            <div style='margin-top:12px;'><button type='submit'>Save Bookmark</button></div>
          </form>
        </div>
        """

        self._send_bytes(200, _page("Directory", search_html + tag_bar + list_html + form_html))

    def do_POST(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path != "/add":
            self._send_bytes(404, _page("Not Found", "<div class='err'>Unknown endpoint.</div>"))
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_bytes(400, _page("Bad Request", "<div class='err'>Invalid Content-Length.</div>"))
            return
        if length <= 0 or length > MAX_POST_BYTES:
            self._send_bytes(413, _page("Too Large", "<div class='err'>Submission exceeds size limit.</div>"))
            return

        form = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8", errors="replace"), keep_blank_values=True)
        title = (form.get("title") or [""])[0].strip()[:MAX_TITLE_LEN]
        url = (form.get("url") or [""])[0].strip()[:MAX_URL_LEN]
        desc = (form.get("description") or [""])[0].strip()[:MAX_DESC_LEN]
        tags = ",".join(_clean_tags((form.get("tags") or [""])[0][:MAX_TAGS_LEN]))

        scheme = urllib.parse.urlsplit(url).scheme.lower()
        if not title or not url or scheme not in ALLOWED_SCHEMES:
            self._send_bytes(
                400,
                _page("Invalid Bookmark", "<div class='err'>Provide a title and a valid agora://, http://, or https:// URL.</div>"),
            )
            return

        now = int(time.time())
        with _DB_LOCK, _connect_db() as conn:
            conn.execute(
                "INSERT INTO bookmarks (title, url, description, tags, created_at) VALUES (?, ?, ?, ?, ?)",
                (title, url, desc, tags, now),
            )
            conn.execute(
                """
                DELETE FROM bookmarks WHERE id NOT IN (
                    SELECT id FROM bookmarks ORDER BY created_at DESC LIMIT ?
                )
                """,
                (MAX_BOOKMARKS,),
            )
        self._redirect("/")


def main() -> None:
    _init_db()
    SOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    if SOCK_PATH.exists():
        SOCK_PATH.unlink()

    httpd = UnixHTTPServer(str(SOCK_PATH), BookmarksHandler)
    os.chmod(SOCK_PATH, 0o660)

    def _shutdown(_signum, _frame):
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    sys.stderr.write(f"[agora-bookmarks] Listening on {SOCK_PATH} (db={DB_PATH})\n")
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
        if SOCK_PATH.exists():
            SOCK_PATH.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
