import base64
import datetime
import json
import socket
from pathlib import Path, PurePosixPath

from PyQt6.QtCore import QThread, pyqtSignal

from portal.config import SOCKET_PATH, STREAM_CHUNK_SIZE


def safe_int(val) -> int:
    try:
        return int(val)
    except Exception:
        return 0


def fmt_ts(ts) -> str:
    try:
        return datetime.datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(ts)


def send_daemon_cmd(payload: dict, timeout: float = 30.0) -> dict:
    """Send a single JSON command to agora_daemon over /run/agora/daemon.sock."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect(SOCKET_PATH)
            s.sendall((json.dumps(payload) + "\n").encode("utf-8"))
            data = b""
            while not data.endswith(b"\n"):
                chunk = s.recv(65536)
                if not chunk:
                    break
                data += chunk
        return json.loads(data.decode("utf-8"))
    except Exception as e:
        return {"ok": False, "error": str(e)}


class DaemonWorker(QThread):
    """Run socket/QUIC requests off the GUI thread so the window never freezes."""
    finished = pyqtSignal(dict)

    def __init__(self, payload: dict):
        super().__init__()
        self.payload = payload

    def run(self):
        self.finished.emit(send_daemon_cmd(self.payload))


def run_daemon_async(workers: list, payload: dict, callback) -> DaemonWorker:
    """Spawn a DaemonWorker and keep a reference alive until it exits."""
    worker = DaemonWorker(payload)
    worker.finished.connect(callback)

    def _cleanup(_resp):
        if worker in workers:
            workers.remove(worker)
        worker.wait(500)

    worker.finished.connect(_cleanup)
    workers.append(worker)
    worker.start()
    return worker


class DownloadWorker(QThread):
    """Streams a local or remote file directly to ~/Downloads in 512 KB chunks."""
    finished = pyqtSignal(dict)

    def __init__(self, rel_path: str, ticket: str | None, dest_dir: Path):
        super().__init__()
        self.rel_path = rel_path
        self.ticket = ticket
        self.dest_dir = dest_dir

    def run(self):
        try:
            stat_cmd = (
                {"cmd": "peer_stat", "ticket": self.ticket, "path": self.rel_path}
                if self.ticket
                else {"cmd": "stat", "path": self.rel_path}
            )
            info = send_daemon_cmd(stat_cmd)
            if not info.get("ok"):
                self.finished.emit({"ok": False, "error": info.get("error", "Stat failed")})
                return

            total_size = int(info["size"])
            self.dest_dir.mkdir(parents=True, exist_ok=True)
            dest_path = self.dest_dir / Path(self.rel_path).name

            pos = 0
            with dest_path.open("wb") as f:
                while pos < total_size:
                    to_read = min(STREAM_CHUNK_SIZE, total_size - pos)
                    range_cmd = (
                        {
                            "cmd": "peer_get_range",
                            "ticket": self.ticket,
                            "path": self.rel_path,
                            "offset": pos,
                            "length": to_read,
                        }
                        if self.ticket
                        else {
                            "cmd": "get_range",
                            "path": self.rel_path,
                            "offset": pos,
                            "length": to_read,
                        }
                    )
                    res = send_daemon_cmd(range_cmd)
                    if not res.get("ok"):
                        self.finished.emit({"ok": False, "error": res.get("error", "Range read failed")})
                        return
                    chunk = base64.b64decode(res["data_b64"])
                    if not chunk:
                        break
                    f.write(chunk)
                    pos += len(chunk)

            self.finished.emit({"ok": True, "dest": str(dest_path), "bytes": pos})
        except Exception as e:
            self.finished.emit({"ok": False, "error": str(e)})


class MetaWorker(QThread):
    """Resolves per-file / per-folder .agora-meta.json flags (local or peer)."""
    finished = pyqtSignal(int, dict)

    def __init__(self, seq: int, rel_path: str, ticket: str | None):
        super().__init__()
        self.seq = seq
        self.rel_path = rel_path
        self.ticket = ticket

    def run(self):
        downloadable = True
        p = PurePosixPath(self.rel_path.lstrip("/"))
        filename = p.name

        dirs: list[PurePosixPath] = []
        cur = p.parent
        while True:
            dirs.append(cur)
            if str(cur) == ".":
                break
            cur = cur.parent

        for idx, d in enumerate(dirs):
            meta_path = ".agora-meta.json" if str(d) == "." else f"{d.as_posix()}/.agora-meta.json"
            cmd = (
                {"cmd": "peer_get", "ticket": self.ticket, "path": meta_path}
                if self.ticket
                else {"cmd": "get", "path": meta_path}
            )
            resp = send_daemon_cmd(cmd, timeout=5.0)
            if not resp.get("ok"):
                err = str(resp.get("error", "")).lower()
                if self.ticket and ("timed out" in err or "connection" in err):
                    break
                continue

            try:
                data = json.loads(resp["content"])
            except (TypeError, ValueError):
                continue
            if not isinstance(data, dict):
                continue

            if idx == 0:
                files_map = data.get("files")
                if isinstance(files_map, dict) and filename in files_map:
                    entry = files_map[filename]
                    if isinstance(entry, dict) and isinstance(entry.get("downloadable"), bool):
                        downloadable = entry["downloadable"]
                        break

            if isinstance(data.get("downloadable"), bool):
                downloadable = data["downloadable"]
                break

        self.finished.emit(self.seq, {"downloadable": downloadable})