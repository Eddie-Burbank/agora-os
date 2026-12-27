#!/usr/bin/env python3
"""
agora-git — Zero-JS, read-only cgit-style repository viewer for Agora OS.
Binds strictly to /run/agora-services/git.sock (zero TCP).
"""

from __future__ import annotations

import html
import os
import re
import signal
import socketserver
import subprocess
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path

SOCK_PATH = Path(os.environ.get("AGORA_GIT_SOCK", "/run/agora-services/git.sock"))
GIT_ROOT = Path(os.environ.get("AGORA_GIT_DIR", "/var/lib/agora/git"))

MAX_BLOB_BYTES = 512 * 1024  # 512 KB cap for file/diff views
SAFE_REPO_RE = re.compile(r"^[A-Za-z0-9._-]+$")
SAFE_HASH_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")

CSS = """
body { background:#121212; color:#e0e0e0; font-family:'Liberation Sans',sans-serif; margin:0; padding:24px; }
.wrap { max-width:960px; margin:0 auto; }
header { display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid #2e2e2e; padding-bottom:12px; margin-bottom:18px; }
h1 { margin:0; font-size:20px; color:#35a854; }
h2 { margin:0 0 10px; font-size:16px; color:#35a854; }
a { color:#4ade80; text-decoration:none; }
a:hover { text-decoration:underline; }
.badge { font-family:monospace; font-size:11px; padding:3px 7px; border-radius:3px; border:1px solid #166534; background:#0f291a; color:#4ade80; }
.card { background:#1a1a1a; border:1px solid #2e2e2e; padding:16px; margin-bottom:14px; }
.bar { display:flex; justify-content:space-between; align-items:center; gap:10px; flex-wrap:wrap; margin-bottom:12px; font-family:monospace; font-size:12px; }
.meta { color:#9ca3af; font-family:monospace; font-size:12px; }
table { width:100%; border-collapse:collapse; font-family:monospace; font-size:12px; }
th, td { text-align:left; padding:7px 8px; border-bottom:1px solid #262626; }
th { color:#9ca3af; }
pre { background:#0e0e0e; border:1px solid #2e2e2e; padding:12px; overflow-x:auto; font-family:monospace; font-size:12px; line-height:1.45; }
.diff-add { color:#4ade80; }
.diff-del { color:#f87171; }
.diff-hdr { color:#60a5fa; }
.err { border:1px solid #991b1b; background:#2c1315; color:#f87171; padding:10px 12px; margin-bottom:14px; font-size:13px; }
"""


def _page(title: str, body: str) -> bytes:
    doc = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)} — Agora Git</title>"
        f"<style>{CSS}</style></head><body><div class='wrap'>"
        "<header><h1><a href='/'>Agora Git</a></h1>"
        "<span class='badge'>READ-ONLY GIT • ZERO-JS • UNIX SOCKET</span></header>"
        f"{body}</div></body></html>"
    )
    return doc.encode("utf-8")


def _git_dir_for(repo_name: str) -> Path | None:
    if not SAFE_REPO_RE.match(repo_name) or repo_name.startswith("."):
        return None
    root = GIT_ROOT.resolve()
    cand = (GIT_ROOT / repo_name).resolve()
    if not cand.is_relative_to(root) or not cand.is_dir():
        return None
    if (cand / "HEAD").is_file() and (cand / "objects").is_dir():
        return cand
    if (cand / ".git" / "HEAD").is_file():
        return cand / ".git"
    return None


def _run_git(git_dir: Path, args: list[str], timeout: float = 5.0) -> tuple[int, bytes]:
    cmd = ["/usr/bin/git", "-c", "safe.directory=*", f"--git-dir={git_dir}", *args]
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        return res.returncode, res.stdout
    except Exception:
        return 1, b""


def _list_repos() -> list[dict]:
    repos: list[dict] = []
    if not GIT_ROOT.is_dir():
        return repos
    for p in sorted(GIT_ROOT.iterdir(), key=lambda x: x.name.lower()):
        gdir = _git_dir_for(p.name)
        if not gdir:
            continue
        desc = ""
        desc_file = gdir / "description"
        if desc_file.is_file():
            try:
                raw_desc = desc_file.read_text(encoding="utf-8", errors="replace").strip()
                if raw_desc and not raw_desc.startswith("Unnamed repository"):
                    desc = raw_desc[:160]
            except OSError:
                pass
        rc, out = _run_git(gdir, ["log", "-1", "--format=%cr|%s"])
        last_age, last_subj = ("empty", "")
        if rc == 0 and out:
            parts = out.decode("utf-8", errors="replace").strip().split("|", 1)
            last_age = parts[0] if parts else "empty"
            last_subj = parts[1] if len(parts) > 1 else ""
        repos.append({"name": p.name, "desc": desc, "last_age": last_age, "last_subj": last_subj})
    return repos


def _colorize_diff(text: str) -> str:
    lines = []
    for ln in text.splitlines():
        esc = html.escape(ln)
        if ln.startswith("+") and not ln.startswith("+++"):
            lines.append(f"<span class='diff-add'>{esc}</span>")
        elif ln.startswith("-") and not ln.startswith("---"):
            lines.append(f"<span class='diff-del'>{esc}</span>")
        elif ln.startswith("@@") or ln.startswith("diff --git"):
            lines.append(f"<span class='diff-hdr'>{esc}</span>")
        else:
            lines.append(esc)
    return "\n".join(lines)


class UnixHTTPServer(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def get_request(self):
        req, _addr = self.socket.accept()
        return req, ("unix", 0)


class GitHandler(BaseHTTPRequestHandler):
    server_version = "AgoraGit/1.0"
    sys_version = ""

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write(f"[agora-git] {fmt % args}\n")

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
        parts = [urllib.parse.unquote(p) for p in parsed.path.strip("/").split("/") if p]

        if not parts:
            repos = _list_repos()
            if repos:
                rows = "".join(
                    f"<tr><td><a href='/r/{urllib.parse.quote(r['name'])}'>{html.escape(r['name'])}</a></td>"
                    f"<td>{html.escape(r['desc'] or r['last_subj'] or '—')}</td>"
                    f"<td>{html.escape(r['last_age'])}</td></tr>"
                    for r in repos
                )
                body = f"<div class='card'><h2>Repositories ({len(repos)})</h2><table><tr><th>Repository</th><th>Description / Latest Commit</th><th>Updated</th></tr>{rows}</table></div>"
            else:
                body = "<div class='card'><div class='meta'>No repositories yet. Place bare or working Git repos in /var/lib/agora/git/ to publish.</div></div>"
            self._send_bytes(200, _page("Repositories", body))
            return

        if parts[0] != "r" or len(parts) < 2:
            self._send_bytes(404, _page("Not Found", "<div class='err'><b>404</b> — Unknown path.</div>"))
            return

        repo = parts[1]
        gdir = _git_dir_for(repo)
        if not gdir:
            self._send_bytes(404, _page("Not Found", "<div class='err'><b>404</b> — Repository not found.</div>"))
            return

        qrepo = urllib.parse.quote(repo)
        sub = parts[2] if len(parts) > 2 else "log"

        nav = (
            f"<div class='bar'><div><a href='/'>&larr; Repos</a> / <b>{html.escape(repo)}</b></div>"
            f"<div><a href='/r/{qrepo}'>Commits</a> &nbsp;|&nbsp; <a href='/r/{qrepo}/tree'>Files</a></div></div>"
        )

        if sub == "log":
            rc, out = _run_git(gdir, ["log", "-n", "40", "--format=%H%x1f%h%x1f%an%x1f%ad%x1f%s", "--date=short"])
            if rc != 0 or not out.strip():
                self._send_bytes(200, _page(repo, nav + "<div class='card'><div class='meta'>Repository has no commits yet.</div></div>"))
                return
            rows = []
            for ln in out.decode("utf-8", errors="replace").splitlines():
                cols = ln.split("\x1f")
                if len(cols) < 5:
                    continue
                full_h, short_h, author, date_s, subj = cols[:5]
                rows.append(
                    f"<tr><td><a href='/r/{qrepo}/commit/{full_h}'><code>{html.escape(short_h)}</code></a></td>"
                    f"<td>{html.escape(subj)}</td>"
                    f"<td>{html.escape(author)}</td>"
                    f"<td>{html.escape(date_s)}</td></tr>"
                )
            body = nav + f"<div class='card'><h2>Recent Commits</h2><table><tr><th>Hash</th><th>Subject</th><th>Author</th><th>Date</th></tr>{''.join(rows)}</table></div>"
            self._send_bytes(200, _page(f"{repo} — Commits", body))
            return

        if sub == "commit" and len(parts) == 4:
            chash = parts[3]
            if not SAFE_HASH_RE.match(chash):
                self._send_bytes(400, _page("Bad Request", "<div class='err'>Invalid commit hash.</div>"))
                return
            rc, out = _run_git(gdir, ["show", "--stat", "--patch", chash, "--"])
            if rc != 0:
                self._send_bytes(404, _page("Not Found", "<div class='err'>Commit not found.</div>"))
                return
            truncated = len(out) > MAX_BLOB_BYTES
            text = out[:MAX_BLOB_BYTES].decode("utf-8", errors="replace")
            note = "<div class='meta'>Diff truncated at 512 KB.</div>" if truncated else ""
            body = nav + f"<div class='card'><h2>Commit {html.escape(chash[:12])}</h2>{note}<pre>{_colorize_diff(text)}</pre></div>"
            self._send_bytes(200, _page(f"{repo} @ {chash[:8]}", body))
            return

        if sub == "tree":
            rel = "/".join(parts[3:])
            if ".." in parts[3:]:
                self._send_bytes(400, _page("Bad Request", "<div class='err'>Invalid path.</div>"))
                return
            spec = f"HEAD:{rel}" if rel else "HEAD"
            rc, out = _run_git(gdir, ["ls-tree", "-l", spec])
            if rc != 0:
                self._send_bytes(404, _page("Not Found", "<div class='err'>Tree not found or repo is empty.</div>"))
                return
            rows = []
            if rel:
                parent = "/".join(parts[3:-1])
                up_url = f"/r/{qrepo}/tree/{urllib.parse.quote(parent)}" if parent else f"/r/{qrepo}/tree"
                rows.append(f"<tr><td>dir</td><td><a href='{up_url}'>..</a></td><td>—</td></tr>")
            for ln in out.decode("utf-8", errors="replace").splitlines():
                if "\t" not in ln:
                    continue
                meta, name = ln.split("\t", 1)
                mcols = meta.split()
                if len(mcols) < 4:
                    continue
                otype, size_s = mcols[1], mcols[3]
                child_rel = f"{rel}/{name}" if rel else name
                qchild = urllib.parse.quote(child_rel)
                if otype == "tree":
                    rows.append(f"<tr><td>dir</td><td><a href='/r/{qrepo}/tree/{qchild}'>{html.escape(name)}/</a></td><td>—</td></tr>")
                else:
                    rows.append(f"<tr><td>file</td><td><a href='/r/{qrepo}/blob/{qchild}'>{html.escape(name)}</a></td><td>{html.escape(size_s)} B</td></tr>")
            body = nav + f"<div class='card'><h2>Files: /{html.escape(rel)}</h2><table><tr><th>Type</th><th>Name</th><th>Size</th></tr>{''.join(rows)}</table></div>"
            self._send_bytes(200, _page(f"{repo} — Files", body))
            return

        if sub == "blob" and len(parts) >= 4:
            rel = "/".join(parts[3:])
            if ".." in parts[3:]:
                self._send_bytes(400, _page("Bad Request", "<div class='err'>Invalid path.</div>"))
                return
            rc, out = _run_git(gdir, ["show", f"HEAD:{rel}"])
            if rc != 0:
                self._send_bytes(404, _page("Not Found", "<div class='err'>File not found.</div>"))
                return
            if b"\x00" in out[:4096]:
                content_html = f"<div class='meta'>Binary file ({len(out)} bytes) — preview skipped.</div>"
            else:
                truncated = len(out) > MAX_BLOB_BYTES
                text = out[:MAX_BLOB_BYTES].decode("utf-8", errors="replace")
                note = "<div class='meta'>Truncated at 512 KB.</div>" if truncated else ""
                content_html = f"{note}<pre>{html.escape(text)}</pre>"
            parent = "/".join(parts[3:-1])
            up_url = f"/r/{qrepo}/tree/{urllib.parse.quote(parent)}" if parent else f"/r/{qrepo}/tree"
            body = nav + f"<div class='card'><div class='bar'><h2>{html.escape(rel)}</h2><a href='{up_url}'>&larr; Directory</a></div>{content_html}</div>"
            self._send_bytes(200, _page(f"{repo} — {rel}", body))
            return

        self._send_bytes(404, _page("Not Found", "<div class='err'><b>404</b> — Unknown route.</div>"))


def main() -> None:
    SOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    if SOCK_PATH.exists():
        SOCK_PATH.unlink()

    httpd = UnixHTTPServer(str(SOCK_PATH), GitHandler)
    os.chmod(SOCK_PATH, 0o660)

    def _shutdown(_signum, _frame):
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    sys.stderr.write(f"[agora-git] Listening on {SOCK_PATH} (dir={GIT_ROOT})\n")
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()
        if SOCK_PATH.exists():
            SOCK_PATH.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
