import re
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field

ROOM_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
CTRL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

MAX_HOSTED_ROOMS = 25
MAX_JOINED_ROOMS = 25
MAX_MESSAGES_PER_ROOM = 200
MAX_MEMBERS_PER_ROOM = 100
MAX_MESSAGE_LEN = 2000
MAX_TITLE_LEN = 64
MAX_TOPIC_LEN = 160
MAX_HANDLE_LEN = 32
INITIAL_HISTORY_LIMIT = 50
MEMBER_TTL_SEC = 90.0
RATE_WINDOW_SEC = 5.0
RATE_MAX_MSGS = 10


def normalize_room_id(raw: str) -> str:
    slug = str(raw or "").strip().lstrip("#").lower().replace(" ", "-")
    return slug if ROOM_ID_RE.match(slug) else ""


def clean_handle(raw: str, fallback: str = "peer") -> str:
    text = str(raw or "").replace("\r", " ").replace("\n", " ").replace("\t", " ")
    text = CTRL_CHARS_RE.sub("", text).strip()
    return text[:MAX_HANDLE_LEN] if text else fallback


def clean_text(raw: str, max_len: int = MAX_MESSAGE_LEN) -> str:
    text = str(raw or "").replace("\r\n", "\n").replace("\r", "\n")
    text = CTRL_CHARS_RE.sub("", text).strip()
    return text[:max_len]


def make_room_key(host_id: str, room_id: str, is_local: bool = False) -> str:
    if is_local:
        return f"local:{room_id}"
    return f"{host_id}:{room_id}"


@dataclass
class HostedRoom:
    room_id: str
    title: str
    topic: str
    public: bool
    host_id: str
    host_handle: str
    host_ticket: str
    created_at: int
    last_seq: int = 0
    messages: deque = field(default_factory=lambda: deque(maxlen=MAX_MESSAGES_PER_ROOM))
    members: dict[str, dict] = field(default_factory=dict)
    kicked: set[str] = field(default_factory=set)
    rate_log: dict[str, deque] = field(default_factory=dict)

    def append_message(
        self,
        sender_id: str,
        sender_handle: str,
        sender_ticket: str,
        text: str,
        kind: str = "chat",
        client_msg_id: str = "",
    ) -> dict:
        self.last_seq += 1
        msg = {
            "seq": self.last_seq,
            "msg_id": client_msg_id[:64] if client_msg_id else uuid.uuid4().hex,
            "sender_id": sender_id,
            "sender_handle": sender_handle,
            "sender_ticket": sender_ticket,
            "text": text,
            "ts": int(time.time()),
            "kind": kind,
        }
        self.messages.append(msg)
        return msg

    def find_dup(self, sender_id: str, client_msg_id: str) -> dict | None:
        if not client_msg_id:
            return None
        cid = client_msg_id[:64]
        for msg in reversed(self.messages):
            if msg["kind"] == "chat" and msg["sender_id"] == sender_id and msg["msg_id"] == cid:
                return msg
        return None

    def check_rate_limit(self, sender_id: str, now: float) -> bool:
        dq = self.rate_log.get(sender_id)
        if dq is None:
            dq = deque()
            self.rate_log[sender_id] = dq
        while dq and (now - dq[0]) > RATE_WINDOW_SEC:
            dq.popleft()
        if len(dq) >= RATE_MAX_MSGS:
            return False
        dq.append(now)
        return True

    def touch_member(self, eid: str, handle: str, ticket: str, now: float) -> bool:
        is_new = eid not in self.members
        if is_new and len(self.members) >= MAX_MEMBERS_PER_ROOM:
            return False
        self.members[eid] = {
            "endpoint_id": eid,
            "handle": handle,
            "ticket": ticket if ticket else self.members.get(eid, {}).get("ticket", ""),
            "is_host": eid == self.host_id,
            "last_seen": now,
        }
        return is_new

    def prune_stale(self, now: float) -> None:
        stale = [
            eid for eid, m in self.members.items()
            if not m.get("is_host") and (now - m.get("last_seen", now)) > MEMBER_TTL_SEC
        ]
        for eid in stale:
            info = self.members.pop(eid, None)
            if info:
                self.append_message("system", "system", "", f"{info['handle']} timed out.", kind="system")
            self.rate_log.pop(eid, None)

    def public_members(self) -> list[dict]:
        items = [
            {
                "endpoint_id": m["endpoint_id"],
                "handle": m["handle"],
                "ticket": m.get("ticket", ""),
                "is_host": bool(m.get("is_host")),
            }
            for m in self.members.values()
        ]
        items.sort(key=lambda m: (not m["is_host"], m["handle"].lower()))
        return items

    def summary(self) -> dict:
        return {
            "room_id": self.room_id,
            "room_key": make_room_key(self.host_id, self.room_id, is_local=True),
            "title": self.title,
            "topic": self.topic,
            "public": self.public,
            "host_id": self.host_id,
            "host_handle": self.host_handle,
            "member_count": len(self.members),
            "message_count": len(self.messages),
            "last_seq": self.last_seq,
            "created_at": self.created_at,
        }


@dataclass
class JoinedRemoteRoom:
    room_key: str
    room_id: str
    host_id: str
    host_ticket: str
    host_label: str
    title: str
    topic: str
    joined_at: int
    last_seq: int = 0
    messages: deque = field(default_factory=lambda: deque(maxlen=MAX_MESSAGES_PER_ROOM))
    members: list[dict] = field(default_factory=list)
    last_poll_ok: bool = True
    last_error: str = ""
    closed: bool = False
    next_poll_at: float = 0.0
    reset_counter: int = 0

    def merge_messages(self, incoming: list[dict], reset: bool = False) -> None:
        if reset:
            self.messages.clear()
            self.last_seq = 0
            self.reset_counter += 1
        existing_seqs = {m["seq"] for m in self.messages}
        for raw in incoming:
            seq = int(raw.get("seq", 0))
            if seq <= 0 or seq in existing_seqs:
                continue
            self.messages.append(raw)
            existing_seqs.add(seq)
            if seq > self.last_seq:
                self.last_seq = seq


class ChatManager:
    """Thread-safe RAM-only P2P chat room state manager (zero disk persistence)."""

    def __init__(self):
        self._lock = threading.RLock()
        self._hosted: dict[str, HostedRoom] = {}
        self._joined: dict[str, JoinedRemoteRoom] = {}

    # --- Host lifecycle ---
    def create_room(
        self,
        room_id: str,
        title: str,
        topic: str,
        public: bool,
        host_id: str,
        host_handle: str,
        host_ticket: str,
    ) -> dict:
        rid = normalize_room_id(room_id)
        if not rid:
            return {
                "ok": False,
                "error": "Room ID must be 1-32 chars: lowercase letters, digits, '-' or '_'.",
            }
        clean_title = clean_text(title, MAX_TITLE_LEN) or f"#{rid}"
        clean_topic = clean_text(topic, MAX_TOPIC_LEN)
        h_name = clean_handle(host_handle, "host")
        now = time.time()

        with self._lock:
            if rid in self._hosted:
                return {"ok": False, "error": f"Room '#{rid}' is already hosted."}
            if len(self._hosted) >= MAX_HOSTED_ROOMS:
                return {"ok": False, "error": f"Hosted room limit reached ({MAX_HOSTED_ROOMS})."}
            room = HostedRoom(
                room_id=rid,
                title=clean_title,
                topic=clean_topic,
                public=bool(public),
                host_id=host_id,
                host_handle=h_name,
                host_ticket=host_ticket,
                created_at=int(now),
            )
            room.touch_member(host_id, h_name, host_ticket, now)
            room.append_message("system", "system", "", f"Room #{rid} created (RAM-only).", kind="system")
            self._hosted[rid] = room
            return {"ok": True, "room": room.summary()}

    def close_room(self, room_id: str) -> dict:
        rid = normalize_room_id(room_id)
        with self._lock:
            removed = self._hosted.pop(rid, None)
            if not removed:
                return {"ok": False, "error": f"Hosted room '#{rid}' not found."}
            return {"ok": True, "room_id": rid}

    def kick_member(self, room_id: str, target_id: str) -> dict:
        rid = normalize_room_id(room_id)
        tid = str(target_id or "").strip()
        with self._lock:
            room = self._hosted.get(rid)
            if not room:
                return {"ok": False, "error": f"Hosted room '#{rid}' not found."}
            if not tid or tid == room.host_id:
                return {"ok": False, "error": "Cannot kick the room host."}
            info = room.members.pop(tid, None)
            room.kicked.add(tid)
            room.rate_log.pop(tid, None)
            who = info["handle"] if info else tid[:8]
            room.append_message("system", "system", "", f"{who} was kicked by host.", kind="system")
            return {"ok": True, "kicked": tid}

    def list_hosted_rooms(self, public_only: bool = False) -> list[dict]:
        now = time.time()
        with self._lock:
            out = []
            for room in sorted(self._hosted.values(), key=lambda r: r.room_id):
                room.prune_stale(now)
                if public_only and not room.public:
                    continue
                out.append(room.summary())
            return out

    # --- Host local post (host chatting in their own room) ---
    def local_post(
        self,
        room_id: str,
        host_id: str,
        host_handle: str,
        host_ticket: str,
        text: str,
        client_msg_id: str = "",
    ) -> dict:
        rid = normalize_room_id(room_id)
        body = clean_text(text, MAX_MESSAGE_LEN)
        if not body:
            return {"ok": False, "error": "Message cannot be empty."}
        h_name = clean_handle(host_handle, "host")
        now = time.time()

        with self._lock:
            room = self._hosted.get(rid)
            if not room:
                return {"ok": False, "error": f"Hosted room '#{rid}' not found."}
            room.host_handle = h_name
            room.host_ticket = host_ticket
            room.touch_member(host_id, h_name, host_ticket, now)
            dup = room.find_dup(host_id, client_msg_id)
            if dup is not None:
                return {"ok": True, "message": dup, "last_seq": room.last_seq}
            msg = room.append_message(host_id, h_name, host_ticket, body, "chat", client_msg_id)
            return {"ok": True, "message": msg, "last_seq": room.last_seq}

    # --- Remote peer RPC handlers (caller verifies chat_online + blocklist + remote_id) ---
    def remote_list_rooms(self, host_id: str, host_handle: str) -> dict:
        rooms = self.list_hosted_rooms(public_only=True)
        return {
            "ok": True,
            "host_id": host_id,
            "host_handle": clean_handle(host_handle, "host"),
            "rooms": rooms,
        }

    def remote_join(
        self,
        room_id: str,
        sender_id: str,
        sender_handle: str,
        sender_ticket: str = "",
    ) -> dict:
        rid = normalize_room_id(room_id)
        if not rid:
            return {"ok": False, "error": "Invalid room ID."}
        handle = clean_handle(sender_handle, sender_id[:8] or "peer")
        now = time.time()

        with self._lock:
            room = self._hosted.get(rid)
            if not room:
                return {"ok": False, "error": f"Room '#{rid}' does not exist.", "code": "room_closed"}
            if sender_id in room.kicked:
                return {"ok": False, "error": "You have been kicked from this room.", "code": "kicked"}
            room.prune_stale(now)
            was_new = sender_id not in room.members
            if was_new and len(room.members) >= MAX_MEMBERS_PER_ROOM:
                return {"ok": False, "error": "Room is full."}
            room.touch_member(sender_id, handle, sender_ticket, now)
            if was_new:
                room.append_message("system", "system", "", f"{handle} joined #{rid}.", kind="system")
            recent = list(room.messages)[-INITIAL_HISTORY_LIMIT:]
            return {
                "ok": True,
                "room_id": room.room_id,
                "title": room.title,
                "topic": room.topic,
                "host_id": room.host_id,
                "host_handle": room.host_handle,
                "last_seq": room.last_seq,
                "messages": recent,
                "members": room.public_members(),
            }

    def remote_poll(
        self,
        room_id: str,
        sender_id: str,
        sender_handle: str,
        sender_ticket: str = "",
        since_seq: int = 0,
    ) -> dict:
        rid = normalize_room_id(room_id)
        handle = clean_handle(sender_handle, sender_id[:8] or "peer")
        try:
            since = max(0, int(since_seq))
        except Exception:
            since = 0
        now = time.time()

        with self._lock:
            room = self._hosted.get(rid)
            if not room:
                return {"ok": False, "error": f"Room '#{rid}' closed by host.", "code": "room_closed"}
            if sender_id in room.kicked:
                return {"ok": False, "error": "You have been kicked from this room.", "code": "kicked"}
            room.prune_stale(now)
            was_new = sender_id not in room.members
            room.touch_member(sender_id, handle, sender_ticket, now)
            if was_new:
                room.append_message("system", "system", "", f"{handle} rejoined #{rid}.", kind="system")

            reset = False
            if since > room.last_seq:
                reset = True
                msgs = list(room.messages)[-INITIAL_HISTORY_LIMIT:]
            elif since == 0:
                msgs = list(room.messages)[-INITIAL_HISTORY_LIMIT:]
            else:
                msgs = [m for m in room.messages if m["seq"] > since]

            return {
                "ok": True,
                "room_id": room.room_id,
                "title": room.title,
                "topic": room.topic,
                "host_id": room.host_id,
                "host_handle": room.host_handle,
                "last_seq": room.last_seq,
                "reset": reset,
                "messages": msgs,
                "members": room.public_members(),
            }

    def remote_post(
        self,
        room_id: str,
        sender_id: str,
        sender_handle: str,
        sender_ticket: str,
        text: str,
        client_msg_id: str = "",
    ) -> dict:
        rid = normalize_room_id(room_id)
        body = clean_text(text, MAX_MESSAGE_LEN)
        if not body:
            return {"ok": False, "error": "Message cannot be empty."}
        handle = clean_handle(sender_handle, sender_id[:8] or "peer")
        now = time.time()

        with self._lock:
            room = self._hosted.get(rid)
            if not room:
                return {"ok": False, "error": f"Room '#{rid}' closed by host.", "code": "room_closed"}
            if sender_id in room.kicked:
                return {"ok": False, "error": "You have been kicked from this room.", "code": "kicked"}
            dup = room.find_dup(sender_id, client_msg_id)
            if dup is not None:
                return {"ok": True, "message": dup, "last_seq": room.last_seq}
            if not room.check_rate_limit(sender_id, now):
                return {"ok": False, "error": "Rate limit exceeded — slow down briefly."}
            was_new = sender_id not in room.members
            room.touch_member(sender_id, handle, sender_ticket, now)
            if was_new:
                room.append_message("system", "system", "", f"{handle} joined #{rid}.", kind="system")
            msg = room.append_message(sender_id, handle, sender_ticket, body, "chat", client_msg_id)
            return {"ok": True, "message": msg, "last_seq": room.last_seq}

    def remote_leave(self, room_id: str, sender_id: str, sender_handle: str = "") -> dict:
        rid = normalize_room_id(room_id)
        with self._lock:
            room = self._hosted.get(rid)
            if not room:
                return {"ok": True}
            info = room.members.pop(sender_id, None)
            room.rate_log.pop(sender_id, None)
            if info:
                who = info["handle"] or clean_handle(sender_handle, sender_id[:8] or "peer")
                room.append_message("system", "system", "", f"{who} left #{rid}.", kind="system")
            return {"ok": True}

    # --- Client joined remote room registry ---
    def register_joined_remote(
        self,
        host_id: str,
        host_ticket: str,
        host_label: str,
        join_resp: dict,
    ) -> dict:
        rid = normalize_room_id(join_resp.get("room_id", ""))
        hid = str(join_resp.get("host_id") or host_id or "").strip()
        if not rid or not hid:
            return {"ok": False, "error": "Host returned incomplete room metadata."}
        room_key = make_room_key(hid, rid, is_local=False)
        now = time.time()

        with self._lock:
            if room_key not in self._joined and len(self._joined) >= MAX_JOINED_ROOMS:
                return {"ok": False, "error": f"Joined room limit reached ({MAX_JOINED_ROOMS})."}
            entry = JoinedRemoteRoom(
                room_key=room_key,
                room_id=rid,
                host_id=hid,
                host_ticket=host_ticket,
                host_label=clean_handle(host_label or join_resp.get("host_handle") or hid[:8]),
                title=clean_text(join_resp.get("title", ""), MAX_TITLE_LEN) or f"#{rid}",
                topic=clean_text(join_resp.get("topic", ""), MAX_TOPIC_LEN),
                joined_at=int(now),
                members=list(join_resp.get("members", [])),
                last_poll_ok=True,
                last_error="",
                closed=False,
                next_poll_at=time.monotonic() + 1.5,
            )
            entry.merge_messages(join_resp.get("messages", []), reset=True)
            entry.last_seq = max(entry.last_seq, int(join_resp.get("last_seq", 0) or 0))
            self._joined[room_key] = entry
            return {"ok": True, "room_key": room_key, "last_seq": entry.last_seq}

    def get_joined_remote(self, room_key: str) -> dict | None:
        with self._lock:
            r = self._joined.get(room_key)
            if not r:
                return None
            return {
                "room_key": r.room_key,
                "room_id": r.room_id,
                "host_id": r.host_id,
                "host_ticket": r.host_ticket,
                "host_label": r.host_label,
                "last_seq": r.last_seq,
                "closed": r.closed,
            }

    def remove_joined_remote(self, room_key: str) -> dict | None:
        with self._lock:
            r = self._joined.pop(room_key, None)
            if not r:
                return None
            return {
                "room_key": r.room_key,
                "room_id": r.room_id,
                "host_ticket": r.host_ticket,
            }

    def due_remote_polls(self, now: float | None = None) -> list[dict]:
        t = time.monotonic() if now is None else now
        with self._lock:
            due = []
            for r in self._joined.values():
                if r.closed or t < r.next_poll_at:
                    continue
                due.append({
                    "room_key": r.room_key,
                    "room_id": r.room_id,
                    "host_ticket": r.host_ticket,
                    "since_seq": r.last_seq,
                })
            return due

    def apply_remote_poll(self, room_key: str, resp: dict, interval_sec: float = 1.5) -> None:
        now = time.monotonic()
        with self._lock:
            r = self._joined.get(room_key)
            if not r:
                return
            if not resp.get("ok"):
                err = str(resp.get("error", "Host error"))
                code = str(resp.get("code", ""))
                r.last_poll_ok = False
                r.last_error = err
                if code in ("room_closed", "kicked"):
                    r.closed = True
                    r.next_poll_at = now + 30.0
                else:
                    r.next_poll_at = now + 5.0
                return
            r.title = clean_text(resp.get("title", r.title), MAX_TITLE_LEN) or r.title
            r.topic = clean_text(resp.get("topic", r.topic), MAX_TOPIC_LEN)
            r.members = list(resp.get("members", r.members))
            r.merge_messages(resp.get("messages", []), reset=bool(resp.get("reset")))
            r.last_seq = max(r.last_seq, int(resp.get("last_seq", 0) or 0))
            r.last_poll_ok = True
            r.last_error = ""
            r.closed = False
            r.next_poll_at = now + interval_sec

    def append_remote_message(self, room_key: str, msg: dict) -> None:
        with self._lock:
            r = self._joined.get(room_key)
            if not r or not isinstance(msg, dict):
                return
            r.merge_messages([msg], reset=False)

    # --- UI snapshot (pure local RAM read) ---
    def get_state_snapshot(self) -> dict:
        now = time.time()
        with self._lock:
            hosted_out = []
            for room in sorted(self._hosted.values(), key=lambda x: x.room_id):
                room.prune_stale(now)
                hosted_out.append({
                    "room_key": make_room_key(room.host_id, room.room_id, is_local=True),
                    "room_id": room.room_id,
                    "title": room.title,
                    "topic": room.topic,
                    "public": room.public,
                    "is_host": True,
                    "host_id": room.host_id,
                    "host_ticket": room.host_ticket,
                    "host_label": room.host_handle,
                    "last_seq": room.last_seq,
                    "reset_counter": 0,
                    "connected": True,
                    "closed": False,
                    "error": "",
                    "members": room.public_members(),
                    "messages": list(room.messages),
                })

            joined_out = []
            for r in sorted(self._joined.values(), key=lambda x: (x.host_label.lower(), x.room_id)):
                joined_out.append({
                    "room_key": r.room_key,
                    "room_id": r.room_id,
                    "title": r.title,
                    "topic": r.topic,
                    "public": True,
                    "is_host": False,
                    "host_id": r.host_id,
                    "host_ticket": r.host_ticket,
                    "host_label": r.host_label,
                    "last_seq": r.last_seq,
                    "reset_counter": r.reset_counter,
                    "connected": r.last_poll_ok and not r.closed,
                    "closed": r.closed,
                    "error": r.last_error,
                    "members": list(r.members),
                    "messages": list(r.messages),
                })

            return {"ok": True, "hosted": hosted_out, "joined": joined_out}