#!/usr/bin/env python3
import os
import re
import sqlite3
import time
from html.parser import HTMLParser
from pathlib import Path

DEFAULT_DB_PATH = Path("/var/lib/agora/node/index.db")
TEXT_EXTS = {".html", ".htm", ".txt", ".md", ".json", ".css", ".js", ".xml"}
MAX_SNIPPET_CHARS = 300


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
    """Walk ~/Public and return a list of indexable file entries."""
    if not public_dir.exists():
        return []
    entries = []
    for root, _, filenames in os.walk(public_dir):
        for name in sorted(filenames):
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


def init_db(db_path: Path = DEFAULT_DB_PATH):
    """Create the peers table and FTS5 virtual table if they don't exist."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS peers (
                endpoint_id TEXT PRIMARY KEY,
                ticket TEXT NOT NULL,
                last_seen INTEGER NOT NULL
            )
        """)
        conn.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS documents USING fts5(
                endpoint_id UNINDEXED,
                path,
                title,
                snippet,
                size UNINDEXED
            )
        """)
        conn.commit()


def upsert_manifest(endpoint_id: str, ticket: str, files: list[dict], db_path: Path = DEFAULT_DB_PATH):
    """Replace all indexed documents for a peer with its latest manifest."""
    now = int(time.time())
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO peers (endpoint_id, ticket, last_seen)
            VALUES (?, ?, ?)
            ON CONFLICT(endpoint_id) DO UPDATE SET
                ticket = excluded.ticket,
                last_seen = excluded.last_seen
            """,
            (endpoint_id, ticket, now),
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


def search_index(query: str, limit: int = 25, db_path: Path = DEFAULT_DB_PATH) -> list[dict]:
    """Run an FTS5 search across all indexed local and remote peer documents."""
    cleaned = query.strip()
    if not cleaned:
        return []
    # Wrap tokens in quotes to prevent FTS5 syntax errors on special chars
    fts_query = " ".join(f'"{tok}"' for tok in cleaned.split())
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT d.endpoint_id, p.ticket, d.path, d.title, d.snippet, d.size, bm25(documents) AS rank
            FROM documents d
            JOIN peers p ON d.endpoint_id = p.endpoint_id
            WHERE documents MATCH ?
            ORDER BY rank
            LIMIT ?
            """,
            (fts_query, limit),
        ).fetchall()
    return [dict(r) for r in rows]