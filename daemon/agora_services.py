"""Agora OS Service Publisher — raw QUIC stream tunneling to air-gapped Unix sockets."""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import pwd
import re
import socket
import stat
import struct
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable

try:
    import iroh
except ImportError:
    iroh = None  # type: ignore[assignment]

SVC_ALPN = b"agora/svc/1"
SERVICES_SOCK_DIR = Path("/run/agora-services")
SERVICES_DB_DIR = Path("/var/lib/agora/services")
SERVICES_DB_PATH = SERVICES_DB_DIR / "services.json"
ONIONS_MAP_PATH = SERVICES_DB_DIR / "onions.json"
SVC_BRIDGE_SOCK = "/run/agora/svc-bridge.sock"

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
MAX_HANDSHAKE_BYTES = 2048
CHUNK_SIZE = 65536
IDLE_TIMEOUT = 300.0

# Built-in Python services run under isolated system users inside dedicated
# 2750 <user>:agora-svc subdirectories to block socket squatting and sibling access.
BUILTIN_SERVICE_USERS: dict[str, str] = {
    "paste": "agora-svc-paste",
    "drop": "agora-svc-drop",
    "board": "agora-svc-board",
    "card": "agora-svc-card",
    "blog": "agora-svc-blog",
    "gallery": "agora-svc-gallery",
    "wiki": "agora-svc-wiki",
    "poll": "agora-svc-poll",
    "git": "agora-svc-git",
    "links": "agora-svc-links",
}


def validate_slug(slug: str) -> str:
    clean = (slug or "").strip().lower()
    if not SLUG_RE.match(clean):
        raise ValueError(
            "Invalid slug: use 1-48 lowercase letters, digits, or hyphens (must start with alphanumeric)."
        )
    return clean


def expected_socket_path(slug: str) -> Path:
    clean = validate_slug(slug)
    if clean in BUILTIN_SERVICE_USERS:
        return SERVICES_SOCK_DIR / clean / f"{clean}.sock"
    return SERVICES_SOCK_DIR / f"{clean}.sock"


def expected_owner_uid(slug: str, entry: dict | None = None) -> int | None:
    clean = validate_slug(slug)
    username = BUILTIN_SERVICE_USERS.get(clean)
    if username is None and isinstance(entry, dict):
        raw_user = entry.get("owner_user")
        if isinstance(raw_user, str) and raw_user.strip():
            username = raw_user.strip()
    if not username:
        return None
    try:
        return pwd.getpwnam(username).pw_uid
    except KeyError as exc:
        raise PermissionError(f"Required system user '{username}' is missing for service '{clean}'") from exc


def _check_service_subdir(subdir: Path, owner_uid: int | None) -> None:
    st_dir = os.lstat(subdir)
    if stat.S_ISLNK(st_dir.st_mode) or not stat.S_ISDIR(st_dir.st_mode):
        raise ValueError(f"Service socket directory is invalid or symlink: {subdir}")
    if st_dir.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise PermissionError(f"Service socket directory is group/world writable: {subdir}")
    if owner_uid is not None and st_dir.st_uid != owner_uid:
        raise PermissionError(f"Service socket directory owner mismatch for {subdir}")


def resolve_service_socket(slug: str, raw_sock: str | None = None, *, entry: dict | None = None) -> Path:
    """Validate socket path, anti-symlink rules, and (for built-ins) subdir ownership."""
    clean_slug = validate_slug(slug)
    sub_sock = SERVICES_SOCK_DIR / clean_slug / f"{clean_slug}.sock"
    flat_sock = SERVICES_SOCK_DIR / f"{clean_slug}.sock"
    owner_uid = expected_owner_uid(clean_slug, entry)

    if clean_slug in BUILTIN_SERVICE_USERS:
        candidate = Path(raw_sock) if raw_sock else sub_sock
        if candidate != sub_sock:
            raise ValueError(f"Built-in service '{clean_slug}' socket path must be {sub_sock}")
        _check_service_subdir(sub_sock.parent, owner_uid)
    else:
        candidate = Path(raw_sock) if raw_sock else flat_sock
        if candidate not in (flat_sock, sub_sock):
            raise ValueError(f"Socket path must be {flat_sock} (or {sub_sock})")
        if candidate == sub_sock:
            _check_service_subdir(sub_sock.parent, owner_uid)

    if candidate.is_symlink():
        raise ValueError("Symlinks are not permitted in /run/agora-services")
    try:
        st_sock = os.lstat(candidate)
        if not stat.S_ISSOCK(st_sock.st_mode):
            raise ValueError(f"Path is not a Unix socket: {candidate}")
        if owner_uid is not None and st_sock.st_uid != owner_uid:
            raise PermissionError(f"Socket owner UID mismatch for '{clean_slug}'")
    except FileNotFoundError:
        pass
    return candidate


def _verify_peer_uid(writer: asyncio.StreamWriter, expected_uid: int | None) -> None:
    if expected_uid is None:
        return
    sock = writer.get_extra_info("socket")
    if sock is None:
        raise PermissionError("Cannot inspect Unix socket peer credentials")
    creds = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3I"))
    _pid, peer_uid, _gid = struct.unpack("3I", creds)
    if peer_uid != expected_uid:
        raise PermissionError(f"Socket peer UID mismatch (got {peer_uid}, expected {expected_uid})")


def _extract_addr_id(addr, fallback: str = "") -> str:
    val = getattr(addr, "id", None)
    if callable(val):
        val = val()
    return str(val) if val else fallback


def is_socket_live(path: Path) -> bool:
    try:
        st = os.lstat(path)
        return stat.S_ISSOCK(st.st_mode)
    except OSError:
        return False


def init_storage() -> None:
    SERVICES_DB_DIR.mkdir(parents=True, exist_ok=True)
    if not SERVICES_DB_PATH.exists():
        save_registry({})


def load_registry() -> dict[str, dict]:
    try:
        raw = json.loads(SERVICES_DB_PATH.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("services"), dict):
            return raw["services"]
    except FileNotFoundError:
        return {}
    except Exception as e:
        print(f"[agora-services] Failed to read {SERVICES_DB_PATH}: {e!r}", file=sys.stderr, flush=True)
    return {}


def save_registry(services: dict[str, dict]) -> None:
    SERVICES_DB_DIR.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"version": 1, "services": services}, indent=2, sort_keys=True) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".services.", suffix=".tmp", dir=str(SERVICES_DB_DIR))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp_name, 0o660)
        os.replace(tmp_name, SERVICES_DB_PATH)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load_onions_map() -> dict[str, str]:
    try:
        raw = json.loads(ONIONS_MAP_PATH.read_text(encoding="utf-8"))
        onions = raw.get("onions") if isinstance(raw, dict) else None
        if isinstance(onions, dict):
            out: dict[str, str] = {}
            for k, v in onions.items():
                if isinstance(k, str) and SLUG_RE.match(k) and isinstance(v, str) and v.endswith(".onion"):
                    out[k] = v.strip()
            return out
    except FileNotFoundError:
        return {}
    except Exception as e:
        print(f"[agora-services] Failed to read {ONIONS_MAP_PATH}: {e!r}", file=sys.stderr, flush=True)
    return {}


def is_quic_service_allowed(slug: str) -> bool:
    clean = validate_slug(slug)
    entry = load_registry().get(clean)
    if not isinstance(entry, dict):
        return False
    if not bool(entry.get("enabled", True)):
        return False
    return bool(entry.get("quic_enabled", True))


def list_services(*, public_only: bool = False) -> list[dict]:
    reg = load_registry()
    onions = load_onions_map()
    items: list[dict] = []
    for slug, entry in sorted(reg.items()):
        if not SLUG_RE.match(slug):
            continue
        enabled = bool(entry.get("enabled", True))
        quic_enabled = bool(entry.get("quic_enabled", True))
        onion_enabled = bool(entry.get("onion_enabled", False))
        if public_only and (not enabled or not quic_enabled):
            continue
        sock_path = expected_socket_path(slug)
        onion_addr = onions.get(slug, "") if onion_enabled else ""
        item = {
            "slug": slug,
            "title": str(entry.get("title") or slug),
            "description": str(entry.get("description") or ""),
            "enabled": enabled,
            "quic_enabled": quic_enabled,
            "onion_enabled": onion_enabled,
            "onion_address": onion_addr,
            "live": is_socket_live(sock_path),
        }
        if not public_only:
            item["socket"] = str(sock_path)
            item["created_at"] = entry.get("created_at")
        items.append(item)
    return items


async def get_connection_alpn(conn) -> bytes:
    try:
        attr = getattr(conn, "alpn", None)
        val = attr() if callable(attr) else attr
        if inspect.isawaitable(val):
            val = await val
        print(f"[agora-services] Inbound ALPN raw={val!r}", flush=True)
        if isinstance(val, str):
            return val.encode("utf-8")
        return bytes(val) if val else b""
    except Exception as e:
        print(f"[agora-services] get_connection_alpn error: {e!r}", file=sys.stderr, flush=True)
        return b""


async def _read_quic_line(recv, max_bytes: int = MAX_HANDSHAKE_BYTES, timeout: float = 10.0) -> tuple[bytes, bytes]:
    buf = bytearray()
    deadline = time.monotonic() + timeout
    while True:
        nl = buf.find(b"\n")
        if nl != -1:
            return bytes(buf[:nl]), bytes(buf[nl + 1 :])
        if len(buf) >= max_bytes:
            raise ValueError("Handshake line exceeded maximum length")
        rem = deadline - time.monotonic()
        if rem <= 0:
            raise asyncio.TimeoutError("Timed out reading handshake line")
        chunk = await asyncio.wait_for(recv.read(min(4096, max_bytes - len(buf))), timeout=rem)
        if not chunk:
            raise EOFError("QUIC stream closed before handshake completed")
        buf.extend(chunk)


async def _splice_unix_and_quic(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    quic_recv,
    quic_send,
    *,
    initial_from_quic: bytes = b"",
    initial_from_unix: bytes = b"",
) -> None:
    """Bidirectionally pipe raw bytes between a Unix stream and an iroh QUIC stream."""
    abort_event = asyncio.Event()

    async def unix_to_quic() -> None:
        try:
            if initial_from_unix:
                await quic_send.write_all(initial_from_unix)
            while not abort_event.is_set():
                data = await asyncio.wait_for(reader.read(CHUNK_SIZE), timeout=IDLE_TIMEOUT)
                if not data:
                    break
                await quic_send.write_all(data)
            try:
                await quic_send.finish()
            except Exception:
                pass
        except Exception:
            abort_event.set()
            raise

    async def quic_to_unix() -> None:
        try:
            if initial_from_quic:
                writer.write(initial_from_quic)
                await writer.drain()
            while not abort_event.is_set():
                chunk = await asyncio.wait_for(quic_recv.read(CHUNK_SIZE), timeout=IDLE_TIMEOUT)
                if not chunk:
                    break
                writer.write(chunk)
                await writer.drain()
            if writer.can_write_eof():
                try:
                    writer.write_eof()
                except Exception:
                    pass
        except Exception:
            abort_event.set()
            raise

    t1 = asyncio.create_task(unix_to_quic())
    t2 = asyncio.create_task(quic_to_unix())
    try:
        done, pending = await asyncio.wait({t1, t2}, return_when=asyncio.FIRST_EXCEPTION)
        if any(t.exception() is not None for t in done if not t.cancelled()):
            for p in pending:
                p.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
    finally:
        for t in (t1, t2):
            if not t.done():
                t.cancel()
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass


async def _handle_inbound_service_stream(
    stream,
    remote_id: str,
    sem: asyncio.Semaphore,
    is_blocked: Callable[[str], bool] | None = None,
    is_service_allowed: Callable[[str], bool] | None = None,
) -> None:
    async with sem:
        recv = stream.recv()
        send = stream.send()
        try:
            if is_blocked and remote_id and is_blocked(remote_id):
                await send.write_all(b'{"ok":false,"error":"blocked"}\n')
                await send.finish()
                return

            line, remainder = await _read_quic_line(recv)
            req = json.loads(line.decode("utf-8"))
            slug = validate_slug(str(req.get("service", "")))

            entry = load_registry().get(slug)
            if not entry or not entry.get("enabled", True):
                await send.write_all(b'{"ok":false,"error":"service_not_found"}\n')
                await send.finish()
                return
            allowed = is_service_allowed(slug) if is_service_allowed else bool(entry.get("quic_enabled", True))
            if not allowed:
                await send.write_all(b'{"ok":false,"error":"quic_disabled"}\n')
                await send.finish()
                return

            owner_uid = expected_owner_uid(slug, entry)
            sock_path = resolve_service_socket(slug, entry.get("socket"), entry=entry)
            if not is_socket_live(sock_path):
                await send.write_all(b'{"ok":false,"error":"service_offline"}\n')
                await send.finish()
                return

            reader, writer = await asyncio.wait_for(
                asyncio.open_unix_connection(str(sock_path)),
                timeout=5.0,
            )
            try:
                _verify_peer_uid(writer, owner_uid)
            except Exception:
                writer.close()
                await writer.wait_closed()
                raise
            await send.write_all(b'{"ok":true}\n')
            await _splice_unix_and_quic(reader, writer, recv, send, initial_from_quic=remainder)
        except Exception as e:
            err_text = f"{type(e).__name__}: {e}" if str(e) else repr(e)
            try:
                err_msg = json.dumps({"ok": False, "error": err_text}).encode("utf-8") + b"\n"
                await send.write_all(err_msg)
                await send.finish()
            except Exception:
                pass
            print(
                f"[agora-services] Inbound stream error ({remote_id[:8] or '?'}): {err_text}",
                file=sys.stderr,
                flush=True,
            )


async def handle_service_connection(
    conn,
    remote_id: str,
    is_blocked: Callable[[str], bool] | None = None,
    is_service_allowed: Callable[[str], bool] | None = None,
) -> None:
    sem = asyncio.Semaphore(64)
    active_tasks: set[asyncio.Task] = set()
    try:
        while True:
            try:
                stream = await asyncio.wait_for(conn.accept_bi(), timeout=180.0)
            except Exception:
                break
            task = asyncio.create_task(_handle_inbound_service_stream(stream, remote_id, sem, is_blocked, is_service_allowed))
            active_tasks.add(task)
            task.add_done_callback(active_tasks.discard)
    finally:
        if active_tasks:
            try:
                await asyncio.wait_for(asyncio.gather(*list(active_tasks), return_exceptions=True), timeout=5.0)
            except Exception:
                pass


class ServiceConnectionPool:
    """Pools authenticated iroh QUIC connections for ALPN agora/svc/1."""

    def __init__(self, idle_ttl: float = 120.0):
        self._idle_ttl = idle_ttl
        self._conns: dict[str, tuple[object, float]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def _lock_for(self, key: str) -> asyncio.Lock:
        lock = self._locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[key] = lock
        return lock

    @staticmethod
    def _is_alive(conn) -> bool:
        fn = getattr(conn, "close_reason", None)
        if callable(fn):
            try:
                return fn() is None
            except Exception:
                return False
        return True

    async def get_conn(self, endpoint: iroh.Endpoint, ticket_str: str):
        ticket = iroh.EndpointTicket.from_string(ticket_str.strip())
        addr = ticket.endpoint_addr()
        key = _extract_addr_id(addr, ticket_str.strip())

        now = time.monotonic()
        entry = self._conns.get(key)
        if entry is not None:
            conn, last_used = entry
            if (now - last_used) <= self._idle_ttl and self._is_alive(conn):
                self._conns[key] = (conn, now)
                return conn
            self._conns.pop(key, None)

        async with self._lock_for(key):
            now = time.monotonic()
            entry = self._conns.get(key)
            if entry is not None:
                conn, last_used = entry
                if (now - last_used) <= self._idle_ttl and self._is_alive(conn):
                    self._conns[key] = (conn, now)
                    return conn
                self._conns.pop(key, None)
            conn = await endpoint.connect(addr, SVC_ALPN)
            self._conns[key] = (conn, time.monotonic())
            return conn

    def drop(self, ticket_str: str) -> None:
        try:
            addr = iroh.EndpointTicket.from_string(ticket_str.strip()).endpoint_addr()
            key = _extract_addr_id(addr, ticket_str.strip())
            self._conns.pop(key, None)
        except Exception:
            pass


_SVC_POOL = ServiceConnectionPool()


async def _splice_two_unix(
    r1: asyncio.StreamReader,
    w1: asyncio.StreamWriter,
    r2: asyncio.StreamReader,
    w2: asyncio.StreamWriter,
) -> None:
    async def copy(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
        while True:
            data = await asyncio.wait_for(src.read(CHUNK_SIZE), timeout=IDLE_TIMEOUT)
            if not data:
                break
            dst.write(data)
            await dst.drain()
        if dst.can_write_eof():
            try:
                dst.write_eof()
            except Exception:
                pass

    t1 = asyncio.create_task(copy(r1, w2))
    t2 = asyncio.create_task(copy(r2, w1))
    try:
        done, pending = await asyncio.wait({t1, t2}, return_when=asyncio.FIRST_EXCEPTION)
        if any(t.exception() is not None for t in done if not t.cancelled()):
            for p in pending:
                p.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
    finally:
        for w in (w1, w2):
            w.close()
            try:
                await w.wait_closed()
            except Exception:
                pass


async def handle_bridge_client(
    endpoint: iroh.Endpoint,
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
) -> None:
    """Host-to-cage bridge on /run/agora/svc-bridge.sock."""
    try:
        raw_line = await asyncio.wait_for(reader.readline(), timeout=10.0)
        if not raw_line:
            writer.close()
            return
        req = json.loads(raw_line.decode("utf-8"))
        slug = validate_slug(str(req.get("service", "")))
        ticket = str(req.get("ticket", "")).strip()

        is_self_ticket = False
        if ticket and ticket != "local":
            try:
                t_addr = iroh.EndpointTicket.from_string(ticket).endpoint_addr()
                if _extract_addr_id(t_addr) == str(endpoint.id()):
                    is_self_ticket = True
            except Exception:
                pass

        # Direct local mode (explicit "local" or own ticket, since iroh disallows self-dial)
        if ticket == "local" or is_self_ticket:
            entry = load_registry().get(slug)
            if not entry or not entry.get("enabled", True):
                writer.write(b'{"ok":false,"error":"service_not_found"}\n')
                await writer.drain()
                writer.close()
                return
            if is_self_ticket and not is_quic_service_allowed(slug):
                writer.write(b'{"ok":false,"error":"quic_disabled"}\n')
                await writer.drain()
                writer.close()
                return
            owner_uid = expected_owner_uid(slug, entry)
            sock_path = resolve_service_socket(slug, entry.get("socket"), entry=entry)
            if not is_socket_live(sock_path):
                writer.write(b'{"ok":false,"error":"service_offline"}\n')
                await writer.drain()
                writer.close()
                return
            up_r, up_w = await asyncio.wait_for(asyncio.open_unix_connection(str(sock_path)), timeout=5.0)
            try:
                _verify_peer_uid(up_w, owner_uid)
            except Exception:
                up_w.close()
                await up_w.wait_closed()
                raise
            writer.write(b'{"ok":true}\n')
            await writer.drain()
            await _splice_two_unix(reader, writer, up_r, up_w)
            return

        if not ticket:
            raise ValueError("Missing ticket")

        # Dial remote peer over iroh QUIC ALPN agora/svc/1
        last_err: Exception | None = None
        stream = None
        for attempt in range(2):
            try:
                conn = await _SVC_POOL.get_conn(endpoint, ticket)
                stream = await conn.open_bi()
                break
            except Exception as e:
                last_err = e
                _SVC_POOL.drop(ticket)
                if attempt == 1:
                    raise last_err

        q_send = stream.send()
        q_recv = stream.recv()
        await q_send.write_all((json.dumps({"service": slug}) + "\n").encode("utf-8"))
        ack_line, remainder = await _read_quic_line(q_recv)
        ack = json.loads(ack_line.decode("utf-8"))
        if not ack.get("ok"):
            writer.write(ack_line + b"\n")
            await writer.drain()
            writer.close()
            return

        writer.write(b'{"ok":true}\n')
        await writer.drain()
        await _splice_unix_and_quic(reader, writer, q_recv, q_send, initial_from_quic=remainder)
    except Exception as e:
        err_text = f"{type(e).__name__}: {e}" if str(e) else repr(e)
        print(f"[agora-services] Bridge error: {err_text}", file=sys.stderr, flush=True)
        try:
            writer.write((json.dumps({"ok": False, "error": err_text}) + "\n").encode("utf-8"))
            await writer.drain()
        except Exception:
            pass
        writer.close()


async def start_bridge_server(endpoint: iroh.Endpoint):
    if os.path.exists(SVC_BRIDGE_SOCK):
        os.unlink(SVC_BRIDGE_SOCK)
    server = await asyncio.start_unix_server(
        lambda r, w: handle_bridge_client(endpoint, r, w),
        path=SVC_BRIDGE_SOCK,
    )
    os.chmod(SVC_BRIDGE_SOCK, 0o660)
    print(f"[agora-services] Service bridge ready at {SVC_BRIDGE_SOCK}", flush=True)
    return server