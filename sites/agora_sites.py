#!/usr/bin/env python3
"""Host-anchored declarative SQLite + Ed25519 backend & moderation engine for Agora [SITE] apps."""
import base64
import hashlib
import json
import os
import re
import sqlite3
import time
import uuid
from pathlib import Path, PurePosixPath
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

SITE_DATA_DIR = Path("/var/lib/agora/sites")
SITE_MANIFEST_NAME = ".agora-site.json"

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{0,31}$")
_FIELD_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,31}$")
_HANDLE_RE = re.compile(r"[^A-Za-z0-9._-]+")
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_IMAGE_DATA_URL_RE = re.compile(r"^data:image/(webp|jpeg|png);base64,([A-Za-z0-9+/=]+)$")

READ_MODES = {"public", "signed_peers", "contacts_only", "owner_only", "owner_or_author"}
WRITE_MODES = {"signed_peers", "contacts_only", "owner_only"}
MOD_MODES = {"open", "pre_moderated"}
RECORD_STATUSES = {"approved", "pending", "hidden"}

MAX_PAYLOAD_BYTES = 300 * 1024
DEFAULT_MAX_DB_MB = 50
MAX_CLOCK_SKEW_SEC = 300
FLAG_RATE_LIMIT_SEC = 5


def init_storage(data_dir: Path = SITE_DATA_DIR) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)


def sanitize_handle(raw: str) -> str:
    return _HANDLE_RE.sub("", (raw or "").strip())[:32]


def normalize_site_id(raw: str) -> str:
    """Normalize a relative POSIX folder path inside PUBLIC_DIR (rejects traversal)."""
    s = str(raw or "").strip().replace("\\", "/").strip("/")
    if not s or "\x00" in s:
        return ""
    parts = [p for p in PurePosixPath(s).parts if p not in ("", ".")]
    if not parts or any(p == ".." or p.startswith(".") for p in parts):
        return ""
    return "/".join(parts)


def resolve_site_dir(public_dir: Path, site_id: str) -> tuple[str, Path] | tuple[None, None]:
    norm = normalize_site_id(site_id)
    if not norm:
        return None, None
    pub = public_dir.resolve()
    target = (pub / norm).resolve()
    if not target.is_relative_to(pub) or not target.is_dir():
        return None, None
    if not (target / SITE_MANIFEST_NAME).is_file():
        return None, None
    return norm, target


def _db_path_for_site(site_id: str, data_dir: Path = SITE_DATA_DIR) -> Path:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", site_id).strip("_")[:40] or "site"
    digest = hashlib.sha256(site_id.encode("utf-8")).hexdigest()[:12]
    return data_dir / f"{slug}_{digest}.db"


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path, timeout=5.0)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=5000")
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS records (
            id TEXT PRIMARY KEY,
            collection TEXT NOT NULL,
            parent_id TEXT NOT NULL DEFAULT '',
            author_id TEXT NOT NULL,
            author_pubkey TEXT NOT NULL,
            author_handle TEXT NOT NULL DEFAULT '',
            author_ticket TEXT NOT NULL DEFAULT '',
            data_json TEXT NOT NULL,
            signature TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'approved',
            pinned INTEGER NOT NULL DEFAULT 0,
            locked INTEGER NOT NULL DEFAULT 0,
            host_note TEXT NOT NULL DEFAULT '',
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_records_col_time
            ON records(collection, status, pinned DESC, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_records_parent
            ON records(collection, parent_id, created_at ASC);
        CREATE INDEX IF NOT EXISTS idx_records_author
            ON records(collection, author_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS flags (
            id TEXT PRIMARY KEY,
            record_id TEXT NOT NULL,
            collection TEXT NOT NULL,
            reporter_id TEXT NOT NULL,
            reporter_handle TEXT NOT NULL DEFAULT '',
            reason TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'open',
            created_at INTEGER NOT NULL,
            UNIQUE(record_id, reporter_id)
        );
        CREATE INDEX IF NOT EXISTS idx_flags_status_rec
            ON flags(status, collection, record_id);

        CREATE TABLE IF NOT EXISTS mod_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            action TEXT NOT NULL,
            collection TEXT NOT NULL DEFAULT '',
            target_id TEXT NOT NULL DEFAULT '',
            detail TEXT NOT NULL DEFAULT '',
            created_at INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS site_policy (
            key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL,
            updated_at INTEGER NOT NULL
        );
        """
    )
    return con


def _log_mod(con: sqlite3.Connection, action: str, collection: str, target_id: str, detail: str = "") -> None:
    con.execute(
        "INSERT INTO mod_log (action, collection, target_id, detail, created_at) VALUES (?, ?, ?, ?, ?)",
        (str(action)[:40], str(collection)[:40], str(target_id)[:80], str(detail)[:280], int(time.time())),
    )


def _parse_collection_spec(name: str, raw: dict) -> dict | None:
    if not _IDENT_RE.match(name) or not isinstance(raw, dict):
        return None
    read_mode = str(raw.get("read", "public")).lower()
    if read_mode not in READ_MODES:
        read_mode = "public"
    write_mode = str(raw.get("write", "owner_only")).lower()
    if write_mode not in WRITE_MODES:
        write_mode = "owner_only"
    mod_mode = str(raw.get("moderation", "open")).lower()
    if mod_mode not in MOD_MODES:
        mod_mode = "open"

    raw_fields = raw.get("fields", {})
    fields: dict[str, dict] = {}
    if isinstance(raw_fields, dict):
        for fname, fspec in raw_fields.items():
            if not _FIELD_RE.match(str(fname)) or not isinstance(fspec, dict):
                continue
            ftype = str(fspec.get("type", "string")).lower()
            if ftype not in ("string", "int", "float", "bool", "image"):
                ftype = "string"
            max_cap = 260000 if ftype == "image" else 32000
            default_max = 210000 if ftype == "image" else 2000
            spec = {
                "type": ftype,
                "required": bool(fspec.get("required", False)),
                "max_len": max(1, min(int(fspec.get("max_len", default_max)), max_cap)),
            }
            if "default" in fspec:
                spec["default"] = fspec["default"]
            if "min" in fspec:
                spec["min"] = fspec["min"]
            if "max" in fspec:
                spec["max"] = fspec["max"]
            if isinstance(fspec.get("choices"), list):
                spec["choices"] = fspec["choices"][:64]
            fields[str(fname)] = spec

    parent_col = str(raw.get("parent_collection", "")).strip()
    parent_fld = str(raw.get("parent_field", "")).strip()
    if not (_IDENT_RE.match(parent_col) and _FIELD_RE.match(parent_fld)):
        parent_col, parent_fld = "", ""

    stock_col = str(raw.get("stock_collection", "")).strip()
    stock_item = str(raw.get("stock_item_field", "")).strip()
    stock_qty = str(raw.get("stock_qty_field", "")).strip()
    if not (_IDENT_RE.match(stock_col) and _FIELD_RE.match(stock_item) and _FIELD_RE.match(stock_qty)):
        stock_col, stock_item, stock_qty = "", "", ""

    notify_mb = _HANDLE_RE.sub("", str(raw.get("notify_mailbox", "")).strip().lower())[:32]

    return {
        "name": name,
        "read": read_mode,
        "write": write_mode,
        "moderation": mod_mode,
        "rate_limit_sec": max(0, min(int(raw.get("rate_limit_sec", 5)), 86400)),
        "max_rows": max(1, min(int(raw.get("max_rows", 10000)), 250000)),
        "parent_collection": parent_col,
        "parent_field": parent_fld,
        "stock_collection": stock_col,
        "stock_item_field": stock_item,
        "stock_qty_field": stock_qty,
        "notify_mailbox": notify_mb,
        "fields": fields,
    }


def load_site_manifest(public_dir: Path, site_id: str) -> tuple[str | None, dict | None, str]:
    norm, site_dir = resolve_site_dir(public_dir, site_id)
    if not norm or not site_dir:
        return None, None, "Site not found or missing .agora-site.json"
    try:
        raw = json.loads((site_dir / SITE_MANIFEST_NAME).read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return None, None, "Invalid .agora-site.json (must be a JSON object)"
    except Exception as e:
        return None, None, f"Failed to parse .agora-site.json: {e}"

    collections: dict[str, dict] = {}
    raw_cols = raw.get("collections", {})
    if isinstance(raw_cols, dict):
        for cname, cspec in raw_cols.items():
            parsed = _parse_collection_spec(str(cname), cspec)
            if parsed:
                collections[parsed["name"]] = parsed

    flag_mb = _HANDLE_RE.sub("", str(raw.get("flag_mailbox", "moderation")).strip().lower())[:32] or "moderation"
    manifest = {
        "site_id": norm,
        "name": str(raw.get("name") or PurePosixPath(norm).name)[:100],
        "template": str(raw.get("template") or "custom")[:40],
        "description": str(raw.get("description") or "")[:280],
        "max_db_mb": max(1, min(int(raw.get("max_db_mb", DEFAULT_MAX_DB_MB)), 500)),
        "hide_blocked": bool(raw.get("hide_blocked", True)),
        "flag_mailbox": flag_mb,
        "collections": collections,
    }
    return norm, manifest, ""


def _apply_policy_overrides(manifest: dict, norm: str, data_dir: Path = SITE_DATA_DIR) -> dict:
    db_path = _db_path_for_site(norm, data_dir)
    if not db_path.is_file():
        return manifest
    try:
        with _connect(db_path) as con:
            rows = con.execute("SELECT key, value_json FROM site_policy").fetchall()
    except Exception:
        return manifest
    for row in rows:
        key = str(row["key"])
        try:
            val = json.loads(row["value_json"])
        except Exception:
            continue
        if key == "hide_blocked":
            manifest["hide_blocked"] = bool(val)
        elif key == "flag_mailbox":
            clean_mb = _HANDLE_RE.sub("", str(val or "").strip().lower())[:32]
            if clean_mb:
                manifest["flag_mailbox"] = clean_mb
        elif key.startswith("col:") and isinstance(val, dict):
            cname = key[4:]
            cspec = manifest["collections"].get(cname)
            if not cspec:
                continue
            if val.get("moderation") in MOD_MODES:
                cspec["moderation"] = val["moderation"]
            if val.get("read") in READ_MODES:
                cspec["read"] = val["read"]
            if val.get("write") in WRITE_MODES:
                cspec["write"] = val["write"]
            if "rate_limit_sec" in val:
                try:
                    cspec["rate_limit_sec"] = max(0, min(int(val["rate_limit_sec"]), 86400))
                except (TypeError, ValueError):
                    pass
    return manifest


def load_effective_manifest(
    public_dir: Path,
    site_id: str,
    data_dir: Path = SITE_DATA_DIR,
) -> tuple[str | None, dict | None, str]:
    norm, manifest, err = load_site_manifest(public_dir, site_id)
    if not norm or not manifest:
        return None, None, err
    return norm, _apply_policy_overrides(manifest, norm, data_dir), ""


def list_local_sites(public_dir: Path, data_dir: Path = SITE_DATA_DIR) -> list[dict]:
    pub = public_dir.resolve()
    if not pub.exists():
        return []
    found: list[dict] = []
    for root, _, filenames in os.walk(pub):
        if SITE_MANIFEST_NAME not in filenames:
            continue
        rel = Path(root).relative_to(pub).as_posix()
        norm, manifest, _err = load_effective_manifest(pub, rel, data_dir)
        if not norm or not manifest:
            continue
        pending = hidden = total = open_flags = 0
        db_path = _db_path_for_site(norm, data_dir)
        if db_path.is_file():
            try:
                with _connect(db_path) as con:
                    total = con.execute("SELECT COUNT(*) FROM records").fetchone()[0]
                    pending = con.execute("SELECT COUNT(*) FROM records WHERE status = 'pending'").fetchone()[0]
                    hidden = con.execute("SELECT COUNT(*) FROM records WHERE status = 'hidden'").fetchone()[0]
                    open_flags = con.execute("SELECT COUNT(*) FROM flags WHERE status = 'open'").fetchone()[0]
            except Exception:
                pass
        found.append({
            "site_id": norm,
            "name": manifest["name"],
            "template": manifest["template"],
            "collections": list(manifest["collections"].keys()),
            "hide_blocked": manifest["hide_blocked"],
            "total_records": total,
            "pending_count": pending,
            "hidden_count": hidden,
            "open_flags_count": open_flags,
        })
    found.sort(key=lambda s: s["site_id"].lower())
    return found


# --- Ed25519 Signing & Verification ---
def _canonical_submission_bytes(envelope: dict) -> bytes:
    payload = {
        "v": int(envelope.get("v", 1)),
        "action": str(envelope.get("action", "submit")),
        "site_id": str(envelope["site_id"]),
        "host_id": str(envelope["host_id"]),
        "collection": str(envelope["collection"]),
        "record_id": str(envelope["record_id"]),
        "author_id": str(envelope["author_id"]),
        "author_pubkey": str(envelope["author_pubkey"]),
        "author_handle": sanitize_handle(str(envelope.get("author_handle", ""))),
        "author_ticket": str(envelope.get("author_ticket", "")).strip(),
        "data": envelope["data"],
        "created_at": int(envelope["created_at"]),
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def build_signed_submission(
    secret_key_bytes: bytes,
    author_id: str,
    host_id: str,
    site_id: str,
    collection: str,
    data: dict,
    author_handle: str = "",
    author_ticket: str = "",
    record_id: str = "",
) -> dict:
    priv = Ed25519PrivateKey.from_private_bytes(secret_key_bytes[:32])
    pub_raw = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    envelope = {
        "v": 1,
        "action": "submit",
        "site_id": normalize_site_id(site_id),
        "host_id": str(host_id).strip(),
        "collection": str(collection).strip(),
        "record_id": (record_id or str(uuid.uuid4())).strip(),
        "author_id": str(author_id).strip(),
        "author_pubkey": base64.b64encode(pub_raw).decode("ascii"),
        "author_handle": sanitize_handle(author_handle),
        "author_ticket": str(author_ticket or "").strip(),
        "data": data if isinstance(data, dict) else {},
        "created_at": int(time.time()),
    }
    sig = priv.sign(_canonical_submission_bytes(envelope))
    envelope["signature"] = base64.b64encode(sig).decode("ascii")
    return envelope


def verify_signed_submission(envelope: dict, expected_host_id: str, expected_site_id: str) -> tuple[bool, str]:
    try:
        if not isinstance(envelope, dict):
            return False, "Invalid submission envelope"
        if str(envelope.get("site_id", "")) != expected_site_id:
            return False, "Submission site_id mismatch"
        if str(envelope.get("host_id", "")) != expected_host_id:
            return False, "Submission host_id mismatch"
        author_id = str(envelope["author_id"])
        pub_raw = base64.b64decode(envelope["author_pubkey"])
        sig = base64.b64decode(envelope["signature"])
        if _HEX64_RE.match(author_id) and pub_raw.hex() != author_id.lower():
            return False, "Ed25519 public key does not match author_id"
        created_at = int(envelope["created_at"])
        if abs(int(time.time()) - created_at) > MAX_CLOCK_SKEW_SEC:
            return False, "Submission timestamp outside allowed 5-minute window"
        pub = Ed25519PublicKey.from_public_bytes(pub_raw)
        pub.verify(sig, _canonical_submission_bytes(envelope))
        return True, ""
    except (KeyError, TypeError, ValueError, InvalidSignature):
        return False, "Invalid Ed25519 signature"


def _validate_data(spec: dict, raw_data: dict, partial: bool = False) -> tuple[dict | None, str]:
    if not isinstance(raw_data, dict):
        return None, "Submission data must be a JSON object"
    fields = spec["fields"]
    unknown = [k for k in raw_data.keys() if k not in fields]
    if unknown:
        return None, f"Unexpected field(s): {', '.join(unknown[:5])}"

    cleaned: dict = {}
    for fname, fspec in fields.items():
        if fname not in raw_data or raw_data[fname] is None:
            if partial:
                continue
            if "default" in fspec:
                val = fspec["default"]
            elif fspec["required"]:
                return None, f"Missing required field: {fname}"
            else:
                continue
        else:
            val = raw_data[fname]

        ftype = fspec["type"]
        if ftype == "string":
            if not isinstance(val, str):
                val = str(val)
            val = val.strip()
            if fspec["required"] and not val:
                return None, f"Field '{fname}' cannot be empty"
            if len(val) > fspec["max_len"]:
                return None, f"Field '{fname}' exceeds {fspec['max_len']} characters"
        elif ftype == "int":
            if isinstance(val, bool):
                return None, f"Field '{fname}' must be an integer"
            try:
                val = int(val)
            except (TypeError, ValueError):
                return None, f"Field '{fname}' must be an integer"
            if "min" in fspec and val < int(fspec["min"]):
                return None, f"Field '{fname}' must be >= {fspec['min']}"
            if "max" in fspec and val > int(fspec["max"]):
                return None, f"Field '{fname}' must be <= {fspec['max']}"
        elif ftype == "float":
            if isinstance(val, bool):
                return None, f"Field '{fname}' must be a number"
            try:
                val = float(val)
            except (TypeError, ValueError):
                return None, f"Field '{fname}' must be a number"
            if "min" in fspec and val < float(fspec["min"]):
                return None, f"Field '{fname}' must be >= {fspec['min']}"
            if "max" in fspec and val > float(fspec["max"]):
                return None, f"Field '{fname}' must be <= {fspec['max']}"
        elif ftype == "bool":
            val = bool(val)
        elif ftype == "image":
            if not isinstance(val, str):
                return None, f"Field '{fname}' must be a base64 image data URL"
            val = val.strip()
            if not val:
                if fspec["required"]:
                    return None, f"Field '{fname}' requires an image"
            else:
                if len(val) > fspec["max_len"]:
                    return None, f"Image '{fname}' exceeds size limit ({fspec['max_len']} chars)"
                m = _IMAGE_DATA_URL_RE.match(val)
                if not m:
                    return None, f"Image '{fname}' must be a valid WebP, JPEG, or PNG data URL"
                fmt, b64_part = m.group(1), m.group(2)
                try:
                    raw_img = base64.b64decode(b64_part, validate=True)
                except Exception:
                    return None, f"Image '{fname}' has invalid base64 data"
                valid_magic = (
                    (fmt == "webp" and len(raw_img) >= 12 and raw_img[:4] == b"RIFF" and raw_img[8:12] == b"WEBP")
                    or (fmt == "jpeg" and len(raw_img) >= 3 and raw_img[:3] == b"\xff\xd8\xff")
                    or (fmt == "png" and len(raw_img) >= 8 and raw_img[:8] == b"\x89PNG\r\n\x1a\n")
                )
                if not valid_magic:
                    return None, f"Image '{fname}' header does not match declared {fmt} format"

        if "choices" in fspec and val not in fspec["choices"]:
            return None, f"Invalid value for '{fname}'"

        cleaned[fname] = val

    if len(json.dumps(cleaned, separators=(",", ":")).encode("utf-8")) > MAX_PAYLOAD_BYTES:
        return None, "Submission exceeds maximum payload size"
    return cleaned, ""


def _can_read(read_mode: str, is_owner: bool, is_contact: bool, requester_id: str) -> bool:
    if is_owner:
        return True
    if read_mode == "public":
        return True
    if read_mode in ("signed_peers", "owner_or_author"):
        return bool(requester_id)
    if read_mode == "contacts_only":
        return bool(requester_id and is_contact)
    return False


def _can_write(write_mode: str, is_owner: bool, is_contact: bool, requester_id: str) -> bool:
    if is_owner:
        return True
    if write_mode == "signed_peers":
        return bool(requester_id)
    if write_mode == "contacts_only":
        return bool(requester_id and is_contact)
    return False


def _row_to_dict(row: sqlite3.Row) -> dict:
    try:
        data = json.loads(row["data_json"])
    except Exception:
        data = {}
    return {
        "id": row["id"],
        "collection": row["collection"],
        "parent_id": row["parent_id"],
        "author_id": row["author_id"],
        "author_handle": row["author_handle"],
        "author_ticket": row["author_ticket"],
        "data": data,
        "status": row["status"],
        "pinned": bool(row["pinned"]),
        "locked": bool(row["locked"]),
        "host_note": row["host_note"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


# --- Core Site Operations ---
def get_site_info(
    public_dir: Path,
    site_id: str,
    host_id: str,
    requester_id: str,
    is_owner: bool,
    is_contact: bool,
    data_dir: Path = SITE_DATA_DIR,
) -> dict:
    norm, manifest, err = load_effective_manifest(public_dir, site_id, data_dir)
    if not norm or not manifest:
        return {"ok": False, "error": err}

    counts: dict[str, dict[str, int]] = {}
    total_open_flags = 0
    total_hidden = 0
    db_path = _db_path_for_site(norm, data_dir)
    if db_path.is_file():
        with _connect(db_path) as con:
            if is_owner:
                total_open_flags = con.execute("SELECT COUNT(*) FROM flags WHERE status = 'open'").fetchone()[0]
                total_hidden = con.execute("SELECT COUNT(*) FROM records WHERE status = 'hidden'").fetchone()[0]
            for cname, cspec in manifest["collections"].items():
                if not _can_read(cspec["read"], is_owner, is_contact, requester_id):
                    continue
                if is_owner:
                    approved = con.execute(
                        "SELECT COUNT(*) FROM records WHERE collection = ? AND status = 'approved'",
                        (cname,),
                    ).fetchone()[0]
                    pending = con.execute(
                        "SELECT COUNT(*) FROM records WHERE collection = ? AND status = 'pending'",
                        (cname,),
                    ).fetchone()[0]
                    hidden = con.execute(
                        "SELECT COUNT(*) FROM records WHERE collection = ? AND status = 'hidden'",
                        (cname,),
                    ).fetchone()[0]
                    flagged = con.execute(
                        "SELECT COUNT(DISTINCT record_id) FROM flags WHERE collection = ? AND status = 'open'",
                        (cname,),
                    ).fetchone()[0]
                    counts[cname] = {"approved": approved, "pending": pending, "hidden": hidden, "flagged": flagged}
                elif cspec["read"] == "owner_or_author":
                    own = con.execute(
                        "SELECT COUNT(*) FROM records WHERE collection = ? AND author_id = ? AND status != 'hidden'",
                        (cname, requester_id),
                    ).fetchone()[0]
                    counts[cname] = {"approved": own}
                else:
                    approved = con.execute(
                        "SELECT COUNT(*) FROM records WHERE collection = ? AND status = 'approved'",
                        (cname,),
                    ).fetchone()[0]
                    counts[cname] = {"approved": approved}

    cols_out = {}
    for cname, cspec in manifest["collections"].items():
        cols_out[cname] = {
            "read": cspec["read"],
            "write": cspec["write"],
            "moderation": cspec["moderation"],
            "rate_limit_sec": cspec["rate_limit_sec"],
            "can_read": _can_read(cspec["read"], is_owner, is_contact, requester_id),
            "can_write": _can_write(cspec["write"], is_owner, is_contact, requester_id),
            "fields": cspec["fields"],
            "counts": counts.get(cname, {"approved": 0}),
        }

    return {
        "ok": True,
        "site_id": norm,
        "host_id": host_id,
        "name": manifest["name"],
        "template": manifest["template"],
        "description": manifest["description"],
        "hide_blocked": manifest["hide_blocked"],
        "flag_mailbox": manifest["flag_mailbox"],
        "open_flags": total_open_flags,
        "hidden_count": total_hidden,
        "is_owner": is_owner,
        "collections": cols_out,
    }


def query_collection(
    public_dir: Path,
    site_id: str,
    collection: str,
    requester_id: str,
    is_owner: bool,
    is_contact: bool,
    parent_id: str = "",
    record_id: str = "",
    filters: dict | None = None,
    status: str = "",
    order: str = "",
    limit: int = 100,
    offset: int = 0,
    blocked_ids: set[str] | None = None,
    flagged_only: bool = False,
    data_dir: Path = SITE_DATA_DIR,
) -> dict:
    norm, manifest, err = load_effective_manifest(public_dir, site_id, data_dir)
    if not norm or not manifest:
        return {"ok": False, "error": err}
    cspec = manifest["collections"].get(collection)
    if not cspec:
        return {"ok": False, "error": f"Unknown collection: {collection}"}
    if not _can_read(cspec["read"], is_owner, is_contact, requester_id):
        return {"ok": False, "error": "Read access denied for this collection"}

    where = ["collection = ?"]
    params: list = [collection]
    clean_blocked = sorted({str(x) for x in (blocked_ids or set()) if x})

    if cspec["read"] == "owner_or_author" and not is_owner:
        where.append("author_id = ?")
        params.append(requester_id)

    if record_id:
        where.append("id = ?")
        params.append(str(record_id).strip())
    if parent_id:
        where.append("parent_id = ?")
        params.append(str(parent_id).strip())

    if not is_owner and manifest.get("hide_blocked", True) and clean_blocked:
        ph = ",".join("?" for _ in clean_blocked)
        where.append(f"author_id NOT IN ({ph})")
        params.extend(clean_blocked)

    req_status = str(status or "").strip().lower()
    if is_owner:
        if flagged_only:
            where.append(
                "EXISTS (SELECT 1 FROM flags f WHERE f.record_id = records.id "
                "AND f.collection = records.collection AND f.status = 'open')"
            )
        elif req_status in RECORD_STATUSES:
            where.append("status = ?")
            params.append(req_status)
        elif req_status != "all":
            where.append("status != 'hidden'")
    else:
        if requester_id:
            where.append("(status = 'approved' OR (status = 'pending' AND author_id = ?))")
            params.append(requester_id)
        else:
            where.append("status = 'approved'")

    if isinstance(filters, dict):
        for fk, fv in filters.items():
            fk_s = str(fk)
            if fk_s not in cspec["fields"] or not _FIELD_RE.match(fk_s):
                return {"ok": False, "error": f"Invalid filter field: {fk_s}"}
            if not isinstance(fv, (str, int, float, bool)):
                return {"ok": False, "error": f"Invalid filter value for {fk_s}"}
            where.append("json_extract(data_json, ?) = ?")
            params.append(f"$.{fk_s}")
            params.append(fv)

    lim = max(1, min(int(limit or 100), 200))
    off = max(0, int(offset or 0))
    ord_low = str(order or "").strip().lower()
    if ord_low not in ("asc", "desc"):
        ord_low = "asc" if parent_id else "desc"

    sql = (
        f"SELECT * FROM records WHERE {' AND '.join(where)} "
        f"ORDER BY pinned DESC, created_at {ord_low.upper()} LIMIT ? OFFSET ?"
    )
    params.extend([lim, off])

    child_cols = [
        cn for cn, cs in manifest["collections"].items() if cs["parent_collection"] == collection
    ]

    db_path = _db_path_for_site(norm, data_dir)
    if not db_path.is_file():
        return {"ok": True, "site_id": norm, "collection": collection, "records": []}

    blocked_set = set(clean_blocked)
    with _connect(db_path) as con:
        rows = con.execute(sql, params).fetchall()
        records = [_row_to_dict(r) for r in rows]

        if records and child_cols:
            ids = [r["id"] for r in records]
            ph = ",".join("?" for _ in ids)
            child_col = child_cols[0]
            c_params: list = [child_col, *ids]
            c_filter = ""
            if not is_owner and manifest.get("hide_blocked", True) and clean_blocked:
                bph = ",".join("?" for _ in clean_blocked)
                c_filter = f" AND author_id NOT IN ({bph})"
                c_params.extend(clean_blocked)
            count_rows = con.execute(
                f"SELECT parent_id, COUNT(*) AS cnt FROM records "
                f"WHERE collection = ? AND status = 'approved' AND parent_id IN ({ph}){c_filter} "
                f"GROUP BY parent_id",
                c_params,
            ).fetchall()
            cmap = {cr["parent_id"]: cr["cnt"] for cr in count_rows}
            for rec in records:
                rec["reply_count"] = cmap.get(rec["id"], 0)

        if records and is_owner:
            ids = [r["id"] for r in records]
            ph = ",".join("?" for _ in ids)
            f_rows = con.execute(
                f"SELECT record_id, COUNT(*) AS cnt FROM flags "
                f"WHERE collection = ? AND status = 'open' AND record_id IN ({ph}) "
                f"GROUP BY record_id",
                [collection, *ids],
            ).fetchall()
            fmap = {fr["record_id"]: fr["cnt"] for fr in f_rows}
            for rec in records:
                rec["flag_count"] = fmap.get(rec["id"], 0)
                rec["author_blocked"] = rec["author_id"] in blocked_set

    return {
        "ok": True,
        "site_id": norm,
        "collection": collection,
        "is_owner": is_owner,
        "records": records,
    }


def submit_record(
    public_dir: Path,
    site_id: str,
    host_id: str,
    envelope: dict,
    is_owner: bool,
    is_contact: bool,
    remote_id: str = "",
    verified_ticket: str = "",
    data_dir: Path = SITE_DATA_DIR,
) -> dict:
    norm, manifest, err = load_effective_manifest(public_dir, site_id, data_dir)
    if not norm or not manifest:
        return {"ok": False, "error": err}

    ok_sig, sig_err = verify_signed_submission(envelope, host_id, norm)
    if not ok_sig:
        return {"ok": False, "error": sig_err}

    author_id = str(envelope["author_id"])
    if remote_id and author_id != remote_id:
        return {"ok": False, "error": "Signed author_id does not match authenticated QUIC peer"}

    collection = str(envelope.get("collection", ""))
    cspec = manifest["collections"].get(collection)
    if not cspec:
        return {"ok": False, "error": f"Unknown collection: {collection}"}

    if not _can_write(cspec["write"], is_owner, is_contact, author_id):
        return {"ok": False, "error": "Write access denied for this collection"}

    cleaned_data, val_err = _validate_data(cspec, envelope.get("data", {}), partial=False)
    if cleaned_data is None:
        return {"ok": False, "error": val_err}

    db_path = _db_path_for_site(norm, data_dir)
    if not is_owner and db_path.is_file():
        if db_path.stat().st_size >= manifest["max_db_mb"] * 1024 * 1024:
            return {"ok": False, "error": "Site storage quota reached"}

    parent_id = ""
    if cspec["parent_collection"] and cspec["parent_field"]:
        parent_id = str(cleaned_data.get(cspec["parent_field"], "")).strip()
        if not parent_id:
            return {"ok": False, "error": f"Missing {cspec['parent_field']}"}

    now = int(time.time())
    record_id = str(envelope["record_id"]).strip()[:64]
    if not record_id:
        return {"ok": False, "error": "Missing record_id"}

    status = "approved" if (is_owner or cspec["moderation"] == "open") else "pending"
    author_handle = sanitize_handle(str(envelope.get("author_handle", "")))
    author_ticket = verified_ticket if remote_id else str(envelope.get("author_ticket", "")).strip()

    con = _connect(db_path)
    try:
        con.execute("BEGIN IMMEDIATE")
        if con.execute("SELECT 1 FROM records WHERE id = ?", (record_id,)).fetchone():
            con.rollback()
            return {"ok": False, "error": "Duplicate submission ID"}

        if not is_owner:
            row_count = con.execute(
                "SELECT COUNT(*) FROM records WHERE collection = ?", (collection,)
            ).fetchone()[0]
            if row_count >= cspec["max_rows"]:
                con.rollback()
                return {"ok": False, "error": "Collection row limit reached"}

            if cspec["rate_limit_sec"] > 0:
                last_row = con.execute(
                    "SELECT MAX(created_at) FROM records WHERE collection = ? AND author_id = ?",
                    (collection, author_id),
                ).fetchone()
                last_ts = int(last_row[0] or 0) if last_row else 0
                wait = cspec["rate_limit_sec"] - (now - last_ts)
                if wait > 0:
                    con.rollback()
                    return {"ok": False, "error": f"Rate limited — please wait {wait}s before posting again"}

        if cspec["parent_collection"]:
            prow = con.execute(
                "SELECT status, locked FROM records WHERE collection = ? AND id = ?",
                (cspec["parent_collection"], parent_id),
            ).fetchone()
            if not prow or prow["status"] != "approved":
                con.rollback()
                return {"ok": False, "error": "Parent thread/item not found"}
            if prow["locked"] and not is_owner:
                con.rollback()
                return {"ok": False, "error": "Thread is locked by host"}

        if cspec["stock_collection"]:
            item_id = str(cleaned_data.get(cspec["stock_item_field"], "")).strip()
            qty = int(cleaned_data.get(cspec["stock_qty_field"], 1))
            srow = con.execute(
                "SELECT data_json, status FROM records WHERE collection = ? AND id = ?",
                (cspec["stock_collection"], item_id),
            ).fetchone()
            if not srow or srow["status"] != "approved":
                con.rollback()
                return {"ok": False, "error": "Requested item is no longer available"}
            sdata = json.loads(srow["data_json"])
            avail = int(sdata.get("stock", 0))
            if qty <= 0 or avail < qty:
                con.rollback()
                return {"ok": False, "error": f"Insufficient stock (available: {avail})"}
            sdata["stock"] = avail - qty
            if sdata["stock"] == 0 and "status" in sdata:
                sdata["status"] = "Sold Out"
            con.execute(
                "UPDATE records SET data_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(sdata, separators=(",", ":")), now, item_id),
            )

        con.execute(
            """
            INSERT INTO records
                (id, collection, parent_id, author_id, author_pubkey, author_handle,
                 author_ticket, data_json, signature, status, pinned, locked, host_note,
                 created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, '', ?, ?)
            """,
            (
                record_id,
                collection,
                parent_id,
                author_id,
                str(envelope["author_pubkey"]),
                author_handle,
                author_ticket,
                json.dumps(cleaned_data, separators=(",", ":")),
                str(envelope["signature"]),
                status,
                now,
                now,
            ),
        )
        con.commit()
        saved_row = con.execute("SELECT * FROM records WHERE id = ?", (record_id,)).fetchone()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()

    res = {
        "ok": True,
        "site_id": norm,
        "collection": collection,
        "record": _row_to_dict(saved_row),
    }
    if cspec["notify_mailbox"]:
        res["notify_mailbox"] = cspec["notify_mailbox"]
        res["site_name"] = manifest["name"]
        res["author_pubkey"] = str(envelope["author_pubkey"])
    return res


def delete_record(
    public_dir: Path,
    site_id: str,
    collection: str,
    record_id: str,
    requester_id: str,
    is_owner: bool,
    data_dir: Path = SITE_DATA_DIR,
) -> dict:
    norm, manifest, err = load_effective_manifest(public_dir, site_id, data_dir)
    if not norm or not manifest:
        return {"ok": False, "error": err}
    if collection not in manifest["collections"]:
        return {"ok": False, "error": f"Unknown collection: {collection}"}

    db_path = _db_path_for_site(norm, data_dir)
    if not db_path.is_file():
        return {"ok": False, "error": "Record not found"}

    rid = str(record_id).strip()
    with _connect(db_path) as con:
        row = con.execute(
            "SELECT author_id, locked FROM records WHERE collection = ? AND id = ?",
            (collection, rid),
        ).fetchone()
        if not row:
            return {"ok": False, "error": "Record not found"}
        if not is_owner:
            if row["author_id"] != requester_id:
                return {"ok": False, "error": "Only the host or original author can delete this record"}
            if row["locked"]:
                return {"ok": False, "error": "Locked records can only be removed by the host"}

        con.execute("DELETE FROM records WHERE id = ?", (rid,))
        con.execute("DELETE FROM flags WHERE record_id = ?", (rid,))
        child_cols = [
            cn for cn, cs in manifest["collections"].items() if cs["parent_collection"] == collection
        ]
        for cc in child_cols:
            con.execute("DELETE FROM records WHERE collection = ? AND parent_id = ?", (cc, rid))
        con.execute("DELETE FROM flags WHERE NOT EXISTS (SELECT 1 FROM records r WHERE r.id = flags.record_id)")
        if is_owner:
            _log_mod(con, "delete", collection, rid, f"author={row['author_id'][:12]}")
        con.commit()

    return {"ok": True, "deleted": True, "record_id": rid}


def flag_record(
    public_dir: Path,
    site_id: str,
    collection: str,
    record_id: str,
    reporter_id: str,
    reporter_handle: str = "",
    reason: str = "",
    is_owner: bool = False,
    data_dir: Path = SITE_DATA_DIR,
) -> dict:
    norm, manifest, err = load_effective_manifest(public_dir, site_id, data_dir)
    if not norm or not manifest:
        return {"ok": False, "error": err}
    if collection not in manifest["collections"]:
        return {"ok": False, "error": f"Unknown collection: {collection}"}
    if not reporter_id:
        return {"ok": False, "error": "Authenticated peer required to flag content"}

    rid = str(record_id).strip()
    clean_reason = str(reason or "").strip()[:300] or "Flagged for host review"
    clean_handle = sanitize_handle(reporter_handle)
    db_path = _db_path_for_site(norm, data_dir)
    if not db_path.is_file():
        return {"ok": False, "error": "Record not found"}

    now = int(time.time())
    with _connect(db_path) as con:
        rec = con.execute(
            "SELECT id, author_id, author_handle, status FROM records WHERE collection = ? AND id = ?",
            (collection, rid),
        ).fetchone()
        if not rec or rec["status"] == "hidden":
            return {"ok": False, "error": "Record not found"}

        existing = con.execute(
            "SELECT id, status FROM flags WHERE record_id = ? AND reporter_id = ?",
            (rid, reporter_id),
        ).fetchone()
        if existing:
            return {
                "ok": True,
                "is_new": False,
                "already_flagged": True,
                "flag_id": existing["id"],
            }

        if not is_owner:
            last = con.execute(
                "SELECT MAX(created_at) FROM flags WHERE reporter_id = ?",
                (reporter_id,),
            ).fetchone()
            last_ts = int(last[0] or 0) if last else 0
            wait = FLAG_RATE_LIMIT_SEC - (now - last_ts)
            if wait > 0:
                return {"ok": False, "error": f"Please wait {wait}s before flagging again"}

        fid = str(uuid.uuid4())
        con.execute(
            """
            INSERT INTO flags (id, record_id, collection, reporter_id, reporter_handle, reason, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'open', ?)
            """,
            (fid, rid, collection, reporter_id, clean_handle, clean_reason, now),
        )
        con.commit()

    return {
        "ok": True,
        "is_new": True,
        "flag_id": fid,
        "site_id": norm,
        "site_name": manifest["name"],
        "flag_mailbox": manifest["flag_mailbox"],
        "collection": collection,
        "record_id": rid,
        "target_author_id": rec["author_id"],
        "target_author_handle": rec["author_handle"],
        "reason": clean_reason,
        "created_at": now,
    }


def list_flags(
    public_dir: Path,
    site_id: str,
    collection: str = "",
    status: str = "open",
    data_dir: Path = SITE_DATA_DIR,
) -> dict:
    norm, manifest, err = load_effective_manifest(public_dir, site_id, data_dir)
    if not norm or not manifest:
        return {"ok": False, "error": err}
    db_path = _db_path_for_site(norm, data_dir)
    if not db_path.is_file():
        return {"ok": True, "flags": []}

    where = []
    params: list = []
    if status in ("open", "resolved", "dismissed"):
        where.append("f.status = ?")
        params.append(status)
    if collection:
        where.append("f.collection = ?")
        params.append(collection)
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    with _connect(db_path) as con:
        rows = con.execute(
            f"""
            SELECT f.*, COALESCE(r.author_id, '') AS target_author_id,
                   COALESCE(r.author_handle, '') AS target_author_handle,
                   COALESCE(r.status, 'deleted') AS record_status
            FROM flags f
            LEFT JOIN records r ON f.record_id = r.id
            {clause}
            ORDER BY f.created_at DESC
            LIMIT 200
            """,
            params,
        ).fetchall()
    return {"ok": True, "site_id": norm, "flags": [dict(r) for r in rows]}


def list_mod_log(
    public_dir: Path,
    site_id: str,
    limit: int = 100,
    data_dir: Path = SITE_DATA_DIR,
) -> dict:
    norm, manifest, err = load_effective_manifest(public_dir, site_id, data_dir)
    if not norm or not manifest:
        return {"ok": False, "error": err}
    db_path = _db_path_for_site(norm, data_dir)
    if not db_path.is_file():
        return {"ok": True, "entries": []}
    lim = max(1, min(int(limit or 100), 300))
    with _connect(db_path) as con:
        rows = con.execute(
            "SELECT * FROM mod_log ORDER BY id DESC LIMIT ?", (lim,)
        ).fetchall()
    return {"ok": True, "site_id": norm, "entries": [dict(r) for r in rows]}


def update_site_policy(
    public_dir: Path,
    site_id: str,
    patch: dict,
    host_id: str,
    data_dir: Path = SITE_DATA_DIR,
) -> dict:
    """Persist runtime moderation policy overrides inside the site's SQLite DB."""
    norm, manifest, err = load_effective_manifest(public_dir, site_id, data_dir)
    if not norm or not manifest:
        return {"ok": False, "error": err}
    if not isinstance(patch, dict):
        return {"ok": False, "error": "Policy patch must be a JSON object"}

    now = int(time.time())
    changed: list[str] = []
    db_path = _db_path_for_site(norm, data_dir)
    with _connect(db_path) as con:
        if "hide_blocked" in patch:
            val = bool(patch["hide_blocked"])
            con.execute(
                "INSERT INTO site_policy (key, value_json, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
                ("hide_blocked", json.dumps(val), now),
            )
            changed.append(f"hide_blocked={val}")
        if "flag_mailbox" in patch:
            mb = _HANDLE_RE.sub("", str(patch["flag_mailbox"] or "").strip().lower())[:32]
            if mb:
                con.execute(
                    "INSERT INTO site_policy (key, value_json, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
                    ("flag_mailbox", json.dumps(mb), now),
                )
                changed.append(f"flag_mailbox={mb}")
        raw_cols = patch.get("collections")
        if isinstance(raw_cols, dict):
            for cname, cpatch in raw_cols.items():
                if cname not in manifest["collections"] or not isinstance(cpatch, dict):
                    continue
                cur_row = con.execute(
                    "SELECT value_json FROM site_policy WHERE key = ?", (f"col:{cname}",)
                ).fetchone()
                stored = json.loads(cur_row["value_json"]) if cur_row else {}
                if cpatch.get("moderation") in MOD_MODES:
                    stored["moderation"] = cpatch["moderation"]
                if cpatch.get("read") in READ_MODES:
                    stored["read"] = cpatch["read"]
                if cpatch.get("write") in WRITE_MODES:
                    stored["write"] = cpatch["write"]
                if "rate_limit_sec" in cpatch:
                    stored["rate_limit_sec"] = max(0, min(int(cpatch["rate_limit_sec"]), 86400))
                con.execute(
                    "INSERT INTO site_policy (key, value_json, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
                    (f"col:{cname}", json.dumps(stored), now),
                )
                changed.append(f"{cname}:{stored}")
        if changed:
            _log_mod(con, "policy_update", "", norm, "; ".join(changed)[:260])
        con.commit()

    return get_site_info(public_dir, norm, host_id, host_id, is_owner=True, is_contact=True, data_dir=data_dir)


def moderate_record(
    public_dir: Path,
    site_id: str,
    collection: str,
    record_id: str,
    action: str,
    host_note: str = "",
    data_patch: dict | None = None,
    data_dir: Path = SITE_DATA_DIR,
) -> dict:
    """Host-only moderation & merchant management actions."""
    norm, manifest, err = load_effective_manifest(public_dir, site_id, data_dir)
    if not norm or not manifest:
        return {"ok": False, "error": err}

    act = str(action or "").strip().lower()
    rid = str(record_id or "").strip()
    db_path = _db_path_for_site(norm, data_dir)

    # Site-wide author actions (collection may be empty)
    if act in ("hide_author", "purge_author"):
        if not rid:
            return {"ok": False, "error": "author_id is required in record_id"}
        if not db_path.is_file():
            return {"ok": True, "affected": 0, "action": act}
        now = int(time.time())
        with _connect(db_path) as con:
            if act == "hide_author":
                cur = con.execute(
                    "UPDATE records SET status = 'hidden', updated_at = ? WHERE author_id = ? AND status != 'hidden'",
                    (now, rid),
                )
                affected = cur.rowcount
                con.execute(
                    "UPDATE flags SET status = 'resolved' WHERE status = 'open' AND record_id IN "
                    "(SELECT id FROM records WHERE author_id = ?)",
                    (rid,),
                )
            else:
                parent_rows = con.execute("SELECT id, collection FROM records WHERE author_id = ?", (rid,)).fetchall()
                affected = len(parent_rows)
                for pr in parent_rows:
                    child_cols = [cn for cn, cs in manifest["collections"].items() if cs["parent_collection"] == pr["collection"]]
                    for cc in child_cols:
                        con.execute("DELETE FROM records WHERE collection = ? AND parent_id = ?", (cc, pr["id"]))
                con.execute("DELETE FROM records WHERE author_id = ?", (rid,))
                con.execute("DELETE FROM flags WHERE NOT EXISTS (SELECT 1 FROM records r WHERE r.id = flags.record_id)")
            _log_mod(con, act, collection or "*", rid, f"affected={affected} {str(host_note or '')[:160]}".strip())
            con.commit()
        return {"ok": True, "action": act, "author_id": rid, "affected": affected}

    cspec = manifest["collections"].get(collection)
    if not cspec:
        return {"ok": False, "error": f"Unknown collection: {collection}"}

    if act == "delete":
        return delete_record(public_dir, norm, collection, rid, "", is_owner=True, data_dir=data_dir)

    if not db_path.is_file():
        return {"ok": False, "error": "Record not found"}

    now = int(time.time())
    with _connect(db_path) as con:
        row = con.execute(
            "SELECT * FROM records WHERE collection = ? AND id = ?",
            (collection, rid),
        ).fetchone()
        if not row:
            return {"ok": False, "error": "Record not found"}

        detail = str(host_note or "")[:200]
        if act in ("approve", "restore"):
            con.execute("UPDATE records SET status = 'approved', updated_at = ? WHERE id = ?", (now, rid))
        elif act == "hide":
            con.execute("UPDATE records SET status = 'hidden', updated_at = ? WHERE id = ?", (now, rid))
            con.execute("UPDATE flags SET status = 'resolved' WHERE collection = ? AND record_id = ? AND status = 'open'", (collection, rid))
        elif act == "dismiss_flags":
            con.execute("UPDATE flags SET status = 'dismissed' WHERE collection = ? AND record_id = ? AND status = 'open'", (collection, rid))
        elif act == "pin":
            con.execute("UPDATE records SET pinned = 1, updated_at = ? WHERE id = ?", (now, rid))
        elif act == "unpin":
            con.execute("UPDATE records SET pinned = 0, updated_at = ? WHERE id = ?", (now, rid))
        elif act == "lock":
            con.execute("UPDATE records SET locked = 1, updated_at = ? WHERE id = ?", (now, rid))
        elif act == "unlock":
            con.execute("UPDATE records SET locked = 0, updated_at = ? WHERE id = ?", (now, rid))
        elif act == "set_note":
            con.execute(
                "UPDATE records SET host_note = ?, updated_at = ? WHERE id = ?",
                (str(host_note or "").strip()[:280], now, rid),
            )
        elif act == "update_data":
            existing = json.loads(row["data_json"])
            if not isinstance(data_patch, dict):
                return {"ok": False, "error": "data_patch must be a JSON object"}
            merged = {**existing, **data_patch}
            validated, val_err = _validate_data(cspec, merged, partial=False)
            if validated is None:
                return {"ok": False, "error": val_err}
            con.execute(
                "UPDATE records SET data_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(validated, separators=(",", ":")), now, rid),
            )
            detail = f"keys={','.join(sorted(data_patch.keys()))}"
        else:
            return {"ok": False, "error": f"Unknown moderation action: {act}"}

        _log_mod(con, act, collection, rid, detail)
        con.commit()
        updated = con.execute("SELECT * FROM records WHERE id = ?", (rid,)).fetchone()

    return {"ok": True, "record": _row_to_dict(updated)}
