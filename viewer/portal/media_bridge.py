import base64
import json
import mimetypes
import re
import secrets
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qs, quote, unquote, urlencode, urlparse

from portal.config import AUDIO_EXTS, IMAGE_EXTS, PDF_EXTS, STREAM_CHUNK_SIZE, VIDEO_EXTS
from portal.ipc import send_daemon_cmd

MAX_API_BODY_BYTES = 384 * 1024
HIDDEN_SITE_FILES = {".agora-site.json", ".agora-meta.json"}

_SITE_LOCK = threading.Lock()
_SITE_SESSIONS: dict[str, dict] = {}
_SITE_KEYS: dict[tuple[str, str], str] = {}
_HEAD_TAG_RE = re.compile(r"(<head\b[^>]*>)", re.IGNORECASE)

_SITE_BRIDGE_JS = r"""(function () {
  const TOKEN = __TOKEN_JSON__;
  const SITE_ID = __SITE_ID_JSON__;
  const IS_LOCAL = __IS_LOCAL_JSON__;
  const BASE = '/api/site/' + encodeURIComponent(TOKEN);

  async function apiGet(path) {
    const res = await fetch(BASE + path, { cache: 'no-store' });
    return await res.json();
  }

  async function apiPost(path, body) {
    const res = await fetch(BASE + path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      cache: 'no-store',
      body: JSON.stringify(body || {}),
    });
    return await res.json();
  }

  function escapeHtml(val) {
    return String(val == null ? '' : val)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function formatTime(unixSec) {
    const n = Number(unixSec || 0);
    if (!n) return '';
    try {
      return new Date(n * 1000).toLocaleString();
    } catch (_e) {
      return String(n);
    }
  }

  function compressImage(file, opts) {
    const o = opts || {};
    const maxDim = Number(o.maxDim || 900);
    const maxChars = Number(o.maxChars || 195000);
    return new Promise((resolve, reject) => {
      if (!file || !file.type || !file.type.startsWith('image/')) {
        return reject(new Error('Please select a valid image file.'));
      }
      const objUrl = URL.createObjectURL(file);
      const img = new Image();
      img.onload = () => {
        try {
          let w = img.naturalWidth || img.width || 1;
          let h = img.naturalHeight || img.height || 1;
          const scale = Math.min(1, maxDim / Math.max(w, h));
          w = Math.max(1, Math.round(w * scale));
          h = Math.max(1, Math.round(h * scale));

          const canvas = document.createElement('canvas');
          const ctx = canvas.getContext('2d');
          const encodePass = (cw, ch) => {
            canvas.width = cw;
            canvas.height = ch;
            ctx.fillStyle = '#121212';
            ctx.fillRect(0, 0, cw, ch);
            ctx.drawImage(img, 0, 0, cw, ch);
            for (const q of [0.82, 0.72, 0.60, 0.48, 0.36]) {
              let out = canvas.toDataURL('image/webp', q);
              if (!out.startsWith('data:image/webp')) {
                out = canvas.toDataURL('image/jpeg', q);
              }
              if (out.length <= maxChars) return out;
            }
            return null;
          };

          let dataUrl = encodePass(w, h);
          if (!dataUrl) {
            dataUrl = encodePass(Math.max(1, Math.round(w * 0.7)), Math.max(1, Math.round(h * 0.7)));
          }
          if (!dataUrl) {
            return reject(new Error('Image is still too large after compression. Try a smaller photo.'));
          }
          resolve(dataUrl);
        } catch (err) {
          reject(err);
        } finally {
          URL.revokeObjectURL(objUrl);
        }
      };
      img.onerror = () => {
        URL.revokeObjectURL(objUrl);
        reject(new Error('Could not decode image file.'));
      };
      img.src = objUrl;
    });
  }

  window.agora = Object.freeze({
    siteId: SITE_ID,
    isLocal: IS_LOCAL,
    me: () => apiGet('/me'),
    info: () => apiGet('/info'),
    query: (collection, opts) => apiPost('/query', Object.assign({ collection }, opts || {})),
    submit: (collection, data) => apiPost('/submit', { collection, data: data || {} }),
    delete: (collection, recordId) => apiPost('/delete', { collection, record_id: recordId }),
    moderate: (collection, recordId, action, opts) =>
      apiPost('/moderate', Object.assign({ collection, record_id: recordId, action }, opts || {})),
    flag: (collection, recordId, reason) =>
      apiPost('/flag', { collection, record_id: recordId, reason: reason || '' }),
    policy: (patch) => apiPost('/policy', { patch: patch || {} }),
    flags: (collection, status) =>
      apiPost('/flags', { collection: collection || '', status: status || 'open' }),
    modLog: (limit) => apiPost('/mod_log', { limit: limit || 100 }),
    blockAuthor: (endpointId, scope, reason, siteAction) =>
      apiPost('/block_author', {
        endpoint_id: endpointId,
        scope: scope || 'comms',
        reason: reason || '',
        site_action: siteAction || 'hide_author',
      }),
    compressImage,
    escapeHtml,
    formatTime,
  });
})();
"""


def register_site_session(site_root: str, ticket: str | None = None) -> str:
    """Bind a random capability token strictly to (site_root, ticket_or_local)."""
    norm = "/".join(
        p for p in PurePosixPath(str(site_root or "").replace("\\", "/")).parts
        if p not in ("", ".", "..", "/")
    )
    t_key = (ticket or "").strip()
    key = (norm, t_key)
    with _SITE_LOCK:
        existing = _SITE_KEYS.get(key)
        if existing and existing in _SITE_SESSIONS:
            return existing
        token = secrets.token_hex(16)
        _SITE_SESSIONS[token] = {"site_root": norm, "ticket": t_key or None}
        _SITE_KEYS[key] = token
        # Cap memory at 64 active site sessions
        while len(_SITE_SESSIONS) > 64:
            oldest_tok = next(iter(_SITE_SESSIONS))
            removed = _SITE_SESSIONS.pop(oldest_tok, None)
            if removed:
                _SITE_KEYS.pop((removed["site_root"], removed["ticket"] or ""), None)
        return token


def _get_site_session(token: str) -> dict | None:
    with _SITE_LOCK:
        sess = _SITE_SESSIONS.get(token)
        return dict(sess) if sess else None


def build_site_url(port: int, token: str, page_rel: str = "index.html") -> str:
    clean = str(page_rel or "index.html").lstrip("/")
    return f"http://127.0.0.1:{port}/site/{token}/{quote(clean, safe='/')}"


def is_media(path: str) -> bool:
    low = path.lower()
    return low.endswith(AUDIO_EXTS) or low.endswith(VIDEO_EXTS) or low.endswith(IMAGE_EXTS)


def is_pdf(path: str) -> bool:
    return path.lower().endswith(PDF_EXTS)


def is_playable_av(path: str) -> bool:
    low = path.lower()
    return low.endswith(AUDIO_EXTS) or low.endswith(VIDEO_EXTS)


def detect_external_player() -> tuple[str | None, str | None]:
    for cmd, name in (("celluloid", "Celluloid"), ("mpv", "mpv")):
        found = shutil.which(cmd)
        if found:
            return found, name
    return None, None


def build_media_url(port: int, path: str, ticket: str | None = None) -> str:
    params = {"path": path}
    if ticket:
        params["ticket"] = ticket
    return f"http://127.0.0.1:{port}/media?{urlencode(params)}"


def launch_external_player(exe: str, name: str, url: str, rel_path: str) -> None:
    title = Path(rel_path).name
    if name == "Celluloid":
        cmd = [exe, "--new-window", f"--mpv-force-media-title={title}", url]
    else:
        cmd = [exe, f"--force-media-title={title}", url]

    subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def _safe_inline_filename(rel_path: str) -> str:
    return re.sub(r"[^A-Za-z0-9._ -]", "_", Path(rel_path).name) or "file"


def _resolve_site_asset_path(site_root: str, raw_subpath: str) -> str | None:
    decoded = unquote(raw_subpath or "").replace("\\", "/").lstrip("/")
    if not decoded or decoded.endswith("/"):
        decoded = (decoded + "index.html").lstrip("/")
    if "\x00" in decoded:
        return None
    parts = [p for p in PurePosixPath(decoded).parts if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    if parts[-1] in HIDDEN_SITE_FILES or any(p.startswith(".") for p in parts):
        return None
    return f"{site_root}/{'/'.join(parts)}"


def _inject_bridge_script(html_text: str, token: str) -> str:
    tag = f'<script src="/_agora/bridge.js?token={token}"></script>'
    if _HEAD_TAG_RE.search(html_text):
        return _HEAD_TAG_RE.sub(lambda m: m.group(1) + "\n" + tag, html_text, count=1)
    return tag + "\n" + html_text


class AgoraMediaHandler(BaseHTTPRequestHandler):
    """Loopback-only HTTP 206 media + [SITE] static & window.agora API bridge over daemon.sock."""

    def log_message(self, format, *args):
        pass  # Keep stdout clean

    def _is_host_session(self, ticket: str | None) -> bool:
        if not ticket:
            return True
        st = send_daemon_cmd({"cmd": "status"})
        return bool(st.get("ok") and st.get("ticket") == ticket)

    def _send_json(self, payload: dict, status: int = 200):
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _parse_media_params(self):
        parsed = urlparse(self.path)
        if parsed.path != "/media":
            return None, None
        qs = parse_qs(parsed.query)
        rel_path = qs.get("path", [""])[0]
        ticket = qs.get("ticket", [""])[0] or None
        return rel_path, ticket

    def _parse_site_route(self):
        parsed = urlparse(self.path)
        parts = parsed.path.split("/", 3)
        # /site/<token> or /site/<token>/<subpath>
        if len(parts) >= 3 and parts[1] == "site" and parts[2]:
            sub = parts[3] if len(parts) > 3 else ""
            return parts[2], sub
        return None, None

    def _parse_api_route(self):
        parsed = urlparse(self.path)
        parts = parsed.path.split("/")
        # /api/site/<token>/<action>
        if len(parts) == 5 and parts[1] == "api" and parts[2] == "site" and parts[3] and parts[4]:
            return parts[3], parts[4]
        return None, None

    def _stat_file(self, rel_path: str, ticket: str | None):
        if ticket:
            return send_daemon_cmd({"cmd": "peer_stat", "ticket": ticket, "path": rel_path})
        return send_daemon_cmd({"cmd": "stat", "path": rel_path})

    def _fetch_range(self, rel_path: str, ticket: str | None, offset: int, length: int):
        if ticket:
            return send_daemon_cmd({
                "cmd": "peer_get_range",
                "ticket": ticket,
                "path": rel_path,
                "offset": offset,
                "length": length,
            })
        return send_daemon_cmd({
            "cmd": "get_range",
            "path": rel_path,
            "offset": offset,
            "length": length,
        })

    def _effective_mime(self, rel_path: str, reported_mime: str) -> str:
        if is_pdf(rel_path):
            return "application/pdf"
        if reported_mime and reported_mime != "application/octet-stream":
            return reported_mime
        guessed, _ = mimetypes.guess_type(rel_path)
        return guessed or reported_mime or "application/octet-stream"

    def _serve_stream(self, rel_path: str, ticket: str | None, head_only: bool = False):
        info = self._stat_file(rel_path, ticket)
        if not info.get("ok"):
            self.send_error(404, info.get("error", "Not found"))
            return

        total_size = int(info["size"])
        mime_type = self._effective_mime(rel_path, info.get("mime", ""))
        if head_only:
            self.send_response(200)
            self.send_header("Content-Type", mime_type)
            self.send_header("Content-Length", str(total_size))
            self.send_header("Accept-Ranges", "bytes")
            if is_pdf(rel_path):
                self.send_header("Content-Disposition", f'inline; filename="{_safe_inline_filename(rel_path)}"')
            self.end_headers()
            return

        range_header = self.headers.get("Range")
        start = 0
        end = total_size - 1
        status = 200

        if range_header and total_size > 0:
            match = re.match(r"bytes=(\d*)-(\d*)", range_header.strip())
            if match:
                s_str, e_str = match.groups()
                if s_str == "" and e_str != "":
                    suffix_len = int(e_str)
                    if suffix_len <= 0:
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{total_size}")
                        self.end_headers()
                        return
                    start = max(0, total_size - suffix_len)
                    end = total_size - 1
                else:
                    if s_str:
                        start = int(s_str)
                    if e_str:
                        end = int(e_str)
                if start >= total_size or start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{total_size}")
                    self.end_headers()
                    return
                end = min(end, total_size - 1)
                status = 206

        content_length = max(0, end - start + 1) if total_size > 0 else 0
        self.send_response(status)
        self.send_header("Content-Type", mime_type)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(content_length))
        self.send_header("Cache-Control", "no-store")
        if is_pdf(rel_path):
            self.send_header("Content-Disposition", f'inline; filename="{_safe_inline_filename(rel_path)}"')
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{total_size}")
        self.end_headers()

        pos = start
        remaining = content_length
        try:
            while remaining > 0:
                to_read = min(STREAM_CHUNK_SIZE, remaining)
                res = self._fetch_range(rel_path, ticket, pos, to_read)
                if not res.get("ok"):
                    break
                chunk = base64.b64decode(res["data_b64"])
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
                pos += len(chunk)
                remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _serve_site_file(self, token: str, subpath: str, head_only: bool = False):
        sess = _get_site_session(token)
        if not sess:
            self.send_error(404, "Unknown site session")
            return
        full_path = _resolve_site_asset_path(sess["site_root"], subpath)
        if not full_path:
            self.send_error(403, "Invalid site asset path")
            return
        ticket = sess["ticket"]

        if full_path.lower().endswith((".html", ".htm")):
            cmd = {"cmd": "peer_get", "ticket": ticket, "path": full_path} if ticket else {"cmd": "get", "path": full_path}
            res = send_daemon_cmd(cmd)
            if not res.get("ok"):
                self.send_error(404, res.get("error", "Page not found"))
                return
            injected = _inject_bridge_script(str(res.get("content", "")), token).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(injected)))
            self.send_header("Cache-Control", "no-store")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self' data: blob:; script-src 'self' 'unsafe-inline'; "
                "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                "media-src 'self' data: blob:; connect-src 'self'; object-src 'none'; base-uri 'self';",
            )
            self.end_headers()
            if not head_only:
                self.wfile.write(injected)
            return

        self._serve_stream(full_path, ticket, head_only=head_only)

    def _serve_bridge_js(self):
        qs = parse_qs(urlparse(self.path).query)
        token = qs.get("token", [""])[0]
        sess = _get_site_session(token)
        if not sess:
            self.send_error(404, "Unknown site session")
            return
        body = (
            _SITE_BRIDGE_JS
            .replace("__TOKEN_JSON__", json.dumps(token))
            .replace("__SITE_ID_JSON__", json.dumps(sess["site_root"]))
            .replace("__IS_LOCAL_JSON__", "true" if not sess["ticket"] else "false")
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/javascript; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_HEAD(self):
        rel_path, ticket = self._parse_media_params()
        if rel_path:
            self._serve_stream(rel_path, ticket, head_only=True)
            return
        token, subpath = self._parse_site_route()
        if token:
            self._serve_site_file(token, subpath, head_only=True)
            return
        self.send_error(404)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/_agora/bridge.js":
            self._serve_bridge_js()
            return

        token, action = self._parse_api_route()
        if token and action:
            sess = _get_site_session(token)
            if not sess:
                self._send_json({"ok": False, "error": "Invalid site token"}, status=403)
                return
            if action == "me":
                st = send_daemon_cmd({"cmd": "status"})
                if not st.get("ok"):
                    self._send_json(st, status=502)
                    return
                self._send_json({
                    "ok": True,
                    "endpoint_id": st.get("endpoint_id", ""),
                    "username": st.get("username", "citizen"),
                    "mail_address": st.get("mail_address", ""),
                    "is_local": not bool(sess["ticket"]),
                })
                return
            if action == "info":
                if sess["ticket"]:
                    res = send_daemon_cmd({"cmd": "peer_site_info", "ticket": sess["ticket"], "site": sess["site_root"]})
                else:
                    res = send_daemon_cmd({"cmd": "site_info", "site": sess["site_root"]})
                self._send_json(res, status=200 if res.get("ok") else 400)
                return
            self._send_json({"ok": False, "error": f"Unknown GET site API action: {action}"}, status=404)
            return

        token, subpath = self._parse_site_route()
        if token:
            if not subpath and not parsed.path.endswith("/"):
                self.send_response(302)
                self.send_header("Location", f"/site/{token}/index.html")
                self.end_headers()
                return
            self._serve_site_file(token, subpath, head_only=False)
            return

        rel_path, ticket = self._parse_media_params()
        if rel_path:
            self._serve_stream(rel_path, ticket, head_only=False)
            return

        self.send_error(404)

    def do_POST(self):
        token, action = self._parse_api_route()
        if not token or not action:
            self._send_json({"ok": False, "error": "Unknown endpoint"}, status=404)
            return
        sess = _get_site_session(token)
        if not sess:
            self._send_json({"ok": False, "error": "Invalid site token"}, status=403)
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length < 0 or length > MAX_API_BODY_BYTES:
            self._send_json({"ok": False, "error": "Request body too large"}, status=413)
            return
        raw_body = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(raw_body.decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError("JSON body must be an object")
        except Exception as e:
            self._send_json({"ok": False, "error": f"Invalid JSON: {e}"}, status=400)
            return

        site_root = sess["site_root"]
        ticket = sess["ticket"]

        if action == "query":
            req = {
                "cmd": "peer_site_query" if ticket else "site_query",
                "site": site_root,
                "collection": str(body.get("collection", "")),
                "parent_id": str(body.get("parent_id", "")),
                "record_id": str(body.get("record_id", "")),
                "filters": body.get("filters"),
                "status": str(body.get("status", "")),
                "flagged_only": bool(body.get("flagged_only", False)),
                "order": str(body.get("order", "")),
                "limit": int(body.get("limit", 100)),
                "offset": int(body.get("offset", 0)),
            }
            if ticket:
                req["ticket"] = ticket
            res = send_daemon_cmd(req)
            self._send_json(res, status=200 if res.get("ok") else 400)
            return

        if action == "submit":
            req = {
                "cmd": "peer_site_submit" if ticket else "site_submit",
                "site": site_root,
                "collection": str(body.get("collection", "")),
                "data": body.get("data", {}),
            }
            if ticket:
                req["ticket"] = ticket
            res = send_daemon_cmd(req)
            self._send_json(res, status=200 if res.get("ok") else 400)
            return

        if action == "delete":
            req = {
                "cmd": "peer_site_delete" if ticket else "site_delete",
                "site": site_root,
                "collection": str(body.get("collection", "")),
                "record_id": str(body.get("record_id", "")),
            }
            if ticket:
                req["ticket"] = ticket
            res = send_daemon_cmd(req)
            self._send_json(res, status=200 if res.get("ok") else 400)
            return

        if action == "flag":
            req = {
                "cmd": "peer_site_flag" if ticket else "site_flag",
                "site": site_root,
                "collection": str(body.get("collection", "")),
                "record_id": str(body.get("record_id", "")),
                "reason": str(body.get("reason", "")),
            }
            if ticket:
                req["ticket"] = ticket
            res = send_daemon_cmd(req)
            self._send_json(res, status=200 if res.get("ok") else 400)
            return

        if action in ("moderate", "policy", "flags", "mod_log", "block_author"):
            if not self._is_host_session(ticket):
                self._send_json({"ok": False, "error": "Moderation is host-only"}, status=403)
                return
            if action == "moderate":
                res = send_daemon_cmd({
                    "cmd": "site_moderate",
                    "site": site_root,
                    "collection": str(body.get("collection", "")),
                    "record_id": str(body.get("record_id", "")),
                    "action": str(body.get("action", "")),
                    "host_note": str(body.get("host_note", "")),
                    "data_patch": body.get("data_patch"),
                })
            elif action == "policy":
                res = send_daemon_cmd({
                    "cmd": "site_policy",
                    "site": site_root,
                    "patch": body.get("patch", {}),
                })
            elif action == "flags":
                res = send_daemon_cmd({
                    "cmd": "site_flags",
                    "site": site_root,
                    "collection": str(body.get("collection", "")),
                    "status": str(body.get("status", "open")),
                })
            elif action == "mod_log":
                res = send_daemon_cmd({
                    "cmd": "site_mod_log",
                    "site": site_root,
                    "limit": int(body.get("limit", 100)),
                })
            else:
                res = send_daemon_cmd({
                    "cmd": "site_block_author",
                    "site": site_root,
                    "endpoint_id": str(body.get("endpoint_id", "")),
                    "scope": str(body.get("scope", "comms")),
                    "reason": str(body.get("reason", "")),
                    "site_action": str(body.get("site_action", "hide_author")),
                })
            self._send_json(res, status=200 if res.get("ok") else 400)
            return

        self._send_json({"ok": False, "error": f"Unknown POST site API action: {action}"}, status=404)


class MediaBridge:
    """Owns the loopback HTTP 206 & [SITE] server lifecycle on an ephemeral port."""

    def __init__(self):
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), AgoraMediaHandler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._server.shutdown()
        self._server.server_close()
