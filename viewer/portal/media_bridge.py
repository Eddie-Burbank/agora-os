import base64
import re
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

from portal.config import AUDIO_EXTS, IMAGE_EXTS, PDF_EXTS, STREAM_CHUNK_SIZE, VIDEO_EXTS
from portal.ipc import send_daemon_cmd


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


class AgoraMediaHandler(BaseHTTPRequestHandler):
    """Loopback-only HTTP 206 Partial Content bridge over /run/agora/daemon.sock."""

    def log_message(self, format, *args):
        pass  # Keep stdout clean

    def _parse_params(self):
        parsed = urlparse(self.path)
        if parsed.path != "/media":
            return None, None
        qs = parse_qs(parsed.query)
        rel_path = qs.get("path", [""])[0]
        ticket = qs.get("ticket", [""])[0] or None
        return rel_path, ticket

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
        return reported_mime or "application/octet-stream"

    def do_HEAD(self):
        rel_path, ticket = self._parse_params()
        if not rel_path:
            self.send_error(404)
            return
        info = self._stat_file(rel_path, ticket)
        if not info.get("ok"):
            self.send_error(404, info.get("error", "Not found"))
            return
        mime_type = self._effective_mime(rel_path, info.get("mime", ""))
        self.send_response(200)
        self.send_header("Content-Type", mime_type)
        self.send_header("Content-Length", str(info["size"]))
        self.send_header("Accept-Ranges", "bytes")
        if is_pdf(rel_path):
            self.send_header("Content-Disposition", f'inline; filename="{_safe_inline_filename(rel_path)}"')
        self.end_headers()

    def do_GET(self):
        rel_path, ticket = self._parse_params()
        if not rel_path:
            self.send_error(404)
            return

        info = self._stat_file(rel_path, ticket)
        if not info.get("ok"):
            self.send_error(404, info.get("error", "Not found"))
            return

        total_size = int(info["size"])
        mime_type = self._effective_mime(rel_path, info.get("mime", ""))
        range_header = self.headers.get("Range")

        start = 0
        end = total_size - 1
        status = 200

        if range_header and total_size > 0:
            match = re.match(r"bytes=(\d*)-(\d*)", range_header.strip())
            if match:
                s_str, e_str = match.groups()
                if s_str == "" and e_str != "":
                    # Suffix byte range (used by PDF readers fetching EOF xref/trailer)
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
            pass  # Normal when scrubbing/seeking closes the previous HTTP stream


class MediaBridge:
    """Owns the loopback HTTP 206 server lifecycle on an ephemeral port."""

    def __init__(self):
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), AgoraMediaHandler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._server.shutdown()
        self._server.server_close()