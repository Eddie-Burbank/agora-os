#!/usr/bin/env python3
import asyncio
import base64
import json
import mimetypes
import os
import sys
import traceback
from pathlib import Path
import iroh

# Allow importing indexer/agora_index.py and mail/agora_mail.py from the repo root
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
from indexer import agora_index  # noqa: E402
from mail import agora_mail  # noqa: E402

SOCKET_PATH = "/run/agora/daemon.sock"
PUBLIC_DIR = Path("/var/lib/agora/public").resolve()
NODE_DIR = Path("/var/lib/agora/node")
KEY_PATH = NODE_DIR / "secret.key"
PROFILE_PATH = NODE_DIR / "profile.json"

ALPN = b"agora/1"
MAX_RESPONSE_BYTES = 10 * 1024 * 1024  # 10 MB cap per request
MAX_RANGE_BYTES = 1024 * 1024          # 1 MB cap per byte-range chunk
MAX_AVATAR_BYTES = 128 * 1024          # 128 KB cap for raster avatars
AVATAR_MIME_BY_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


def load_or_create_key() -> iroh.SecretKey:
    if KEY_PATH.exists():
        return iroh.SecretKey.from_bytes(KEY_PATH.read_bytes())
    KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
    sk = iroh.SecretKey.generate()
    KEY_PATH.write_bytes(sk.to_bytes())
    os.chmod(KEY_PATH, 0o600)
    return sk


def load_node_profile() -> dict:
    defaults = {
        "username": "citizen",
        "bio": "",
        "avatar_file": "",
        "node_online": True,
        "chat_online": True,
    }
    try:
        if PROFILE_PATH.is_file():
            raw = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                defaults["username"] = agora_mail.sanitize_handle(str(raw.get("username") or "citizen")) or "citizen"
                defaults["bio"] = str(raw.get("bio") or "").strip()[:280]
                defaults["avatar_file"] = str(raw.get("avatar_file") or "")
                defaults["node_online"] = bool(raw.get("node_online", True))
                defaults["chat_online"] = bool(raw.get("chat_online", True))
    except Exception:
        pass
    return defaults


def save_node_profile(profile: dict):
    NODE_DIR.mkdir(parents=True, exist_ok=True)
    PROFILE_PATH.write_text(json.dumps(profile, indent=2), encoding="utf-8")


def _read_avatar_payload(profile: dict) -> tuple[str, str]:
    name = profile.get("avatar_file", "")
    if not name or "/" in name or "\\" in name:
        return "", ""
    ext = Path(name).suffix.lower()
    mime = AVATAR_MIME_BY_EXT.get(ext)
    if not mime:
        return "", ""
    path = NODE_DIR / name
    if not path.is_file():
        return "", ""
    data = path.read_bytes()
    if len(data) > MAX_AVATAR_BYTES:
        return "", ""
    return mime, base64.b64encode(data).decode("ascii")


def build_profile_payload(endpoint_id: str, include_avatar: bool = True) -> dict:
    prof = load_node_profile()
    avatar_mime, avatar_b64 = _read_avatar_payload(prof) if include_avatar else ("", "")
    return {
        "endpoint_id": endpoint_id,
        "username": prof["username"],
        "bio": prof["bio"],
        "mail_address": agora_mail.format_mail_address(prof["username"], endpoint_id),
        "node_online": prof["node_online"],
        "chat_online": prof["chat_online"],
        "avatar_mime": avatar_mime,
        "avatar_b64": avatar_b64,
    }


def resolve_public_path(rel_path: str):
    if not rel_path:
        return None
    target = (PUBLIC_DIR / rel_path).resolve()
    if not target.is_relative_to(PUBLIC_DIR) or not target.is_file():
        return None
    return target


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
    target = resolve_public_path(rel_path)
    if target is None:
        return None
    return target.read_text(encoding="utf-8", errors="replace")


def stat_public_file(rel_path: str):
    target = resolve_public_path(rel_path)
    if target is None:
        return None
    mime, _ = mimetypes.guess_type(str(target))
    return {
        "size": target.stat().st_size,
        "mime": mime or "application/octet-stream",
    }


def read_public_range(rel_path: str, offset: int, length: int):
    target = resolve_public_path(rel_path)
    if target is None:
        return None
    size = target.stat().st_size
    offset = max(0, min(int(offset), size))
    length = max(0, min(int(length), MAX_RANGE_BYTES))
    mime, _ = mimetypes.guess_type(str(target))

    with target.open("rb") as f:
        f.seek(offset)
        chunk = f.read(length)

    return {
        "offset": offset,
        "length": len(chunk),
        "size": size,
        "mime": mime or "application/octet-stream",
        "data_b64": base64.b64encode(chunk).decode("ascii"),
    }


def _extract_remote_id(conn) -> str:
    for attr in ("remote_id", "remote_endpoint_id"):
        fn = getattr(conn, attr, None)
        if callable(fn):
            try:
                return str(fn())
            except Exception:
                pass
    return ""


def process_local_request(
    req: dict,
    endpoint_id: str,
    is_remote: bool = False,
    remote_id: str = "",
) -> dict:
    cmd = req.get("cmd")
    prof = load_node_profile()

    if is_remote and remote_id:
        if agora_index.get_block_scope(remote_id) == "all":
            return {"ok": False, "error": "Node blocked"}

    if cmd == "profile":
        return {"ok": True, **build_profile_payload(endpoint_id, include_avatar=True)}

    if is_remote and cmd in ("list", "get", "stat", "get_range", "manifest", "peer_search"):
        if not prof["node_online"]:
            return {"ok": False, "error": "Node sharing is currently offline"}

    if cmd == "list":
        return {"ok": True, "files": list_public_files()}
    if cmd == "get":
        content = read_public_file(req.get("path", ""))
        if content is None:
            return {"ok": False, "error": "File not found or invalid path"}
        return {"ok": True, "content": content}
    if cmd == "stat":
        info = stat_public_file(req.get("path", ""))
        if info is None:
            return {"ok": False, "error": "File not found or invalid path"}
        return {"ok": True, **info}
    if cmd == "get_range":
        res = read_public_range(
            req.get("path", ""),
            req.get("offset", 0),
            req.get("length", MAX_RANGE_BYTES),
        )
        if res is None:
            return {"ok": False, "error": "File not found or invalid path"}
        return {"ok": True, **res}
    if cmd == "manifest":
        return {
            "ok": True,
            "endpoint_id": endpoint_id,
            "username": prof["username"],
            "files": agora_index.build_local_manifest(PUBLIC_DIR),
        }
    if cmd == "peer_search":
        q = str(req.get("query", "")).strip()
        limit = max(1, min(int(req.get("limit", 20)), 25))
        results = agora_index.search_index(
            q, limit=limit, endpoint_id=endpoint_id, exclude_blocked=False
        )
        return {
            "ok": True,
            "endpoint_id": endpoint_id,
            "username": prof["username"],
            "count": len(results),
            "results": results,
        }
    if cmd == "mail_deliver":
        envelope = req.get("envelope", {})
        sender_id = str(envelope.get("sender_id") or "")
        for check_id in (remote_id, sender_id):
            if check_id and agora_index.get_block_scope(check_id) in ("all", "comms"):
                return {"ok": False, "error": "Comms blocked by recipient"}
        if is_remote and not prof["chat_online"]:
            return {"ok": False, "error": "Recipient is in DND / Comms offline"}
        if not agora_mail.store_incoming(envelope):
            return {"ok": False, "error": "Invalid Ed25519 signature"}
        # Refresh peer handle/ticket cache when verified mail arrives
        sender_ticket = str(envelope.get("sender_ticket") or "").strip()
        sender_handle = str(envelope.get("sender_handle") or "").strip()
        if sender_id and (sender_ticket or sender_handle):
            agora_index.update_peer_metadata(sender_id, ticket=sender_ticket, handle=sender_handle)
        return {"ok": True, "msg_id": envelope.get("msg_id")}

    return {"ok": False, "error": f"Unknown peer command: {cmd}"}


async def handle_peer_connection(incoming, endpoint_id: str):
    try:
        accepting = await incoming.accept()
        conn = await accepting.connect()
        remote_id = _extract_remote_id(conn)
        stream = await conn.accept_bi()
        recv = stream.recv()
        send = stream.send()

        raw = await recv.read_to_end(65536)
        req = json.loads(raw.decode("utf-8"))
        resp = process_local_request(req, endpoint_id, is_remote=True, remote_id=remote_id)

        await send.write_all(json.dumps(resp).encode("utf-8"))
        await send.finish()

        # Keep send/stream/conn alive until the peer finishes reading and closes
        closed_fn = getattr(conn, "closed", None)
        res = None
        if callable(closed_fn):
            try:
                res = closed_fn()
            except Exception:
                res = None
        if hasattr(res, "__await__"):
            try:
                await asyncio.wait_for(res, timeout=5.0)
            except Exception:
                pass
        else:
            await asyncio.sleep(2.0)
    except Exception as e:
            print(f"[agora-daemon] Peer request error: {e!r}", file=sys.stderr, flush=True)
            traceback.print_exc()
            sys.stderr.flush()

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


async def try_deliver_one(endpoint: iroh.Endpoint, row: dict) -> bool:
    try:
        envelope = json.loads(row["envelope_json"])
        res = await query_peer(
            endpoint,
            row["recipient_ticket"],
            {"cmd": "mail_deliver", "envelope": envelope},
        )
        if res.get("ok"):
            agora_mail.mark_outbox_sent(row["msg_id"])
            return True
        agora_mail.mark_outbox_retry(row["msg_id"], res.get("error", "Rejected"))
    except Exception as e:
        agora_mail.mark_outbox_retry(row["msg_id"], repr(e))
    return False


async def outbox_delivery_loop(endpoint: iroh.Endpoint):
    while not endpoint.is_closed():
        for row in agora_mail.get_queued_outbox():
            await try_deliver_one(endpoint, row)
        await asyncio.sleep(60)


def _enrich_inbox_messages(messages: list[dict]) -> list[dict]:
    contacts_by_id = {c["endpoint_id"]: c for c in agora_index.list_contacts()}
    peers_by_id = {p["endpoint_id"]: p for p in agora_index.list_peers()}
    enriched = []
    for m in messages:
        sid = m.get("sender_id", "")
        c = contacts_by_id.get(sid)
        p = peers_by_id.get(sid)
        alias = c["alias"] if c else ""
        handle = m.get("sender_handle") or (c["handle"] if c else "") or (p["handle"] if p else "")
        ticket = m.get("sender_ticket") or (c["ticket"] if c else "") or (p["ticket"] if p else "")
        row = dict(m)
        row["sender_alias"] = alias
        row["sender_handle"] = handle
        row["sender_ticket"] = ticket
        row["sender_address"] = agora_mail.format_mail_address(handle, sid)
        enriched.append(row)
    return enriched


async def handle_unix_client(
    endpoint: iroh.Endpoint,
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
):
    try:
        raw = await reader.readline()
        if not raw:
            return
        req = json.loads(raw.decode("utf-8"))
        cmd = req.get("cmd")
        my_id = str(endpoint.id())
        my_ticket = str(iroh.EndpointTicket.from_addr(endpoint.addr()))

        if cmd == "status":
            prof_info = build_profile_payload(my_id, include_avatar=True)
            resp = {
                "ok": True,
                "service": "agora-daemon",
                "endpoint_id": my_id,
                "ticket": my_ticket,
                "public_files": len(list_public_files()),
                **prof_info,
            }
        elif cmd == "get_profile":
            resp = {"ok": True, **build_profile_payload(my_id, include_avatar=True)}
        elif cmd == "set_profile":
            prof = load_node_profile()
            if "username" in req:
                clean_u = agora_mail.sanitize_handle(str(req["username"]))
                if clean_u:
                    prof["username"] = clean_u
            if "bio" in req:
                prof["bio"] = str(req["bio"]).strip()[:280]
            if req.get("clear_avatar"):
                old = prof.get("avatar_file", "")
                if old and "/" not in old and "\\" not in old:
                    (NODE_DIR / old).unlink(missing_ok=True)
                prof["avatar_file"] = ""
            elif req.get("avatar_b64") and req.get("avatar_ext"):
                ext = str(req["avatar_ext"]).lower()
                if ext not in AVATAR_MIME_BY_EXT:
                    raise ValueError("Unsupported avatar format (PNG/JPG/WebP only)")
                raw_av = base64.b64decode(req["avatar_b64"])
                if len(raw_av) > MAX_AVATAR_BYTES:
                    raise ValueError("Avatar exceeds 128 KB limit")
                old = prof.get("avatar_file", "")
                if old and "/" not in old and "\\" not in old:
                    (NODE_DIR / old).unlink(missing_ok=True)
                dest_name = f"avatar{ext}"
                NODE_DIR.mkdir(parents=True, exist_ok=True)
                (NODE_DIR / dest_name).write_bytes(raw_av)
                prof["avatar_file"] = dest_name
            save_node_profile(prof)
            agora_index.update_peer_metadata(my_id, ticket=my_ticket, handle=prof["username"], bio=prof["bio"])
            resp = {"ok": True, **build_profile_payload(my_id, include_avatar=True)}
        elif cmd == "set_presence":
            prof = load_node_profile()
            if "node_online" in req:
                prof["node_online"] = bool(req["node_online"])
            if "chat_online" in req:
                prof["chat_online"] = bool(req["chat_online"])
            save_node_profile(prof)
            resp = {
                "ok": True,
                "node_online": prof["node_online"],
                "chat_online": prof["chat_online"],
            }
        elif cmd in ("list", "get", "stat", "get_range", "manifest"):
            resp = process_local_request(req, my_id, is_remote=False)
        elif cmd == "reindex":
            prof = load_node_profile()
            files = agora_index.build_local_manifest(PUBLIC_DIR)
            count = agora_index.upsert_manifest(my_id, my_ticket, files, handle=prof["username"])
            resp = {"ok": True, "indexed_files": count}
        elif cmd == "crawl":
            target_in = str(req.get("ticket") or req.get("to") or "").strip()
            resolved = agora_index.resolve_peer(target_in)
            ticket_str = resolved["ticket"] if resolved and resolved.get("ticket") else target_in
            if resolved and resolved.get("endpoint_id") and agora_index.get_block_scope(resolved["endpoint_id"]) == "all":
                resp = {"ok": False, "error": "Cannot crawl a blocked node"}
            else:
                peer_resp = await query_peer(endpoint, ticket_str, {"cmd": "manifest"})
                if not peer_resp.get("ok"):
                    resp = peer_resp
                elif agora_index.get_block_scope(peer_resp["endpoint_id"]) == "all":
                    resp = {"ok": False, "error": "Peer is blocked"}
                else:
                    count = agora_index.upsert_manifest(
                        peer_resp["endpoint_id"],
                        ticket_str,
                        peer_resp["files"],
                        handle=str(peer_resp.get("username") or ""),
                    )
                    resp = {
                        "ok": True,
                        "peer_id": peer_resp["endpoint_id"],
                        "username": peer_resp.get("username", ""),
                        "indexed_files": count,
                    }
        elif cmd == "search":
            scope_eid = str(req.get("endpoint_id") or "").strip() or None
            limit = int(req.get("limit", 25))
            results = agora_index.search_index(req.get("query", ""), limit=limit, endpoint_id=scope_eid)
            resp = {"ok": True, "count": len(results), "results": results}
        elif cmd == "peer_search":
            target_in = str(req.get("ticket") or req.get("to") or "").strip()
            resolved = agora_index.resolve_peer(target_in)
            ticket_str = resolved["ticket"] if resolved and resolved.get("ticket") else target_in
            peer_resp = await query_peer(
                endpoint,
                ticket_str,
                {
                    "cmd": "peer_search",
                    "query": str(req.get("query", "")),
                    "limit": int(req.get("limit", 20)),
                },
            )
            if peer_resp.get("ok"):
                # Attach ticket so Portal can open live results immediately
                for r in peer_resp.get("results", []):
                    r["ticket"] = ticket_str
            resp = peer_resp
        elif cmd == "peer_profile":
            target_in = str(req.get("ticket") or req.get("to") or "").strip()
            resolved = agora_index.resolve_peer(target_in)
            ticket_str = resolved["ticket"] if resolved and resolved.get("ticket") else target_in
            peer_resp = await query_peer(endpoint, ticket_str, {"cmd": "profile"})
            if peer_resp.get("ok") and peer_resp.get("endpoint_id"):
                agora_index.update_peer_metadata(
                    peer_resp["endpoint_id"],
                    ticket=ticket_str,
                    handle=str(peer_resp.get("username") or ""),
                    bio=str(peer_resp.get("bio") or ""),
                )
            resp = peer_resp
        elif cmd == "peers_list":
            resp = {"ok": True, "peers": agora_index.list_peers()}
        elif cmd == "contacts_list":
            resp = {"ok": True, "contacts": agora_index.list_contacts()}
        elif cmd == "contact_save":
            saved = agora_index.upsert_contact(
                endpoint_id=str(req.get("endpoint_id", "")),
                alias=str(req.get("alias", "")),
                ticket=str(req.get("ticket", "")),
                handle=str(req.get("handle", "")),
                bio=str(req.get("bio", "")),
                notes=str(req.get("notes", "")),
            )
            resp = {"ok": True, "contact": saved}
        elif cmd == "contact_delete":
            deleted = agora_index.delete_contact(str(req.get("endpoint_id", "")))
            resp = {"ok": True, "deleted": deleted}
        elif cmd == "resolve_peer":
            found = agora_index.resolve_peer(str(req.get("query") or req.get("to") or ""))
            if found:
                resp = {"ok": True, **found}
            else:
                resp = {"ok": False, "error": "Could not resolve node address or alias"}
        elif cmd == "block_list":
            resp = {"ok": True, "blocked": agora_index.list_blocked()}
        elif cmd == "block_set":
            entry = agora_index.set_block(
                endpoint_id=str(req.get("endpoint_id", "")),
                scope=str(req.get("scope", "all")),
                reason=str(req.get("reason", "")),
                purge_index=bool(req.get("purge_index", True)),
            )
            resp = {"ok": True, "blocked": entry}
        elif cmd == "block_remove":
            removed = agora_index.unblock_node(str(req.get("endpoint_id", "")))
            resp = {"ok": True, "removed": removed}
        elif cmd == "peer_list":
            resp = await query_peer(endpoint, req["ticket"], {"cmd": "list"})
        elif cmd == "peer_get":
            resp = await query_peer(endpoint, req["ticket"], {"cmd": "get", "path": req["path"]})
        elif cmd == "peer_stat":
            resp = await query_peer(endpoint, req["ticket"], {"cmd": "stat", "path": req["path"]})
        elif cmd == "peer_get_range":
            resp = await query_peer(
                endpoint,
                req["ticket"],
                {
                    "cmd": "get_range",
                    "path": req["path"],
                    "offset": req.get("offset", 0),
                    "length": req.get("length", MAX_RANGE_BYTES),
                },
            )
        elif cmd == "mail_send":
            raw_target = str(req.get("to") or req.get("ticket") or "").strip()
            resolved = agora_index.resolve_peer(raw_target)
            if not resolved or not resolved.get("ticket"):
                resp = {"ok": False, "error": f"Unknown recipient or missing EndpointTicket: {raw_target}"}
            else:
                target_eid = resolved.get("endpoint_id", "")
                if target_eid and agora_index.get_block_scope(target_eid) == "all":
                    resp = {"ok": False, "error": "Cannot send mail to a blocked node"}
                else:
                    prof = load_node_profile()
                    mailbox = agora_mail.sanitize_mailbox(
                        str(req.get("mailbox") or resolved.get("mailbox") or "main")
                    )
                    recipient_label = raw_target if raw_target != resolved["ticket"] else (
                        resolved.get("alias") or resolved.get("handle") or ""
                    )
                    sk_bytes = KEY_PATH.read_bytes()
                    envelope = agora_mail.build_signed_envelope(
                        sk_bytes,
                        my_id,
                        req.get("subject", ""),
                        req.get("body", ""),
                        sender_ticket=my_ticket,
                        sender_handle=prof["username"],
                        mailbox=mailbox,
                    )
                    msg_id = agora_mail.queue_outgoing(
                        resolved["ticket"],
                        envelope,
                        recipient_label=recipient_label,
                        mailbox=mailbox,
                    )
                    delivered = await try_deliver_one(
                        endpoint,
                        {
                            "msg_id": msg_id,
                            "recipient_ticket": resolved["ticket"],
                            "envelope_json": json.dumps(envelope),
                        },
                    )
                    resp = {
                        "ok": True,
                        "msg_id": msg_id,
                        "mailbox": mailbox,
                        "recipient_label": recipient_label,
                        "status": "sent" if delivered else "queued",
                    }
        elif cmd == "mail_inbox":
            mb = req.get("mailbox")
            msgs = _enrich_inbox_messages(agora_mail.list_inbox(mb))
            resp = {"ok": True, "messages": msgs}
        elif cmd == "mail_outbox":
            resp = {"ok": True, "messages": agora_mail.list_outbox()}
        elif cmd == "mail_read":
            agora_mail.mark_inbox_read(req["msg_id"])
            resp = {"ok": True}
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
    agora_mail.init_db()
    sk = load_or_create_key()
    prof = load_node_profile()

    builder = iroh.EndpointBuilder()
    builder = builder.apply_n0() or builder
    builder = builder.secret_key(sk.to_bytes()) or builder
    builder = builder.alpns([ALPN]) or builder

    print("[agora-daemon] Binding iroh QUIC endpoint inside agora-ns...")
    endpoint = await builder.bind()
    await endpoint.online()

    my_id = str(endpoint.id())
    ticket = str(iroh.EndpointTicket.from_addr(endpoint.addr()))

    # Index our own ~/Agora folder on startup
    local_count = agora_index.upsert_manifest(
        my_id, ticket, agora_index.build_local_manifest(PUBLIC_DIR), handle=prof["username"]
    )
    print(f"[agora-daemon] Online! Endpoint ID: {my_id}")
    print(f"[agora-daemon] Mail Address: {agora_mail.format_mail_address(prof['username'], my_id)}")
    print(f"[agora-daemon] Ticket: {ticket}")
    print(f"[agora-daemon] Indexed {local_count} local file(s) into SQLite FTS5.")

    if os.path.exists(SOCKET_PATH):
        os.unlink(SOCKET_PATH)

    server = await asyncio.start_unix_server(
        lambda r, w: handle_unix_client(endpoint, r, w),
        path=SOCKET_PATH,
        limit=2 * 1024 * 1024,
    )
    os.chmod(SOCKET_PATH, 0o660)
    print(f"[agora-daemon] Unix bridge ready at {SOCKET_PATH}")

    p2p_task = asyncio.create_task(accept_loop(endpoint, my_id))
    mail_task = asyncio.create_task(outbox_delivery_loop(endpoint))
    async with server:
        await asyncio.gather(server.serve_forever(), p2p_task, mail_task)


if __name__ == "__main__":
    asyncio.run(main())