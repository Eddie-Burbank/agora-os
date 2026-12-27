#!/usr/bin/env python3
"""
agora-board — Zero-JS community bulletin & barter board Published Service for Agora OS.
Binds strictly to /run/agora-services/board.sock (zero TCP).
"""

from __future__ import annotations

import html
import os
import signal
import socketserver
import sqlite3
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path

SOCK_PATH = Path(os.environ.get("AGORA_BOARD_SOCK", "/run/agora-services/board.sock"))
DB_PATH = Path(os.environ.get("AGORA_BOARD_DB", "/var/lib/agora/board/board.db"))

CATEGORIES = ("General", "Barter / Trade", "Services", "Events", "Wanted")
MAX_THREADS = 200
MAX_REPLIES_PER_THREAD = 50
MAX_TITLE_LEN = 100
MAX_AUTHOR_LEN = 40
MAX_BODY_LEN = 4000
MAX_POST_BYTES = 16 * 1024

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
.cat-bar { display:flex; gap:8px; flex-wrap:wrap; margin-bottom:16px; }
.cat-pill { font-size:12px; padding:4px 10px; border:1px solid #2e2e2e; background:#1a1a1a; color:#c0c0c0; }
.cat-pill.active { background:#2b593f; border-color:#35a854; color:#ffffff; font-weight:bold; }
.card { background:#1a1a1a; border:1px solid #2e2e2e; padding:14px 16px; margin-bottom:12px; }
.thread-row { display:flex; justify-content:space-between; align-items:baseline; gap:12px; }
.thread-title { font-size:15px; font-weight:bold; }
.meta { color:#9ca3af; font-family:monospace; font-size:11px; margin-top:4px; }
.body-text { white-space:pre-wrap; word-break:break-word; margin-top:10px; line-height:1.45; font-size:13px; }
.reply { background:#161616; border-left:3px solid #35a854; padding:10px 14px; margin:8px 0; }
label { display:block; font-size:12px; color:#b0b0b0; margin:10px 0 4px; }
input[type=text], select, textarea { width:100%; box-sizing:border-box; background:#121212; color:#e0e0e0; border:1px solid #3a3a3a; padding:8px; font-family:monospace; font-size:13px; }
textarea { min-height:110px; resize:vertical; }
.row { display:flex; gap:12px; flex-wrap:wrap; }
.row > div { flex:1; min-width:180px; }
button { background:#2b593f; color:#ffffff; border:1px solid #35a854; padding:8px 16px; font-weight:bold; cursor:pointer; margin-top:12px; }
button:hover { background:#35a854; color:#0d1610; }
.err { border:1px solid #991b1b; background:#2c1315; color:#f87171; padding:10px 12px; margin-bottom:14px; font-size:13px; }
"""


def _page(title: str, body: str) -> bytes:
    doc = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)} — Agora Board</title>"
        f"<style>{CSS}</style></head><body><div class='wrap'>"
        "<header><h1><a href='/'>Agora Board</a></h1>"
        "<span class='badge'>BULLETIN &amp; BARTER • ZERO-JS • UNIX SOCKET</span></header>"
        f"{body}</div></body></html>"
    )
    return doc.encode("utf-8")


def _connect_db() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _DB_LOCK, _connect_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS threads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT NOT NULL,
                title TEXT NOT NULL,
                author TEXT NOT NULL,
                body TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                bumped_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS replies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                thread_id INTEGER NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
                author TEXT NOT NULL,
                body TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_threads_bumped ON threads(bumped_at DESC);
            CREATE INDEX IF NOT EXISTS idx_replies_thread ON replies(thread_id, created_at ASC);
            """
        )


def _fmt_ts(ts: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(ts))


class UnixHTTPServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def get_request(self):
        req, _addr = self.socket.accept()
        return req, ("unix", 0)


class BoardHandler(BaseHTTPRequestHandler):
    server_version = "AgoraBoard/1.0"
    sys_version = ""

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write(f"[agora-board] {fmt % args}\n")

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
        qs = urllib.parse.parse_qs(parsed.query)

        if path in ("", "/"):
            sel_cat = (qs.get("cat") or [""])[0]
            if sel_cat not in CATEGORIES:
                sel_cat = ""

            with _DB_LOCK, _connect_db() as conn:
                if sel_cat:
                    rows = conn.execute(
                        """
                        SELECT t.*, (SELECT COUNT(*) FROM replies r WHERE r.thread_id = t.id) AS reply_count
                        FROM threads t WHERE t.category = ? ORDER BY t.bumped_at DESC LIMIT 100
                        """,
                        (sel_cat,),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT t.*, (SELECT COUNT(*) FROM replies r WHERE r.thread_id = t.id) AS reply_count
                        FROM threads t ORDER BY t.bumped_at DESC LIMIT 100
                        """
                    ).fetchall()

            pills = [f"<a class='cat-pill{' active' if not sel_cat else ''}' href='/'>All</a>"]
            for c in CATEGORIES:
                cls = "cat-pill active" if sel_cat == c else "cat-pill"
                pills.append(f"<a class='{cls}' href='/?cat={urllib.parse.quote(c)}'>{html.escape(c)}</a>")
            cat_bar = f"<div class='cat-bar'>{''.join(pills)}</div>"

            if rows:
                cards = []
                for r in rows:
                    snippet = r["body"][:180] + ("..." if len(r["body"]) > 180 else "")
                    cards.append(
                        f"<div class='card'>"
                        f"<div class='thread-row'>"
                        f"<a class='thread-title' href='/t/{r['id']}'>{html.escape(r['title'])}</a>"
                        f"<span class='badge'>{html.escape(r['category'])}</span>"
                        f"</div>"
                        f"<div class='meta'>by {html.escape(r['author'])} • {_fmt_ts(r['created_at'])} • {r['reply_count']} repl{'y' if r['reply_count'] == 1 else 'ies'}</div>"
                        f"<div class='body-text'>{html.escape(snippet)}</div>"
                        f"</div>"
                    )
                list_html = "".join(cards)
            else:
                list_html = "<div class='card'><div class='meta'>No posts in this category yet. Start the first thread below.</div></div>"

            cat_opts = "".join(
                f"<option value='{html.escape(c)}'{' selected' if c == sel_cat else ''}>{html.escape(c)}</option>"
                for c in CATEGORIES
            )
            form_html = f"""
            <div class='card'>
              <h2>New Post</h2>
              <form method='POST' action='/post'>
                <div class='row'>
                  <div>
                    <label for='category'>Category</label>
                    <select id='category' name='category'>{cat_opts}</select>
                  </div>
                  <div>
                    <label for='author'>Handle (optional)</label>
                    <input id='author' name='author' type='text' maxlength='{MAX_AUTHOR_LEN}' placeholder='anonymous'>
                  </div>
                </div>
                <label for='title'>Title</label>
                <input id='title' name='title' type='text' maxlength='{MAX_TITLE_LEN}' required placeholder='What are you sharing, trading, or asking?'>
                <label for='body'>Message (max {MAX_BODY_LEN} chars)</label>
                <textarea id='body' name='body' maxlength='{MAX_BODY_LEN}' required placeholder='Details, contact handle, or agora:// link...'></textarea>
                <button type='submit'>Publish Post</button>
              </form>
            </div>
            """
            self._send_bytes(200, _page(sel_cat or "All Posts", cat_bar + list_html + form_html))
            return

        if path.startswith("/t/"):
            raw_id = path[len("/t/"):].strip("/")
            if not raw_id.isdigit():
                self._send_bytes(404, _page("Not Found", "<div class='err'>Invalid thread ID.</div>"))
                return
            tid = int(raw_id)
            with _DB_LOCK, _connect_db() as conn:
                thread = conn.execute("SELECT * FROM threads WHERE id = ?", (tid,)).fetchone()
                if not thread:
                    self._send_bytes(404, _page("Not Found", "<div class='err'>Thread not found.</div>"))
                    return
                replies = conn.execute(
                    "SELECT * FROM replies WHERE thread_id = ? ORDER BY created_at ASC", (tid,)
                ).fetchall()

            replies_html = ""
            for rep in replies:
                replies_html += (
                    f"<div class='reply'>"
                    f"<div class='meta'><b>{html.escape(rep['author'])}</b> • {_fmt_ts(rep['created_at'])}</div>"
                    f"<div class='body-text'>{html.escape(rep['body'])}</div>"
                    f"</div>"
                )
            if not replies_html:
                replies_html = "<div class='meta' style='margin:10px 0;'>No replies yet.</div>"

            if len(replies) < MAX_REPLIES_PER_THREAD:
                reply_form = f"""
                <div class='card'>
                  <h2>Post Reply</h2>
                  <form method='POST' action='/t/{tid}/reply'>
                    <label for='author'>Handle (optional)</label>
                    <input id='author' name='author' type='text' maxlength='{MAX_AUTHOR_LEN}' placeholder='anonymous'>
                    <label for='body'>Reply</label>
                    <textarea id='body' name='body' maxlength='{MAX_BODY_LEN}' required></textarea>
                    <button type='submit'>Post Reply</button>
                  </form>
                </div>
                """
            else:
                reply_form = "<div class='card'><div class='meta'>Thread reached maximum reply limit.</div></div>"

            body = f"""
            <div style='margin-bottom:12px;'><a href='/'>&larr; Back to Board</a></div>
            <div class='card'>
              <div class='thread-row'>
                <h2>{html.escape(thread['title'])}</h2>
                <span class='badge'>{html.escape(thread['category'])}</span>
              </div>
              <div class='meta'>by {html.escape(thread['author'])} • {_fmt_ts(thread['created_at'])}</div>
              <div class='body-text'>{html.escape(thread['body'])}</div>
            </div>
            {replies_html}
            {reply_form}
            """
            self._send_bytes(200, _page(thread["title"], body))
            return

        self._send_bytes(404, _page("Not Found", "<div class='err'><b>404</b> — Unknown path.</div>"))

    def do_POST(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_bytes(400, _page("Bad Request", "<div class='err'>Invalid Content-Length.</div>"))
            return
        if length <= 0 or length > MAX_POST_BYTES:
            self._send_bytes(413, _page("Too Large", "<div class='err'>Submission exceeds size limit.</div>"))
            return

        form = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8", errors="replace"), keep_blank_values=True)

        if path == "/post":
            category = (form.get("category") or ["General"])[0]
            if category not in CATEGORIES:
                category = "General"
            title = (form.get("title") or [""])[0].strip()[:MAX_TITLE_LEN]
            author = ((form.get("author") or [""])[0].strip() or "anonymous")[:MAX_AUTHOR_LEN]
            body = (form.get("body") or [""])[0].strip()[:MAX_BODY_LEN]
            if not title or not body:
                self._send_bytes(400, _page("Invalid Post", "<div class='err'>Title and message are required.</div>"))
                return
            now = int(time.time())
            with _DB_LOCK, _connect_db() as conn:
                cur = conn.execute(
                    "INSERT INTO threads (category, title, author, body, created_at, bumped_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (category, title, author, body, now, now),
                )
                tid = cur.lastrowid
                conn.execute(
                    """
                    DELETE FROM threads WHERE id NOT IN (
                        SELECT id FROM threads ORDER BY bumped_at DESC LIMIT ?
                    )
                    """,
                    (MAX_THREADS,),
                )
            self._redirect(f"/t/{tid}")
            return

        if path.startswith("/t/") and path.endswith("/reply"):
            raw_id = path[len("/t/"):-len("/reply")].strip("/")
            if not raw_id.isdigit():
                self._send_bytes(404, _page("Not Found", "<div class='err'>Invalid thread ID.</div>"))
                return
            tid = int(raw_id)
            author = ((form.get("author") or [""])[0].strip() or "anonymous")[:MAX_AUTHOR_LEN]
            body = (form.get("body") or [""])[0].strip()[:MAX_BODY_LEN]
            if not body:
                self._send_bytes(400, _page("Invalid Reply", "<div class='err'>Reply cannot be empty.</div>"))
                return
            now = int(time.time())
            with _DB_LOCK, _connect_db() as conn:
                exists = conn.execute("SELECT id FROM threads WHERE id = ?", (tid,)).fetchone()
                if not exists:
                    self._send_bytes(404, _page("Not Found", "<div class='err'>Thread not found.</div>"))
                    return
                cnt = conn.execute("SELECT COUNT(*) FROM replies WHERE thread_id = ?", (tid,)).fetchone()[0]
                if cnt >= MAX_REPLIES_PER_THREAD:
                    self._send_bytes(403, _page("Locked", "<div class='err'>Thread reply limit reached.</div>"))
                    return
                conn.execute(
                    "INSERT INTO replies (thread_id, author, body, created_at) VALUES (?, ?, ?, ?)",
                    (tid, author, body, now),
                )
                conn.execute("UPDATE threads SET bumped_at = ? WHERE id = ?", (now, tid))
            self._redirect(f"/t/{tid}")
            return

        self._send_bytes(404, _page("Not Found", "<div class='err'>Unknown endpoint.</div>"))


def main() -> None:
    _init_db()
    SOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    if SOCK_PATH.exists():
        SOCK_PATH.unlink()

    httpd = UnixHTTPServer(str(SOCK_PATH), BoardHandler)
    os.chmod(SOCK_PATH, 0o660)

    def _shutdown(_signum, _frame):
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    sys.stderr.write(f"[agora-board] Listening on {SOCK_PATH} (db={DB_PATH})\n")
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
        if SOCK_PATH.exists():
            SOCK_PATH.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
