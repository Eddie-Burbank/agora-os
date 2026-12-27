"""Per-service 127.0.0.1:<ephemeral_port> origin forwarder for Agora Portal."""

from __future__ import annotations

import asyncio
import atexit
import html
import json
import re
import threading

SVC_BRIDGE_SOCK = "/run/agora/svc-bridge.sock"
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
CHUNK_SIZE = 65536
IDLE_TIMEOUT = 300.0


def validate_slug(slug: str) -> str:
    clean = (slug or "").strip().lower()
    if not SLUG_RE.match(clean):
        raise ValueError(f"Invalid service slug: {slug!r}")
    return clean


async def _send_http_502(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    slug: str,
    err_msg: str,
) -> None:
    try:
        try:
            await asyncio.wait_for(reader.read(4096), timeout=0.1)
        except Exception:
            pass
        body = (
            "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            "<title>Agora Service Unavailable</title>"
            "<style>"
            "body{background:#0d0d0f;color:#e6e6eb;font-family:monospace;max-width:640px;margin:48px auto;padding:0 20px;}"
            ".box{border:1px solid #3a2328;border-radius:8px;padding:24px;background:#161114;}"
            "h1{color:#ff7b72;margin-top:0;font-size:18px;}code{color:#ffa657;}"
            "</style></head><body><div class='box'>"
            f"<h1>Service Unavailable: {html.escape(slug)}</h1>"
            "<p>Could not connect to this published service through <code>agora/svc/1</code>.</p>"
            f"<p><code>{html.escape(err_msg)}</code></p>"
            "</div></body></html>"
        ).encode("utf-8")
        headers = (
            "HTTP/1.1 502 Bad Gateway\r\n"
            "Content-Type: text/html; charset=utf-8\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n"
        ).encode("ascii")
        writer.write(headers + body)
        await writer.drain()
    except Exception:
        pass


async def _splice_streams(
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
        for t in (t1, t2):
            if not t.done():
                t.cancel()
        for w in (w1, w2):
            w.close()
            try:
                await w.wait_closed()
            except Exception:
                pass


class ServiceProxyManager:
    """Manages isolated 127.0.0.1:<port> proxies backed by /run/agora/svc-bridge.sock."""

    def __init__(self, bridge_sock: str = SVC_BRIDGE_SOCK):
        self._bridge_sock = bridge_sock
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._proxies: dict[tuple[str, str], tuple[int, asyncio.AbstractServer]] = {}
        self._closed = False
        atexit.register(self.shutdown)

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is not None and self._loop.is_running():
                return self._loop
            loop = asyncio.new_event_loop()
            ready = threading.Event()

            def _runner() -> None:
                asyncio.set_event_loop(loop)
                ready.set()
                loop.run_forever()

            t = threading.Thread(target=_runner, name="agora-svc-proxy", daemon=True)
            t.start()
            ready.wait(timeout=5.0)
            self._loop = loop
            self._thread = t
            return loop

    async def _handle_tcp_client(
        self,
        ticket: str,
        slug: str,
        client_r: asyncio.StreamReader,
        client_w: asyncio.StreamWriter,
    ) -> None:
        up_w: asyncio.StreamWriter | None = None
        try:
            up_r, up_w = await asyncio.wait_for(
                asyncio.open_unix_connection(self._bridge_sock),
                timeout=10.0,
            )
            handshake = (json.dumps({"ticket": ticket, "service": slug}) + "\n").encode("utf-8")
            up_w.write(handshake)
            await up_w.drain()

            ack_line = await asyncio.wait_for(up_r.readline(), timeout=20.0)
            if not ack_line:
                await _send_http_502(client_r, client_w, slug, "Service bridge closed before handshake.")
                return
            ack = json.loads(ack_line.decode("utf-8"))
            if not ack.get("ok"):
                err = str(ack.get("error") or "Unknown bridge error")
                await _send_http_502(client_r, client_w, slug, err)
                return

            await _splice_streams(client_r, client_w, up_r, up_w)
            up_w = None  # closed by _splice_streams
            return
        except Exception as e:
            err_text = f"{type(e).__name__}: {e}" if str(e) else repr(e)
            await _send_http_502(client_r, client_w, slug, err_text)
        finally:
            if up_w is not None:
                up_w.close()
            client_w.close()
            try:
                await client_w.wait_closed()
            except Exception:
                pass

    async def _start_proxy(self, ticket: str, slug: str) -> int:
        key = (ticket, slug)
        existing = self._proxies.get(key)
        if existing is not None:
            return existing[0]

        server = await asyncio.start_server(
            lambda r, w: self._handle_tcp_client(ticket, slug, r, w),
            host="127.0.0.1",
            port=0,
        )
        port = int(server.sockets[0].getsockname()[1])
        self._proxies[key] = (port, server)
        return port

    def ensure_proxy(self, ticket: str, slug: str) -> int:
        clean_slug = validate_slug(slug)
        clean_ticket = (ticket or "").strip() or "local"
        loop = self._ensure_loop()
        fut = asyncio.run_coroutine_threadsafe(self._start_proxy(clean_ticket, clean_slug), loop)
        return int(fut.result(timeout=5.0))

    async def _shutdown_all(self) -> None:
        servers = [srv for _, srv in self._proxies.values()]
        self._proxies.clear()
        for srv in servers:
            srv.close()
        for srv in servers:
            try:
                await srv.wait_closed()
            except Exception:
                pass

    def shutdown(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            loop = self._loop
        if loop is not None and loop.is_running():
            try:
                fut = asyncio.run_coroutine_threadsafe(self._shutdown_all(), loop)
                fut.result(timeout=2.0)
            except Exception:
                pass
            loop.call_soon_threadsafe(loop.stop)
