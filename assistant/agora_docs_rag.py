#!/usr/bin/env python3
"""Local SQLite FTS5 RAG over Agora OS documentation hosted in /opt/agora/docs/."""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

SCHEMA_VERSION = "2"
DB_PATH = Path.home() / ".cache" / "agora-assistant" / "docs.db"

PRIMARY_DOCS_DIR = Path(os.environ.get("AGORA_DOCS_DIR", "/opt/agora/docs"))
CORE_DOCS = ("README.md", "CONTRIBUTING.md", "THREAT_MODEL.md")
FALLBACK_DOC_DIRS = (
    Path("/usr/share/doc/agora"),
    Path("/opt/agora"),
)
ALLOWED_SUFFIXES = {".md", ".txt"}
MAX_DOC_BYTES = 2 * 1024 * 1024  # 2 MiB per document

BUILTIN_CHEATSHEET = """# Agora OS Core CLI Cheat Sheet

## Network Access & Clearnet (agora-connect)
The root desktop namespace is loopback-only (`inet agora_root_cage`). Regular apps cannot reach clearnet directly.
- Run a command inside `agora-ns`: `agora-connect <command>` (e.g., `agora-connect git pull`, `sudo agora-connect apt update`)
- Sandboxed clearnet browser: `agora-connect firefox-esr` or `agora-connect firefox-esr --ephemeral`
- Caged GPG-verified Tor Browser: `agora-connect tor`

## Wi-Fi & WireGuard VPN (inside agora-ns)
- Wi-Fi CLI: `agora-wifi status --json` (or GUI: Agora Portal -> Node -> Wi-Fi Networks...)
- WireGuard VPN GUI: Agora Portal -> Node -> VPN... (`agora-vpn`)

## Firewall & Daemon Verification
- Check host loopback cage: `sudo nft list table inet agora_root_cage`
- Check namespace firewall: `sudo ip netns exec agora-ns nft list table inet agora_filter`
- Check listening ports: `ss -tulnp` and `sudo ip netns exec agora-ns ss -tulnp`
- Daemon status/logs: `systemctl is-active agora-root-lockdown agora-cage agora-daemon` and `journalctl -u agora-daemon -n 40 --no-pager`

## Published Services & Tor v3 .onion Mirroring
- List/probe services: `agora-publish list` and `agora-publish probe local <slug>`
- Toggle Tor v3 `.onion`: `agora-publish set <slug> --onion on && sudo agora-onion sync`
- Browse local services in Agora Portal: `agora://services/local` and `agora://service/local/<slug>`

## Agora-Store & Bubblewrap Sandboxing
- Launch store GUI: `agora-store`
- Store status: `agora-store-ctl status`
- Dry-run a sandboxed app: `agora-launch --dry-run <app-id>`
- Install catalog app/service: `pkexec /usr/local/sbin/agora-store-ctl install <app-id>`

## Local LLM Assistant
- Status / RAM recommendation: `/usr/local/sbin/agora-llm-ctl status` or `recommend`
- Service logs: `journalctl -u agora-llm -n 30 --no-pager`
- Socket: `/run/agora-llm/llm.sock`
"""

FENCE_OPEN_RE = re.compile(r"^\s*(`{3,}|~{3,})")
FENCE_CLOSE_RE = re.compile(r"^\s*(`{3,}|~{3,})\s*$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
TOKEN_RE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]*[a-zA-Z0-9]|[a-zA-Z0-9]{2,}")
EMPTY_PUNCT_RE = re.compile(r"[\s\-=|:*`#]+")

STOP_WORDS = {
    "the", "and", "for", "with", "that", "this", "how", "what", "why", "who",
    "where", "when", "can", "you", "your", "from", "into", "are", "use", "run",
    "does", "have", "has", "get", "will", "not", "but", "about", "there", "their",
    "would", "could", "should", "its", "all", "any", "was", "were", "been", "just",
}


def _safe_doc_file(path: Path, base_dir: Path) -> bool:
    try:
        if path.is_symlink() or not path.is_file():
            return False
        base_resolved = base_dir.resolve()
        if not path.resolve().is_relative_to(base_resolved):
            return False
        return path.stat().st_size <= MAX_DOC_BYTES
    except OSError:
        return False


def _discover_doc_files() -> list[tuple[str, Path]]:
    """Return [(source_label, path), ...] from PRIMARY_DOCS_DIR + core fallbacks."""
    found: list[tuple[str, Path]] = []
    seen_names: set[str] = set()

    if PRIMARY_DOCS_DIR.is_dir():
        # Index core docs first in predictable order
        for fname in CORE_DOCS:
            p = PRIMARY_DOCS_DIR / fname
            if _safe_doc_file(p, PRIMARY_DOCS_DIR):
                found.append((fname, p))
                seen_names.add(fname.lower())

        # Include any extra .md / .txt docs placed under PRIMARY_DOCS_DIR
        for p in sorted(PRIMARY_DOCS_DIR.rglob("*")):
            if p.suffix.lower() not in ALLOWED_SUFFIXES:
                continue
            rel = p.relative_to(PRIMARY_DOCS_DIR)
            if any(part.startswith(".") for part in rel.parts):
                continue
            if p.name.lower() in seen_names:
                continue
            if not _safe_doc_file(p, PRIMARY_DOCS_DIR):
                continue
            found.append((str(rel), p))
            seen_names.add(str(rel).lower())

    # Fallback strictly for missing core docs
    for base in FALLBACK_DOC_DIRS:
        if not base.is_dir():
            continue
        for fname in CORE_DOCS:
            if fname.lower() in seen_names:
                continue
            p = base / fname
            if _safe_doc_file(p, base):
                found.append((fname, p))
                seen_names.add(fname.lower())

    return found


def _compute_fingerprint(doc_files: list[tuple[str, Path]]) -> str:
    entries: list[list] = []
    for source, path in doc_files:
        try:
            st = path.stat()
            entries.append([source, str(path), st.st_size, st.st_mtime_ns])
        except OSError:
            continue
    return json.dumps(entries, separators=(",", ":"))


def _chunk_markdown(source: str, text: str, max_chars: int = 1200) -> list[tuple[str, str, str]]:
    """Split Markdown into chunks with H1>H2>H3 breadcrumbs, preserving code fences."""
    chunks: list[tuple[str, str, str]] = []
    heading_stack: list[tuple[int, str]] = []
    buf: list[str] = []
    size = 0
    in_fence: tuple[str, int] | None = None

    def current_heading() -> str:
        if not heading_stack:
            return "Overview"
        return " > ".join(title for _, title in heading_stack)[:180]

    def flush() -> None:
        nonlocal buf, size
        body = "\n".join(buf).strip()
        if body and EMPTY_PUNCT_RE.sub("", body):
            chunks.append((source, current_heading(), body))
        buf = []
        size = 0

    for line in text.splitlines():
        if in_fence is not None:
            buf.append(line)
            size += len(line) + 1
            cm = FENCE_CLOSE_RE.match(line)
            if cm and cm.group(1)[0] == in_fence[0] and len(cm.group(1)) >= in_fence[1]:
                in_fence = None
            elif size > max_chars * 2:
                # Guard against unusually huge fenced blocks overflowing prompt budget
                flush()
            continue

        om = FENCE_OPEN_RE.match(line)
        if om:
            marker = om.group(1)
            in_fence = (marker[0], len(marker))
            buf.append(line)
            size += len(line) + 1
            continue

        hm = HEADING_RE.match(line)
        if hm:
            flush()
            level = len(hm.group(1))
            title = hm.group(2).strip()[:90] or "Section"
            heading_stack = [(lv, t) for lv, t in heading_stack if lv < level]
            heading_stack.append((level, title))
            continue

        if size + len(line) + 1 > max_chars and buf:
            flush()
        buf.append(line)
        size += len(line) + 1

    flush()
    return chunks


def _is_index_stale(doc_files: list[tuple[str, Path]]) -> bool:
    if not DB_PATH.is_file():
        return True
    try:
        conn = sqlite3.connect(str(DB_PATH))
        try:
            rows = dict(conn.execute("SELECT key, value FROM docs_meta").fetchall())
        finally:
            conn.close()
    except sqlite3.Error:
        return True
    if rows.get("schema_version") != SCHEMA_VERSION:
        return True
    return rows.get("fingerprint") != _compute_fingerprint(doc_files)


def rebuild_index() -> int:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    doc_files = _discover_doc_files()

    all_rows: list[tuple[str, str, str]] = []
    source_meta: list[dict] = []

    # Built-in quick CLI reference
    cheat_chunks = _chunk_markdown("agora-cli-cheatsheet", BUILTIN_CHEATSHEET)
    all_rows.extend(cheat_chunks)
    source_meta.append({
        "source": "agora-cli-cheatsheet",
        "path": "<builtin>",
        "bytes": len(BUILTIN_CHEATSHEET.encode("utf-8")),
        "sha256": hashlib.sha256(BUILTIN_CHEATSHEET.encode("utf-8")).hexdigest()[:16],
        "chunks": len(cheat_chunks),
    })

    for source, path in doc_files:
        try:
            raw = path.read_bytes()
            text = raw.decode("utf-8", errors="ignore")
        except OSError:
            continue
        doc_chunks = _chunk_markdown(source, text)
        all_rows.extend(doc_chunks)
        source_meta.append({
            "source": source,
            "path": str(path),
            "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest()[:16],
            "chunks": len(doc_chunks),
        })

    tmp_db = DB_PATH.with_suffix(".db.tmp")
    tmp_db.unlink(missing_ok=True)
    conn = sqlite3.connect(str(tmp_db))
    try:
        conn.execute("CREATE TABLE docs_meta (key TEXT PRIMARY KEY, value TEXT)")
        conn.execute("CREATE VIRTUAL TABLE docs_fts USING fts5(source, heading, body)")
        conn.executemany(
            "INSERT INTO docs_fts(source, heading, body) VALUES (?, ?, ?)",
            all_rows,
        )
        conn.executemany(
            "INSERT INTO docs_meta(key, value) VALUES (?, ?)",
            [
                ("schema_version", SCHEMA_VERSION),
                ("fingerprint", _compute_fingerprint(doc_files)),
                ("sources", json.dumps(source_meta)),
                ("primary_dir", str(PRIMARY_DOCS_DIR)),
            ],
        )
        conn.commit()
    finally:
        conn.close()

    os.replace(tmp_db, DB_PATH)
    return len(all_rows)


def _build_fts_query(query: str, max_terms: int = 12) -> str:
    terms: list[str] = []
    seen: set[str] = set()
    for raw in TOKEN_RE.findall(query):
        tok = raw.strip("._-").lower()
        if len(tok) < 2 or tok in STOP_WORDS or tok in seen:
            continue
        seen.add(tok)
        terms.append(f'"{tok}"')
        if len(terms) >= max_terms:
            break
    return " OR ".join(terms)


def search_docs(query: str, limit: int = 4, max_total_chars: int = 3200) -> str:
    doc_files = _discover_doc_files()
    if _is_index_stale(doc_files):
        rebuild_index()

    fts_query = _build_fts_query(query)
    if not fts_query:
        return ""

    try:
        conn = sqlite3.connect(str(DB_PATH))
        try:
            rows = conn.execute(
                "SELECT source, heading, body "
                "FROM docs_fts "
                "WHERE docs_fts MATCH ? "
                "ORDER BY bm25(docs_fts, 1.0, 2.0, 1.0) "
                "LIMIT ?",
                (fts_query, max(limit * 3, 12)),
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return ""

    if not rows:
        return ""

    # Prefer diversity across headings (max 2 chunks per heading on pass 1)
    selected: list[tuple[str, str, str]] = []
    deferred: list[tuple[str, str, str]] = []
    heading_counts: dict[tuple[str, str], int] = {}
    for row in rows:
        key = (row[0], row[1])
        count = heading_counts.get(key, 0)
        if count < 2:
            selected.append(row)
            heading_counts[key] = count + 1
        else:
            deferred.append(row)

    ordered = selected + deferred
    parts: list[str] = []
    total = 0
    for source, heading, body in ordered:
        snippet = f"[{source} — {heading}]\n{body.strip()}"
        if len(parts) >= limit:
            break
        if total + len(snippet) > max_total_chars and parts:
            continue
        parts.append(snippet)
        total += len(snippet)
    return "\n\n---\n\n".join(parts)


def get_status() -> dict:
    doc_files = _discover_doc_files()
    stale = _is_index_stale(doc_files)
    sources: list[dict] = []
    total_chunks = 0
    if DB_PATH.is_file():
        try:
            conn = sqlite3.connect(str(DB_PATH))
            try:
                meta = dict(conn.execute("SELECT key, value FROM docs_meta").fetchall())
                sources = json.loads(meta.get("sources", "[]"))
                total_chunks = int(conn.execute("SELECT count(*) FROM docs_fts").fetchone()[0])
            finally:
                conn.close()
        except Exception:
            stale = True
    return {
        "db_path": str(DB_PATH),
        "primary_docs_dir": str(PRIMARY_DOCS_DIR),
        "db_exists": DB_PATH.is_file(),
        "stale": stale,
        "total_chunks": total_chunks,
        "sources": sources,
    }


def main() -> None:
    p = argparse.ArgumentParser(description="Agora OS local documentation FTS5 RAG indexer")
    p.add_argument("--status", action="store_true", help="Show indexed doc sources and chunk counts")
    p.add_argument("--search", default=None, help="Test FTS5 retrieval for a query string")
    p.add_argument("--limit", type=int, default=4, help="Max chunks to return with --search")
    args = p.parse_args()

    if args.status:
        st = get_status()
        print(f"Primary dir : {st['primary_docs_dir']}")
        print(f"DB path     : {st['db_path']} (exists={st['db_exists']}, stale={st['stale']})")
        print(f"Total chunks: {st['total_chunks']}")
        for s in st["sources"]:
            print(f"  - {s['source']:22s} {s['chunks']:3d} chunks  {s['bytes']:7d} B  {s['path']}")
        return

    if args.search is not None:
        out = search_docs(args.search, limit=args.limit)
        print(out or "(no matching chunks)")
        return

    count = rebuild_index()
    st = get_status()
    print(f"Indexed {count} chunks into {DB_PATH}")
    for s in st["sources"]:
        print(f"  - {s['source']:22s} {s['chunks']:3d} chunks  ({s['path']})")


if __name__ == "__main__":
    sys.exit(main() or 0)