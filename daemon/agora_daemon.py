#!/usr/bin/env python3
import asyncio
import json
import os
import sys
import traceback
from pathlib import Path
import iroh

# Allow importing indexer/agora_index.py from the repo root
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
from indexer import agora_index  # noqa: E402

SOCKET_PATH = "/run/agora/daemon.sock"
PUBLIC_DIR = Path("/var/lib/agora/public").resolve()
KEY_PATH = Path("/var/lib/agora/node/secret.key")
ALPN = b"agora/1"
MAX_RESPONSE_BYTES = 10 * 1024 * 1024  # 10 MB cap per request


def load_or_create_key() -> iroh.SecretKey:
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


def process_local_request(req: dict, endpoint_id: str) -> dict:
    cmd = req.get("cmd")
    if cmd == "list":
        return {"ok": True, "files": list_public_files()}
    if cmd == "get":
        content = read_public_file(req.get("path", ""))
        if content is None:
            return {"ok": False, "error": "File not found or invalid path"}
        return {"ok": True, "content": content}
    if cmd == "manifest":
        return {
            "ok": True,
            "endpoint_id": endpoint_id,
            "files": agora_index.build_local_manifest(PUBLIC_DIR),
        }
    return {"ok": False, "error": f"Unknown peer command: {cmd}"}


async def handle_peer_connection(incoming, endpoint_id: str):
    try:
        accepting = await incoming.accept()
        conn = await accepting.connect()
        stream = await conn.accept_bi()
        recv = stream.recv()
        send = stream.send()

        raw = await recv.read_to_end(65536)
        req = json.loads(raw.decode("utf-8"))
        resp = process_local_request(req, endpoint_id)

        await send.write_all(json.dumps(resp).encode("utf-8"))
        await send.finish()
    except Exception as e:
        print(f"[agora-daemon] Peer request error: {e!r}")


async def accept_loop(endpoint: iroh.Endpoint, endpoint_id: str):
    while not endpoint.is_closed():
        incoming = await endpoint.accept_next()
        if incoming is None:
            break
        asyncio.create_task(handle_peer_connection(incoming, endpoint_id))


async def query_peer(endpoint: iroh.Endpoint, ticket_str: str, payload: dict) -> dict:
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
    try:
        raw = await reader.readline()
        if not raw:
            return
        req = json.loads(raw.decode("utf-8"))
        cmd = req.get("cmd")
        my_id = str(endpoint.id())

        if cmd == "status":
            ticket = str(iroh.EndpointTicket.from_addr(endpoint.addr()))
            resp = {
                "ok": True,
                "service": "agora-daemon",
                "endpoint_id": my_id,
                "ticket": ticket,
                "public_files": len(list_public_files()),
            }
        elif cmd in ("list", "get", "manifest"):
            resp = process_local_request(req, my_id)
        elif cmd == "reindex":
            ticket = str(iroh.EndpointTicket.from_addr(endpoint.addr()))
            files = agora_index.build_local_manifest(PUBLIC_DIR)
            count = agora_index.upsert_manifest(my_id, ticket, files)
            resp = {"ok": True, "indexed_files": count}
        elif cmd == "crawl":
            ticket_str = req["ticket"].strip()
            peer_resp = await query_peer(endpoint, ticket_str, {"cmd": "manifest"})
            if not peer_resp.get("ok"):
                resp = peer_resp
            else:
                count = agora_index.upsert_manifest(
                    peer_resp["endpoint_id"],
                    ticket_str,
                    peer_resp["files"],
                )
                resp = {
                    "ok": True,
                    "peer_id": peer_resp["endpoint_id"],
                    "indexed_files": count,
                }
        elif cmd == "search":
            results = agora_index.search_index(req.get("query", ""))
            resp = {"ok": True, "count": len(results), "results": results}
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
    agora_index.init_db()
    sk = load_or_create_key()

    builder = iroh.EndpointBuilder()
    builder = builder.apply_n0() or builder
    builder = builder.secret_key(sk.to_bytes()) or builder
    builder = builder.alpns([ALPN]) or builder

    print("[agora-daemon] Binding iroh QUIC endpoint inside agora-ns...")
    endpoint = await builder.bind()
    await endpoint.online()

    my_id = str(endpoint.id())
    ticket = str(iroh.EndpointTicket.from_addr(endpoint.addr()))

    # Index our own ~/Public folder on startup
    local_count = agora_index.upsert_manifest(
        my_id, ticket, agora_index.build_local_manifest(PUBLIC_DIR)
    )
    print(f"[agora-daemon] Online! Endpoint ID: {my_id}")
    print(f"[agora-daemon] Ticket: {ticket}")
    print(f"[agora-daemon] Indexed {local_count} local file(s) into SQLite FTS5.")

    if os.path.exists(SOCKET_PATH):
        os.unlink(SOCKET_PATH)

    server = await asyncio.start_unix_server(
        lambda r, w: handle_unix_client(endpoint, r, w),
        path=SOCKET_PATH,
    )
    os.chmod(SOCKET_PATH, 0o660)
    print(f"[agora-daemon] Unix bridge ready at {SOCKET_PATH}")

    p2p_task = asyncio.create_task(accept_loop(endpoint, my_id))
    async with server:
        await asyncio.gather(server.serve_forever(), p2p_task)


if __name__ == "__main__":
    asyncio.run(main())