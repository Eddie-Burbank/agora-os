#!/usr/bin/env python3
import os
import re
import sqlite3
import time
from html.parser import HTMLParser
from pathlib import Path

DEFAULT_DB_PATH = Path("/var/lib/agora/node/index.db")
TEXT_EXTS = {".html", ".htm", ".txt", ".md", ".json", ".css", ".js", ".xml"}
SKIP_INDEX_NAMES = {".agora-meta.json", ".agora-site.json"}
MAX_SNIPPET_CHARS = 300
_ALIAS_RE = re.compile(r"[^A-Za-z0-9._-]+")


class _HTMLTextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_title = False
        self.in_ignored = False
        self.title_parts = []
        self.text_parts = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "title":
            self.in_title = True
        elif tag in ("script", "style"):
            self.in_ignored = True

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "title":
            self.in_title = False
        elif tag in ("script", "style"):
            self.in_ignored = False

    def handle_data(self, data):
        if self.in_ignored:
            return
        cleaned = data.strip()
        if not cleaned:
            return
        if self.in_title:
            self.title_parts.append(cleaned)
        else:
            self.text_parts.append(cleaned)


def _extract_metadata(file_path: Path):
    """Extract a searchable title and short snippet from text/HTML files."""
    ext = file_path.suffix.lower()
    if ext not in TEXT_EXTS:
        return file_path.name, f"Binary file ({ext or 'unknown'})"

    try:
        raw = file_path.read_text(encoding="utf-8", errors="replace")[:16384]
    except Exception:
        return file_path.name, ""

    if ext in (".html", ".htm"):
        parser = _HTMLTextExtractor()
        parser.feed(raw)
        title = " ".join(parser.title_parts).strip() or file_path.name
        text = re.sub(r"\s+", " ", " ".join(parser.text_parts)).strip()
        return title, text[:MAX_SNIPPET_CHARS]

    text = re.sub(r"\s+", " ", raw).strip()
    return file_path.name, text[:MAX_SNIPPET_CHARS]


def build_local_manifest(public_dir: Path) -> list[dict]:
    """Walk ~/Agora and return a list of indexable file entries."""
    if not public_dir.exists():
        return []
    entries = []
    for root, _, filenames in os.walk(public_dir):
        for name in sorted(filenames):
            if name in SKIP_INDEX_NAMES:
                continue
            full_path = Path(root) / name
            rel_path = str(full_path.relative_to(public_dir))
            stat = full_path.stat()
            title, snippet = _extract_metadata(full_path)
            entries.append({
                "path": rel_path,
                "title": title,
                "snippet": snippet,
                "size": stat.st_size,
                "mtime": int(stat.st_mtime),
            })
    return entries


def _ensure_column(conn: sqlite3.Connection, table: str, col: str, ddl: str):
    existing = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if col not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


def init_db(db_path: Path = DEFAULT_DB_PATH):
    """Create peers, FTS5 documents, contacts (petnames), and blocked_nodes tables."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS peers (
                endpoint_id TEXT PRIMARY KEY,
                ticket TEXT NOT NULL,
                last_seen INTEGER NOT NULL,
                handle TEXT NOT NULL DEFAULT ''
            )
        """)
        _ensure_column(conn, "peers", "handle", "TEXT NOT NULL DEFAULT ''")

        conn.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS documents USING fts5(
                endpoint_id UNINDEXED,
                path,
                title,
                snippet,
                size UNINDEXED
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS contacts (
                endpoint_id TEXT PRIMARY KEY,
                alias TEXT NOT NULL,
                handle TEXT NOT NULL DEFAULT '',
                ticket TEXT NOT NULL DEFAULT '',
                bio TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                added_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            )
        """)
        conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_contacts_alias_nocase
            ON contacts(LOWER(alias))
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS blocked_nodes (
                endpoint_id TEXT PRIMARY KEY,
                scope TEXT NOT NULL DEFAULT 'all',
                reason TEXT NOT NULL DEFAULT '',
                created_at INTEGER NOT NULL
            )
        """)
        conn.commit()


def upsert_manifest(
    endpoint_id: str,
    ticket: str,
    files: list[dict],
    handle: str = "",
    db_path: Path = DEFAULT_DB_PATH,
):
    """Replace all indexed documents for a peer with its latest manifest."""
    now = int(time.time())
    clean_handle = _ALIAS_RE.sub("", (handle or "").strip())[:32]
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO peers (endpoint_id, ticket, last_seen, handle)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(endpoint_id) DO UPDATE SET
                ticket = excluded.ticket,
                last_seen = excluded.last_seen,
                handle = CASE WHEN excluded.handle != '' THEN excluded.handle ELSE peers.handle END
            """,
            (endpoint_id, ticket, now, clean_handle),
        )
        conn.execute("DELETE FROM documents WHERE endpoint_id = ?", (endpoint_id,))
        conn.executemany(
            """
            INSERT INTO documents (endpoint_id, path, title, snippet, size)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (
                    endpoint_id,
                    f.get("path", ""),
                    f.get("title", ""),
                    f.get("snippet", ""),
                    int(f.get("size", 0)),
                )
                for f in files
            ],
        )
        conn.commit()
    return len(files)


def update_peer_metadata(
    endpoint_id: str,
    ticket: str = "",
    handle: str = "",
    bio: str = "",
    db_path: Path = DEFAULT_DB_PATH,
):
    """Keep peers and saved contacts fresh when a profile card or ticket is seen."""
    if not endpoint_id:
        return
    now = int(time.time())
    clean_handle = _ALIAS_RE.sub("", (handle or "").strip())[:32]
    clean_bio = (bio or "").strip()[:280]
    with sqlite3.connect(db_path) as conn:
        if ticket:
            conn.execute(
                """
                INSERT INTO peers (endpoint_id, ticket, last_seen, handle)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(endpoint_id) DO UPDATE SET
                    ticket = excluded.ticket,
                    last_seen = excluded.last_seen,
                    handle = CASE WHEN excluded.handle != '' THEN excluded.handle ELSE peers.handle END
                """,
                (endpoint_id, ticket.strip(), now, clean_handle),
            )
        elif clean_handle:
            conn.execute(
                "UPDATE peers SET handle = ?, last_seen = ? WHERE endpoint_id = ?",
                (clean_handle, now, endpoint_id),
            )
        conn.execute(
            """
            UPDATE contacts SET
                ticket = CASE WHEN ? != '' THEN ? ELSE ticket END,
                handle = CASE WHEN ? != '' THEN ? ELSE handle END,
                bio = CASE WHEN ? != '' THEN ? ELSE bio END,
                updated_at = ?
            WHERE endpoint_id = ?
            """,
            (ticket.strip(), ticket.strip(), clean_handle, clean_handle, clean_bio, clean_bio, now, endpoint_id),
        )
        conn.commit()


def search_index(
    query: str,
    limit: int = 25,
    endpoint_id: str | None = None,
    exclude_blocked: bool = True,
    db_path: Path = DEFAULT_DB_PATH,
) -> list[dict]:
    """Run an FTS5 search across all indexed peers or scoped to a single endpoint_id."""
    cleaned = (query or "").strip()
    if not cleaned:
        return []
    tokens = [tok.replace('"', "") for tok in cleaned.split() if tok.replace('"', "")]
    if not tokens:
        return []
    fts_query = " ".join(f'"{tok}"' for tok in tokens)

    where = ["documents MATCH ?"]
    params: list = [fts_query]
    if endpoint_id:
        where.append("d.endpoint_id = ?")
        params.append(endpoint_id)
    if exclude_blocked:
        where.append("(b.scope IS NULL OR b.scope != 'all')")

    sql = f"""
        SELECT
            d.endpoint_id,
            p.ticket,
            d.path,
            d.title,
            d.snippet,
            d.size,
            COALESCE(c.alias, '') AS alias,
            COALESCE(NULLIF(c.handle, ''), p.handle, '') AS handle,
            bm25(documents) AS rank
        FROM documents d
        JOIN peers p ON d.endpoint_id = p.endpoint_id
        LEFT JOIN contacts c ON d.endpoint_id = c.endpoint_id
        LEFT JOIN blocked_nodes b ON d.endpoint_id = b.endpoint_id
        WHERE {' AND '.join(where)}
        ORDER BY rank
        LIMIT ?
    """
    params.append(max(1, min(int(limit), 100)))

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def list_peers(db_path: Path = DEFAULT_DB_PATH) -> list[dict]:
    """List known indexed peers with contact alias and block status."""
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT
                p.endpoint_id,
                p.ticket,
                p.last_seen,
                COALESCE(c.alias, '') AS alias,
                COALESCE(NULLIF(c.handle, ''), p.handle, '') AS handle,
                COALESCE(b.scope, '') AS block_scope
            FROM peers p
            LEFT JOIN contacts c ON p.endpoint_id = c.endpoint_id
            LEFT JOIN blocked_nodes b ON p.endpoint_id = b.endpoint_id
            ORDER BY p.last_seen DESC
            """
        ).fetchall()
    return [dict(r) for r in rows]


# --- Contacts / Petnames ---
def list_contacts(db_path: Path = DEFAULT_DB_PATH) -> list[dict]:
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM contacts ORDER BY LOWER(alias) ASC"
        ).fetchall()
    return [dict(r) for r in rows]


def get_contact(endpoint_id: str, db_path: Path = DEFAULT_DB_PATH) -> dict | None:
    if not endpoint_id:
        return None
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT * FROM contacts WHERE endpoint_id = ?", (endpoint_id,)
        ).fetchone()
    return dict(row) if row else None


def upsert_contact(
    endpoint_id: str,
    alias: str,
    ticket: str = "",
    handle: str = "",
    bio: str = "",
    notes: str = "",
    db_path: Path = DEFAULT_DB_PATH,
) -> dict:
    eid = (endpoint_id or "").strip()
    clean_alias = _ALIAS_RE.sub("", (alias or "").strip())[:32]
    if not eid:
        raise ValueError("endpoint_id is required")
    if not clean_alias:
        raise ValueError("alias must contain letters or numbers")

    clean_handle = _ALIAS_RE.sub("", (handle or "").strip())[:32]
    clean_ticket = (ticket or "").strip()
    clean_bio = (bio or "").strip()[:280]
    clean_notes = (notes or "").strip()[:500]
    now = int(time.time())

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        conflict = conn.execute(
            "SELECT endpoint_id FROM contacts WHERE LOWER(alias) = LOWER(?) AND endpoint_id != ?",
            (clean_alias, eid),
        ).fetchone()
        if conflict:
            raise ValueError(f"Alias '{clean_alias}' is already assigned to another node")

        # Pull known ticket/handle from peers if caller didn't pass one
        if not clean_ticket or not clean_handle:
            peer = conn.execute(
                "SELECT ticket, handle FROM peers WHERE endpoint_id = ?", (eid,)
            ).fetchone()
            if peer:
                clean_ticket = clean_ticket or peer["ticket"]
                clean_handle = clean_handle or peer["handle"]

        conn.execute(
            """
            INSERT INTO contacts (endpoint_id, alias, handle, ticket, bio, notes, added_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(endpoint_id) DO UPDATE SET
                alias = excluded.alias,
                handle = CASE WHEN excluded.handle != '' THEN excluded.handle ELSE contacts.handle END,
                ticket = CASE WHEN excluded.ticket != '' THEN excluded.ticket ELSE contacts.ticket END,
                bio = CASE WHEN excluded.bio != '' THEN excluded.bio ELSE contacts.bio END,
                notes = excluded.notes,
                updated_at = excluded.updated_at
            """,
            (eid, clean_alias, clean_handle, clean_ticket, clean_bio, clean_notes, now, now),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM contacts WHERE endpoint_id = ?", (eid,)).fetchone()
    return dict(row)


def delete_contact(endpoint_id: str, db_path: Path = DEFAULT_DB_PATH) -> bool:
    with sqlite3.connect(db_path) as conn:
        cur = conn.execute("DELETE FROM contacts WHERE endpoint_id = ?", (endpoint_id.strip(),))
        conn.commit()
        return cur.rowcount > 0


def _lookup_node_target(target: str, db_path: Path = DEFAULT_DB_PATH) -> dict | None:
    """Resolve an alias, handle, exact endpoint_id, or >=6-char ID prefix."""
    t = target.strip()
    if not t:
        return None

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row

        # 1. Exact alias match in contacts
        row = conn.execute(
            "SELECT endpoint_id, alias, handle, ticket FROM contacts WHERE LOWER(alias) = LOWER(?)",
            (t,),
        ).fetchone()
        if row:
            return dict(row)

        # 2. Exact endpoint_id match in contacts or peers
        row = conn.execute(
            """
            SELECT p.endpoint_id, COALESCE(c.alias, '') AS alias,
                   COALESCE(NULLIF(c.handle, ''), p.handle, '') AS handle,
                   COALESCE(NULLIF(c.ticket, ''), p.ticket, '') AS ticket
            FROM peers p
            LEFT JOIN contacts c ON p.endpoint_id = c.endpoint_id
            WHERE p.endpoint_id = ?
            """,
            (t,),
        ).fetchone()
        if row:
            return dict(row)

        # 3. Unambiguous handle match in contacts
        rows = conn.execute(
            "SELECT endpoint_id, alias, handle, ticket FROM contacts WHERE LOWER(handle) = LOWER(?)",
            (t,),
        ).fetchall()
        if len(rows) == 1:
            return dict(rows[0])

        # 4. Unambiguous endpoint_id prefix (>= 6 chars) in contacts, then peers
        if len(t) >= 6:
            prefix = f"{t.lower()}%"
            rows = conn.execute(
                "SELECT endpoint_id, alias, handle, ticket FROM contacts WHERE LOWER(endpoint_id) LIKE ?",
                (prefix,),
            ).fetchall()
            if len(rows) == 1:
                return dict(rows[0])

            rows = conn.execute(
                """
                SELECT p.endpoint_id, COALESCE(c.alias, '') AS alias,
                       COALESCE(NULLIF(c.handle, ''), p.handle, '') AS handle,
                       COALESCE(NULLIF(c.ticket, ''), p.ticket, '') AS ticket
                FROM peers p
                LEFT JOIN contacts c ON p.endpoint_id = c.endpoint_id
                WHERE LOWER(p.endpoint_id) LIKE ?
                """,
                (prefix,),
            ).fetchall()
            if len(rows) == 1:
                return dict(rows[0])

    return None


def resolve_peer(identifier: str, db_path: Path = DEFAULT_DB_PATH) -> dict | None:
    """
    Resolve a friendly address, alias, handle@shortid, mailbox@alias, or raw EndpointTicket.
    Returns {endpoint_id, ticket, alias, handle, mailbox} or None.
    """
    raw = (identifier or "").strip()
    if not raw:
        return None

    # Handle left@right syntax (e.g. orders@billy, dylan@8f2c4a1b, orders@<ticket>)
    if "@" in raw:
        left, right = raw.split("@", 1)
        left = left.strip()
        right = right.strip()
        found = _lookup_node_target(right, db_path)
        if found:
            low_left = left.lower()
            is_primary = low_left in (
                "",
                "main",
                found.get("alias", "").lower(),
                found.get("handle", "").lower(),
            )
            mailbox = "main" if is_primary else (_ALIAS_RE.sub("", low_left)[:32] or "main")
            found["mailbox"] = mailbox
            return found

        if " " not in right and len(right) >= 40:
            mb = _ALIAS_RE.sub("", left.lower())[:32] or "main"
            return {"endpoint_id": "", "ticket": right, "alias": "", "handle": "", "mailbox": mb}
        return None

    found = _lookup_node_target(raw, db_path)
    if found:
        found["mailbox"] = "main"
        return found

    if " " not in raw and len(raw) >= 40:
        return {"endpoint_id": "", "ticket": raw, "alias": "", "handle": "", "mailbox": "main"}

    return None


# --- Blocklist (scope: 'all' or 'comms') ---
def list_blocked(db_path: Path = DEFAULT_DB_PATH) -> list[dict]:
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT b.endpoint_id, b.scope, b.reason, b.created_at,
                   COALESCE(c.alias, '') AS alias,
                   COALESCE(NULLIF(c.handle, ''), p.handle, '') AS handle
            FROM blocked_nodes b
            LEFT JOIN contacts c ON b.endpoint_id = c.endpoint_id
            LEFT JOIN peers p ON b.endpoint_id = p.endpoint_id
            ORDER BY b.created_at DESC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def get_block_scope(endpoint_id: str, db_path: Path = DEFAULT_DB_PATH) -> str | None:
    if not endpoint_id:
        return None
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT scope FROM blocked_nodes WHERE endpoint_id = ?", (endpoint_id,)
        ).fetchone()
    return row[0] if row else None


def set_block(
    endpoint_id: str,
    scope: str = "all",
    reason: str = "",
    purge_index: bool = True,
    db_path: Path = DEFAULT_DB_PATH,
) -> dict:
    eid = (endpoint_id or "").strip()
    if not eid:
        raise ValueError("endpoint_id is required")
    clean_scope = "comms" if str(scope).lower() == "comms" else "all"
    clean_reason = (reason or "").strip()[:200]
    now = int(time.time())
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO blocked_nodes (endpoint_id, scope, reason, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(endpoint_id) DO UPDATE SET
                scope = excluded.scope,
                reason = excluded.reason,
                created_at = excluded.created_at
            """,
            (eid, clean_scope, clean_reason, now),
        )
        if clean_scope == "all" and purge_index:
            conn.execute("DELETE FROM documents WHERE endpoint_id = ?", (eid,))
        conn.commit()
    return {"endpoint_id": eid, "scope": clean_scope, "reason": clean_reason, "created_at": now}


def unblock_node(endpoint_id: str, db_path: Path = DEFAULT_DB_PATH) -> bool:
    with sqlite3.connect(db_path) as conn:
        cur = conn.execute("DELETE FROM blocked_nodes WHERE endpoint_id = ?", (endpoint_id.strip(),))
        conn.commit()
        return cur.rowcount > 0