#!/usr/bin/env python3
import asyncio
import json
import os
from pathlib import Path
import iroh
import traceback

SOCKET_PATH = "/run/agora/daemon.sock"
PUBLIC_DIR = Path("/var/lib/agora/public").resolve()
KEY_PATH = Path("/var/lib/agora/node/secret.key")
ALPN = b"agora/1"
MAX_RESPONSE_BYTES = 10 * 1024 * 1024  # 10 MB cap per request


def load_or_create_key() -> iroh.SecretKey:
    """Load persistent node identity or generate a new one."""
    if KEY_PATH.exists():
        return iroh.SecretKey.from_bytes(KEY_PATH.read_bytes())
    KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
    sk = iroh.SecretKey.generate()
    KEY_PATH.write_bytes(sk.to_bytes())
    os.chmod(KEY_PATH, 0o600)
    return sk


def list_public_files():
    if not PUBLIC_DIR.exists():
        return []
    files = []
    for root, _, filenames in os.walk(PUBLIC_DIR):
        for name in filenames:
            full_path = Path(root) / name
            files.append(str(full_path.relative_to(PUBLIC_DIR)))
    return sorted(files)


def read_public_file(rel_path: str):
    target = (PUBLIC_DIR / rel_path).resolve()
    if not str(target).startswith(str(PUBLIC_DIR)) or not target.is_file():
        return None
    return target.read_text(encoding="utf-8", errors="replace")


def process_local_request(req: dict) -> dict:
    """Handle list/get requests against our local ~/Public directory."""
    cmd = req.get("cmd")
    if cmd == "list":
        return {"ok": True, "files": list_public_files()}
    if cmd == "get":
        content = read_public_file(req.get("path", ""))
        if content is None:
            return {"ok": False, "error": "File not found or invalid path"}
        return {"ok": True, "content": content}
    return {"ok": False, "error": f"Unknown peer command: {cmd}"}


async def handle_peer_connection(incoming):
    """Serve an incoming encrypted QUIC connection from another Agora node."""
    try:
        accepting = await incoming.accept()
        conn = await accepting.connect()
        stream = await conn.accept_bi()
        recv = stream.recv()
        send = stream.send()

        raw = await recv.read_to_end(65536)
        req = json.loads(raw.decode("utf-8"))
        resp = process_local_request(req)

        await send.write_all(json.dumps(resp).encode("utf-8"))
        await send.finish()
    except Exception as e:
        print(f"[agora-daemon] Peer request error: {e}")


async def accept_loop(endpoint: iroh.Endpoint):
    """Continuously accept incoming P2P connections."""
    while not endpoint.is_closed():
        incoming = await endpoint.accept_next()
        if incoming is None:
            break
        asyncio.create_task(handle_peer_connection(incoming))


async def query_peer(endpoint: iroh.Endpoint, ticket_str: str, payload: dict) -> dict:
    """Connect to a remote Agora node by ticket and send a JSON request."""
    ticket = iroh.EndpointTicket.from_string(ticket_str.strip())
    conn = await endpoint.connect(ticket.endpoint_addr(), ALPN)
    stream = await conn.open_bi()
    send = stream.send()
    recv = stream.recv()

    await send.write_all(json.dumps(payload).encode("utf-8"))
    await send.finish()

    raw = await recv.read_to_end(MAX_RESPONSE_BYTES)
    return json.loads(raw.decode("utf-8"))


async def handle_unix_client(endpoint: iroh.Endpoint, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
    """Handle commands from the offline Cinnamon desktop over /run/agora/daemon.sock."""
    try:
        raw = await reader.readline()
        if not raw:
            return
        req = json.loads(raw.decode("utf-8"))
        cmd = req.get("cmd")

        if cmd == "status":
            addr = endpoint.addr()
            ticket = iroh.EndpointTicket.from_addr(addr)
            resp = {
                "ok": True,
                "service": "agora-daemon",
                "endpoint_id": str(endpoint.id()),
                "ticket": str(ticket),
                "public_files": len(list_public_files()),
            }
        elif cmd in ("list", "get"):
            resp = process_local_request(req)
        elif cmd == "peer_list":
            resp = await query_peer(endpoint, req["ticket"], {"cmd": "list"})
        elif cmd == "peer_get":
            resp = await query_peer(endpoint, req["ticket"], {"cmd": "get", "path": req["path"]})
        else:
            resp = {"ok": False, "error": f"Unknown command: {cmd}"}

        writer.write((json.dumps(resp) + "\n").encode("utf-8"))
        await writer.drain()
    except Exception as e:
        traceback.print_exc()
        err = {"ok": False, "error": repr(e)}
        writer.write((json.dumps(err) + "\n").encode("utf-8"))
        await writer.drain()
    finally:
        writer.close()
        await writer.wait_closed()


async def main():
    sk = load_or_create_key()

    builder = iroh.EndpointBuilder()
    builder = builder.apply_n0() or builder
    builder = builder.secret_key(sk.to_bytes()) or builder
    builder = builder.alpns([ALPN]) or builder

    print("[agora-daemon] Binding iroh QUIC endpoint inside agora-ns...")
    endpoint = await builder.bind()
    await endpoint.online()

    addr = endpoint.addr()
    ticket = iroh.EndpointTicket.from_addr(addr)
    print(f"[agora-daemon] Online! Endpoint ID: {endpoint.id()}")
    print(f"[agora-daemon] Ticket: {ticket}")

    if os.path.exists(SOCKET_PATH):
        os.unlink(SOCKET_PATH)

    server = await asyncio.start_unix_server(
        lambda r, w: handle_unix_client(endpoint, r, w),
        path=SOCKET_PATH,
    )
    os.chmod(SOCKET_PATH, 0o660)
    print(f"[agora-daemon] Unix bridge ready at {SOCKET_PATH}")

    p2p_task = asyncio.create_task(accept_loop(endpoint))
    async with server:
        await asyncio.gather(server.serve_forever(), p2p_task)


if __name__ == "__main__":
    asyncio.run(main())