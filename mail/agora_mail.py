#!/usr/bin/env python3
import base64
import json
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


def _conn():
    MAIL_DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(MAIL_DB)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with _conn() as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS inbox (
                msg_id TEXT PRIMARY KEY,
                sender_id TEXT NOT NULL,
                sender_pubkey TEXT NOT NULL,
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


def _canonical_bytes(envelope: dict) -> bytes:
    payload = {
        "msg_id": envelope["msg_id"],
        "sender_id": envelope["sender_id"],
        "sender_pubkey": envelope["sender_pubkey"],
        "subject": envelope["subject"],
        "body": envelope["body"],
        "created_at": envelope["created_at"],
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def build_signed_envelope(
    secret_key_bytes: bytes, sender_id: str, subject: str, body: str
) -> dict:
    priv = Ed25519PrivateKey.from_private_bytes(secret_key_bytes[:32])
    pub_raw = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    envelope = {
        "msg_id": str(uuid.uuid4()),
        "sender_id": sender_id,
        "sender_pubkey": base64.b64encode(pub_raw).decode("ascii"),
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
        pub = Ed25519PublicKey.from_public_bytes(pub_raw)
        pub.verify(sig, _canonical_bytes(envelope))
        return True
    except (KeyError, ValueError, InvalidSignature):
        return False


def queue_outgoing(recipient_ticket: str, envelope: dict) -> str:
    with _conn() as con:
        con.execute(
            """
            INSERT INTO outbox (msg_id, recipient_ticket, subject, body, envelope_json, created_at, status)
            VALUES (?, ?, ?, ?, ?, ?, 'queued')
            """,
            (
                envelope["msg_id"],
                recipient_ticket.strip(),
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
    with _conn() as con:
        con.execute(
            """
            INSERT OR IGNORE INTO inbox
                (msg_id, sender_id, sender_pubkey, subject, body, created_at, received_at, verified, read)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (
                envelope["msg_id"],
                envelope["sender_id"],
                envelope["sender_pubkey"],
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


def list_inbox() -> list[dict]:
    with _conn() as con:
        rows = con.execute(
            "SELECT * FROM inbox ORDER BY received_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def list_outbox() -> list[dict]:
    with _conn() as con:
        rows = con.execute(
            "SELECT msg_id, recipient_ticket, subject, body, created_at, status, attempts, last_error "
            "FROM outbox ORDER BY created_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def mark_inbox_read(msg_id: str):
    with _conn() as con:
        con.execute("UPDATE inbox SET read = 1 WHERE msg_id = ?", (msg_id,))