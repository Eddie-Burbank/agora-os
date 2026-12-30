"""Hardened Atom/RSS feed engine for Agora Portal (QUIC agora/svc/1 only, zero clearnet)."""

from __future__ import annotations

import datetime as dt
import email.utils
import hashlib
import json
import os
import re
import socket
import sqlite3
import stat
import threading
import time
import urllib.parse
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from xml.parsers import expat

DAEMON_SOCK = os.environ.get("AGORA_DAEMON_SOCK", "/run/agora/daemon.sock")
SVC_BRIDGE_SOCK = os.environ.get("AGORA_SVC_BRIDGE_SOCK", "/run/agora/svc-bridge.sock")
DEFAULT_DB_PATH = Path.home() / ".local" / "share" / "agora" / "feeds.db"

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
FEED_PATH_RE = re.compile(r"^/[A-Za-z0-9._/?=&%-]{0,127}$")
TARGET_RE = re.compile(r"^[A-Za-z0-9._@:-]{1,2048}$")
XML_ENC_RE = re.compile(rb"<\?xml[^>]*encoding\s*=\s*['\"]([A-Za-z0-9._-]+)['\"]", re.IGNORECASE)
HTTP_STATUS_RE = re.compile(rb"^HTTP/1\.[01]\s+(\d{3})(?:\s|$)")

MAX_HEADER_BYTES = 16 * 1024
MAX_FEED_BYTES = 512 * 1024
MAX_XML_DEPTH = 24
MAX_XML_ELEMENTS = 4000
MAX_XML_TEXT_CHARS = 512 * 1024
MAX_ELEM_TEXT_CHARS = 65536
MAX_ATTRS_PER_ELEM = 32
MAX_ATTR_LEN = 2048
MAX_ENTRIES_PER_FEED = 100
MAX_ITEMS_PER_SUB = 200
MAX_SUBS = 100
MAX_TITLE_LEN = 200
MAX_SUMMARY_LEN = 4000
MAX_LINK_LEN = 512
MAX_UID_LEN = 256
MIN_POLL_INTERVAL = 60
MAX_POLL_INTERVAL = 86400
DEFAULT_POLL_INTERVAL = 300

ALLOWED_ENCODINGS = frozenset({"utf-8", "utf8", "us-ascii", "ascii"})
ATOM_NS = "http://www.w3.org/2005/Atom"
STRIP_SUBTREES = frozenset({
    "script", "style", "noscript", "template", "svg", "math",
    "object", "embed", "iframe", "applet", "form", "head",
})
BLOCK_TAGS = frozenset({
    "br", "p", "div", "li", "tr", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6",
    "blockquote", "pre", "section", "article", "header", "footer", "hr",
})
CONTROL_STRIP_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u202a-\u202e\u2066-\u2069]")
SINGLE_LINE_CTRL_RE = re.compile(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]+")

_DB_LOCK = threading.Lock()


class FeedError(Exception):
    """Base error for feed validation, transport, or parsing failures."""


class FeedSecurityError(FeedError):
    """Raised when untrusted XML/HTTP input violates security boundaries."""


@dataclass
class FeedEntry:
    entry_uid: str
    title: str
    link: str
    summary: str
    published_at: int


@dataclass
class ParsedFeed:
    fmt: str
    title: str
    entries: list[FeedEntry]


class _HtmlToPlain(HTMLParser):
    """Strips HTML markup and drops executable/embedded subtrees, outputting plain text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_stack: list[str] = []
        self._parts: list[str] = []
        self._total = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in STRIP_SUBTREES:
            self._skip_stack.append(t)
            return
        if not self._skip_stack and t in BLOCK_TAGS:
            self._append("\n")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if not self._skip_stack and t in BLOCK_TAGS:
            self._append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if self._skip_stack:
            for idx in range(len(self._skip_stack) - 1, -1, -1):
                if self._skip_stack[idx] == t:
                    del self._skip_stack[idx:]
                    break
            return
        if t in BLOCK_TAGS:
            self._append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_stack and data:
            self._append(data)

    def handle_comment(self, data: str) -> None:
        return

    def handle_decl(self, decl: str) -> None:
        return

    def _append(self, text: str) -> None:
        if self._total >= MAX_SUMMARY_LEN * 2:
            return
        chunk = text[: (MAX_SUMMARY_LEN * 2 - self._total)]
        self._parts.append(chunk)
        self._total += len(chunk)

    def get_text(self) -> str:
        raw = "".join(self._parts)
        raw = CONTROL_STRIP_RE.sub("", raw)
        lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in raw.replace("\r\n", "\n").replace("\r", "\n").splitlines()]
        cleaned: list[str] = []
        prev_blank = False
        for ln in lines:
            if not ln:
                if cleaned and not prev_blank:
                    cleaned.append("")
                prev_blank = True
            else:
                cleaned.append(ln)
                prev_blank = False
        return "\n".join(cleaned).strip()[:MAX_SUMMARY_LEN]


def html_to_plain(raw: str) -> str:
    if not raw:
        return ""
    parser = _HtmlToPlain()
    try:
        parser.feed(raw[: MAX_ELEM_TEXT_CHARS])
        parser.close()
    except Exception:
        # Fail safe to raw text with angle-bracket tags stripped
        fallback = re.sub(r"<[^>]*>", " ", raw)
        return clean_multiline(fallback, MAX_SUMMARY_LEN)
    return parser.get_text()


def clean_single_line(raw: str, max_len: int) -> str:
    s = SINGLE_LINE_CTRL_RE.sub(" ", raw or "")
    s = re.sub(r"\s+", " ", s).strip()
    return s[:max_len]


def clean_multiline(raw: str, max_len: int) -> str:
    s = CONTROL_STRIP_RE.sub("", (raw or "").replace("\r\n", "\n").replace("\r", "\n"))
    return s.strip()[:max_len]


def validate_slug(slug: str) -> str:
    clean = (slug or "").strip().lower()
    if not SLUG_RE.fullmatch(clean):
        raise FeedError("Invalid service slug (1-48 lowercase letters, digits, hyphens).")
    return clean


def validate_target(target: str) -> str:
    clean = (target or "").strip()
    if clean.lower() in ("local", "self"):
        return "local"
    if not TARGET_RE.fullmatch(clean) or ".." in clean or "/" in clean or "\\" in clean:
        raise FeedError("Invalid peer target (use 'local', a contact alias, or an EndpointTicket).")
    return clean


def validate_feed_path(raw_path: str) -> str:
    p = (raw_path or "/feed.xml").strip() or "/feed.xml"
    if not FEED_PATH_RE.fullmatch(p) or p.startswith("//") or ".." in p or "//" in p:
        raise FeedError("Feed path must start with '/' (no '//', '..', whitespace, or control chars).")
    return p


def clamp_interval(val: int) -> int:
    return max(MIN_POLL_INTERVAL, min(MAX_POLL_INTERVAL, int(val)))


def parse_timestamp(raw: str, fallback: int = 0) -> int:
    s = (raw or "").strip()
    if not s:
        return fallback
    try:
        iso = s[:-1] + "+00:00" if s.endswith("Z") else s
        parsed = dt.datetime.fromisoformat(iso)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return int(parsed.timestamp())
    except Exception:
        pass
    try:
        parsed_rfc = email.utils.parsedate_to_datetime(s)
        if parsed_rfc.tzinfo is None:
            parsed_rfc = parsed_rfc.replace(tzinfo=dt.timezone.utc)
        return int(parsed_rfc.timestamp())
    except Exception:
        return fallback


def _split_qname(name: str) -> tuple[str, str]:
    if " " in name:
        ns, local = name.rsplit(" ", 1)
        return ns, local
    return "", name


def parse_feed_xml(raw_bytes: bytes) -> ParsedFeed:
    """Strictly parse Atom 1.0 or RSS 2.0 XML while rejecting DTDs, entities, and bombs."""
    if not isinstance(raw_bytes, (bytes, bytearray)):
        raise FeedSecurityError("Feed payload must be bytes")
    data = bytes(raw_bytes)
    if not data:
        raise FeedError("Feed response is empty")
    if len(data) > MAX_FEED_BYTES:
        raise FeedSecurityError(f"Feed exceeds {MAX_FEED_BYTES} byte cap")
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    if b"\x00" in data:
        raise FeedSecurityError("Null bytes rejected (unsupported encoding or binary payload)")

    m_enc = XML_ENC_RE.search(data[:256])
    if m_enc:
        enc = m_enc.group(1).decode("ascii", errors="ignore").lower()
        if enc not in ALLOWED_ENCODINGS:
            raise FeedSecurityError(f"Disallowed XML encoding: {enc!r}")

    try:
        text = data.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise FeedSecurityError(f"Feed is not valid UTF-8: {exc}") from exc

    # Strip illegal XML 1.0 control characters before parsing (preserve tab/LF/CR)
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text):
        raise FeedSecurityError("Illegal control character in XML payload")

    parser = expat.ParserCreate(encoding="UTF-8", namespace_separator=" ")
    parser.buffer_text = True
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    if hasattr(parser, "SetReparseDeferralEnabled"):
        parser.SetReparseDeferralEnabled(False)
    if hasattr(parser, "SetBillionLaughsAttackProtectionMaximumAmplification"):
        parser.SetBillionLaughsAttackProtectionMaximumAmplification(1.0)
    if hasattr(parser, "SetBillionLaughsAttackProtectionActivationThreshold"):
        parser.SetBillionLaughsAttackProtectionActivationThreshold(65536)

    def _forbid(msg: str):
        def _handler(*_args: Any, **_kwargs: Any) -> int:
            raise FeedSecurityError(msg)
        return _handler

    # Reject any DTD, internal/external entity, notation, or unparsed entity.
    # Intentionally do NOT register ElementDeclHandler (CVE-2026-4224 hardening).
    parser.StartDoctypeDeclHandler = _forbid("DTD declarations are forbidden in feeds")
    parser.EntityDeclHandler = _forbid("Entity declarations are forbidden in feeds")
    parser.UnparsedEntityDeclHandler = _forbid("Unparsed entity declarations are forbidden in feeds")
    parser.NotationDeclHandler = _forbid("Notation declarations are forbidden in feeds")
    parser.ExternalEntityRefHandler = _forbid("External entity references are forbidden in feeds")
    parser.NotStandaloneHandler = lambda: 0

    state: dict[str, Any] = {
        "fmt": "",
        "feed_title": "",
        "entries": [],
        "stack": [],
        "elem_count": 0,
        "text_total": 0,
        "in_item": False,
        "cur_item": None,
        "cur_item_depth": 0,
        "in_channel": False,
    }
    now_ts = int(time.time())

    def _on_start(name: str, attrs: dict[str, str]) -> None:
        state["elem_count"] += 1
        if state["elem_count"] > MAX_XML_ELEMENTS:
            raise FeedSecurityError(f"XML element count exceeds {MAX_XML_ELEMENTS}")
        if len(attrs) > MAX_ATTRS_PER_ELEM:
            raise FeedSecurityError("Too many XML attributes on element")
        clean_attrs: dict[str, str] = {}
        for ak, av in attrs.items():
            if len(av) > MAX_ATTR_LEN:
                raise FeedSecurityError("XML attribute value exceeds cap")
            _, alocal = _split_qname(ak)
            clean_attrs[alocal.lower()] = av

        stack: list[tuple[str, str, dict[str, str], list[str], int]] = state["stack"]
        if len(stack) >= MAX_XML_DEPTH:
            raise FeedSecurityError(f"XML nesting depth exceeds {MAX_XML_DEPTH}")

        ns, local_raw = _split_qname(name)
        local = local_raw.lower()

        if not stack:
            if local == "feed" and ns in ("", ATOM_NS):
                state["fmt"] = "atom"
            elif local == "rss" and ns == "":
                state["fmt"] = "rss"
            else:
                raise FeedSecurityError(f"Unsupported feed root element: {local!r}")
        elif state["fmt"] == "rss" and len(stack) == 1 and local == "channel":
            state["in_channel"] = True
        elif state["fmt"] == "atom" and len(stack) == 1 and local == "entry" and ns in ("", ATOM_NS):
            if len(state["entries"]) < MAX_ENTRIES_PER_FEED:
                state["in_item"] = True
                state["cur_item_depth"] = len(stack) + 1
                state["cur_item"] = {"title": "", "id": "", "link": "", "link_prio": 99, "summary": "", "content": "", "ts": 0}
        elif state["fmt"] == "rss" and state["in_channel"] and len(stack) == 2 and local == "item":
            if len(state["entries"]) < MAX_ENTRIES_PER_FEED:
                state["in_item"] = True
                state["cur_item_depth"] = len(stack) + 1
                state["cur_item"] = {"title": "", "id": "", "link": "", "link_prio": 99, "summary": "", "content": "", "ts": 0}

        stack.append((ns, local, clean_attrs, [], 0))

    def _on_data(chunk: str) -> None:
        stack = state["stack"]
        if not stack or not chunk:
            return
        state["text_total"] += len(chunk)
        if state["text_total"] > MAX_XML_TEXT_CHARS:
            raise FeedSecurityError(f"XML text content exceeds {MAX_XML_TEXT_CHARS} chars")
        ns, local, attrs, buf, blen = stack[-1]
        if blen < MAX_ELEM_TEXT_CHARS:
            keep = chunk[: (MAX_ELEM_TEXT_CHARS - blen)]
            buf.append(keep)
            stack[-1] = (ns, local, attrs, buf, blen + len(keep))

    def _on_end(name: str) -> None:
        stack = state["stack"]
        ns, local, attrs, buf, _blen = stack.pop()
        text_val = "".join(buf)
        depth_after = len(stack)

        fmt = state["fmt"]
        cur = state["cur_item"]

        # Feed-level title
        if not state["in_item"] and not state["feed_title"]:
            if fmt == "atom" and depth_after == 1 and local == "title":
                state["feed_title"] = clean_single_line(
                    html_to_plain(text_val) if attrs.get("type", "").lower() in ("html", "xhtml") else text_val,
                    MAX_TITLE_LEN,
                )
            elif fmt == "rss" and state["in_channel"] and depth_after == 2 and local == "title":
                state["feed_title"] = clean_single_line(text_val, MAX_TITLE_LEN)

        if state["in_item"] and cur is not None:
            # Direct child of <entry> or <item>
            if depth_after == state["cur_item_depth"]:
                if local == "title":
                    t_raw = html_to_plain(text_val) if attrs.get("type", "").lower() in ("html", "xhtml") else text_val
                    cur["title"] = clean_single_line(t_raw, MAX_TITLE_LEN)
                elif local in ("id", "guid"):
                    cur["id"] = clean_single_line(text_val, MAX_UID_LEN)
                elif local == "link":
                    if fmt == "atom":
                        rel = attrs.get("rel", "alternate").lower()
                        href = clean_single_line(attrs.get("href", ""), MAX_LINK_LEN)
                        if href and rel in ("alternate", ""):
                            prio = 0 if rel == "alternate" else 1
                            if prio < cur["link_prio"]:
                                cur["link"] = href
                                cur["link_prio"] = prio
                    else:
                        href = clean_single_line(text_val, MAX_LINK_LEN)
                        if href and not cur["link"]:
                            cur["link"] = href
                elif local in ("updated", "published", "pubdate", "date"):
                    ts = parse_timestamp(text_val, 0)
                    if ts > 0 and (cur["ts"] == 0 or local in ("updated", "pubdate")):
                        cur["ts"] = ts
                elif local in ("summary", "description"):
                    cur["summary"] = html_to_plain(text_val)
                elif local in ("content", "encoded"):
                    cur["content"] = html_to_plain(text_val)

            elif depth_after == state["cur_item_depth"] - 1 and (
                (fmt == "atom" and local == "entry") or (fmt == "rss" and local == "item")
            ):
                body = cur["summary"] or cur["content"]
                if cur["content"] and len(cur["content"]) > len(cur["summary"]):
                    body = cur["content"]
                title = cur["title"] or "(untitled)"
                uid = cur["id"] or cur["link"]
                if not uid:
                    uid = hashlib.sha256(f"{title}|{cur['ts']}|{body[:200]}".encode("utf-8")).hexdigest()[:32]
                state["entries"].append(FeedEntry(
                    entry_uid=uid[:MAX_UID_LEN],
                    title=title,
                    link=cur["link"][:MAX_LINK_LEN],
                    summary=body[:MAX_SUMMARY_LEN],
                    published_at=cur["ts"] or now_ts,
                ))
                state["in_item"] = False
                state["cur_item"] = None
                state["cur_item_depth"] = 0

        if fmt == "rss" and depth_after == 1 and local == "channel":
            state["in_channel"] = False

    parser.StartElementHandler = _on_start
    parser.CharacterDataHandler = _on_data
    parser.EndElementHandler = _on_end

    try:
        parser.Parse(text, True)
    except FeedSecurityError:
        raise
    except expat.ExpatError as exc:
        raise FeedError(f"Invalid XML feed: {exc}") from exc

    return ParsedFeed(
        fmt=state["fmt"],
        title=state["feed_title"],
        entries=state["entries"],
    )


def resolve_safe_post_url(target: str, slug: str, raw_link: str) -> str | None:
    """Return a safe agora:// URL for opening an entry, or None for external/unsafe links."""
    link = clean_single_line(raw_link, MAX_LINK_LEN)
    if not link or "\\" in link:
        return None
    if link.startswith("/") and not link.startswith("//"):
        return f"agora://service/{target}/{slug}{link}"
    parsed = urllib.parse.urlsplit(link)
    if parsed.scheme.lower() == "agora":
        netloc = parsed.netloc.lower()
        # Block agora://ui/ (internal Portal actions) and any non-browsing schemes
        if netloc in ("service", "services", "visit"):
            return link
    return None


def _decode_chunked(raw_body: bytes, max_bytes: int) -> bytes:
    out = bytearray()
    pos = 0
    total_len = len(raw_body)
    while True:
        crlf = raw_body.find(b"\r\n", pos)
        if crlf == -1:
            raise FeedError("Malformed chunked response (missing size CRLF)")
        size_line = raw_body[pos:crlf].split(b";", 1)[0].strip()
        try:
            chunk_len = int(size_line, 16)
        except ValueError as exc:
            raise FeedError("Malformed chunked response (invalid hex size)") from exc
        if chunk_len < 0 or chunk_len > max_bytes:
            raise FeedSecurityError("Chunk size exceeds feed limit")
        pos = crlf + 2
        if chunk_len == 0:
            break
        if pos + chunk_len > total_len:
            raise FeedError("Truncated chunked response")
        if len(out) + chunk_len > max_bytes:
            raise FeedSecurityError(f"Feed exceeds {max_bytes} byte cap")
        out.extend(raw_body[pos : pos + chunk_len])
        pos += chunk_len
        if raw_body[pos : pos + 2] != b"\r\n":
            raise FeedError("Malformed chunked response (missing trailing CRLF)")
        pos += 2
    return bytes(out)


def fetch_feed_via_bridge(
    target: str,
    slug: str,
    feed_path: str,
    *,
    bridge_sock: str = SVC_BRIDGE_SOCK,
    timeout: float = 15.0,
) -> bytes:
    """Fetch a feed strictly over /run/agora/svc-bridge.sock (never clearnet)."""
    t = validate_target(target)
    s = validate_slug(slug)
    p = validate_feed_path(feed_path)

    if not Path(bridge_sock).exists():
        raise FeedError(f"Service bridge socket missing: {bridge_sock}")

    deadline = time.monotonic() + timeout
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(bridge_sock)
        handshake = (json.dumps({"ticket": t, "service": s}) + "\n").encode("utf-8")
        sock.sendall(handshake)

        # Read bridge handshake line byte-bounded
        ack_buf = bytearray()
        while b"\n" not in ack_buf:
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise FeedError("Timed out waiting for svc-bridge handshake")
            sock.settimeout(rem)
            ch = sock.recv(4096)
            if not ch:
                raise FeedError("Service bridge closed before handshake")
            ack_buf.extend(ch)
            if len(ack_buf) > 4096:
                raise FeedSecurityError("Oversized svc-bridge handshake")
        ack_line, leftover = bytes(ack_buf).split(b"\n", 1)
        ack = json.loads(ack_line.decode("utf-8"))
        if not ack.get("ok"):
            raise FeedError(str(ack.get("error") or "bridge rejected request"))

        req = (
            f"GET {p} HTTP/1.0\r\n"
            f"Host: {s}.agora.local\r\n"
            f"Accept: application/atom+xml, application/rss+xml, application/xml;q=0.9, */*;q=0.1\r\n"
            f"Connection: close\r\n\r\n"
        ).encode("ascii")
        sock.sendall(req)

        raw = bytearray(leftover)
        max_wire = MAX_FEED_BYTES + MAX_HEADER_BYTES + 65536
        while True:
            hdr_end = raw.find(b"\r\n\r\n")
            if hdr_end == -1 and len(raw) > MAX_HEADER_BYTES:
                raise FeedSecurityError("HTTP response headers exceed cap")
            if len(raw) > max_wire:
                raise FeedSecurityError(f"Feed response exceeds {MAX_FEED_BYTES} byte cap")
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise FeedError("Timed out reading feed response")
            sock.settimeout(rem)
            chunk = sock.recv(65536)
            if not chunk:
                break
            raw.extend(chunk)

    hdr_end = raw.find(b"\r\n\r\n")
    if hdr_end == -1:
        raise FeedError("Incomplete HTTP response (missing header terminator)")
    hdr_bytes = bytes(raw[:hdr_end])
    body_bytes = bytes(raw[hdr_end + 4 :])

    lines = hdr_bytes.split(b"\r\n")
    if not lines:
        raise FeedError("Empty HTTP response headers")
    m_status = HTTP_STATUS_RE.match(lines[0])
    if not m_status:
        raise FeedError("Invalid HTTP status line")
    status_code = int(m_status.group(1))
    if status_code != 200:
        raise FeedError(f"HTTP {status_code} (redirects and error responses rejected)")

    headers: dict[str, str] = {}
    for ln in lines[1:]:
        if b":" in ln:
            k, v = ln.split(b":", 1)
            headers[k.decode("latin-1").strip().lower()] = v.decode("latin-1").strip()

    cl_raw = headers.get("content-length", "")
    if cl_raw:
        try:
            cl = int(cl_raw)
        except ValueError as exc:
            raise FeedError("Invalid Content-Length header") from exc
        if cl < 0 or cl > MAX_FEED_BYTES:
            raise FeedSecurityError(f"Feed Content-Length exceeds {MAX_FEED_BYTES} byte cap")

    te = headers.get("transfer-encoding", "").lower()
    if "chunked" in te:
        body_bytes = _decode_chunked(body_bytes, MAX_FEED_BYTES)
    elif len(body_bytes) > MAX_FEED_BYTES:
        raise FeedSecurityError(f"Feed body exceeds {MAX_FEED_BYTES} byte cap")

    return body_bytes


def _daemon_rpc(payload: dict, daemon_sock: str = DAEMON_SOCK, timeout: float = 4.0) -> dict | None:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect(daemon_sock)
            s.sendall((json.dumps(payload) + "\n").encode("utf-8"))
            buf = bytearray()
            while not buf.endswith(b"\n"):
                chunk = s.recv(65536)
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > 2 * 1024 * 1024:
                    return None
        return json.loads(buf.decode("utf-8")) if buf else None
    except Exception:
        return None


def check_target_blocked(
    target: str,
    cached_endpoint_id: str = "",
    *,
    daemon_sock: str = DAEMON_SOCK,
) -> tuple[bool, str, str]:
    """Return (is_blocked, reason, resolved_endpoint_id). Fails closed for remote if daemon unreachable."""
    if target == "local":
        return False, "", ""

    bl_resp = _daemon_rpc({"cmd": "block_list"}, daemon_sock=daemon_sock)
    if not isinstance(bl_resp, dict) or not bl_resp.get("ok"):
        return True, "cannot verify blocklist (daemon unreachable)", cached_endpoint_id

    blocked_map: dict[str, str] = {}
    for b in bl_resp.get("blocked") or []:
        if not isinstance(b, dict):
            continue
        eid = str(b.get("endpoint_id") or "").strip()
        scope = str(b.get("scope") or "").strip().lower()
        if eid and scope in ("all", "comms"):
            blocked_map[eid] = scope

    resolved_eid = cached_endpoint_id.strip()
    if not resolved_eid or not target.startswith("endpoint"):
        res = _daemon_rpc({"cmd": "resolve_peer", "query": target}, daemon_sock=daemon_sock)
        if isinstance(res, dict) and res.get("ok") and res.get("endpoint_id"):
            resolved_eid = str(res["endpoint_id"]).strip()

    if not resolved_eid and blocked_map:
        for list_cmd, key in (({"cmd": "contacts_list"}, "contacts"), ({"cmd": "peers_list"}, "peers")):
            lr = _daemon_rpc(list_cmd, daemon_sock=daemon_sock)
            if isinstance(lr, dict) and lr.get("ok"):
                for item in lr.get(key) or []:
                    if isinstance(item, dict) and item.get("ticket") == target and item.get("endpoint_id"):
                        resolved_eid = str(item["endpoint_id"]).strip()
                        break
            if resolved_eid:
                break

    if resolved_eid and resolved_eid in blocked_map:
        return True, f"blocked ({blocked_map[resolved_eid]})", resolved_eid
    return False, "", resolved_eid


class FeedStore:
    """Thread-safe SQLite WAL store for feed subscriptions and cached plain-text items."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
        self._init_db()

    def _ensure_safe_path(self) -> None:
        parent = self.db_path.parent
        if parent.is_symlink():
            raise FeedSecurityError(f"Refusing symlink feed directory: {parent}")
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.db_path.is_symlink():
            raise FeedSecurityError(f"Refusing symlink feed database: {self.db_path}")

    def _connect(self) -> sqlite3.Connection:
        self._ensure_safe_path()
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            os.chmod(self.db_path, 0o600)
        except OSError:
            pass
        return conn

    def _init_db(self) -> None:
        with _DB_LOCK, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS subscriptions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    label TEXT NOT NULL,
                    target TEXT NOT NULL,
                    endpoint_id TEXT NOT NULL DEFAULT '',
                    slug TEXT NOT NULL,
                    feed_path TEXT NOT NULL DEFAULT '/feed.xml',
                    poll_interval_sec INTEGER NOT NULL DEFAULT 300,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    last_polled_at INTEGER NOT NULL DEFAULT 0,
                    last_success_at INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT NOT NULL DEFAULT '',
                    feed_title TEXT NOT NULL DEFAULT '',
                    created_at INTEGER NOT NULL,
                    UNIQUE(target, slug, feed_path)
                );
                CREATE TABLE IF NOT EXISTS items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    sub_id INTEGER NOT NULL REFERENCES subscriptions(id) ON DELETE CASCADE,
                    entry_uid TEXT NOT NULL,
                    title TEXT NOT NULL,
                    link TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    published_at INTEGER NOT NULL,
                    fetched_at INTEGER NOT NULL,
                    read INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(sub_id, entry_uid)
                );
                CREATE INDEX IF NOT EXISTS idx_feed_items_sub ON items(sub_id, published_at DESC);
                CREATE INDEX IF NOT EXISTS idx_feed_items_read ON items(read);
                """
            )

    def get_setting(self, key: str, default: str = "") -> str:
        with _DB_LOCK, self._connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        with _DB_LOCK, self._connect() as conn:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(value)),
            )

    def add_subscription(
        self,
        *,
        label: str,
        target: str,
        slug: str = "blog",
        feed_path: str = "/feed.xml",
        poll_interval_sec: int = DEFAULT_POLL_INTERVAL,
        enabled: bool = True,
    ) -> int:
        clean_target = validate_target(target)
        clean_slug = validate_slug(slug)
        clean_path = validate_feed_path(feed_path)
        interval = clamp_interval(poll_interval_sec)
        clean_label = clean_single_line(label or f"{clean_target}/{clean_slug}", 80) or f"{clean_target}/{clean_slug}"
        now = int(time.time())
        with _DB_LOCK, self._connect() as conn:
            cnt = conn.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0]
            if cnt >= MAX_SUBS:
                raise FeedError(f"Maximum subscription limit ({MAX_SUBS}) reached")
            cur = conn.execute(
                """
                INSERT INTO subscriptions (label, target, slug, feed_path, poll_interval_sec, enabled, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (clean_label, clean_target, clean_slug, clean_path, interval, 1 if enabled else 0, now),
            )
            return int(cur.lastrowid)

    def update_subscription(
        self,
        sub_id: int,
        *,
        label: str | None = None,
        poll_interval_sec: int | None = None,
        enabled: bool | None = None,
    ) -> None:
        with _DB_LOCK, self._connect() as conn:
            if label is not None:
                conn.execute(
                    "UPDATE subscriptions SET label = ? WHERE id = ?",
                    (clean_single_line(label, 80) or f"feed-{sub_id}", sub_id),
                )
            if poll_interval_sec is not None:
                conn.execute(
                    "UPDATE subscriptions SET poll_interval_sec = ? WHERE id = ?",
                    (clamp_interval(poll_interval_sec), sub_id),
                )
            if enabled is not None:
                conn.execute(
                    "UPDATE subscriptions SET enabled = ? WHERE id = ?",
                    (1 if enabled else 0, sub_id),
                )

    def delete_subscription(self, sub_id: int) -> None:
        with _DB_LOCK, self._connect() as conn:
            conn.execute("DELETE FROM subscriptions WHERE id = ?", (sub_id,))

    def list_subscriptions(self) -> list[dict[str, Any]]:
        with _DB_LOCK, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT s.*,
                       (SELECT COUNT(*) FROM items i WHERE i.sub_id = s.id AND i.read = 0) AS unread_count,
                       (SELECT COUNT(*) FROM items i WHERE i.sub_id = s.id) AS total_count
                FROM subscriptions s
                ORDER BY LOWER(s.label) ASC, s.id ASC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def get_subscription(self, sub_id: int) -> dict[str, Any] | None:
        with _DB_LOCK, self._connect() as conn:
            row = conn.execute("SELECT * FROM subscriptions WHERE id = ?", (sub_id,)).fetchone()
            return dict(row) if row else None

    def list_items(self, sub_id: int | None = None, *, unread_only: bool = False, limit: int = 300) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if sub_id is not None:
            clauses.append("i.sub_id = ?")
            params.append(sub_id)
        if unread_only:
            clauses.append("i.read = 0")
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(max(1, min(int(limit), 1000)))
        with _DB_LOCK, self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT i.*, s.label AS sub_label, s.target AS sub_target, s.slug AS sub_slug
                FROM items i
                JOIN subscriptions s ON s.id = i.sub_id
                {where}
                ORDER BY i.published_at DESC, i.id DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
            return [dict(r) for r in rows]

    def unread_total(self) -> int:
        with _DB_LOCK, self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM items WHERE read = 0").fetchone()[0])

    def mark_item_read(self, item_id: int, read: bool = True) -> None:
        with _DB_LOCK, self._connect() as conn:
            conn.execute("UPDATE items SET read = ? WHERE id = ?", (1 if read else 0, item_id))

    def mark_all_read(self, sub_id: int | None = None) -> None:
        with _DB_LOCK, self._connect() as conn:
            if sub_id is None:
                conn.execute("UPDATE items SET read = 1 WHERE read = 0")
            else:
                conn.execute("UPDATE items SET read = 1 WHERE sub_id = ? AND read = 0", (sub_id,))

    def record_poll_result(
        self,
        sub_id: int,
        *,
        ok: bool,
        error: str = "",
        endpoint_id: str | None = None,
        parsed: ParsedFeed | None = None,
    ) -> int:
        now = int(time.time())
        new_count = 0
        with _DB_LOCK, self._connect() as conn:
            if endpoint_id is not None:
                conn.execute("UPDATE subscriptions SET endpoint_id = ? WHERE id = ?", (endpoint_id, sub_id))
            if ok and parsed is not None:
                for ent in parsed.entries:
                    cur = conn.execute(
                        """
                        INSERT OR IGNORE INTO items (sub_id, entry_uid, title, link, summary, published_at, fetched_at, read)
                        VALUES (?, ?, ?, ?, ?, ?, ?, 0)
                        """,
                        (sub_id, ent.entry_uid, ent.title, ent.link, ent.summary, ent.published_at, now),
                    )
                    if cur.rowcount == 1:
                        new_count += 1
                # Prune oldest items beyond per-feed cap (prefer keeping unread)
                conn.execute(
                    """
                    DELETE FROM items WHERE sub_id = ? AND id NOT IN (
                        SELECT id FROM items WHERE sub_id = ?
                        ORDER BY read ASC, published_at DESC, id DESC
                        LIMIT ?
                    )
                    """,
                    (sub_id, sub_id, MAX_ITEMS_PER_SUB),
                )
                conn.execute(
                    """
                    UPDATE subscriptions
                    SET last_polled_at = ?, last_success_at = ?, last_error = '',
                        feed_title = CASE WHEN ? != '' THEN ? ELSE feed_title END
                    WHERE id = ?
                    """,
                    (now, now, parsed.title, parsed.title, sub_id),
                )
            else:
                conn.execute(
                    "UPDATE subscriptions SET last_polled_at = ?, last_error = ? WHERE id = ?",
                    (now, clean_single_line(error, 200), sub_id),
                )
        return new_count

    def due_subscriptions(self, *, now_ts: int | None = None) -> list[dict[str, Any]]:
        now = now_ts if now_ts is not None else int(time.time())
        due: list[dict[str, Any]] = []
        for sub in self.list_subscriptions():
            if not sub.get("enabled"):
                continue
            interval = clamp_interval(int(sub.get("poll_interval_sec") or DEFAULT_POLL_INTERVAL))
            if (now - int(sub.get("last_polled_at") or 0)) >= interval:
                due.append(sub)
        return due


def poll_subscription(
    store: FeedStore,
    sub_id: int,
    *,
    is_auto: bool = False,
    private_client: bool = False,
    daemon_sock: str = DAEMON_SOCK,
    bridge_sock: str = SVC_BRIDGE_SOCK,
) -> dict[str, Any]:
    """Poll one subscription safely, honoring offline mode, Private Client, and blocklist."""
    sub = store.get_subscription(sub_id)
    if not sub:
        return {"ok": False, "sub_id": sub_id, "error": "subscription not found", "new_items": 0}

    target = str(sub["target"])
    is_remote = (target != "local")

    if is_remote:
        if store.get_setting("offline_mode", "0") == "1":
            return {"ok": False, "sub_id": sub_id, "skipped": "offline", "error": "offline mode active", "new_items": 0}
        allow_priv_remote = (store.get_setting("allow_private_remote", "0") == "1")
        if private_client and (is_auto or not allow_priv_remote):
            return {
                "ok": False,
                "sub_id": sub_id,
                "skipped": "private_client",
                "error": "paused in Private Client mode",
                "new_items": 0,
            }
        blocked, reason, eid = check_target_blocked(
            target,
            str(sub.get("endpoint_id") or ""),
            daemon_sock=daemon_sock,
        )
        if eid and eid != sub.get("endpoint_id"):
            store.record_poll_result(sub_id, ok=False, error=reason if blocked else "", endpoint_id=eid)
        if blocked:
            store.record_poll_result(sub_id, ok=False, error=reason, endpoint_id=eid)
            return {"ok": False, "sub_id": sub_id, "skipped": "blocked", "error": reason, "new_items": 0}
    else:
        eid = ""

    try:
        raw_xml = fetch_feed_via_bridge(
            target,
            str(sub["slug"]),
            str(sub["feed_path"]),
            bridge_sock=bridge_sock,
        )
        parsed = parse_feed_xml(raw_xml)
        new_count = store.record_poll_result(sub_id, ok=True, endpoint_id=eid or None, parsed=parsed)
        return {
            "ok": True,
            "sub_id": sub_id,
            "label": sub["label"],
            "new_items": new_count,
            "total_parsed": len(parsed.entries),
            "feed_title": parsed.title,
        }
    except Exception as exc:
        msg = clean_single_line(str(exc) or repr(exc), 200)
        store.record_poll_result(sub_id, ok=False, error=msg, endpoint_id=eid or None)
        return {"ok": False, "sub_id": sub_id, "label": sub["label"], "error": msg, "new_items": 0}
