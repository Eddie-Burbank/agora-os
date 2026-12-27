#!/usr/bin/env python3
"""
agora-wiki — Zero-JS Markdown wiki with revision history for Agora OS.
Binds strictly to /run/agora-services/wiki.sock (zero TCP).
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

SOCK_PATH = Path(os.environ.get("AGORA_WIKI_SOCK", "/run/agora-services/wiki.sock"))
DB_PATH = Path(os.environ.get("AGORA_WIKI_DB", "/var/lib/agora/wiki/wiki.db"))

MAX_PAGES = 500
MAX_REVS_PER_PAGE = 50
MAX_BODY_BYTES = 64 * 1024
MAX_TITLE_LEN = 100
MAX_EDITOR_LEN = 40
MAX_SUMMARY_LEN = 120
SAFE_SLUG_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

_DB_LOCK = threading.Lock()

CSS = """
body { background:#121212; color:#e0e0e0; font-family:'Liberation Sans',sans-serif; margin:0; padding:24px; }
.wrap { max-width:900px; margin:0 auto; }
header { display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid #2e2e2e; padding-bottom:12px; margin-bottom:18px; }
h1 { margin:0; font-size:20px; color:#35a854; }
h2, h3, h4 { color:#35a854; margin:16px 0 8px; }
a { color:#4ade80; text-decoration:none; }
a:hover { text-decoration:underline; }
.badge { font-family:monospace; font-size:11px; padding:3px 7px; border-radius:3px; border:1px solid #166534; background:#0f291a; color:#4ade80; }
.card { background:#1a1a1a; border:1px solid #2e2e2e; padding:16px; margin-bottom:14px; }
.bar { display:flex; justify-content:space-between; align-items:center; gap:10px; flex-wrap:wrap; margin-bottom:12px; font-family:monospace; font-size:12px; }
.meta { color:#9ca3af; font-family:monospace; font-size:12px; }
.content { line-height:1.6; font-size:14px; }
.content p { margin:0 0 12px; }
.content pre { background:#0e0e0e; border:1px solid #2e2e2e; padding:12px; overflow-x:auto; font-family:monospace; font-size:13px; }
.content code { background:#0e0e0e; padding:2px 5px; font-family:monospace; font-size:13px; border:1px solid #262626; }
.content pre code { border:none; padding:0; background:transparent; }
.content ul { padding-left:20px; margin:0 0 12px; }
label { display:block; font-size:12px; color:#b0b0b0; margin:10px 0 4px; }
input[type=text], textarea { width:100%; box-sizing:border-box; background:#121212; color:#e0e0e0; border:1px solid #3a3a3a; padding:8px; font-family:monospace; font-size:13px; }
textarea { min-height:260px; resize:vertical; }
.row { display:flex; gap:12px; flex-wrap:wrap; }
.row > div { flex:1; min-width:180px; }
button { background:#2b593f; color:#ffffff; border:1px solid #35a854; padding:8px 16px; font-weight:bold; cursor:pointer; margin-top:12px; }
button:hover { background:#35a854; color:#0d1610; }
table { width:100%; border-collapse:collapse; font-family:monospace; font-size:12px; }
th, td { text-align:left; padding:8px; border-bottom:1px solid #262626; }
th { color:#9ca3af; }
.err { border:1px solid #991b1b; background:#2c1315; color:#f87171; padding:10px 12px; margin-bottom:14px; font-size:13px; }
"""


def _page(title: str, body: str) -> bytes:
    doc = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)} — Agora Wiki</title>"
        f"<style>{CSS}</style></head><body><div class='wrap'>"
        "<header><h1><a href='/'>Agora Wiki</a></h1>"
        "<span class='badge'>WIKI • REVISIONS • ZERO-JS</span></header>"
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
            CREATE TABLE IF NOT EXISTS pages (
                slug TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                body TEXT NOT NULL,
                updated_at INTEGER NOT NULL,
                updated_by TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS revisions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                slug TEXT NOT NULL REFERENCES pages(slug) ON DELETE CASCADE,
                title TEXT NOT NULL,
                body TEXT NOT NULL,
                editor TEXT NOT NULL,
                summary TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_revs_slug ON revisions(slug, created_at DESC);
            """
        )


def _fmt_ts(ts: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(ts))


def _norm_slug(raw: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_-]+", "-", raw.strip()).strip("-")
    return s[:64]


def _inline_md(text: str) -> str:
    s = html.escape(text)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", s)

    def _wikilink(m: re.Match) -> str:
        raw_target = m.group(1).strip()
        slug = _norm_slug(raw_target)
        if not slug:
            return raw_target
        return f"<a href='/w/{urllib.parse.quote(slug)}'>{raw_target}</a>"

    s = re.sub(r"\[\[([^\]]+)\]\]", _wikilink, s)

    def _link(m: re.Match) -> str:
        label, url = m.group(1), m.group(2)
        if re.match(r"^(https?://|agora://|/)", url, re.IGNORECASE):
            return f"<a href='{url}'>{label}</a>"
        return label

    s = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", _link, s)
    return s


def _render_md(raw: str) -> str:
    lines = raw.splitlines()
    out: list[str] = []
    in_code = False
    code_buf: list[str] = []
    in_list = False
    para_buf: list[str] = []

    def _flush_para():
        if para_buf:
            out.append(f"<p>{_inline_md(' '.join(para_buf))}</p>")
            para_buf.clear()

    def _flush_list():
        nonlocal in_list
        if in_list:
            out.append("</ul>")
            in_list = False

    for line in lines:
        if line.strip().startswith("```"):
            _flush_para()
            _flush_list()
            if in_code:
                out.append(f"<pre><code>{html.escape(chr(10).join(code_buf))}</code></pre>")
                code_buf.clear()
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_buf.append(line)
            continue

        stripped = line.strip()
        if not stripped:
            _flush_para()
            _flush_list()
            continue

        m = re.match(r"^(#{1,3})\s+(.*)$", stripped)
        if m:
            _flush_para()
            _flush_list()
            lvl = min(len(m.group(1)) + 1, 4)
            out.append(f"<h{lvl}>{_inline_md(m.group(2))}</h{lvl}>")
            continue

        if stripped.startswith(("- ", "* ")):
            _flush_para()
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{_inline_md(stripped[2:].strip())}</li>")
            continue

        _flush_list()
        para_buf.append(stripped)

    if in_code and code_buf:
        out.append(f"<pre><code>{html.escape(chr(10).join(code_buf))}</code></pre>")
    _flush_para()
    _flush_list()
    return "\n".join(out)


class UnixHTTPServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def get_request(self):
        req, _addr = self.socket.accept()
        return req, ("unix", 0)


class WikiHandler(BaseHTTPRequestHandler):
    server_version = "AgoraWiki/1.0"
    sys_version = ""

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write(f"[agora-wiki] {fmt % args}\n")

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

        if path in ("", "/"):
            with _DB_LOCK, _connect_db() as conn:
                pages = conn.execute(
                    "SELECT slug, title, updated_at, updated_by FROM pages ORDER BY updated_at DESC LIMIT 200"
                ).fetchall()

            if pages:
                rows = "".join(
                    f"<tr><td><a href='/w/{urllib.parse.quote(p['slug'])}'>{html.escape(p['title'])}</a> "
                    f"<span class='meta'>({html.escape(p['slug'])})</span></td>"
                    f"<td>{html.escape(p['updated_by'])}</td>"
                    f"<td>{_fmt_ts(p['updated_at'])}</td></tr>"
                    for p in pages
                )
                list_html = f"<table><tr><th>Page</th><th>Last Editor</th><th>Updated</th></tr>{rows}</table>"
            else:
                list_html = "<div class='meta'>No wiki pages yet. Create the first page below (e.g. <code>Home</code>).</div>"

            body = f"""
            <div class='card'>
              <h2>Wiki Pages ({len(pages)})</h2>
              {list_html}
            </div>
            <div class='card'>
              <h2>Create or Open a Page</h2>
              <form method='POST' action='/goto'>
                <label for='slug'>Page Slug (letters, numbers, - or _)</label>
                <input id='slug' name='slug' type='text' maxlength='64' required placeholder='Home'>
                <button type='submit'>Open / Create Page</button>
              </form>
            </div>
            """
            self._send_bytes(200, _page("Index", body))
            return

        if path.startswith("/w/"):
            slug = _norm_slug(urllib.parse.unquote(path[len("/w/"):]).strip("/"))
            if not SAFE_SLUG_RE.match(slug):
                self._send_bytes(400, _page("Invalid Slug", "<div class='err'>Invalid page slug.</div>"))
                return
            with _DB_LOCK, _connect_db() as conn:
                row = conn.execute("SELECT * FROM pages WHERE slug = ?", (slug,)).fetchone()
            if not row:
                body = f"""
                <div class='card'>
                  <h2>Page '{html.escape(slug)}' does not exist yet.</h2>
                  <p><a href='/edit/{urllib.parse.quote(slug)}'>Create this page &rarr;</a></p>
                </div>
                """
                self._send_bytes(404, _page(slug, body))
                return
            body = f"""
            <div class='bar'>
              <a href='/'>&larr; All Pages</a>
              <div>
                <a href='/edit/{urllib.parse.quote(slug)}'>Edit Page</a> &nbsp;|&nbsp;
                <a href='/history/{urllib.parse.quote(slug)}'>History</a>
              </div>
            </div>
            <div class='card'>
              <h2>{html.escape(row['title'])}</h2>
              <div class='meta'>Slug: {html.escape(slug)} • Last edited by {html.escape(row['updated_by'])} on {_fmt_ts(row['updated_at'])}</div>
              <div class='content' style='margin-top:14px;'>{_render_md(row['body'])}</div>
            </div>
            """
            self._send_bytes(200, _page(row["title"], body))
            return

        if path.startswith("/edit/"):
            slug = _norm_slug(urllib.parse.unquote(path[len("/edit/"):]).strip("/"))
            if not SAFE_SLUG_RE.match(slug):
                self._send_bytes(400, _page("Invalid Slug", "<div class='err'>Invalid page slug.</div>"))
                return
            with _DB_LOCK, _connect_db() as conn:
                row = conn.execute("SELECT * FROM pages WHERE slug = ?", (slug,)).fetchone()
            title_val = row["title"] if row else slug.replace("-", " ").replace("_", " ").title()
            body_val = row["body"] if row else ""
            body = f"""
            <div class='bar'><a href='/w/{urllib.parse.quote(slug)}'>&larr; Cancel</a></div>
            <div class='card'>
              <h2>{'Edit' if row else 'Create'}: {html.escape(slug)}</h2>
              <form method='POST' action='/save/{urllib.parse.quote(slug)}'>
                <label for='title'>Page Title</label>
                <input id='title' name='title' type='text' maxlength='{MAX_TITLE_LEN}' required value='{html.escape(title_val)}'>
                <label for='body'>Markdown Content (supports [[WikiLinks]], headings, lists, code blocks)</label>
                <textarea id='body' name='body' required>{html.escape(body_val)}</textarea>
                <div class='row'>
                  <div>
                    <label for='editor'>Editor Handle (optional)</label>
                    <input id='editor' name='editor' type='text' maxlength='{MAX_EDITOR_LEN}' placeholder='anonymous'>
                  </div>
                  <div>
                    <label for='summary'>Edit Summary (optional)</label>
                    <input id='summary' name='summary' type='text' maxlength='{MAX_SUMMARY_LEN}' placeholder='Updated section...'>
                  </div>
                </div>
                <button type='submit'>Save Revision</button>
              </form>
            </div>
            """
            self._send_bytes(200, _page(f"Edit {slug}", body))
            return

        if path.startswith("/history/"):
            slug = _norm_slug(urllib.parse.unquote(path[len("/history/"):]).strip("/"))
            if not SAFE_SLUG_RE.match(slug):
                self._send_bytes(400, _page("Invalid Slug", "<div class='err'>Invalid page slug.</div>"))
                return
            with _DB_LOCK, _connect_db() as conn:
                revs = conn.execute(
                    "SELECT id, title, editor, summary, created_at FROM revisions WHERE slug = ? ORDER BY created_at DESC LIMIT ?",
                    (slug, MAX_REVS_PER_PAGE),
                ).fetchall()
            if revs:
                rows = "".join(
                    f"<tr><td><a href='/rev/{r['id']}'>#{r['id']}</a></td>"
                    f"<td>{html.escape(r['editor'])}</td>"
                    f"<td>{html.escape(r['summary'] or '—')}</td>"
                    f"<td>{_fmt_ts(r['created_at'])}</td></tr>"
                    for r in revs
                )
                tbl = f"<table><tr><th>Rev</th><th>Editor</th><th>Summary</th><th>Timestamp</th></tr>{rows}</table>"
            else:
                tbl = "<div class='meta'>No revisions found for this page.</div>"
            body = f"""
            <div class='bar'><a href='/w/{urllib.parse.quote(slug)}'>&larr; Back to Page</a></div>
            <div class='card'><h2>Revision History: {html.escape(slug)}</h2>{tbl}</div>
            """
            self._send_bytes(200, _page(f"History: {slug}", body))
            return

        if path.startswith("/rev/"):
            raw_id = path[len("/rev/"):].strip("/")
            if not raw_id.isdigit():
                self._send_bytes(404, _page("Not Found", "<div class='err'>Invalid revision ID.</div>"))
                return
            with _DB_LOCK, _connect_db() as conn:
                rev = conn.execute("SELECT * FROM revisions WHERE id = ?", (int(raw_id),)).fetchone()
            if not rev:
                self._send_bytes(404, _page("Not Found", "<div class='err'>Revision not found.</div>"))
                return
            body = f"""
            <div class='bar'>
              <a href='/history/{urllib.parse.quote(rev['slug'])}'>&larr; Back to History</a>
              <a href='/w/{urllib.parse.quote(rev['slug'])}'>Current Version</a>
            </div>
            <div class='card'>
              <h2>{html.escape(rev['title'])} (Rev #{rev['id']})</h2>
              <div class='meta'>By {html.escape(rev['editor'])} • {_fmt_ts(rev['created_at'])} • {html.escape(rev['summary'] or 'No summary')}</div>
              <div class='content' style='margin-top:14px;'>{_render_md(rev['body'])}</div>
            </div>
            """
            self._send_bytes(200, _page(f"Rev #{rev['id']}", body))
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
        if length <= 0 or length > MAX_BODY_BYTES + 4096:
            self._send_bytes(413, _page("Too Large", "<div class='err'>Submission exceeds size limit.</div>"))
            return

        form = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8", errors="replace"), keep_blank_values=True)

        if path == "/goto":
            slug = _norm_slug((form.get("slug") or [""])[0])
            if not SAFE_SLUG_RE.match(slug):
                self._send_bytes(400, _page("Invalid Slug", "<div class='err'>Use letters, numbers, dashes, or underscores.</div>"))
                return
            with _DB_LOCK, _connect_db() as conn:
                exists = conn.execute("SELECT 1 FROM pages WHERE slug = ?", (slug,)).fetchone()
            self._redirect(f"/w/{urllib.parse.quote(slug)}" if exists else f"/edit/{urllib.parse.quote(slug)}")
            return

        if path.startswith("/save/"):
            slug = _norm_slug(urllib.parse.unquote(path[len("/save/"):]).strip("/"))
            if not SAFE_SLUG_RE.match(slug):
                self._send_bytes(400, _page("Invalid Slug", "<div class='err'>Invalid page slug.</div>"))
                return
            title = ((form.get("title") or [""])[0].strip() or slug)[:MAX_TITLE_LEN]
            body = (form.get("body") or [""])[0]
            if not body.strip() or len(body.encode("utf-8")) > MAX_BODY_BYTES:
                self._send_bytes(400, _page("Invalid Content", "<div class='err'>Content is empty or exceeds 64 KB limit.</div>"))
                return
            editor = ((form.get("editor") or [""])[0].strip() or "anonymous")[:MAX_EDITOR_LEN]
            summary = (form.get("summary") or [""])[0].strip()[:MAX_SUMMARY_LEN]
            now = int(time.time())

            with _DB_LOCK, _connect_db() as conn:
                exists = conn.execute("SELECT 1 FROM pages WHERE slug = ?", (slug,)).fetchone()
                if not exists:
                    cnt = conn.execute("SELECT COUNT(*) FROM pages").fetchone()[0]
                    if cnt >= MAX_PAGES:
                        self._send_bytes(507, _page("Wiki Full", "<div class='err'>Maximum page limit reached.</div>"))
                        return
                conn.execute(
                    """
                    INSERT INTO pages (slug, title, body, updated_at, updated_by)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(slug) DO UPDATE SET
                        title=excluded.title, body=excluded.body,
                        updated_at=excluded.updated_at, updated_by=excluded.updated_by
                    """,
                    (slug, title, body, now, editor),
                )
                conn.execute(
                    "INSERT INTO revisions (slug, title, body, editor, summary, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (slug, title, body, editor, summary, now),
                )
                conn.execute(
                    """
                    DELETE FROM revisions WHERE slug = ? AND id NOT IN (
                        SELECT id FROM revisions WHERE slug = ? ORDER BY created_at DESC LIMIT ?
                    )
                    """,
                    (slug, slug, MAX_REVS_PER_PAGE),
                )
            self._redirect(f"/w/{urllib.parse.quote(slug)}")
            return

        self._send_bytes(404, _page("Not Found", "<div class='err'>Unknown endpoint.</div>"))


def main() -> None:
    _init_db()
    SOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    if SOCK_PATH.exists():
        SOCK_PATH.unlink()

    httpd = UnixHTTPServer(str(SOCK_PATH), WikiHandler)
    os.chmod(SOCK_PATH, 0o660)

    def _shutdown(_signum, _frame):
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    sys.stderr.write(f"[agora-wiki] Listening on {SOCK_PATH} (db={DB_PATH})\n")
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
        if SOCK_PATH.exists():
            SOCK_PATH.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
