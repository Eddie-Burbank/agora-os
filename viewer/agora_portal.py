#!/usr/bin/env python3
import base64
import datetime
import html
import json
import re
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

from PyQt6.QtCore import Qt, QThread, QUrl, pyqtSignal
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

SOCKET_PATH = "/run/agora/daemon.sock"
STREAM_CHUNK_SIZE = 512 * 1024  # 512 KB per range read

AUDIO_EXTS = (".mp3", ".flac", ".ogg", ".wav", ".m4a", ".opus", ".aac")
VIDEO_EXTS = (".mp4", ".webm", ".mkv", ".ogv", ".mov")
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")

DARK_STYLE = """
QMainWindow, QWidget {
    background-color: #121212;
    color: #e0e0e0;
    font-family: 'Liberation Sans', sans-serif;
    font-size: 13px;
}
QLineEdit, QListWidget, QTextEdit {
    background-color: #1a1a1a;
    color: #e0e0e0;
    border: 1px solid #2e2e2e;
    padding: 6px;
}
QListWidget::item:selected {
    background-color: #2b593f;
    color: #ffffff;
}
QPushButton {
    background-color: #222222;
    color: #e0e0e0;
    border: 1px solid #3a3a3a;
    padding: 6px 10px;
}
QPushButton:hover {
    background-color: #2b593f;
    border-color: #35a854;
}
QLabel#sectionHeader {
    font-weight: bold;
    color: #35a854;
    padding: 4px 0;
}
QTabWidget::pane {
    border: 1px solid #2e2e2e;
    background-color: #121212;
}
QTabBar::tab {
    background-color: #1a1a1a;
    color: #b0b0b0;
    border: 1px solid #2e2e2e;
    padding: 7px 14px;
    margin-right: 2px;
}
QTabBar::tab:selected {
    background-color: #2b593f;
    color: #ffffff;
    border-color: #35a854;
}
"""


def send_daemon_cmd(payload: dict) -> dict:
    """Send a single JSON command to agora_daemon over /run/agora/daemon.sock."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(30.0)
            s.connect(SOCKET_PATH)
            s.sendall((json.dumps(payload) + "\n").encode("utf-8"))
            data = b""
            while not data.endswith(b"\n"):
                chunk = s.recv(65536)
                if not chunk:
                    break
                data += chunk
        return json.loads(data.decode("utf-8"))
    except Exception as e:
        return {"ok": False, "error": str(e)}


def fmt_ts(ts: int) -> str:
    try:
        return datetime.datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(ts)


class AgoraMediaHandler(BaseHTTPRequestHandler):
    """Loopback-only HTTP 206 Partial Content bridge over /run/agora/daemon.sock."""

    def log_message(self, format, *args):
        pass  # Keep stdout clean

    def _parse_params(self):
        parsed = urlparse(self.path)
        if parsed.path != "/media":
            return None, None
        qs = parse_qs(parsed.query)
        rel_path = qs.get("path", [""])[0]
        ticket = qs.get("ticket", [""])[0] or None
        return rel_path, ticket

    def _stat_file(self, rel_path: str, ticket: str | None):
        if ticket:
            return send_daemon_cmd({"cmd": "peer_stat", "ticket": ticket, "path": rel_path})
        return send_daemon_cmd({"cmd": "stat", "path": rel_path})

    def _fetch_range(self, rel_path: str, ticket: str | None, offset: int, length: int):
        if ticket:
            return send_daemon_cmd({
                "cmd": "peer_get_range",
                "ticket": ticket,
                "path": rel_path,
                "offset": offset,
                "length": length,
            })
        return send_daemon_cmd({
            "cmd": "get_range",
            "path": rel_path,
            "offset": offset,
            "length": length,
        })

    def do_HEAD(self):
        rel_path, ticket = self._parse_params()
        if not rel_path:
            self.send_error(404)
            return
        info = self._stat_file(rel_path, ticket)
        if not info.get("ok"):
            self.send_error(404, info.get("error", "Not found"))
            return
        self.send_response(200)
        self.send_header("Content-Type", info["mime"])
        self.send_header("Content-Length", str(info["size"]))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()

    def do_GET(self):
        rel_path, ticket = self._parse_params()
        if not rel_path:
            self.send_error(404)
            return

        info = self._stat_file(rel_path, ticket)
        if not info.get("ok"):
            self.send_error(404, info.get("error", "Not found"))
            return

        total_size = info["size"]
        mime_type = info["mime"]
        range_header = self.headers.get("Range")

        start = 0
        end = total_size - 1
        status = 200

        if range_header and total_size > 0:
            match = re.match(r"bytes=(\d*)-(\d*)", range_header.strip())
            if match:
                s_str, e_str = match.groups()
                if s_str:
                    start = int(s_str)
                if e_str:
                    end = int(e_str)
                if start >= total_size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{total_size}")
                    self.end_headers()
                    return
                end = min(end, total_size - 1)
                status = 206

        content_length = max(0, end - start + 1) if total_size > 0 else 0

        self.send_response(status)
        self.send_header("Content-Type", mime_type)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(content_length))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{total_size}")
        self.end_headers()

        pos = start
        remaining = content_length
        try:
            while remaining > 0:
                to_read = min(STREAM_CHUNK_SIZE, remaining)
                res = self._fetch_range(rel_path, ticket, pos, to_read)
                if not res.get("ok"):
                    break
                chunk = base64.b64decode(res["data_b64"])
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
                pos += len(chunk)
                remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass  # Normal when scrubbing/seeking closes the previous HTTP stream


class DaemonWorker(QThread):
    """Run socket/QUIC requests off the GUI thread so the window never freezes."""
    finished = pyqtSignal(dict)

    def __init__(self, payload: dict):
        super().__init__()
        self.payload = payload

    def run(self):
        self.finished.emit(send_daemon_cmd(self.payload))


class AgoraPortal(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Agora Portal")
        self.resize(1280, 760)
        self.my_endpoint_id = ""
        self.my_ticket = ""
        self._workers = []

        # Start loopback-only HTTP 206 media bridge on an ephemeral port
        self._http_server = ThreadingHTTPServer(("127.0.0.1", 0), AgoraMediaHandler)
        self.media_port = self._http_server.server_address[1]
        self._http_thread = threading.Thread(
            target=self._http_server.serve_forever, daemon=True
        )
        self._http_thread.start()

        self._build_ui()
        self.refresh_status()
        self.refresh_local_files()
        self.refresh_mail()

    def closeEvent(self, event):
        self._http_server.shutdown()
        super().closeEvent(event)

    def _run_async(self, payload: dict, callback):
        worker = DaemonWorker(payload)
        worker.finished.connect(callback)
        worker.finished.connect(lambda _: self._workers.remove(worker))
        self._workers.append(worker)
        worker.start()

    def _build_ui(self):
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # --- LEFT PANE: Local ~/Agora & Peer Crawler ---
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)

        lbl_local = QLabel("LOCAL ~/Agora")
        lbl_local.setObjectName("sectionHeader")
        left_layout.addWidget(lbl_local)

        self.local_list = QListWidget()
        self.local_list.itemClicked.connect(self.open_local_file)
        left_layout.addWidget(self.local_list)

        btn_reindex = QPushButton("Reindex Local Files")
        btn_reindex.clicked.connect(self.reindex_local)
        left_layout.addWidget(btn_reindex)

        lbl_crawl = QLabel("CRAWL REMOTE PEER")
        lbl_crawl.setObjectName("sectionHeader")
        left_layout.addWidget(lbl_crawl)

        self.crawl_input = QLineEdit()
        self.crawl_input.setPlaceholderText("Paste peer EndpointTicket...")
        left_layout.addWidget(self.crawl_input)

        btn_crawl = QPushButton("Crawl & Index Peer")
        btn_crawl.clicked.connect(self.crawl_peer)
        left_layout.addWidget(btn_crawl)

        # --- CENTER PANE: Tabs (Files & Media | P2P Mail) ---
        self.center_tabs = QTabWidget()

        # Tab 1: Files & Media
        files_tab = QWidget()
        files_layout = QVBoxLayout(files_tab)

        search_row = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search Agora (SQLite FTS5 across local + crawled peers)...")
        self.search_input.returnPressed.connect(self.run_search)
        btn_search = QPushButton("Search")
        btn_search.clicked.connect(self.run_search)
        search_row.addWidget(self.search_input)
        search_row.addWidget(btn_search)
        files_layout.addLayout(search_row)

        self.search_results = QListWidget()
        self.search_results.setMaximumHeight(160)
        self.search_results.itemClicked.connect(self.open_search_result)
        self.search_results.hide()
        files_layout.addWidget(self.search_results)

        self.web_view = QWebEngineView()
        self.web_view.setHtml(
            "<body style='background:#121212;color:#e0e0e0;font-family:sans-serif;padding:24px;'>"
            "<h2 style='color:#35a854;'>Agora Portal</h2>"
            "<p>Your desktop is offline. Select a local file on the left, or search indexed peers above.</p>"
            "</body>"
        )
        files_layout.addWidget(self.web_view)
        self.center_tabs.addTab(files_tab, "Files & Media")

        # Tab 2: P2P Mail
        mail_tab = self._build_mail_tab()
        self.center_tabs.addTab(mail_tab, "P2P Mail")

        # --- RIGHT PANE: Node Status & Activity Log ---
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)

        lbl_node = QLabel("NODE IDENTITY")
        lbl_node.setObjectName("sectionHeader")
        right_layout.addWidget(lbl_node)

        self.status_label = QLabel("Connecting to daemon...")
        self.status_label.setWordWrap(True)
        right_layout.addWidget(self.status_label)

        btn_copy_ticket = QPushButton("Copy My Ticket")
        btn_copy_ticket.clicked.connect(self.copy_ticket)
        right_layout.addWidget(btn_copy_ticket)

        lbl_log = QLabel("ACTIVITY LOG")
        lbl_log.setObjectName("sectionHeader")
        right_layout.addWidget(lbl_log)

        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        right_layout.addWidget(self.log_box)

        splitter.addWidget(left_widget)
        splitter.addWidget(self.center_tabs)
        splitter.addWidget(right_widget)
        splitter.setSizes([250, 730, 300])

        self.setCentralWidget(splitter)

    def _build_mail_tab(self) -> QWidget:
        mail_root = QWidget()
        layout = QVBoxLayout(mail_root)

        top_bar = QHBoxLayout()
        lbl_mail = QLabel("AGORA P2P MAIL (Ed25519 Signed Dead-Drops)")
        lbl_mail.setObjectName("sectionHeader")
        btn_refresh = QPushButton("Refresh Mail")
        btn_refresh.clicked.connect(self.refresh_mail)
        top_bar.addWidget(lbl_mail)
        top_bar.addStretch()
        top_bar.addWidget(btn_refresh)
        layout.addLayout(top_bar)

        self.mail_subtabs = QTabWidget()

        # --- Inbox Sub-tab ---
        inbox_tab = QWidget()
        inbox_layout = QVBoxLayout(inbox_tab)
        inbox_split = QSplitter(Qt.Orientation.Vertical)

        self.inbox_list = QListWidget()
        self.inbox_list.itemClicked.connect(self.open_inbox_message)
        self.inbox_reader = QTextEdit()
        self.inbox_reader.setReadOnly(True)
        self.inbox_reader.setPlaceholderText("Select a message to read...")

        inbox_split.addWidget(self.inbox_list)
        inbox_split.addWidget(self.inbox_reader)
        inbox_split.setSizes([220, 360])
        inbox_layout.addWidget(inbox_split)
        self.mail_subtabs.addTab(inbox_tab, "Inbox")

        # --- Outbox Sub-tab ---
        outbox_tab = QWidget()
        outbox_layout = QVBoxLayout(outbox_tab)
        outbox_split = QSplitter(Qt.Orientation.Vertical)

        self.outbox_list = QListWidget()
        self.outbox_list.itemClicked.connect(self.open_outbox_message)
        self.outbox_reader = QTextEdit()
        self.outbox_reader.setReadOnly(True)
        self.outbox_reader.setPlaceholderText("Select an outgoing message to inspect delivery status...")

        outbox_split.addWidget(self.outbox_list)
        outbox_split.addWidget(self.outbox_reader)
        outbox_split.setSizes([220, 360])
        outbox_layout.addWidget(outbox_split)
        self.mail_subtabs.addTab(outbox_tab, "Outbox")

        # --- Compose Sub-tab ---
        compose_tab = QWidget()
        compose_layout = QVBoxLayout(compose_tab)

        to_row = QHBoxLayout()
        self.mail_to_input = QLineEdit()
        self.mail_to_input.setPlaceholderText("Recipient EndpointTicket...")
        btn_self = QPushButton("Use My Ticket")
        btn_self.clicked.connect(lambda: self.mail_to_input.setText(self.my_ticket))
        to_row.addWidget(self.mail_to_input)
        to_row.addWidget(btn_self)
        compose_layout.addLayout(to_row)

        self.mail_subject_input = QLineEdit()
        self.mail_subject_input.setPlaceholderText("Subject...")
        compose_layout.addWidget(self.mail_subject_input)

        self.mail_body_input = QTextEdit()
        self.mail_body_input.setPlaceholderText("Write your message...")
        compose_layout.addWidget(self.mail_body_input)

        btn_send = QPushButton("Send Signed Dead-Drop")
        btn_send.clicked.connect(self.send_mail)
        compose_layout.addWidget(btn_send)
        self.mail_subtabs.addTab(compose_tab, "Compose")

        layout.addWidget(self.mail_subtabs)
        return mail_root

    def log(self, msg: str):
        self.log_box.append(msg)

    # --- Mail Handlers ---
    def refresh_mail(self):
        def _on_inbox(resp):
            self.inbox_list.clear()
            if not resp.get("ok"):
                self.log(f"[ERR] Inbox load failed: {resp.get('error')}")
                return
            msgs = resp.get("messages", [])
            unread = sum(1 for m in msgs if not m.get("read"))
            self.mail_subtabs.setTabText(0, f"Inbox ({unread} new)" if unread else f"Inbox ({len(msgs)})")
            for m in msgs:
                tag = "NEW" if not m.get("read") else "READ"
                short_sender = m["sender_id"][:10]
                item = QListWidgetItem(f"[{tag}] {m['subject']}  —  {short_sender}...  ({fmt_ts(m['received_at'])})")
                item.setData(Qt.ItemDataRole.UserRole, m)
                self.inbox_list.addItem(item)

        def _on_outbox(resp):
            self.outbox_list.clear()
            if not resp.get("ok"):
                self.log(f"[ERR] Outbox load failed: {resp.get('error')}")
                return
            msgs = resp.get("messages", [])
            self.mail_subtabs.setTabText(1, f"Outbox ({len(msgs)})")
            for m in msgs:
                status = m.get("status", "queued").upper()
                item = QListWidgetItem(f"[{status}] {m['subject']}  ({fmt_ts(m['created_at'])})")
                item.setData(Qt.ItemDataRole.UserRole, m)
                self.outbox_list.addItem(item)

        self._run_async({"cmd": "mail_inbox"}, _on_inbox)
        self._run_async({"cmd": "mail_outbox"}, _on_outbox)

    def open_inbox_message(self, item: QListWidgetItem):
        m = item.data(Qt.ItemDataRole.UserRole)
        badge = "VERIFIED Ed25519" if m.get("verified") else "UNVERIFIED"
        text = (
            f"Subject:  {m['subject']}\n"
            f"From:     {m['sender_id']}\n"
            f"Received: {fmt_ts(m['received_at'])}\n"
            f"Crypto:   [{badge}]\n"
            f"{'-' * 60}\n\n"
            f"{m['body']}"
        )
        self.inbox_reader.setPlainText(text)
        if not m.get("read"):
            m["read"] = 1
            self._run_async({"cmd": "mail_read", "msg_id": m["msg_id"]}, lambda _: self.refresh_mail())

    def open_outbox_message(self, item: QListWidgetItem):
        m = item.data(Qt.ItemDataRole.UserRole)
        err_line = f"Last Err: {m['last_error']}\n" if m.get("last_error") else ""
        text = (
            f"Subject:  {m['subject']}\n"
            f"Status:   {m.get('status', 'queued').upper()} (attempts: {m.get('attempts', 0)})\n"
            f"Created:  {fmt_ts(m['created_at'])}\n"
            f"To:       {m['recipient_ticket'][:48]}...\n"
            f"{err_line}"
            f"{'-' * 60}\n\n"
            f"{m['body']}"
        )
        self.outbox_reader.setPlainText(text)

    def send_mail(self):
        ticket = self.mail_to_input.text().strip()
        subject = self.mail_subject_input.text().strip()
        body = self.mail_body_input.toPlainText().strip()
        if not ticket or not body:
            self.log("[ERR] Mail requires a recipient ticket and a message body.")
            return

        self.log("[...] Signing and dispatching dead-drop over QUIC...")

        def _on_send(resp):
            if resp.get("ok"):
                st = resp.get("status", "queued")
                self.log(f"[MAIL] Message {resp.get('msg_id', '')[:8]}... -> {st.upper()}")
                self.mail_subject_input.clear()
                self.mail_body_input.clear()
                self.refresh_mail()
                self.mail_subtabs.setCurrentIndex(1)  # Jump to Outbox
            else:
                self.log(f"[ERR] Mail send failed: {resp.get('error')}")

        self._run_async(
            {"cmd": "mail_send", "ticket": ticket, "subject": subject, "body": body},
            _on_send,
        )

    # --- Media & File Handlers ---
    def _is_media(self, path: str) -> bool:
        low = path.lower()
        return low.endswith(AUDIO_EXTS) or low.endswith(VIDEO_EXTS) or low.endswith(IMAGE_EXTS)

    def _media_url(self, path: str, ticket: str | None = None) -> str:
        params = {"path": path}
        if ticket:
            params["ticket"] = ticket
        return f"http://127.0.0.1:{self.media_port}/media?{urlencode(params)}"

    def _render_media(self, path: str, ticket: str | None = None):
        url = self._media_url(path, ticket)
        safe_title = html.escape(path)
        low = path.lower()

        if low.endswith(AUDIO_EXTS):
            body = (
                f"<h3 style='color:#35a854;margin-bottom:16px;'>{safe_title}</h3>"
                f"<audio controls autoplay style='width:100%;' src='{url}'></audio>"
            )
        elif low.endswith(VIDEO_EXTS):
            body = (
                f"<h3 style='color:#35a854;margin-bottom:12px;'>{safe_title}</h3>"
                f"<video controls autoplay style='max-width:100%;max-height:80vh;background:#000;' src='{url}'></video>"
            )
        else:
            body = (
                f"<h3 style='color:#35a854;margin-bottom:12px;'>{safe_title}</h3>"
                f"<img style='max-width:100%;max-height:82vh;' src='{url}' />"
            )

        self.web_view.setHtml(
            f"<body style='background:#121212;color:#e0e0e0;font-family:sans-serif;padding:24px;'>"
            f"{body}</body>",
            QUrl(f"http://127.0.0.1:{self.media_port}/"),
        )
        self.center_tabs.setCurrentIndex(0)
        self.log(f"[STREAM] {path} (127.0.0.1:{self.media_port})")

    def refresh_status(self):
        def _on_status(resp):
            if not resp.get("ok"):
                self.status_label.setText(f"Daemon offline: {resp.get('error')}")
                self.log(f"[ERR] {resp.get('error')}")
                return
            self.my_endpoint_id = resp.get("endpoint_id", "")
            self.my_ticket = resp.get("ticket", "")
            short_id = f"{self.my_endpoint_id[:12]}...{self.my_endpoint_id[-8:]}"
            self.status_label.setText(f"Online (agora-ns)\nID: {short_id}\nFiles: {resp.get('public_files', 0)}")
            self.log(f"[OK] Connected to /run/agora/daemon.sock (media bridge :{self.media_port})")

        self._run_async({"cmd": "status"}, _on_status)

    def refresh_local_files(self):
        def _on_list(resp):
            self.local_list.clear()
            if resp.get("ok"):
                for f in resp.get("files", []):
                    self.local_list.addItem(f)

        self._run_async({"cmd": "list"}, _on_list)

    def reindex_local(self):
        self.log("[...] Reindexing ~/Agora...")

        def _on_reindex(resp):
            if resp.get("ok"):
                self.log(f"[OK] Indexed {resp.get('indexed_files')} local file(s).")
                self.refresh_local_files()
            else:
                self.log(f"[ERR] Reindex failed: {resp.get('error')}")

        self._run_async({"cmd": "reindex"}, _on_reindex)

    def crawl_peer(self):
        ticket = self.crawl_input.text().strip()
        if not ticket:
            return
        self.log("[...] Crawling remote peer over QUIC...")

        def _on_crawl(resp):
            if resp.get("ok"):
                self.log(f"[OK] Indexed {resp.get('indexed_files')} file(s) from {resp.get('peer_id', '')[:12]}...")
                self.crawl_input.clear()
            else:
                self.log(f"[ERR] Crawl failed: {resp.get('error')}")

        self._run_async({"cmd": "crawl", "ticket": ticket}, _on_crawl)

    def run_search(self):
        query = self.search_input.text().strip()
        if not query:
            self.search_results.hide()
            return

        def _on_search(resp):
            self.search_results.clear()
            if not resp.get("ok"):
                self.log(f"[ERR] Search failed: {resp.get('error')}")
                return
            results = resp.get("results", [])
            self.log(f"[SEARCH] '{query}' -> {len(results)} result(s)")
            for r in results:
                tag = "LOCAL" if r["endpoint_id"] == self.my_endpoint_id else f"PEER:{r['endpoint_id'][:8]}"
                item = QListWidgetItem(f"[{tag}] {r['title']}  ({r['path']})")
                item.setData(Qt.ItemDataRole.UserRole, r)
                self.search_results.addItem(item)
            self.search_results.show()

        self._run_async({"cmd": "search", "query": query}, _on_search)

    def _render_content(self, path: str, content: str):
        if path.lower().endswith((".html", ".htm")):
            self.web_view.setHtml(content)
        else:
            escaped = html.escape(content)
            self.web_view.setHtml(
                f"<body style='background:#121212;color:#e0e0e0;padding:16px;'>"
                f"<pre style='white-space:pre-wrap;font-family:monospace;'>{escaped}</pre></body>"
            )
        self.center_tabs.setCurrentIndex(0)

    def open_local_file(self, item: QListWidgetItem):
        path = item.text()
        if self._is_media(path):
            self._render_media(path)
            return

        def _on_get(resp):
            if resp.get("ok"):
                self._render_content(path, resp["content"])
                self.log(f"[VIEW] local://{path}")
            else:
                self.log(f"[ERR] {resp.get('error')}")

        self._run_async({"cmd": "get", "path": path}, _on_get)

    def open_search_result(self, item: QListWidgetItem):
        meta = item.data(Qt.ItemDataRole.UserRole)
        path = meta["path"]
        is_local = meta["endpoint_id"] == self.my_endpoint_id

        if self._is_media(path):
            self._render_media(path, None if is_local else meta["ticket"])
            return

        payload = {"cmd": "get", "path": path} if is_local else {
            "cmd": "peer_get", "ticket": meta["ticket"], "path": path
        }
        self.log(f"[...] Fetching {path}...")

        def _on_fetch(resp):
            if resp.get("ok"):
                self._render_content(path, resp["content"])
                self.log(f"[VIEW] {path}")
            else:
                self.log(f"[ERR] {resp.get('error')}")

        self._run_async(payload, _on_fetch)

    def copy_ticket(self):
        if self.my_ticket:
            QApplication.clipboard().setText(self.my_ticket)
            self.log("[OK] Ticket copied to clipboard.")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyleSheet(DARK_STYLE)
    window = AgoraPortal()
    window.show()
    sys.exit(app.exec())