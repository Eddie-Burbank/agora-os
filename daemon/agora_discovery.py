"""Opt-in decentralized agora-card discovery (agora/1 PEX, LAN multicast, optional BEP-5 DHT)."""

from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import os
import re
import secrets
import socket
import stat
import struct
import sys
import tempfile
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable

try:
    import iroh
except ImportError:
    iroh = None  # type: ignore[assignment]

FORMAT_TAG = "agora-disc-v1"
DOMAIN_PREFIX = b"AGORA-DISC-v1\x00"
UDP_MAGIC = b"AGD1"

DISC_DIR = Path("/var/lib/agora/discovery")
DISC_CONFIG_PATH = DISC_DIR / "config.json"

MCAST_GROUP = "239.255.77.88"
MCAST_PORT = 44788
DHT_INFO_HASH = hashlib.sha1(b"agora-os:card-directory:v1").digest()
DHT_ROUTERS = (
    ("router.bittorrent.com", 6881),
    ("dht.transmissionbt.com", 6881),
    ("router.utorrent.com", 6881),
)

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
CTRL_OR_BIDI_RE = re.compile(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]")

PAYLOAD_KEYS = frozenset({
    "format", "version", "endpoint_id", "ticket", "username",
    "bio", "services", "ts", "ttl", "seq",
})
PACKET_KEYS = frozenset({"payload", "sig_b64"})

MAX_PACKET_BYTES = 1400
MAX_TICKET_LEN = 900
MAX_USERNAME_LEN = 32
MAX_BIO_LEN = 160
MAX_SERVICES = 16
MAX_ENTRIES = 200
MAX_BOOTSTRAP = 16
DEFAULT_TTL_SEC = 900
MAX_TTL_SEC = 1800
FUTURE_SKEW_SEC = 300
MIN_ANNOUNCE_INTERVAL = 30
MAX_ANNOUNCE_INTERVAL = 600
DEFAULT_ANNOUNCE_INTERVAL = 60

RATE_WINDOW_SEC = 60.0
RATE_MAX_PER_SENDER = 10
RATE_MAX_UDP_GLOBAL = 60
RATE_MAX_TRACKED = 512

DEFAULT_CONFIG: dict[str, Any] = {
    "version": 1,
    "enabled": False,
    "lan_enabled": False,
    "dht_enabled": False,
    "private_client": False,
    "bootstrap_peers": [],
    "announce_interval_sec": DEFAULT_ANNOUNCE_INTERVAL,
}


class DiscoveryError(Exception):
    """Validation or policy failure in discovery layer."""


def _clean_text(raw: str, max_len: int) -> str:
    s = CTRL_OR_BIDI_RE.sub(" ", raw or "")
    s = re.sub(r"\s+", " ", s).strip()
    return s[:max_len]


def _reject_dup_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise DiscoveryError(f"Duplicate JSON key: {k!r}")
        out[k] = v
    return out


def canonical_json_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


# ── Ed25519 Helpers (cryptography preferred, PyNaCl fallback) ─────────────────
def ed25519_sign(seed: bytes, msg: bytes) -> bytes:
    if len(seed) != 32:
        raise DiscoveryError("Invalid 32-byte Ed25519 secret key")
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        return Ed25519PrivateKey.from_private_bytes(seed).sign(msg)
    except ImportError:
        from nacl.signing import SigningKey
        return SigningKey(seed).sign(msg).signature


def ed25519_verify(pubkey: bytes, sig: bytes, msg: bytes) -> bool:
    if len(pubkey) != 32 or len(sig) != 64:
        return False
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        try:
            Ed25519PublicKey.from_public_bytes(pubkey).verify(sig, msg)
            return True
        except InvalidSignature:
            return False
    except ImportError:
        from nacl.exceptions import BadSignatureError
        from nacl.signing import VerifyKey
        try:
            VerifyKey(pubkey).verify(msg, sig)
            return True
        except BadSignatureError:
            return False


def extract_ticket_endpoint_id(ticket_str: str) -> str:
    t = (ticket_str or "").strip()
    if not t or len(t) > MAX_TICKET_LEN or iroh is None:
        return ""
    try:
        addr = iroh.EndpointTicket.from_string(t).endpoint_addr()
        val = getattr(addr, "id", None)
        if callable(val):
            val = val()
        return str(val or "").strip().lower()
    except Exception:
        return ""


# ── Minimal Bounded Bencode (for optional BEP-5 Mainline DHT) ─────────────────
def bencode_encode(val: Any) -> bytes:
    if isinstance(val, int) and not isinstance(val, bool):
        return f"i{val}e".encode("ascii")
    if isinstance(val, bytes):
        return f"{len(val)}:".encode("ascii") + val
    if isinstance(val, str):
        b = val.encode("utf-8")
        return f"{len(b)}:".encode("ascii") + b
    if isinstance(val, list):
        return b"l" + b"".join(bencode_encode(x) for x in val) + b"e"
    if isinstance(val, dict):
        items = sorted(
            ((k.encode("utf-8") if isinstance(k, str) else bytes(k)), v)
            for k, v in val.items()
        )
        return b"d" + b"".join(bencode_encode(k) + bencode_encode(v) for k, v in items) + b"e"
    raise DiscoveryError(f"Unsupported bencode type: {type(val).__name__}")


def bencode_decode(raw: bytes, *, max_depth: int = 8, max_items: int = 64) -> Any:
    if not isinstance(raw, (bytes, bytearray)) or len(raw) > 8192:
        raise DiscoveryError("Invalid or oversized bencode frame")
    data = bytes(raw)
    n = len(data)

    def _parse(pos: int, depth: int) -> tuple[Any, int]:
        if depth > max_depth or pos >= n:
            raise DiscoveryError("Bencode depth exceeded or truncated")
        ch = data[pos : pos + 1]
        if ch == b"i":
            end = data.find(b"e", pos + 1)
            if end == -1 or end == pos + 1:
                raise DiscoveryError("Malformed bencode integer")
            num_b = data[pos + 1 : end]
            if num_b == b"-0" or (num_b.startswith(b"0") and len(num_b) > 1) or (num_b.startswith(b"-0") and len(num_b) > 2):
                raise DiscoveryError("Invalid bencode integer encoding")
            try:
                return int(num_b.decode("ascii")), end + 1
            except Exception as exc:
                raise DiscoveryError("Invalid bencode integer") from exc
        if ch == b"l":
            pos += 1
            out: list[Any] = []
            while pos < n and data[pos : pos + 1] != b"e":
                if len(out) >= max_items:
                    raise DiscoveryError("Bencode list too large")
                item, pos = _parse(pos, depth + 1)
                out.append(item)
            if pos >= n:
                raise DiscoveryError("Unterminated bencode list")
            return out, pos + 1
        if ch == b"d":
            pos += 1
            out_d: dict[bytes, Any] = {}
            while pos < n and data[pos : pos + 1] != b"e":
                if len(out_d) >= max_items:
                    raise DiscoveryError("Bencode dict too large")
                if not data[pos : pos + 1].isdigit():
                    raise DiscoveryError("Bencode dict key must be byte string")
                k, pos = _parse(pos, depth + 1)
                if not isinstance(k, bytes):
                    raise DiscoveryError("Bencode dict key invalid")
                v, pos = _parse(pos, depth + 1)
                out_d[k] = v
            if pos >= n:
                raise DiscoveryError("Unterminated bencode dict")
            return out_d, pos + 1
        if ch.isdigit():
            colon = data.find(b":", pos)
            if colon == -1:
                raise DiscoveryError("Malformed bencode string length")
            len_b = data[pos:colon]
            if len_b.startswith(b"0") and len(len_b) > 1:
                raise DiscoveryError("Invalid bencode string length")
            try:
                slen = int(len_b.decode("ascii"))
            except Exception as exc:
                raise DiscoveryError("Invalid bencode string length") from exc
            if slen < 0 or slen > 2048 or colon + 1 + slen > n:
                raise DiscoveryError("Bencode string out of bounds")
            return data[colon + 1 : colon + 1 + slen], colon + 1 + slen
        raise DiscoveryError("Unexpected bencode token")

    val, end_pos = _parse(0, 0)
    if end_pos != n:
        raise DiscoveryError("Trailing bytes in bencode frame")
    return val


def _is_routable_public_ipv4(ip_str: str) -> bool:
    try:
        ip = ipaddress.IPv4Address(ip_str)
    except ValueError:
        return False
    return ip.is_global and not (ip.is_multicast or ip.is_loopback or ip.is_link_local or ip.is_reserved)


def _unpack_compact_peers(values: Any) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    if not isinstance(values, list):
        return out
    for item in values[:32]:
        if isinstance(item, bytes) and len(item) == 6:
            ip_s = socket.inet_ntop(socket.AF_INET, item[:4])
            port = struct.unpack("!H", item[4:6])[0]
            if 1024 <= port <= 65535 and _is_routable_public_ipv4(ip_s):
                out.append((ip_s, port))
    return out


def _unpack_compact_nodes(nodes_b: Any) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    if not isinstance(nodes_b, bytes):
        return out
    usable = (len(nodes_b) // 26) * 26
    for off in range(0, min(usable, 26 * 16), 26):
        ip_s = socket.inet_ntop(socket.AF_INET, nodes_b[off + 20 : off + 24])
        port = struct.unpack("!H", nodes_b[off + 24 : off + 26])[0]
        if 1024 <= port <= 65535 and _is_routable_public_ipv4(ip_s):
            out.append((ip_s, port))
    return out


def _is_safe_udp_reply(raw: bytes) -> bool:
    return raw.startswith(UDP_MAGIC) and len(raw) <= MAX_PACKET_BYTES


# ── Announcement Signing & Verification ───────────────────────────────────────
def sign_card_announcement(
    sk_bytes: bytes,
    *,
    endpoint_id: str,
    ticket: str,
    username: str,
    bio: str,
    public_services: list[str],
    now_ts: int | None = None,
    seq: int | None = None,
) -> dict[str, Any]:
    eid = (endpoint_id or "").strip().lower()
    if not HEX64_RE.fullmatch(eid):
        raise DiscoveryError("Invalid local endpoint_id")
    clean_ticket = (ticket or "").strip()
    if not clean_ticket or len(clean_ticket) > MAX_TICKET_LEN:
        raise DiscoveryError("Local ticket missing or exceeds size cap")
    clean_svcs: list[str] = []
    for s in public_services:
        sl = str(s or "").strip().lower()
        if SLUG_RE.fullmatch(sl) and sl not in clean_svcs:
            clean_svcs.append(sl)
        if len(clean_svcs) >= MAX_SERVICES:
            break
    clean_svcs.sort()

    now = int(time.time()) if now_ts is None else int(now_ts)
    seq_val = int(time.time() * 1000) if seq is None else int(seq)

    payload: dict[str, Any] = {
        "format": FORMAT_TAG,
        "version": 1,
        "endpoint_id": eid,
        "ticket": clean_ticket,
        "username": _clean_text(username or "agora", MAX_USERNAME_LEN) or "agora",
        "bio": _clean_text(bio or "", MAX_BIO_LEN),
        "services": clean_svcs,
        "ts": now,
        "ttl": DEFAULT_TTL_SEC,
        "seq": seq_val,
    }
    canon = canonical_json_bytes(payload)
    sig = ed25519_sign(sk_bytes, DOMAIN_PREFIX + canon)
    pkt = {"payload": payload, "sig_b64": base64.b64encode(sig).decode("ascii")}
    if len(canonical_json_bytes(pkt)) > MAX_PACKET_BYTES - len(UDP_MAGIC):
        payload["bio"] = payload["bio"][:64]
        canon = canonical_json_bytes(payload)
        sig = ed25519_sign(sk_bytes, DOMAIN_PREFIX + canon)
        pkt = {"payload": payload, "sig_b64": base64.b64encode(sig).decode("ascii")}
    return pkt


def verify_card_announcement(
    packet: Any,
    *,
    now_ts: int | None = None,
    verify_ticket_fn: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    if not isinstance(packet, dict) or set(packet.keys()) != PACKET_KEYS:
        raise DiscoveryError("Invalid announcement envelope")
    raw_size = len(canonical_json_bytes(packet))
    if raw_size > MAX_PACKET_BYTES:
        raise DiscoveryError("Announcement exceeds size cap")

    payload = packet["payload"]
    sig_b64 = packet["sig_b64"]
    if not isinstance(payload, dict) or set(payload.keys()) != PAYLOAD_KEYS:
        raise DiscoveryError("Invalid announcement payload schema")
    if payload["format"] != FORMAT_TAG or payload["version"] != 1:
        raise DiscoveryError("Unsupported announcement format/version")

    eid = payload["endpoint_id"]
    if not isinstance(eid, str) or not HEX64_RE.fullmatch(eid):
        raise DiscoveryError("Invalid endpoint_id")

    ticket = payload["ticket"]
    if not isinstance(ticket, str) or not (10 <= len(ticket) <= MAX_TICKET_LEN) or CTRL_OR_BIDI_RE.search(ticket):
        raise DiscoveryError("Invalid EndpointTicket")
    if verify_ticket_fn is not None:
        t_eid = verify_ticket_fn(ticket)
        if not t_eid or not secrets.compare_digest(t_eid, eid):
            raise DiscoveryError("EndpointTicket ID does not match signer endpoint_id")

    username = payload["username"]
    bio = payload["bio"]
    if not isinstance(username, str) or not (1 <= len(username) <= MAX_USERNAME_LEN) or CTRL_OR_BIDI_RE.search(username):
        raise DiscoveryError("Invalid username")
    if not isinstance(bio, str) or len(bio) > MAX_BIO_LEN or CTRL_OR_BIDI_RE.search(bio):
        raise DiscoveryError("Invalid bio")

    svcs = payload["services"]
    if not isinstance(svcs, list) or len(svcs) > MAX_SERVICES:
        raise DiscoveryError("Invalid services list")
    clean_svcs: list[str] = []
    for s in svcs:
        if not isinstance(s, str) or not SLUG_RE.fullmatch(s):
            raise DiscoveryError(f"Invalid service slug: {s!r}")
        if s not in clean_svcs:
            clean_svcs.append(s)

    ts = payload["ts"]
    ttl = payload["ttl"]
    seq = payload["seq"]
    if any(isinstance(v, bool) or not isinstance(v, int) for v in (ts, ttl, seq)):
        raise DiscoveryError("Invalid numeric timestamp/ttl/seq")
    if not (60 <= ttl <= MAX_TTL_SEC) or seq < 0:
        raise DiscoveryError("Out-of-bounds ttl or seq")

    now = int(time.time()) if now_ts is None else int(now_ts)
    if ts > now + FUTURE_SKEW_SEC or (now - ts) > ttl:
        raise DiscoveryError("Announcement expired or outside clock-skew window")

    if not isinstance(sig_b64, str) or len(sig_b64) > 120:
        raise DiscoveryError("Invalid signature encoding")
    try:
        sig = base64.b64decode(sig_b64, validate=True)
    except Exception as exc:
        raise DiscoveryError("Invalid base64 signature") from exc

    canon = canonical_json_bytes(payload)
    if not ed25519_verify(bytes.fromhex(eid), sig, DOMAIN_PREFIX + canon):
        raise DiscoveryError("Ed25519 announcement signature invalid")

    return {
        "endpoint_id": eid,
        "ticket": ticket,
        "username": username,
        "bio": bio,
        "services": clean_svcs,
        "ts": ts,
        "ttl": ttl,
        "seq": seq,
        "expires_at": ts + ttl,
        "packet": packet,
    }


# ── Sliding-Window Rate Limiter ───────────────────────────────────────────────
class _RateLimiter:
    def __init__(self, max_events: int, window_sec: float = RATE_WINDOW_SEC) -> None:
        self._max = max_events
        self._window = window_sec
        self._buckets: dict[str, deque[float]] = {}

    def allow(self, key: str, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        q = self._buckets.get(key)
        if q is None:
            if len(self._buckets) >= RATE_MAX_TRACKED:
                oldest_key = min(self._buckets, key=lambda k: self._buckets[k][-1] if self._buckets[k] else 0.0)
                self._buckets.pop(oldest_key, None)
            q = deque()
            self._buckets[key] = q
        cutoff = t - self._window
        while q and q[0] <= cutoff:
            q.popleft()
        if len(q) >= self._max:
            return False
        q.append(t)
        return True


# ── Discovery Manager ─────────────────────────────────────────────────────────
class DiscoveryManager:
    """Manages opt-in config, signed directory cache, rate limits, LAN multicast & BEP-5 DHT."""

    def __init__(self, config_path: Path | None = None) -> None:
        self._config_path = Path(config_path) if config_path is not None else DISC_CONFIG_PATH
        self._lock = threading.Lock()
        self._config: dict[str, Any] = dict(DEFAULT_CONFIG)
        self._entries: dict[str, dict[str, Any]] = {}
        self._announce_rl = _RateLimiter(RATE_MAX_PER_SENDER)
        self._query_rl = _RateLimiter(RATE_MAX_PER_SENDER)
        self._udp_global_rl = _RateLimiter(RATE_MAX_UDP_GLOBAL)
        self._mcast_sock: socket.socket | None = None
        self._dht_node_id = secrets.token_bytes(20)
        self._last_seq = 0
        self._last_sync_at = 0
        self._last_mcast_send = 0.0
        self._last_dht_sync = 0.0
        self._last_dht_error = ""
        self._dht_port = 0
        self._load_config()

    def init_storage(self) -> None:
        parent = self._config_path.parent
        parent.mkdir(mode=0o750, parents=True, exist_ok=True)
        if not self._config_path.exists():
            self._save_config_locked()

    def _load_config(self) -> None:
        try:
            st = os.lstat(self._config_path)
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                return
            raw = json.loads(self._config_path.read_text(encoding="utf-8"), object_pairs_hook=_reject_dup_keys)
            if not isinstance(raw, dict):
                return
            cfg = dict(DEFAULT_CONFIG)
            cfg["private_client"] = bool(raw.get("private_client", False))
            cfg["enabled"] = bool(raw.get("enabled", False))
            cfg["lan_enabled"] = bool(raw.get("lan_enabled", False))
            cfg["dht_enabled"] = bool(raw.get("dht_enabled", False))
            if cfg["private_client"]:
                cfg["enabled"] = False
                cfg["lan_enabled"] = False
                cfg["dht_enabled"] = False
            interval = int(raw.get("announce_interval_sec", DEFAULT_ANNOUNCE_INTERVAL))
            cfg["announce_interval_sec"] = max(MIN_ANNOUNCE_INTERVAL, min(MAX_ANNOUNCE_INTERVAL, interval))
            bpeers: list[str] = []
            for bp in (raw.get("bootstrap_peers") or []):
                if isinstance(bp, str):
                    clean = bp.strip()
                    if clean and len(clean) <= MAX_TICKET_LEN and not CTRL_OR_BIDI_RE.search(clean):
                        if clean not in bpeers:
                            bpeers.append(clean)
                if len(bpeers) >= MAX_BOOTSTRAP:
                    break
            cfg["bootstrap_peers"] = bpeers
            self._config = cfg
        except FileNotFoundError:
            pass
        except Exception as exc:
            print(f"[agora-discovery] Failed to load config: {exc!r}", file=sys.stderr, flush=True)

    def _save_config_locked(self) -> None:
        parent = self._config_path.parent
        parent.mkdir(mode=0o750, parents=True, exist_ok=True)
        payload = json.dumps(self._config, indent=2, sort_keys=True) + "\n"
        fd, tmp = tempfile.mkstemp(prefix=".disc.", suffix=".tmp", dir=str(parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, 0o660)
            os.replace(tmp, self._config_path)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def get_status(self, *, node_online: bool = True, blocked_ids: set[str] | None = None) -> dict[str, Any]:
        with self._lock:
            self._prune_locked()
            bset = blocked_ids or set()
            count = sum(1 for eid in self._entries if eid not in bset)
            active = bool(self._config["enabled"]) and not bool(self._config["private_client"])
            return {
                "ok": True,
                "enabled": bool(self._config["enabled"]),
                "lan_enabled": bool(self._config["lan_enabled"]),
                "dht_enabled": bool(self._config["dht_enabled"]),
                "private_client": bool(self._config["private_client"]),
                "active": active,
                "advertising": active and bool(node_online),
                "bootstrap_peers": list(self._config["bootstrap_peers"]),
                "announce_interval_sec": int(self._config["announce_interval_sec"]),
                "cached_count": count,
                "last_sync_at": self._last_sync_at,
                "last_dht_error": self._last_dht_error,
                "mcast_group": f"{MCAST_GROUP}:{MCAST_PORT}",
                "dht_port": self._dht_port,
            }

    def is_active(self) -> bool:
        with self._lock:
            return bool(self._config["enabled"]) and not bool(self._config["private_client"])

    def is_lan_active(self) -> bool:
        with self._lock:
            return bool(self._config["enabled"]) and bool(self._config["lan_enabled"]) and not bool(self._config["private_client"])

    def is_dht_active(self) -> bool:
        with self._lock:
            return bool(self._config["enabled"]) and bool(self._config["dht_enabled"]) and not bool(self._config["private_client"])

    def set_private_client(self, is_private: bool) -> dict[str, Any]:
        with self._lock:
            self._config["private_client"] = bool(is_private)
            if is_private:
                self._config["enabled"] = False
                self._config["lan_enabled"] = False
                self._config["dht_enabled"] = False
                self._entries.clear()
                self._close_mcast_locked()
            self._save_config_locked()
        return self.get_status()

    def set_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if self._config["private_client"] and any(
                bool(patch.get(k)) for k in ("enabled", "lan_enabled", "dht_enabled")
            ):
                raise DiscoveryError(
                    "Node discovery is strictly disabled in Private Client template mode. Switch Node Template first."
                )
            if "enabled" in patch:
                self._config["enabled"] = bool(patch["enabled"])
            if "lan_enabled" in patch:
                self._config["lan_enabled"] = bool(patch["lan_enabled"])
            if "dht_enabled" in patch:
                self._config["dht_enabled"] = bool(patch["dht_enabled"])
            if not self._config["enabled"]:
                self._config["lan_enabled"] = False
                self._config["dht_enabled"] = False
                self._close_mcast_locked()
            elif not self._config["lan_enabled"]:
                self._close_mcast_locked()
            if "announce_interval_sec" in patch:
                iv = int(patch["announce_interval_sec"])
                self._config["announce_interval_sec"] = max(MIN_ANNOUNCE_INTERVAL, min(MAX_ANNOUNCE_INTERVAL, iv))
            if "bootstrap_peers" in patch:
                raw_list = patch["bootstrap_peers"]
                if not isinstance(raw_list, list):
                    raise DiscoveryError("bootstrap_peers must be a list")
                cleaned: list[str] = []
                for item in raw_list:
                    if not isinstance(item, str):
                        continue
                    val = item.strip()
                    if not val:
                        continue
                    if len(val) > MAX_TICKET_LEN or CTRL_OR_BIDI_RE.search(val):
                        raise DiscoveryError("Invalid bootstrap peer entry")
                    if val not in cleaned:
                        cleaned.append(val)
                    if len(cleaned) >= MAX_BOOTSTRAP:
                        break
                self._config["bootstrap_peers"] = cleaned
            self._save_config_locked()
        return self.get_status()

    def next_seq(self) -> int:
        with self._lock:
            now_ms = int(time.time() * 1000)
            self._last_seq = max(now_ms, self._last_seq + 1)
            return self._last_seq

    def _prune_locked(self, now: int | None = None) -> None:
        t = int(time.time()) if now is None else now
        expired = [eid for eid, ent in self._entries.items() if ent["expires_at"] <= t]
        for eid in expired:
            self._entries.pop(eid, None)

    def allow_query(self, source_key: str) -> bool:
        with self._lock:
            return self._query_rl.allow(source_key)

    def ingest_announcement(
        self,
        packet: Any,
        *,
        source_key: str,
        source_kind: str = "quic",
        blocked_ids: set[str] | None = None,
        own_endpoint_id: str = "",
        now_ts: int | None = None,
        verify_ticket_fn: Callable[[str], str] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if not self._config["enabled"] or self._config["private_client"]:
                return {"ok": False, "error": "Discovery disabled"}
            if source_kind in ("lan", "dht") and not self._udp_global_rl.allow("udp-global"):
                return {"ok": False, "error": "Global UDP rate limit exceeded"}
            if not self._announce_rl.allow(source_key):
                return {"ok": False, "error": "Announcement rate limit exceeded"}

        parsed = verify_card_announcement(packet, now_ts=now_ts, verify_ticket_fn=verify_ticket_fn)
        eid = parsed["endpoint_id"]

        if own_endpoint_id and eid == own_endpoint_id.lower():
            return {"ok": True, "ignored": "self"}
        if blocked_ids and eid in blocked_ids:
            return {"ok": False, "error": "Blocked node"}

        with self._lock:
            self._prune_locked(now_ts)
            prev = self._entries.get(eid)
            if prev is not None:
                if parsed["seq"] < prev["seq"] or (parsed["seq"] == prev["seq"] and parsed["ts"] <= prev["ts"]):
                    return {"ok": False, "error": "Stale or replayed announcement"}
            elif len(self._entries) >= MAX_ENTRIES:
                oldest = min(self._entries, key=lambda k: self._entries[k]["ts"])
                self._entries.pop(oldest, None)

            parsed["source"] = source_kind
            parsed["seen_at"] = int(time.time()) if now_ts is None else int(now_ts)
            self._entries[eid] = parsed
            return {"ok": True, "endpoint_id": eid, "username": parsed["username"]}

    def list_entries(
        self,
        *,
        blocked_ids: set[str] | None = None,
        include_packets: bool = False,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        bset = blocked_ids or set()
        cap = max(1, min(int(limit), MAX_ENTRIES))
        with self._lock:
            self._prune_locked()
            items = [ent for eid, ent in self._entries.items() if eid not in bset]
            items.sort(key=lambda e: (e["ts"], e["seq"]), reverse=True)
            out: list[dict[str, Any]] = []
            for ent in items[:cap]:
                if include_packets:
                    out.append(ent["packet"])
                else:
                    out.append({
                        "endpoint_id": ent["endpoint_id"],
                        "ticket": ent["ticket"],
                        "username": ent["username"],
                        "bio": ent["bio"],
                        "services": list(ent["services"]),
                        "ts": ent["ts"],
                        "expires_at": ent["expires_at"],
                        "source": ent.get("source", "quic"),
                    })
            return out

    def get_sync_targets(self, *, blocked_ids: set[str] | None = None, max_targets: int = 8) -> list[str]:
        bset = blocked_ids or set()
        with self._lock:
            self._prune_locked()
            targets: list[str] = list(self._config["bootstrap_peers"])
            seen = set(targets)
            for eid, ent in self._entries.items():
                if eid in bset:
                    continue
                tk = ent["ticket"]
                if tk not in seen:
                    seen.add(tk)
                    targets.append(tk)
                if len(targets) >= max_targets:
                    break
            return targets[:max_targets]

    def mark_sync(self) -> None:
        with self._lock:
            self._last_sync_at = int(time.time())

    # ── LAN Multicast (239.255.77.88:44788 inside agora-ns) ───────────────────
    def _close_mcast_locked(self) -> None:
        if self._mcast_sock is not None:
            try:
                self._mcast_sock.close()
            except OSError:
                pass
            self._mcast_sock = None

    def _ensure_mcast_sock(self) -> socket.socket | None:
        with self._lock:
            if not (self._config["enabled"] and self._config["lan_enabled"] and not self._config["private_client"]):
                self._close_mcast_locked()
                return None
            if self._mcast_sock is not None:
                return self._mcast_sock
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(("0.0.0.0", MCAST_PORT))
                mreq = struct.pack("4s4s", socket.inet_aton(MCAST_GROUP), socket.inet_aton("0.0.0.0"))
                s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
                s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
                s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 0)
                s.setblocking(False)
                self._mcast_sock = s
                return s
            except OSError:
                return None

    def poll_lan(
        self,
        *,
        self_packet: dict[str, Any] | None,
        own_endpoint_id: str,
        blocked_ids: set[str],
        force_send: bool = False,
        verify_ticket_fn: Callable[[str], str] | None = None,
    ) -> int:
        sock = self._ensure_mcast_sock()
        if sock is None:
            return 0
        ingested = 0
        for _ in range(20):
            try:
                raw, addr = sock.recvfrom(2048)
            except BlockingIOError:
                break
            except OSError:
                break
            if not _is_safe_udp_reply(raw):
                continue
            try:
                pkt = json.loads(raw[len(UDP_MAGIC) :].decode("utf-8"), object_pairs_hook=_reject_dup_keys)
                r = self.ingest_announcement(
                    pkt,
                    source_key=f"lan:{addr[0]}",
                    source_kind="lan",
                    blocked_ids=blocked_ids,
                    own_endpoint_id=own_endpoint_id,
                    verify_ticket_fn=verify_ticket_fn,
                )
                if r.get("ok") and not r.get("ignored"):
                    ingested += 1
            except Exception:
                continue

        now = time.monotonic()
        if self_packet is not None and (force_send or (now - self._last_mcast_send) >= 30.0):
            frame = UDP_MAGIC + canonical_json_bytes(self_packet)
            if len(frame) <= MAX_PACKET_BYTES:
                try:
                    sock.sendto(frame, (MCAST_GROUP, MCAST_PORT))
                    self._last_mcast_send = now
                except OSError:
                    pass
        return ingested

    # ── Optional BEP-5 Mainline DHT (runs in worker thread) ───────────────────
    def run_dht_cycle_blocking(
        self,
        *,
        self_packet: dict[str, Any] | None,
        own_endpoint_id: str,
        blocked_ids: set[str],
        verify_ticket_fn: Callable[[str], str] | None = None,
    ) -> int:
        if not self.is_dht_active():
            return 0
        ingested = 0
        err_note = ""
        discovered_peers: set[tuple[str, int]] = set()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(0.8)
                s.bind(("0.0.0.0", 0))
                self._dht_port = s.getsockname()[1]

                # Step 1: query bootstrap routers for DHT_INFO_HASH
                tx_map: dict[bytes, tuple[str, int]] = {}
                for host, port in DHT_ROUTERS:
                    tid = secrets.token_bytes(2)
                    msg = bencode_encode({
                        "t": tid,
                        "y": "q",
                        "q": "get_peers",
                        "a": {"id": self._dht_node_id, "info_hash": DHT_INFO_HASH},
                    })
                    try:
                        s.sendto(msg, (host, port))
                        tx_map[tid] = (host, port)
                    except OSError:
                        continue

                deadline = time.monotonic() + 2.5
                extra_nodes: list[tuple[str, int]] = []
                ann_targets: list[tuple[tuple[str, int], bytes]] = []
                seen_pkts = 0
                while time.monotonic() < deadline and seen_pkts < 32:
                    try:
                        raw, addr = s.recvfrom(4096)
                    except socket.timeout:
                        break
                    except OSError:
                        break
                    seen_pkts += 1
                    try:
                        resp = bencode_decode(raw)
                        if not isinstance(resp, dict) or resp.get(b"t") not in tx_map:
                            continue
                        rbody = resp.get(b"r")
                        if not isinstance(rbody, dict):
                            continue
                        for p in _unpack_compact_peers(rbody.get(b"values")):
                            discovered_peers.add(p)
                        extra_nodes.extend(_unpack_compact_nodes(rbody.get(b"nodes")))
                        tok = rbody.get(b"token")
                        if isinstance(tok, bytes) and 1 <= len(tok) <= 64:
                            ann_targets.append((addr, tok))
                    except Exception:
                        continue

                # Step 2: announce implied_port=1 to responding routers when advertising
                if self_packet is not None:
                    for addr, tok in ann_targets[:4]:
                        tid = secrets.token_bytes(2)
                        ann = bencode_encode({
                            "t": tid,
                            "y": "q",
                            "q": "announce_peer",
                            "a": {
                                "id": self._dht_node_id,
                                "implied_port": 1,
                                "info_hash": DHT_INFO_HASH,
                                "port": self._dht_port,
                                "token": tok,
                            },
                        })
                        try:
                            s.sendto(ann, addr)
                        except OSError:
                            continue

                # Step 3: send AGD1 probe to up to 8 discovered global peers
                for paddr in list(discovered_peers)[:8]:
                    try:
                        s.sendto(UDP_MAGIC, paddr)
                    except OSError:
                        continue
                if discovered_peers:
                    p_deadline = time.monotonic() + 1.5
                    while time.monotonic() < p_deadline:
                        try:
                            raw, addr = s.recvfrom(2048)
                        except (socket.timeout, OSError):
                            break
                        if not _is_safe_udp_reply(raw):
                            continue
                        try:
                            pkt = json.loads(raw[len(UDP_MAGIC) :].decode("utf-8"), object_pairs_hook=_reject_dup_keys)
                            r = self.ingest_announcement(
                                pkt,
                                source_key=f"dht:{addr[0]}",
                                source_kind="dht",
                                blocked_ids=blocked_ids,
                                own_endpoint_id=own_endpoint_id,
                                verify_ticket_fn=verify_ticket_fn,
                            )
                            if r.get("ok") and not r.get("ignored"):
                                ingested += 1
                        except Exception:
                            continue
                _ = extra_nodes
        except Exception as exc:
            err_note = str(exc)[:160]
        with self._lock:
            self._last_dht_error = err_note
            self._last_dht_sync = time.monotonic()
        return ingested
