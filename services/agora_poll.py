#!/usr/bin/env python3
"""
agora-poll — Zero-JS anonymous consensus polls with pure-CSS result bars for Agora OS.
Binds strictly to /run/agora-services/poll.sock (zero TCP).
"""

from __future__ import annotations

import html
import os
import secrets
import signal
import socketserver
import sqlite3
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path

SOCK_PATH = Path(os.environ.get("AGORA_POLL_SOCK", "/run/agora-services/poll.sock"))
DB_PATH = Path(os.environ.get("AGORA_POLL_DB", "/var/lib/agora/poll/poll.db"))

MAX_POLLS = 100
MAX_OPTIONS = 10
MIN_OPTIONS = 2
MAX_QUESTION_LEN = 160
MAX_OPTION_LEN = 100
MAX_POST_BYTES = 16 * 1024

_DB_LOCK = threading.Lock()

CSS = """
body { background:#121212; color:#e0e0e0; font-family:'Liberation Sans',sans-serif; margin:0; padding:24px; }
.wrap { max-width:860px; margin:0 auto; }
header { display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid #2e2e2e; padding-bottom:12px; margin-bottom:18px; }
h1 { margin:0; font-size:20px; color:#35a854; }
h2 { margin:0 0 12px; font-size:16px; color:#35a854; }
a { color:#4ade80; text-decoration:none; }
a:hover { text-decoration:underline; }
.badge { font-family:monospace; font-size:11px; padding:3px 7px; border-radius:3px; border:1px solid #166534; background:#0f291a; color:#4ade80; }
.card { background:#1a1a1a; border:1px solid #2e2e2e; padding:16px; margin-bottom:14px; }
.meta { color:#9ca3af; font-family:monospace; font-size:12px; margin-top:4px; }
.poll-row { display:flex; justify-content:space-between; align-items:baseline; gap:12px; }
.poll-title { font-size:15px; font-weight:bold; }
label { display:block; font-size:12px; color:#b0b0b0; margin:10px 0 4px; }
input[type=text], textarea { width:100%; box-sizing:border-box; background:#121212; color:#e0e0e0; border:1px solid #3a3a3a; padding:8px; font-family:monospace; font-size:13px; }
textarea { min-height:130px; resize:vertical; }
button { background:#2b593f; color:#ffffff; border:1px solid #35a854; padding:8px 16px; font-weight:bold; cursor:pointer; margin-top:12px; }
button:hover { background:#35a854; color:#0d1610; }
.opt-choice { display:flex; align-items:center; gap:10px; padding:8px 10px; margin:6px 0; background:#141414; border:1px solid #2a2a2a; cursor:pointer; }
.opt-choice:hover { border-color:#35a854; }
.bar-wrap { margin:10px 0; }
.bar-label { display:flex; justify-content:space-between; font-size:13px; margin-bottom:4px; }
.bar-track { background:#0e0e0e; border:1px solid #2e2e2e; height:18px; width:100%; }
.bar-fill { background:#2b593f; border-right:2px solid #4ade80; height:100%; }
.err { border:1px solid #991b1b; background:#2c1315; color:#f87171; padding:10px 12px; margin-bottom:14px; font-size:13px; }
.ok { border:1px solid #166534; background:#0f291a; color:#4ade80; padding:10px 12px; margin-bottom:14px; font-size:13px; }
"""


def _page(title: str, body: str) -> bytes:
    doc = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)} — Agora Poll</title>"
        f"<style>{CSS}</style></head><body><div class='wrap'>"
        "<header><h1><a href='/'>Agora Poll</a></h1>"
        "<span class='badge'>CONSENSUS POLLS • ZERO-JS • UNIX SOCKET</span></header>"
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
            CREATE TABLE IF NOT EXISTS polls (
                id TEXT PRIMARY KEY,
                question TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS options (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                poll_id TEXT NOT NULL REFERENCES polls(id) ON DELETE CASCADE,
                label TEXT NOT NULL,
                votes INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_polls_created ON polls(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_options_poll ON options(poll_id, id ASC);
            """
        )


def _fmt_ts(ts: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(ts))


class UnixHTTPServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def get_request(self):
        req, _addr = self.socket.accept()
        return req, ("unix", 0)


class PollHandler(BaseHTTPRequestHandler):
    server_version = "AgoraPoll/1.0"
    sys_version = ""

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write(f"[agora-poll] {fmt % args}\n")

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
            with _DB_LOCK, _connect_db() as conn:
                polls = conn.execute(
                    """
                    SELECT p.id, p.question, p.created_at,
                           COALESCE(SUM(o.votes), 0) AS total_votes,
                           COUNT(o.id) AS opt_count
                    FROM polls p
                    LEFT JOIN options o ON o.poll_id = p.id
                    GROUP BY p.id
                    ORDER BY p.created_at DESC
                    LIMIT 100
                    """
                ).fetchall()

            if polls:
                cards = []
                for p in polls:
                    cards.append(
                        f"<div class='card'>"
                        f"<div class='poll-row'>"
                        f"<a class='poll-title' href='/p/{urllib.parse.quote(p['id'])}'>{html.escape(p['question'])}</a>"
                        f"<span class='badge'>{p['total_votes']} vote{'s' if p['total_votes'] != 1 else ''}</span>"
                        f"</div>"
                        f"<div class='meta'>{p['opt_count']} options • Created {_fmt_ts(p['created_at'])}</div>"
                        f"</div>"
                    )
                list_html = "".join(cards)
            else:
                list_html = "<div class='card'><div class='meta'>No polls yet. Create the first one below.</div></div>"

            form_html = f"""
            <div class='card'>
              <h2>Create a New Poll</h2>
              <form method='POST' action='/create'>
                <label for='question'>Question</label>
                <input id='question' name='question' type='text' maxlength='{MAX_QUESTION_LEN}' required placeholder='What should we prioritize next?'>
                <label for='options'>Options (one per line, {MIN_OPTIONS} to {MAX_OPTIONS} options)</label>
                <textarea id='options' name='options' required placeholder='Option A&#10;Option B&#10;Option C'></textarea>
                <button type='submit'>Create Poll</button>
              </form>
            </div>
            """
            self._send_bytes(200, _page("Polls", list_html + form_html))
            return

        if path.startswith("/p/"):
            pid = path[len("/p/"):].strip("/")
            with _DB_LOCK, _connect_db() as conn:
                poll = conn.execute("SELECT * FROM polls WHERE id = ?", (pid,)).fetchone()
                if not poll:
                    self._send_bytes(404, _page("Not Found", "<div class='err'><b>404</b> — Poll not found.</div>"))
                    return
                opts = conn.execute(
                    "SELECT id, label, votes FROM options WHERE poll_id = ? ORDER BY id ASC", (pid,)
                ).fetchall()

            total = sum(o["votes"] for o in opts)
            voted_banner = "<div class='ok'>Vote recorded!</div>" if (qs.get("voted") or [""])[0] == "1" else ""

            radios = "".join(
                f"<label class='opt-choice'>"
                f"<input type='radio' name='option_id' value='{o['id']}' required>"
                f"<span>{html.escape(o['label'])}</span>"
                f"</label>"
                for o in opts
            )

            bars = []
            for o in opts:
                pct = (o["votes"] * 100.0 / total) if total > 0 else 0.0
                bars.append(
                    f"<div class='bar-wrap'>"
                    f"<div class='bar-label'><span>{html.escape(o['label'])}</span>"
                    f"<span class='meta'>{o['votes']} ({pct:.1f}%)</span></div>"
                    f"<div class='bar-track'><div class='bar-fill' style='width:{pct:.1f}%;'></div></div>"
                    f"</div>"
                )

            body = f"""
            <div style='margin-bottom:12px;'><a href='/'>&larr; All Polls</a></div>
            {voted_banner}
            <div class='card'>
              <h2>{html.escape(poll['question'])}</h2>
              <div class='meta'>Poll ID: {html.escape(pid)} • Created {_fmt_ts(poll['created_at'])} • {total} total vote{'s' if total != 1 else ''}</div>
              <form method='POST' action='/vote/{urllib.parse.quote(pid)}' style='margin-top:12px;'>
                {radios}
                <button type='submit'>Cast Vote</button>
              </form>
            </div>
            <div class='card'>
              <h2>Current Results</h2>
              {''.join(bars)}
            </div>
            """
            self._send_bytes(200, _page(poll["question"], body))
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

        if path == "/create":
            question = (form.get("question") or [""])[0].strip()[:MAX_QUESTION_LEN]
            raw_opts = (form.get("options") or [""])[0]
            opts = [ln.strip()[:MAX_OPTION_LEN] for ln in raw_opts.splitlines() if ln.strip()]
            # Deduplicate while preserving order
            seen: set[str] = set()
            clean_opts: list[str] = []
            for o in opts:
                if o not in seen:
                    seen.add(o)
                    clean_opts.append(o)
            clean_opts = clean_opts[:MAX_OPTIONS]

            if not question or len(clean_opts) < MIN_OPTIONS:
                self._send_bytes(400, _page("Invalid Poll", f"<div class='err'>Provide a question and at least {MIN_OPTIONS} distinct options.</div>"))
                return

            pid = secrets.token_urlsafe(6)
            now = int(time.time())
            with _DB_LOCK, _connect_db() as conn:
                conn.execute("INSERT INTO polls (id, question, created_at) VALUES (?, ?, ?)", (pid, question, now))
                for label in clean_opts:
                    conn.execute("INSERT INTO options (poll_id, label, votes) VALUES (?, ?, 0)", (pid, label))
                conn.execute(
                    """
                    DELETE FROM polls WHERE id NOT IN (
                        SELECT id FROM polls ORDER BY created_at DESC LIMIT ?
                    )
                    """,
                    (MAX_POLLS,),
                )
            self._redirect(f"/p/{urllib.parse.quote(pid)}")
            return

        if path.startswith("/vote/"):
            pid = path[len("/vote/"):].strip("/")
            raw_oid = (form.get("option_id") or [""])[0].strip()
            if not raw_oid.isdigit():
                self._send_bytes(400, _page("Invalid Vote", "<div class='err'>Invalid option selected.</div>"))
                return
            oid = int(raw_oid)
            with _DB_LOCK, _connect_db() as conn:
                cur = conn.execute(
                    "UPDATE options SET votes = votes + 1 WHERE id = ? AND poll_id = ?",
                    (oid, pid),
                )
                if cur.rowcount == 0:
                    self._send_bytes(404, _page("Not Found", "<div class='err'>Poll or option not found.</div>"))
                    return
            self._redirect(f"/p/{urllib.parse.quote(pid)}?voted=1")
            return

        self._send_bytes(404, _page("Not Found", "<div class='err'>Unknown endpoint.</div>"))


def main() -> None:
    _init_db()
    SOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    if SOCK_PATH.exists():
        SOCK_PATH.unlink()

    httpd = UnixHTTPServer(str(SOCK_PATH), PollHandler)
    os.chmod(SOCK_PATH, 0o660)

    def _shutdown(_signum, _frame):
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    sys.stderr.write(f"[agora-poll] Listening on {SOCK_PATH} (db={DB_PATH})\n")
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
        if SOCK_PATH.exists():
            SOCK_PATH.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
