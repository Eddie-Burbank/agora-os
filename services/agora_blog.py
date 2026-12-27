#!/usr/bin/env python3
"""
agora-blog — Zero-JS flat-file Markdown blog & Atom feed for Agora OS.
Binds strictly to /run/agora-services/blog.sock (zero TCP).
"""

from __future__ import annotations

import html
import os
import re
import signal
import socketserver
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path

SOCK_PATH = Path(os.environ.get("AGORA_BLOG_SOCK", "/run/agora-services/blog.sock"))
BLOG_DIR = Path(os.environ.get("AGORA_BLOG_DIR", "/var/lib/agora/blog"))
MAX_FILE_BYTES = 512 * 1024  # 512 KB per post
SAFE_SLUG_RE = re.compile(r"^[A-Za-z0-9._-]+$")

CSS = """
body { background:#121212; color:#e0e0e0; font-family:'Liberation Sans',sans-serif; margin:0; padding:24px; }
.wrap { max-width:860px; margin:0 auto; }
header { display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid #2e2e2e; padding-bottom:12px; margin-bottom:20px; }
h1 { margin:0; font-size:20px; color:#35a854; }
h2, h3 { color:#35a854; margin-top:20px; }
a { color:#4ade80; text-decoration:none; }
a:hover { text-decoration:underline; }
.badge { font-family:monospace; font-size:11px; padding:3px 7px; border-radius:3px; border:1px solid #166534; background:#0f291a; color:#4ade80; }
.card { background:#1a1a1a; border:1px solid #2e2e2e; padding:16px; margin-bottom:14px; }
.post-title { font-size:17px; font-weight:bold; }
.meta { color:#9ca3af; font-family:monospace; font-size:12px; margin-top:4px; }
.tag { display:inline-block; font-family:monospace; font-size:11px; padding:2px 6px; margin-right:5px; border:1px solid #2e2e2e; background:#121212; color:#b0b0b0; }
.content { line-height:1.6; font-size:14px; margin-top:14px; }
.content p { margin:0 0 12px; }
.content pre { background:#0e0e0e; border:1px solid #2e2e2e; padding:12px; overflow-x:auto; font-family:monospace; font-size:13px; }
.content code { background:#0e0e0e; padding:2px 5px; font-family:monospace; font-size:13px; border:1px solid #262626; }
.content pre code { border:none; padding:0; background:transparent; }
.content ul { padding-left:20px; margin:0 0 12px; }
"""


def _page(title: str, body: str) -> bytes:
    doc = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<link rel='alternate' type='application/atom+xml' title='Agora Blog Feed' href='/feed.xml'>"
        f"<title>{html.escape(title)} — Agora Blog</title>"
        f"<style>{CSS}</style></head><body><div class='wrap'>"
        "<header><h1><a href='/'>Agora Blog</a></h1>"
        "<div style='display:flex;gap:8px;align-items:center;'>"
        "<a class='badge' href='/feed.xml'>ATOM FEED</a>"
        "<span class='badge'>FLAT-FILE • ZERO-JS</span></div></header>"
        f"{body}</div></body></html>"
    )
    return doc.encode("utf-8")


def _inline_md(text: str) -> str:
    s = html.escape(text)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", s)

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


def _parse_post(path: Path) -> dict | None:
    try:
        st = path.stat()
        if st.st_size > MAX_FILE_BYTES:
            return None
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    lines = raw.splitlines()
    title = ""
    date_str = ""
    tags: list[str] = []
    body_start = 0

    for i, line in enumerate(lines[:10]):
        if not line.strip():
            if i > 0 and (title or date_str or tags):
                body_start = i + 1
            break
        m = re.match(r"^(Title|Date|Tags):\s*(.+)$", line, re.IGNORECASE)
        if not m:
            break
        k, v = m.group(1).lower(), m.group(2).strip()
        if k == "title":
            title = v[:120]
        elif k == "date":
            date_str = v[:32]
        elif k == "tags":
            tags = [t.strip().lower() for t in v.split(",") if t.strip()][:8]
        body_start = i + 1

    body = "\n".join(lines[body_start:]).strip()
    if not title:
        for ln in body.splitlines():
            if ln.startswith("# "):
                title = ln[2:].strip()[:120]
                break
    if not title:
        title = path.stem.replace("-", " ").replace("_", " ").title()
    if not date_str:
        date_str = time.strftime("%Y-%m-%d", time.gmtime(st.st_mtime))

    excerpt = re.sub(r"[#*`\[\]()]", "", body).strip().replace("\n", " ")[:200]
    return {
        "slug": path.stem,
        "title": title,
        "date": date_str,
        "mtime": st.st_mtime,
        "tags": tags,
        "body": body,
        "excerpt": excerpt,
    }


def _load_posts() -> list[dict]:
    posts: list[dict] = []
    if not BLOG_DIR.is_dir():
        return posts
    for p in BLOG_DIR.iterdir():
        if p.is_file() and p.suffix.lower() in (".md", ".txt") and not p.name.startswith("."):
            if SAFE_SLUG_RE.match(p.stem):
                post = _parse_post(p)
                if post:
                    posts.append(post)
    posts.sort(key=lambda x: (x["date"], x["mtime"]), reverse=True)
    return posts


class UnixHTTPServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def get_request(self):
        req, _addr = self.socket.accept()
        return req, ("unix", 0)


class BlogHandler(BaseHTTPRequestHandler):
    server_version = "AgoraBlog/1.0"
    sys_version = ""

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write(f"[agora-blog] {fmt % args}\n")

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
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path in ("", "/"):
            tag = (qs.get("tag") or [""])[0].strip().lower()
            posts = _load_posts()
            if tag:
                posts = [p for p in posts if tag in p["tags"]]

            banner = f"<div class='meta' style='margin-bottom:12px;'>Filtering by tag: <b>#{html.escape(tag)}</b> • <a href='/'>Clear</a></div>" if tag else ""
            if posts:
                cards = []
                for p in posts:
                    tag_html = "".join(
                        f"<a class='tag' href='/?tag={urllib.parse.quote(t)}'>#{html.escape(t)}</a>"
                        for t in p["tags"]
                    )
                    cards.append(
                        f"<div class='card'>"
                        f"<div class='post-title'><a href='/post/{urllib.parse.quote(p['slug'])}'>{html.escape(p['title'])}</a></div>"
                        f"<div class='meta'>{html.escape(p['date'])} {tag_html}</div>"
                        f"<div class='content'><p>{html.escape(p['excerpt'])}{'...' if len(p['body']) > 200 else ''}</p></div>"
                        f"</div>"
                    )
                body = banner + "".join(cards)
            else:
                body = banner + "<div class='card'><div class='meta'>No posts published yet. Drop .md files into /var/lib/agora/blog/ to publish.</div></div>"
            self._send_bytes(200, _page("Posts", body))
            return

        if path.startswith("/post/"):
            slug = urllib.parse.unquote(path[len("/post/"):]).strip("/")
            if not SAFE_SLUG_RE.match(slug):
                self._send_bytes(404, _page("Not Found", "<div class='card'>Invalid post slug.</div>"))
                return
            post = None
            for ext in (".md", ".txt"):
                cand = BLOG_DIR / f"{slug}{ext}"
                if cand.is_file():
                    post = _parse_post(cand)
                    break
            if not post:
                self._send_bytes(404, _page("Not Found", "<div class='card'><b>404</b> — Post not found.</div>"))
                return
            tag_html = "".join(
                f"<a class='tag' href='/?tag={urllib.parse.quote(t)}'>#{html.escape(t)}</a>"
                for t in post["tags"]
            )
            body = (
                "<div style='margin-bottom:12px;'><a href='/'>&larr; All Posts</a></div>"
                f"<div class='card'><div class='post-title'>{html.escape(post['title'])}</div>"
                f"<div class='meta'>{html.escape(post['date'])} {tag_html}</div>"
                f"<div class='content'>{_render_md(post['body'])}</div></div>"
            )
            self._send_bytes(200, _page(post["title"], body))
            return

        if path == "/feed.xml":
            posts = _load_posts()[:20]
            updated = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            entries = []
            for p in posts:
                pub = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(p["mtime"]))
                entries.append(
                    f"<entry><title>{html.escape(p['title'])}</title>"
                    f"<id>agora:blog:{html.escape(p['slug'])}</id>"
                    f"<link href='/post/{urllib.parse.quote(p['slug'])}'/>"
                    f"<updated>{pub}</updated>"
                    f"<summary>{html.escape(p['excerpt'])}</summary></entry>"
                )
            xml = (
                "<?xml version='1.0' encoding='utf-8'?>"
                "<feed xmlns='[http://www.w3.org/2005/Atom](http://www.w3.org/2005/Atom)'>"
                "<title>Agora Blog</title><id>agora:blog:feed</id>"
                f"<updated>{updated}</updated>{''.join(entries)}</feed>"
            )
            self._send_bytes(200, xml.encode("utf-8"), "application/atom+xml; charset=utf-8")
            return

        self._send_bytes(404, _page("Not Found", "<div class='card'><b>404</b> — Unknown path.</div>"))


def main() -> None:
    SOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    if SOCK_PATH.exists():
        SOCK_PATH.unlink()

    httpd = UnixHTTPServer(str(SOCK_PATH), BlogHandler)
    os.chmod(SOCK_PATH, 0o660)

    def _shutdown(_signum, _frame):
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    sys.stderr.write(f"[agora-blog] Listening on {SOCK_PATH} (dir={BLOG_DIR})\n")
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
        if SOCK_PATH.exists():
            SOCK_PATH.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
