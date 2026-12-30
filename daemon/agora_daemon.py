#!/usr/bin/env python3
import asyncio
import base64
import json
import mimetypes
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path
import iroh

# Allow importing indexer/agora_index.py and mail/agora_mail.py from the repo root
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
from indexer import agora_index  # noqa: E402
from mail import agora_mail  # noqa: E402
from chat import agora_chat  # noqa: E402
from sites import agora_sites  # noqa: E402
import agora_services  # noqa: E402
import agora_discovery  # noqa: E402

CHAT_MGR = agora_chat.ChatManager()
DISC_MGR = agora_discovery.DiscoveryManager()


def _current_ticket(endpoint) -> str:
    try:
        return str(iroh.EndpointTicket.from_addr(endpoint.addr()))
    except Exception:
        return ""


def _verified_sender_ticket(ticket_str: str, expected_id: str) -> str:
    t = str(ticket_str or "").strip()
    if not t or not expected_id:
        return ""
    try:
        addr = iroh.EndpointTicket.from_string(t).endpoint_addr()
        return t if str(addr.id()) == expected_id else ""
    except Exception:
        return ""


from urllib.parse import urlparse


def _parse_chat_invite(raw_target: str) -> tuple[str, str]:
    t = str(raw_target or "").strip()
    if not t:
        return "", ""
    if t.lower().startswith("agora://"):
        parsed = urlparse(t)
        if parsed.netloc.lower() == "chat":
            parts = [p.strip() for p in parsed.path.lstrip("/").split("/", 1)]
            host = parts[0] if parts else ""
            room = parts[1].strip("/") if len(parts) > 1 else ""
            return host, agora_chat.normalize_room_id(room)
    if t.lower().startswith("endpoint") and "/" in t:
        host, room = t.split("/", 1)
        return host.strip(), agora_chat.normalize_room_id(room.strip("/"))
    if t.startswith("@"):
        return t[1:].strip(), ""
    return t, ""


def _resolve_chat_target(raw_target: str) -> dict | None:
    host, _ = _parse_chat_invite(raw_target)
    if not host:
        return None
    if host.lower().startswith("endpoint"):
        try:
            addr = iroh.EndpointTicket.from_string(host).endpoint_addr()
            eid = str(addr.id() if callable(getattr(addr, "id", None)) else addr.id)
            return {"endpoint_id": eid, "ticket": host, "alias": ""}
        except Exception:
            return None
    resolved = agora_index.resolve_peer(host)
    if resolved and resolved.get("ticket"):
        ticket_str = str(resolved["ticket"]).strip()
        try:
            addr = iroh.EndpointTicket.from_string(ticket_str).endpoint_addr()
            eid = str(resolved.get("endpoint_id") or (addr.id() if callable(getattr(addr, "id", None)) else addr.id))
            return {**resolved, "endpoint_id": eid, "ticket": ticket_str}
        except Exception:
            return None
    return None

SOCKET_PATH = "/run/agora/daemon.sock"
PUBLIC_DIR = Path("/var/lib/agora/public").resolve()
NODE_DIR = Path("/var/lib/agora/node")
KEY_PATH = NODE_DIR / "secret.key"
PROFILE_PATH = NODE_DIR / "profile.json"
CARD_PUBLIC_DIR = Path("/var/lib/agora/card")
CARD_SNAPSHOT_PATH = CARD_PUBLIC_DIR / "snapshot.json"
_CARD_MTIME_SIG: tuple | None = None
_CARD_WARNED: bool = False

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
    KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
    if KEY_PATH.exists():
        raw = KEY_PATH.read_bytes()
        if len(raw) == 32:
            try:
                return iroh.SecretKey.from_bytes(raw)
            except Exception:
                pass
        bad_path = KEY_PATH.with_name(f"secret.key.corrupt.{int(time.time())}")
        KEY_PATH.replace(bad_path)
        os.chmod(bad_path, 0o600)

    sk = iroh.SecretKey.generate()
    tmp_path = KEY_PATH.with_name(f".secret.key.tmp.{os.getpid()}")
    tmp_path.write_bytes(sk.to_bytes())
    os.chmod(tmp_path, 0o600)
    os.replace(tmp_path, KEY_PATH)
    return sk


def load_node_profile() -> dict:
    defaults = {
        "username": "agora",
        "bio": "",
        "avatar_file": "",
        "node_online": True,
        "chat_online": True,
    }
    try:
        if PROFILE_PATH.is_file():
            raw = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                defaults["username"] = agora_mail.sanitize_handle(str(raw.get("username") or "agora")) or "agora"
                defaults["bio"] = str(raw.get("bio") or "").strip()[:280]
                defaults["avatar_file"] = str(raw.get("avatar_file") or "")
                defaults["node_online"] = bool(raw.get("node_online", True))
                defaults["chat_online"] = bool(raw.get("chat_online", True))
    except Exception:
        pass
    return defaults



def _sign_bundle_manifest(sk_bytes: bytes, endpoint_id: str, manifest_b64: str) -> dict:
    """Sign a canonical agorapkg-v1 manifest with strict domain separation."""
    if len(sk_bytes) != 32:
        raise ValueError("Node secret.key is invalid length")
    if not isinstance(manifest_b64, str) or len(manifest_b64) > 1_400_000:
        raise ValueError("Invalid or oversized manifest_b64")
    raw = base64.b64decode(manifest_b64, validate=True)
    if not raw or len(raw) > 1_048_576:
        raise ValueError("Decoded manifest exceeds 1 MiB cap")

    def _no_dups(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise ValueError(f"Duplicate JSON key: {k!r}")
            out[k] = v
        return out

    manifest = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_dups)
    canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    if raw != canonical:
        raise ValueError("Manifest bytes must be canonical JSON")
    if manifest.get("format") != "agorapkg-v1" or manifest.get("version") != 1:
        raise ValueError("Unsupported bundle format or version")
    if manifest.get("kind") not in ("blog", "card", "site", "drop-outbox"):
        raise ValueError("Unsupported bundle kind")
    if manifest.get("signer_pubkey") != endpoint_id:
        raise ValueError("signer_pubkey must match this node's endpoint_id")

    signing_msg = b"AGORA-BUNDLE-v1\x00" + canonical
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        sig = Ed25519PrivateKey.from_private_bytes(sk_bytes).sign(signing_msg)
    except ImportError:
        from nacl.signing import SigningKey
        sig = SigningKey(sk_bytes).sign(signing_msg).signature

    return {
        "ok": True,
        "signer_pubkey": endpoint_id,
        "signature_b64": base64.b64encode(sig).decode("ascii"),
    }


def save_node_profile(profile: dict):
    NODE_DIR.mkdir(parents=True, exist_ok=True)
    PROFILE_PATH.write_text(json.dumps(profile, indent=2), encoding="utf-8")


def _card_source_sig() -> tuple:
    parts = []
    for p in (PROFILE_PATH, agora_services.SERVICES_DB_PATH, agora_services.ONIONS_MAP_PATH):
        try:
            st = p.stat()
            parts.append((st.st_mtime_ns, st.st_size))
        except OSError:
            parts.append((0, 0))
    return tuple(parts)


def sync_card_snapshot(*, force: bool = False) -> None:
    global _CARD_MTIME_SIG, _CARD_WARNED
    sig = _card_source_sig()
    if not force and sig == _CARD_MTIME_SIG:
        return
    if not CARD_PUBLIC_DIR.is_dir():
        return
    try:
        prof = load_node_profile()
        svcs = agora_services.list_services(public_only=True)
        payload = json.dumps({
            "version": 1,
            "username": prof["username"],
            "bio": prof["bio"],
            "node_online": prof["node_online"],
            "services": [{k: v for k, v in item.items() if k != "live"} for item in svcs],
            "updated_at": int(time.time()),
        }, indent=2, sort_keys=True) + "\n"
        fd, tmp_name = tempfile.mkstemp(prefix=".snapshot.", suffix=".tmp", dir=str(CARD_PUBLIC_DIR))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp_name, 0o640)
            os.replace(tmp_name, CARD_SNAPSHOT_PATH)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        _CARD_MTIME_SIG = sig
        _CARD_WARNED = False
    except Exception as exc:
        if not _CARD_WARNED:
            print(f"[agora-daemon] Failed to update {CARD_SNAPSHOT_PATH}: {exc!r}", file=sys.stderr, flush=True)
            _CARD_WARNED = True


async def card_snapshot_loop(endpoint: iroh.Endpoint):
    while not endpoint.is_closed():
        sync_card_snapshot()
        await asyncio.sleep(5)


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


def _blocked_comms_ids() -> set[str]:
    return {
        b["endpoint_id"]
        for b in agora_index.list_blocked()
        if b.get("endpoint_id") and b.get("scope") in ("all", "comms")
    }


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

    if is_remote and cmd in ("list", "get", "stat", "get_range", "manifest", "peer_search", "site_info", "site_query", "site_submit", "site_delete", "site_flag"):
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
    if cmd == "chat_list":
        if is_remote and remote_id and agora_index.get_block_scope(remote_id) in ("all", "comms"):
            return {"ok": False, "error": "Comms blocked by host"}
        if is_remote and not prof["chat_online"]:
            return {"ok": False, "error": "Host is in DND / Comms offline"}
        return CHAT_MGR.remote_list_rooms(endpoint_id, prof["username"])
    if cmd in ("chat_join", "chat_poll", "chat_post"):
        if not is_remote or not remote_id:
            return {"ok": False, "error": "Authenticated remote peer required"}
        if agora_index.get_block_scope(remote_id) in ("all", "comms"):
            return {"ok": False, "error": "Comms blocked by host"}
        if not prof["chat_online"]:
            return {"ok": False, "error": "Host is in DND / Comms offline"}
        room_id = str(req.get("room_id", ""))
        sender_handle = str(req.get("sender_handle", ""))
        verified_ticket = _verified_sender_ticket(str(req.get("sender_ticket", "")), remote_id)
        if cmd == "chat_join":
            return CHAT_MGR.remote_join(room_id, remote_id, sender_handle, verified_ticket)
        if cmd == "chat_poll":
            return CHAT_MGR.remote_poll(
                room_id,
                remote_id,
                sender_handle,
                verified_ticket,
                since_seq=req.get("since_seq", 0),
            )
        return CHAT_MGR.remote_post(
            room_id,
            remote_id,
            sender_handle,
            verified_ticket,
            str(req.get("text", "")),
            str(req.get("client_msg_id", "")),
        )
    if cmd == "chat_leave":
        if not is_remote or not remote_id:
            return {"ok": True}
        return CHAT_MGR.remote_leave(
            str(req.get("room_id", "")),
            remote_id,
            str(req.get("sender_handle", "")),
        )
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

    if cmd in ("site_info", "site_query", "site_submit", "site_delete", "site_flag"):
        site_id = str(req.get("site", "") or req.get("site_id", ""))
        requester_id = remote_id if is_remote else endpoint_id
        is_owner = not is_remote
        is_contact = bool(requester_id and agora_index.get_contact(requester_id))
        if cmd == "site_info":
            return agora_sites.get_site_info(PUBLIC_DIR, site_id, endpoint_id, requester_id, is_owner, is_contact)
        if cmd == "site_query":
            return agora_sites.query_collection(
                PUBLIC_DIR,
                site_id,
                str(req.get("collection", "")),
                requester_id=requester_id,
                is_owner=is_owner,
                is_contact=is_contact,
                parent_id=str(req.get("parent_id", "")),
                record_id=str(req.get("record_id", "")),
                filters=req.get("filters"),
                status=str(req.get("status", "")),
                order=str(req.get("order", "")),
                limit=int(req.get("limit", 100)),
                offset=int(req.get("offset", 0)),
                blocked_ids=_blocked_comms_ids(),
                flagged_only=bool(req.get("flagged_only", False)),
            )
        if is_remote and remote_id and agora_index.get_block_scope(remote_id) in ("all", "comms"):
            return {"ok": False, "error": "Comms blocked by host"}
        if cmd == "site_submit":
            envelope = req.get("envelope", {})
            v_ticket = _verified_sender_ticket(str(envelope.get("author_ticket", "")), remote_id) if is_remote else ""
            res = agora_sites.submit_record(
                PUBLIC_DIR,
                site_id,
                endpoint_id,
                envelope,
                is_owner=is_owner,
                is_contact=is_contact,
                remote_id=remote_id if is_remote else "",
                verified_ticket=v_ticket,
            )
            if res.get("ok") and res.get("notify_mailbox"):
                rec = res["record"]
                mb = res["notify_mailbox"]
                site_name = res.get("site_name") or site_id
                subj = f"[{site_name}] New {rec['collection']} submission ({rec['id'][:8]})"
                body_lines = [
                    f"Site:       {site_name} ({site_id})",
                    f"Collection: {rec['collection']}",
                    f"Record ID:  {rec['id']}",
                    f"From:       {rec['author_handle'] or rec['author_id'][:12]} ({rec['author_id'][:16]}...)",
                    "",
                    json.dumps(rec["data"], indent=2),
                ]
                agora_mail.store_verified_notice(
                    msg_id=f"site-{rec['id']}",
                    sender_id=rec["author_id"],
                    sender_pubkey=res.get("author_pubkey", ""),
                    sender_ticket=rec["author_ticket"],
                    sender_handle=rec["author_handle"],
                    mailbox=mb,
                    subject=subj,
                    body="\n".join(body_lines),
                    created_at=rec["created_at"],
                )
            return res
        if cmd == "site_delete":
            return agora_sites.delete_record(
                PUBLIC_DIR,
                site_id,
                str(req.get("collection", "")),
                str(req.get("record_id", "")),
                requester_id=requester_id,
                is_owner=is_owner,
            )
        if cmd == "site_flag":
            rep_handle = str(req.get("reporter_handle", "")) if is_remote else prof["username"]
            res = agora_sites.flag_record(
                PUBLIC_DIR,
                site_id,
                str(req.get("collection", "")),
                str(req.get("record_id", "")),
                reporter_id=requester_id,
                reporter_handle=rep_handle,
                reason=str(req.get("reason", "")),
                is_owner=is_owner,
            )
            if res.get("ok") and res.get("is_new") and res.get("flag_mailbox"):
                site_name = res.get("site_name") or site_id
                subj = f"[{site_name}] Flagged {res['collection']} ({res['record_id'][:8]})"
                body_lines = [
                    f"Site:       {site_name} ({site_id})",
                    f"Collection: {res['collection']}",
                    f"Record ID:  {res['record_id']}",
                    f"Author:     {res['target_author_handle'] or res['target_author_id'][:12]} ({res['target_author_id'][:16]}...)",
                    f"Flagged by: {rep_handle or requester_id[:12]} ({requester_id[:16]}...)",
                    f"Reason:     {res['reason']}",
                ]
                agora_mail.store_verified_notice(
                    msg_id=f"flag-{res['flag_id']}",
                    sender_id=requester_id,
                    sender_pubkey="",
                    sender_ticket="",
                    sender_handle=rep_handle,
                    mailbox=res["flag_mailbox"],
                    subject=subj,
                    body="\n".join(body_lines),
                    created_at=res["created_at"],
                )
            return res

    if cmd == "services_list":
        return {
            "ok": True,
            "endpoint_id": endpoint_id,
            "services": agora_services.list_services(public_only=is_remote),
        }

    if cmd == "disc_announce":
        if not DISC_MGR.is_active():
            return {"ok": False, "error": "Discovery disabled"}
        if is_remote and remote_id and agora_index.get_block_scope(remote_id) in ("all", "comms"):
            return {"ok": False, "error": "Comms blocked by host"}
        try:
            return DISC_MGR.ingest_announcement(
                req.get("packet"),
                source_key=f"quic:{remote_id or 'local'}",
                source_kind="quic",
                blocked_ids=_blocked_comms_ids(),
                own_endpoint_id=endpoint_id,
                verify_ticket_fn=agora_discovery.extract_ticket_endpoint_id,
            )
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    if cmd == "disc_directory":
        if not DISC_MGR.is_active():
            return {"ok": False, "error": "Discovery disabled"}
        if is_remote and remote_id and agora_index.get_block_scope(remote_id) in ("all", "comms"):
            return {"ok": False, "error": "Comms blocked by host"}
        if is_remote and not DISC_MGR.allow_query(f"q:{remote_id}"):
            return {"ok": False, "error": "Rate limit exceeded"}
        blocked = _blocked_comms_ids()
        lim = max(1, min(int(req.get("limit", 40)), 60))
        return {
            "ok": True,
            "packets": DISC_MGR.list_entries(blocked_ids=blocked, include_packets=True, limit=lim),
        }

    return {"ok": False, "error": f"Unknown peer command: {cmd}"}


_HANDSHAKE_LOG_STATE: dict[str, tuple[float, int]] = {}


def _safe_call_str(obj, attr: str) -> str:
    val = getattr(obj, attr, None)
    try:
        if callable(val):
            val = val()
        return str(val) if val is not None else ""
    except Exception:
        return ""


def _addr_peer_id(addr) -> str:
    return _safe_call_str(addr, "id")


async def _safe_await_str(obj, attr: str, timeout: float = 1.0) -> str:
    val = getattr(obj, attr, None)
    try:
        if callable(val):
            val = val()
        if hasattr(val, "__await__"):
            val = await asyncio.wait_for(val, timeout=timeout)
        return str(val) if val is not None else ""
    except Exception:
        return ""


def _log_handshake_warning(raddr: str, laddr: str, err: Exception) -> None:
    now = time.monotonic()
    msg = repr(err)
    key = f"{raddr}|{msg}"
    last_ts, suppressed = _HANDSHAKE_LOG_STATE.get(key, (0.0, 0))
    if now - last_ts < 30.0:
        _HANDSHAKE_LOG_STATE[key] = (last_ts, suppressed + 1)
        return
    _HANDSHAKE_LOG_STATE[key] = (now, 0)
    if len(_HANDSHAKE_LOG_STATE) > 256:
        oldest = sorted(_HANDSHAKE_LOG_STATE.items(), key=lambda kv: kv[1][0])[:128]
        for k, _ in oldest:
            _HANDSHAKE_LOG_STATE.pop(k, None)
    suffix = f" (suppressed {suppressed} similar)" if suppressed else ""
    print(
        f"[agora-daemon] Incoming handshake ignored from={raddr or '?'} "
        f"local={laddr or '?'}: {msg}{suffix}",
        file=sys.stderr,
        flush=True,
    )


async def _handle_peer_stream(
    stream,
    endpoint_id: str,
    remote_id: str,
    sem: asyncio.Semaphore,
):
    async with sem:
        try:
            recv = stream.recv()
            send = stream.send()
            raw = await asyncio.wait_for(recv.read_to_end(512 * 1024), timeout=15.0)
            req = json.loads(raw.decode("utf-8"))
            resp = process_local_request(req, endpoint_id, is_remote=True, remote_id=remote_id)
            await send.write_all(json.dumps(resp).encode("utf-8"))
            await send.finish()
        except Exception as e:
            print(
                f"[agora-daemon] Peer stream error ({remote_id[:8] or '?'}): {e!r}",
                file=sys.stderr,
                flush=True,
            )


async def handle_peer_connection(incoming, endpoint_id: str):
    raddr = await _safe_await_str(incoming, "remote_addr")
    laddr = await _safe_await_str(incoming, "local_addr")
    try:
        accepting = await incoming.accept()
        conn = await accepting.connect()
    except Exception as e:
        _log_handshake_warning(raddr, laddr, e)
        return

    remote_id = _extract_remote_id(conn)
    alpn = await agora_services.get_connection_alpn(conn)
    if alpn == agora_services.SVC_ALPN:
        await agora_services.handle_service_connection(
            conn,
            remote_id,
            is_blocked=lambda rid: rid in _blocked_comms_ids(),
            is_service_allowed=agora_services.is_quic_service_allowed,
        )
        return
    sem = asyncio.Semaphore(32)
    active_tasks: set[asyncio.Task] = set()
    try:
        while True:
            try:
                stream = await asyncio.wait_for(conn.accept_bi(), timeout=180.0)
            except Exception:
                break
            task = asyncio.create_task(_handle_peer_stream(stream, endpoint_id, remote_id, sem))
            active_tasks.add(task)
            task.add_done_callback(active_tasks.discard)
    finally:
        if active_tasks:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*list(active_tasks), return_exceptions=True),
                    timeout=5.0,
                )
            except Exception:
                pass


class PeerConnectionPool:
    """Reuses authenticated iroh QUIC connections per peer with per-peer dial locking."""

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

    def _drop(self, key: str, expected=None) -> None:
        cur = self._conns.get(key)
        if cur is None:
            return
        if expected is not None and cur[0] is not expected:
            return
        self._conns.pop(key, None)

    async def _get_conn(self, endpoint: iroh.Endpoint, key: str, addr):
        now = time.monotonic()
        entry = self._conns.get(key)
        if entry is not None:
            conn, last_used = entry
            if (now - last_used) <= self._idle_ttl and self._is_alive(conn):
                self._conns[key] = (conn, now)
                return conn
            self._drop(key, conn)

        async with self._lock_for(key):
            now = time.monotonic()
            entry = self._conns.get(key)
            if entry is not None:
                conn, last_used = entry
                if (now - last_used) <= self._idle_ttl and self._is_alive(conn):
                    self._conns[key] = (conn, now)
                    return conn
                self._drop(key, conn)
            conn = await endpoint.connect(addr, ALPN)
            self._conns[key] = (conn, time.monotonic())
            return conn

    async def query(self, endpoint: iroh.Endpoint, ticket_str: str, payload: dict) -> dict:
        ticket = iroh.EndpointTicket.from_string(ticket_str.strip())
        addr = ticket.endpoint_addr()
        key = _addr_peer_id(addr) or ticket_str.strip()
        body = json.dumps(payload).encode("utf-8")

        last_err: Exception | None = None
        for attempt in range(2):
            conn = await self._get_conn(endpoint, key, addr)
            try:
                stream = await conn.open_bi()
                send = stream.send()
                recv = stream.recv()
                await send.write_all(body)
                await send.finish()
                raw = await asyncio.wait_for(recv.read_to_end(MAX_RESPONSE_BYTES), timeout=30.0)
                self._conns[key] = (conn, time.monotonic())
                return json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError:
                raise
            except Exception as e:
                last_err = e
                self._drop(key, conn)
                if attempt == 1:
                    raise
        raise last_err


_PEER_POOL = PeerConnectionPool(idle_ttl=120.0)


async def query_peer(endpoint: iroh.Endpoint, ticket_str: str, payload: dict) -> dict:
    return await _PEER_POOL.query(endpoint, ticket_str, payload)

async def accept_loop(endpoint: iroh.Endpoint, endpoint_id: str):
    while not endpoint.is_closed():
        incoming = await endpoint.accept_next()
        if incoming is None:
            break
        asyncio.create_task(handle_peer_connection(incoming, endpoint_id))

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
            sync_card_snapshot(force=True)
            agora_index.update_peer_metadata(my_id, ticket=my_ticket, handle=prof["username"], bio=prof["bio"])
            resp = {"ok": True, **build_profile_payload(my_id, include_avatar=True)}
        elif cmd == "set_presence":
            prof = load_node_profile()
            if "node_online" in req:
                prof["node_online"] = bool(req["node_online"])
            if "chat_online" in req:
                prof["chat_online"] = bool(req["chat_online"])
            save_node_profile(prof)
            sync_card_snapshot(force=True)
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
        elif cmd == "chat_state":
            resp = CHAT_MGR.get_state_snapshot()
        elif cmd == "chat_create":
            prof = load_node_profile()
            resp = CHAT_MGR.create_room(
                str(req.get("room_id", "")),
                str(req.get("title", "")),
                str(req.get("topic", "")),
                bool(req.get("public", True)),
                my_id,
                prof["username"],
                _current_ticket(endpoint),
            )
        elif cmd == "chat_close":
            resp = CHAT_MGR.close_room(str(req.get("room_id", "")))
        elif cmd == "chat_kick":
            resp = CHAT_MGR.kick_member(
                str(req.get("room_id", "")),
                str(req.get("endpoint_id", "")),
            )
        elif cmd == "chat_discover":
            resolved = _resolve_chat_target(str(req.get("target", "")))
            if not resolved or not resolved.get("ticket"):
                resp = {"ok": False, "error": "Unknown host or invalid EndpointTicket"}
            elif resolved.get("endpoint_id") == my_id:
                prof = load_node_profile()
                resp = CHAT_MGR.remote_list_rooms(my_id, prof["username"])
            elif resolved.get("endpoint_id") and agora_index.get_block_scope(resolved["endpoint_id"]) in ("all", "comms"):
                resp = {"ok": False, "error": "Host is blocked locally"}
            else:
                resp = await query_peer(endpoint, resolved["ticket"], {"cmd": "chat_list"})
        elif cmd == "chat_join":
            room_id = agora_chat.normalize_room_id(str(req.get("room_id", "")))
            resolved = _resolve_chat_target(str(req.get("target", "")))
            if not room_id:
                resp = {"ok": False, "error": "Invalid room ID"}
            elif not resolved or not resolved.get("ticket"):
                resp = {"ok": False, "error": "Unknown host or invalid EndpointTicket"}
            elif resolved.get("endpoint_id") == my_id:
                local_matches = [
                    r for r in CHAT_MGR.get_state_snapshot()["hosted"]
                    if r["room_id"] == room_id
                ]
                if local_matches:
                    r0 = local_matches[0]
                    resp = {"ok": True, "room_key": r0["room_key"], "last_seq": r0["last_seq"]}
                else:
                    resp = {"ok": False, "error": f"Local room '#{room_id}' does not exist."}
            elif resolved.get("endpoint_id") and agora_index.get_block_scope(resolved["endpoint_id"]) in ("all", "comms"):
                resp = {"ok": False, "error": "Host is blocked locally"}
            else:
                prof = load_node_profile()
                peer_resp = await query_peer(
                    endpoint,
                    resolved["ticket"],
                    {
                        "cmd": "chat_join",
                        "room_id": room_id,
                        "sender_handle": prof["username"],
                        "sender_ticket": _current_ticket(endpoint),
                    },
                )
                if not peer_resp.get("ok"):
                    resp = peer_resp
                else:
                    host_eid = str(peer_resp.get("host_id") or resolved.get("endpoint_id") or "")
                    host_label = resolved.get("alias") or peer_resp.get("host_handle") or host_eid[:8]
                    resp = CHAT_MGR.register_joined_remote(host_eid, resolved["ticket"], host_label, peer_resp)
        elif cmd == "chat_leave":
            room_key = str(req.get("room_key", "")).strip()
            info = CHAT_MGR.remove_joined_remote(room_key)
            if info:
                prof = load_node_profile()
                try:
                    await asyncio.wait_for(
                        query_peer(
                            endpoint,
                            info["host_ticket"],
                            {
                                "cmd": "chat_leave",
                                "room_id": info["room_id"],
                                "sender_handle": prof["username"],
                            },
                        ),
                        timeout=4.0,
                    )
                except Exception:
                    pass
            resp = {"ok": True}
        elif cmd == "chat_send":
            room_key = str(req.get("room_key", "")).strip()
            text = str(req.get("text", ""))
            cid = str(req.get("client_msg_id", "")).strip()
            prof = load_node_profile()
            if room_key.startswith("local:"):
                rid = room_key.split(":", 1)[1]
                resp = CHAT_MGR.local_post(
                    rid, my_id, prof["username"], _current_ticket(endpoint), text, cid
                )
            else:
                joined = CHAT_MGR.get_joined_remote(room_key)
                if not joined:
                    resp = {"ok": False, "error": "Not joined to that room"}
                elif joined["closed"]:
                    resp = {"ok": False, "error": "Room is closed"}
                elif agora_index.get_block_scope(joined["host_id"]) in ("all", "comms"):
                    resp = {"ok": False, "error": "Host is blocked locally"}
                else:
                    peer_resp = await query_peer(
                        endpoint,
                        joined["host_ticket"],
                        {
                            "cmd": "chat_post",
                            "room_id": joined["room_id"],
                            "sender_handle": prof["username"],
                            "sender_ticket": _current_ticket(endpoint),
                            "text": text,
                            "client_msg_id": cid,
                        },
                    )
                    if peer_resp.get("ok") and isinstance(peer_resp.get("message"), dict):
                        CHAT_MGR.append_remote_message(room_key, peer_resp["message"])
                    resp = peer_resp
        elif cmd == "mail_delete":
            box = str(req.get("box", "inbox")).lower()
            msg_id = str(req.get("msg_id", "")).strip()
            if not msg_id:
                resp = {"ok": False, "error": "msg_id is required"}
            elif box == "inbox":
                resp = {"ok": True, "box": "inbox", "deleted": agora_mail.delete_inbox(msg_id)}
            elif box == "outbox":
                resp = {"ok": True, "box": "outbox", "deleted": agora_mail.delete_outbox(msg_id)}
            else:
                resp = {"ok": False, "error": f"Unknown mailbox store: {box}"}
        elif cmd == "sites_list":
            resp = {"ok": True, "sites": agora_sites.list_local_sites(PUBLIC_DIR)}
        elif cmd in ("site_info", "site_query", "site_delete"):
            resp = process_local_request(req, my_id, is_remote=False)
        elif cmd == "site_submit":
            prof = load_node_profile()
            envelope = agora_sites.build_signed_submission(
                KEY_PATH.read_bytes(),
                author_id=my_id,
                host_id=my_id,
                site_id=str(req.get("site", "") or req.get("site_id", "")),
                collection=str(req.get("collection", "")),
                data=req.get("data", {}),
                author_handle=prof["username"],
                author_ticket=my_ticket,
            )
            resp = process_local_request(
                {"cmd": "site_submit", "site": envelope["site_id"], "envelope": envelope},
                my_id,
                is_remote=False,
            )
        elif cmd == "site_moderate":
            resp = agora_sites.moderate_record(
                PUBLIC_DIR,
                str(req.get("site", "") or req.get("site_id", "")),
                str(req.get("collection", "")),
                str(req.get("record_id", "")),
                str(req.get("action", "")),
                host_note=str(req.get("host_note", "")),
                data_patch=req.get("data_patch"),
            )
        elif cmd == "site_flag":
            resp = process_local_request(req, my_id, is_remote=False)
        elif cmd == "peer_site_flag":
            target_in = str(req.get("ticket") or req.get("to") or "").strip()
            resolved = _resolve_chat_target(target_in)
            if not resolved or not resolved.get("ticket") or not resolved.get("endpoint_id"):
                resp = {"ok": False, "error": f"Unknown site host or invalid EndpointTicket: {target_in}"}
            elif resolved["endpoint_id"] == my_id:
                resp = process_local_request({**req, "cmd": "site_flag"}, my_id, is_remote=False)
            elif agora_index.get_block_scope(resolved["endpoint_id"]) == "all":
                resp = {"ok": False, "error": "Site host is blocked locally"}
            else:
                prof = load_node_profile()
                resp = await query_peer(
                    endpoint,
                    resolved["ticket"],
                    {
                        "cmd": "site_flag",
                        "site": str(req.get("site", "") or req.get("site_id", "")),
                        "collection": str(req.get("collection", "")),
                        "record_id": str(req.get("record_id", "")),
                        "reason": str(req.get("reason", "")),
                        "reporter_handle": prof["username"],
                    },
                )
        elif cmd == "site_policy":
            resp = agora_sites.update_site_policy(
                PUBLIC_DIR,
                str(req.get("site", "") or req.get("site_id", "")),
                req.get("patch", {}),
                my_id,
            )
        elif cmd == "site_flags":
            resp = agora_sites.list_flags(
                PUBLIC_DIR,
                str(req.get("site", "") or req.get("site_id", "")),
                collection=str(req.get("collection", "")),
                status=str(req.get("status", "open")),
            )
        elif cmd == "site_mod_log":
            resp = agora_sites.list_mod_log(
                PUBLIC_DIR,
                str(req.get("site", "") or req.get("site_id", "")),
                limit=int(req.get("limit", 100)),
            )
        elif cmd == "site_block_author":
            target_eid = str(req.get("endpoint_id", "")).strip()
            if not target_eid or target_eid == my_id:
                resp = {"ok": False, "error": "Invalid target endpoint_id"}
            else:
                scope = str(req.get("scope", "comms"))
                reason = str(req.get("reason", "")).strip()[:200]
                blocked_entry = agora_index.set_block(
                    endpoint_id=target_eid,
                    scope=scope,
                    reason=reason,
                    purge_index=(scope == "all"),
                )
                site_action = str(req.get("site_action", "hide_author")).strip().lower()
                site_id = str(req.get("site", "") or req.get("site_id", "")).strip()
                mod_res = None
                if site_id and site_action in ("hide_author", "purge_author"):
                    mod_res = agora_sites.moderate_record(
                        PUBLIC_DIR, site_id, "", target_eid, site_action, host_note=reason
                    )
                resp = {"ok": True, "blocked": blocked_entry, "site_result": mod_res}
        elif cmd in ("peer_site_info", "peer_site_query", "peer_site_submit", "peer_site_delete"):
            target_in = str(req.get("ticket") or req.get("to") or "").strip()
            resolved = _resolve_chat_target(target_in)
            if not resolved or not resolved.get("ticket") or not resolved.get("endpoint_id"):
                resp = {"ok": False, "error": f"Unknown site host or invalid EndpointTicket: {target_in}"}
            elif resolved["endpoint_id"] == my_id:
                local_cmd = cmd.replace("peer_", "", 1)
                if local_cmd == "site_submit":
                    prof = load_node_profile()
                    envelope = agora_sites.build_signed_submission(
                        KEY_PATH.read_bytes(),
                        author_id=my_id,
                        host_id=my_id,
                        site_id=str(req.get("site", "") or req.get("site_id", "")),
                        collection=str(req.get("collection", "")),
                        data=req.get("data", {}),
                        author_handle=prof["username"],
                        author_ticket=my_ticket,
                    )
                    resp = process_local_request(
                        {"cmd": "site_submit", "site": envelope["site_id"], "envelope": envelope},
                        my_id,
                        is_remote=False,
                    )
                else:
                    resp = process_local_request({**req, "cmd": local_cmd}, my_id, is_remote=False)
            elif agora_index.get_block_scope(resolved["endpoint_id"]) == "all":
                resp = {"ok": False, "error": "Site host is blocked locally"}
            else:
                site_id = str(req.get("site", "") or req.get("site_id", ""))
                if cmd == "peer_site_info":
                    payload = {"cmd": "site_info", "site": site_id}
                elif cmd == "peer_site_query":
                    payload = {
                        "cmd": "site_query",
                        "site": site_id,
                        "collection": str(req.get("collection", "")),
                        "parent_id": str(req.get("parent_id", "")),
                        "record_id": str(req.get("record_id", "")),
                        "filters": req.get("filters"),
                        "order": str(req.get("order", "")),
                        "limit": int(req.get("limit", 100)),
                        "offset": int(req.get("offset", 0)),
                    }
                elif cmd == "peer_site_delete":
                    payload = {
                        "cmd": "site_delete",
                        "site": site_id,
                        "collection": str(req.get("collection", "")),
                        "record_id": str(req.get("record_id", "")),
                    }
                else:
                    prof = load_node_profile()
                    envelope = agora_sites.build_signed_submission(
                        KEY_PATH.read_bytes(),
                        author_id=my_id,
                        host_id=resolved["endpoint_id"],
                        site_id=site_id,
                        collection=str(req.get("collection", "")),
                        data=req.get("data", {}),
                        author_handle=prof["username"],
                        author_ticket=my_ticket,
                    )
                    payload = {"cmd": "site_submit", "site": envelope["site_id"], "envelope": envelope}
                resp = await query_peer(endpoint, resolved["ticket"], payload)
        elif cmd == "services_list":
            resp = {
                "ok": True,
                "endpoint_id": str(endpoint.id()),
                "services": agora_services.list_services(public_only=False),
            }
        elif cmd == "peer_services_list":
            ticket_str = str(req.get("ticket", "")).strip()
            if not ticket_str:
                resp = {"ok": False, "error": "Missing ticket"}
            else:
                resp = await query_peer(endpoint, ticket_str, {"cmd": "services_list"})
        elif cmd == "bundle_sign":
            resp = _sign_bundle_manifest(KEY_PATH.read_bytes(), my_id, str(req.get("manifest_b64") or ""))
        elif cmd == "disc_status":
            resp = DISC_MGR.get_status(node_online=load_node_profile()["node_online"], blocked_ids=_blocked_comms_ids())
        elif cmd == "disc_set":
            try:
                resp = DISC_MGR.set_config(req.get("patch") if isinstance(req.get("patch"), dict) else req)
            except Exception as exc:
                resp = {"ok": False, "error": str(exc)}
        elif cmd == "disc_set_private":
            resp = DISC_MGR.set_private_client(bool(req.get("private_client", False)))
        elif cmd == "disc_list":
            resp = {
                "ok": True,
                "entries": DISC_MGR.list_entries(blocked_ids=_blocked_comms_ids(), limit=int(req.get("limit", 100))),
            }
        elif cmd == "disc_sync":
            resp = await _run_discovery_sync(endpoint, my_id, force_udp=True)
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




def _build_local_disc_packet(endpoint_id: str, ticket: str) -> dict | None:
    prof = load_node_profile()
    if not DISC_MGR.is_active() or not prof["node_online"]:
        return None
    svcs = [s["slug"] for s in agora_services.list_services(public_only=True)][:16]
    return agora_discovery.sign_card_announcement(
        KEY_PATH.read_bytes(),
        endpoint_id=endpoint_id,
        ticket=ticket,
        username=prof["username"],
        bio=prof["bio"],
        public_services=svcs,
        seq=DISC_MGR.next_seq(),
    )


async def _run_discovery_sync(endpoint: iroh.Endpoint, endpoint_id: str, *, force_udp: bool = False) -> dict:
    if not DISC_MGR.is_active():
        return {"ok": False, "error": "Discovery is disabled (or locked off in Private Client mode)"}
    my_ticket = _current_ticket(endpoint)
    blocked = _blocked_comms_ids()
    self_pkt = _build_local_disc_packet(endpoint_id, my_ticket)
    added = 0

    # 1. LAN multicast inside agora-ns
    if DISC_MGR.is_lan_active():
        added += DISC_MGR.poll_lan(
            self_packet=self_pkt,
            own_endpoint_id=endpoint_id,
            blocked_ids=blocked,
            force_send=force_udp,
            verify_ticket_fn=agora_discovery.extract_ticket_endpoint_id,
        )

    # 2. Signed agora/1 PEX gossip with bootstrap + cached peers
    targets = DISC_MGR.get_sync_targets(blocked_ids=blocked, max_targets=8)
    for raw_target in targets:
        resolved = agora_index.resolve_peer(raw_target)
        ticket_str = resolved["ticket"] if resolved and resolved.get("ticket") else raw_target
        if not ticket_str or ticket_str == my_ticket:
            continue
        if resolved and resolved.get("endpoint_id") in blocked:
            continue
        try:
            if self_pkt is not None:
                await asyncio.wait_for(
                    query_peer(endpoint, ticket_str, {"cmd": "disc_announce", "packet": self_pkt}),
                    timeout=6.0,
                )
            dir_resp = await asyncio.wait_for(
                query_peer(endpoint, ticket_str, {"cmd": "disc_directory", "limit": 40}),
                timeout=6.0,
            )
            if dir_resp.get("ok") and isinstance(dir_resp.get("packets"), list):
                for pkt in dir_resp["packets"][:40]:
                    ir = DISC_MGR.ingest_announcement(
                        pkt,
                        source_key=f"pex:{ticket_str[:24]}",
                        source_kind="quic",
                        blocked_ids=blocked,
                        own_endpoint_id=endpoint_id,
                        verify_ticket_fn=agora_discovery.extract_ticket_endpoint_id,
                    )
                    if ir.get("ok") and not ir.get("ignored"):
                        added += 1
        except Exception:
            continue

    # 3. Optional BEP-5 Mainline DHT cycle in worker thread
    if DISC_MGR.is_dht_active():
        added += await asyncio.to_thread(
            DISC_MGR.run_dht_cycle_blocking,
            self_packet=self_pkt,
            own_endpoint_id=endpoint_id,
            blocked_ids=blocked,
            verify_ticket_fn=agora_discovery.extract_ticket_endpoint_id,
        )

    DISC_MGR.mark_sync()
    return {"ok": True, "added": added, "cached_count": len(DISC_MGR.list_entries(blocked_ids=blocked))}


async def discovery_loop(endpoint: iroh.Endpoint, endpoint_id: str):
    last_gossip = 0.0
    while not endpoint.is_closed():
        await asyncio.sleep(1.0)
        if not DISC_MGR.is_active():
            DISC_MGR.poll_lan(self_packet=None, own_endpoint_id=endpoint_id, blocked_ids=set())
            continue
        blocked = _blocked_comms_ids()
        if DISC_MGR.is_lan_active():
            self_pkt = _build_local_disc_packet(endpoint_id, _current_ticket(endpoint))
            DISC_MGR.poll_lan(
                self_packet=self_pkt,
                own_endpoint_id=endpoint_id,
                blocked_ids=blocked,
                force_send=False,
                verify_ticket_fn=agora_discovery.extract_ticket_endpoint_id,
            )
        st = DISC_MGR.get_status(node_online=load_node_profile()["node_online"], blocked_ids=blocked)
        interval = float(st["announce_interval_sec"])
        now = time.monotonic()
        if (now - last_gossip) >= interval:
            last_gossip = now
            try:
                await _run_discovery_sync(endpoint, endpoint_id, force_udp=False)
            except Exception:
                pass


async def chat_sync_loop(endpoint: iroh.Endpoint):
    while not endpoint.is_closed():
        await asyncio.sleep(0.5)
        due = CHAT_MGR.due_remote_polls()
        if not due:
            continue
        prof = load_node_profile()
        my_ticket = _current_ticket(endpoint)

        async def _poll_one(item: dict):
            rk = item["room_key"]
            joined = CHAT_MGR.get_joined_remote(rk)
            if not joined:
                return
            if agora_index.get_block_scope(joined["host_id"]) in ("all", "comms"):
                CHAT_MGR.apply_remote_poll(rk, {"ok": False, "error": "Host blocked locally"})
                return
            try:
                r = await asyncio.wait_for(
                    query_peer(
                        endpoint,
                        item["host_ticket"],
                        {
                            "cmd": "chat_poll",
                            "room_id": item["room_id"],
                            "sender_handle": prof["username"],
                            "sender_ticket": my_ticket,
                            "since_seq": item["since_seq"],
                        },
                    ),
                    timeout=8.0,
                )
                CHAT_MGR.apply_remote_poll(rk, r, interval_sec=1.5)
            except Exception as e:
                CHAT_MGR.apply_remote_poll(rk, {"ok": False, "error": str(e) or repr(e)})

        await asyncio.gather(*(_poll_one(it) for it in due), return_exceptions=True)


async def main():
    agora_index.init_db()
    agora_mail.init_db()
    agora_sites.init_storage()
    agora_services.init_storage()
    DISC_MGR.init_storage()
    sync_card_snapshot(force=True)
    sk = load_or_create_key()
    prof = load_node_profile()

    builder = iroh.EndpointBuilder()
    builder = builder.apply_n0() or builder
    builder = builder.secret_key(sk.to_bytes()) or builder
    builder = builder.alpns([ALPN, agora_services.SVC_ALPN]) or builder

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
    svc_bridge = await agora_services.start_bridge_server(endpoint)

    p2p_task = asyncio.create_task(accept_loop(endpoint, my_id))
    mail_task = asyncio.create_task(outbox_delivery_loop(endpoint))
    chat_task = asyncio.create_task(chat_sync_loop(endpoint))
    card_task = asyncio.create_task(card_snapshot_loop(endpoint))
    disc_task = asyncio.create_task(discovery_loop(endpoint, my_id))
    async with server, svc_bridge:
        await asyncio.gather(
            server.serve_forever(),
            svc_bridge.serve_forever(),
            p2p_task,
            mail_task,
            chat_task,
            card_task,
            disc_task,
        )


if __name__ == "__main__":
    asyncio.run(main())