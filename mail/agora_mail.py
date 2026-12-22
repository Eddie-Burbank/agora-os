#!/usr/bin/env python3
import base64
import json
import re
import sqlite3
import time
import uuid
from pathlib import Path
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

MAIL_DB = Path("/var/lib/agora/mail/mail.db")
_HANDLE_RE = re.compile(r"[^A-Za-z0-9._-]+")
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def sanitize_handle(raw: str) -> str:
    cleaned = _HANDLE_RE.sub("", (raw or "").strip())
    return cleaned[:32]


def sanitize_mailbox(raw: str) -> str:
    cleaned = _HANDLE_RE.sub("", (raw or "").strip().lower())
    return cleaned[:32] or "main"


def format_mail_address(handle: str, endpoint_id: str, mailbox: str = "main") -> str:
    short_id = (endpoint_id or "")[:8]
    mb = sanitize_mailbox(mailbox)
    h = sanitize_handle(handle)
    left = mb if mb != "main" else (h or "main")
    return f"{left}@{short_id}" if short_id else left


def _conn():
    MAIL_DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(MAIL_DB)
    con.row_factory = sqlite3.Row
    return con


def _ensure_column(con: sqlite3.Connection, table: str, col: str, ddl: str):
    existing = {r["name"] for r in con.execute(f"PRAGMA table_info({table})").fetchall()}
    if col not in existing:
        con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


def init_db():
    with _conn() as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS inbox (
                msg_id TEXT PRIMARY KEY,
                sender_id TEXT NOT NULL,
                sender_pubkey TEXT NOT NULL,
                sender_ticket TEXT NOT NULL DEFAULT '',
                sender_handle TEXT NOT NULL DEFAULT '',
                mailbox TEXT NOT NULL DEFAULT 'main',
                subject TEXT NOT NULL,
                body TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                received_at INTEGER NOT NULL,
                verified INTEGER NOT NULL DEFAULT 0,
                read INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS outbox (
                msg_id TEXT PRIMARY KEY,
                recipient_ticket TEXT NOT NULL,
                recipient_label TEXT NOT NULL DEFAULT '',
                mailbox TEXT NOT NULL DEFAULT 'main',
                subject TEXT NOT NULL,
                body TEXT NOT NULL,
                envelope_json TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'queued',
                attempts INTEGER NOT NULL DEFAULT 0,
                last_error TEXT DEFAULT ''
            );
            """
        )
        # Non-destructive migrations for pre-existing mail.db files
        _ensure_column(con, "inbox", "sender_ticket", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(con, "inbox", "sender_handle", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(con, "inbox", "mailbox", "TEXT NOT NULL DEFAULT 'main'")
        _ensure_column(con, "outbox", "recipient_label", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(con, "outbox", "mailbox", "TEXT NOT NULL DEFAULT 'main'")


def _canonical_bytes(envelope: dict) -> bytes:
    payload = {
        "msg_id": envelope["msg_id"],
        "sender_id": envelope["sender_id"],
        "sender_pubkey": envelope["sender_pubkey"],
        "subject": envelope["subject"],
        "body": envelope["body"],
        "created_at": envelope["created_at"],
    }
    if int(envelope.get("v", 1)) >= 2:
        payload["v"] = int(envelope["v"])
        payload["sender_ticket"] = str(envelope.get("sender_ticket", ""))
        payload["sender_handle"] = str(envelope.get("sender_handle", ""))
        payload["mailbox"] = sanitize_mailbox(str(envelope.get("mailbox", "main")))
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def build_signed_envelope(
    secret_key_bytes: bytes,
    sender_id: str,
    subject: str,
    body: str,
    sender_ticket: str = "",
    sender_handle: str = "",
    mailbox: str = "main",
) -> dict:
    priv = Ed25519PrivateKey.from_private_bytes(secret_key_bytes[:32])
    pub_raw = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    envelope = {
        "v": 2,
        "msg_id": str(uuid.uuid4()),
        "sender_id": sender_id,
        "sender_pubkey": base64.b64encode(pub_raw).decode("ascii"),
        "sender_ticket": sender_ticket.strip(),
        "sender_handle": sanitize_handle(sender_handle),
        "mailbox": sanitize_mailbox(mailbox),
        "subject": subject.strip() or "(no subject)",
        "body": body,
        "created_at": int(time.time()),
    }
    sig = priv.sign(_canonical_bytes(envelope))
    envelope["signature"] = base64.b64encode(sig).decode("ascii")
    return envelope


def verify_envelope(envelope: dict) -> bool:
    try:
        pub_raw = base64.b64decode(envelope["sender_pubkey"])
        sig = base64.b64decode(envelope["signature"])
        sender_id = str(envelope["sender_id"])
        # Bind Ed25519 public key to hex-encoded EndpointId
        if _HEX64_RE.match(sender_id) and pub_raw.hex() != sender_id.lower():
            return False
        pub = Ed25519PublicKey.from_public_bytes(pub_raw)
        pub.verify(sig, _canonical_bytes(envelope))
        return True
    except (KeyError, TypeError, ValueError, InvalidSignature):
        return False


def queue_outgoing(
    recipient_ticket: str,
    envelope: dict,
    recipient_label: str = "",
    mailbox: str = "main",
) -> str:
    mb = sanitize_mailbox(mailbox or str(envelope.get("mailbox", "main")))
    with _conn() as con:
        con.execute(
            """
            INSERT INTO outbox
                (msg_id, recipient_ticket, recipient_label, mailbox, subject, body, envelope_json, created_at, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'queued')
            """,
            (
                envelope["msg_id"],
                recipient_ticket.strip(),
                recipient_label.strip(),
                mb,
                envelope["subject"],
                envelope["body"],
                json.dumps(envelope),
                envelope["created_at"],
            ),
        )
    return envelope["msg_id"]


def store_incoming(envelope: dict) -> bool:
    verified = 1 if verify_envelope(envelope) else 0
    if not verified:
        return False
    sender_ticket = str(envelope.get("sender_ticket", "")).strip()
    sender_handle = sanitize_handle(str(envelope.get("sender_handle", "")))
    mailbox = sanitize_mailbox(str(envelope.get("mailbox", "main")))
    with _conn() as con:
        con.execute(
            """
            INSERT OR IGNORE INTO inbox
                (msg_id, sender_id, sender_pubkey, sender_ticket, sender_handle, mailbox,
                 subject, body, created_at, received_at, verified, read)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (
                envelope["msg_id"],
                envelope["sender_id"],
                envelope["sender_pubkey"],
                sender_ticket,
                sender_handle,
                mailbox,
                envelope["subject"],
                envelope["body"],
                int(envelope["created_at"]),
                int(time.time()),
                verified,
            ),
        )
    return True


def get_queued_outbox() -> list[dict]:
    with _conn() as con:
        rows = con.execute(
            "SELECT * FROM outbox WHERE status = 'queued' ORDER BY created_at ASC"
        ).fetchall()
    return [dict(r) for r in rows]


def mark_outbox_sent(msg_id: str):
    with _conn() as con:
        con.execute(
            "UPDATE outbox SET status = 'sent', last_error = '' WHERE msg_id = ?",
            (msg_id,),
        )


def mark_outbox_retry(msg_id: str, error: str):
    with _conn() as con:
        con.execute(
            "UPDATE outbox SET attempts = attempts + 1, last_error = ? WHERE msg_id = ?",
            (error[:200], msg_id),
        )


def list_inbox(mailbox: str | None = None) -> list[dict]:
    with _conn() as con:
        if mailbox:
            rows = con.execute(
                "SELECT * FROM inbox WHERE mailbox = ? ORDER BY received_at DESC",
                (sanitize_mailbox(mailbox),),
            ).fetchall()
        else:
            rows = con.execute(
                "SELECT * FROM inbox ORDER BY received_at DESC"
            ).fetchall()
    return [dict(r) for r in rows]


def list_outbox() -> list[dict]:
    with _conn() as con:
        rows = con.execute(
            "SELECT msg_id, recipient_ticket, recipient_label, mailbox, subject, body, "
            "created_at, status, attempts, last_error "
            "FROM outbox ORDER BY created_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def mark_inbox_read(msg_id: str):
    with _conn() as con:
        con.execute("UPDATE inbox SET read = 1 WHERE msg_id = ?", (msg_id,))
        
def delete_inbox(msg_id: str) -> bool:
    with _conn() as con:
        cur = con.execute("DELETE FROM inbox WHERE msg_id = ?", (msg_id,))
        return cur.rowcount > 0


def delete_outbox(msg_id: str) -> bool:
    with _conn() as con:
        cur = con.execute("DELETE FROM outbox WHERE msg_id = ?", (msg_id,))
        return cur.rowcount > 0


def store_verified_notice(
    msg_id: str,
    sender_id: str,
    sender_pubkey: str,
    sender_ticket: str,
    sender_handle: str,
    mailbox: str,
    subject: str,
    body: str,
    created_at: int | None = None,
) -> bool:
    """Insert an already Ed25519-verified site event (e.g. store order) into the local inbox."""
    now = int(time.time())
    ts = int(created_at or now)
    with _conn() as con:
        con.execute(
            """
            INSERT OR IGNORE INTO inbox
                (msg_id, sender_id, sender_pubkey, sender_ticket, sender_handle, mailbox,
                 subject, body, created_at, received_at, verified, read)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0)
            """,
            (
                str(msg_id),
                str(sender_id),
                str(sender_pubkey),
                str(sender_ticket or "").strip(),
                sanitize_handle(str(sender_handle or "")),
                sanitize_mailbox(mailbox),
                str(subject or "(site notice)").strip()[:200],
                str(body or ""),
                ts,
                now,
            ),
        )
    return True
