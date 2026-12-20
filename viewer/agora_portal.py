#!/usr/bin/env python3
import html
import json
import socket
import sys
from PyQt6.QtCore import Qt, QThread, pyqtSignal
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
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

SOCKET_PATH = "/run/agora/daemon.sock"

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
"""


def send_daemon_cmd(payload: dict) -> dict:
    """Send a single JSON command to agora_daemon over /run/agora/daemon.sock."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(15.0)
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

        self._build_ui()
        self.refresh_status()
        self.refresh_local_files()

    def _run_async(self, payload: dict, callback):
        worker = DaemonWorker(payload)
        worker.finished.connect(callback)
        worker.finished.connect(lambda _: self._workers.remove(worker))
        self._workers.append(worker)
        worker.start()

    def _build_ui(self):
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # --- LEFT PANE: Local ~/Public & Peer Crawler ---
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)

        lbl_local = QLabel("LOCAL ~/Public")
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

        # --- CENTER PANE: Federated Search + Sandboxed Viewer ---
        center_widget = QWidget()
        center_layout = QVBoxLayout(center_widget)

        search_row = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search Agora (SQLite FTS5 across local + crawled peers)...")
        self.search_input.returnPressed.connect(self.run_search)
        btn_search = QPushButton("Search")
        btn_search.clicked.connect(self.run_search)
        search_row.addWidget(self.search_input)
        search_row.addWidget(btn_search)
        center_layout.addLayout(search_row)

        self.search_results = QListWidget()
        self.search_results.setMaximumHeight(160)
        self.search_results.itemClicked.connect(self.open_search_result)
        self.search_results.hide()
        center_layout.addWidget(self.search_results)

        self.web_view = QWebEngineView()
        self.web_view.setHtml(
            "<body style='background:#121212;color:#e0e0e0;font-family:sans-serif;padding:24px;'>"
            "<h2 style='color:#35a854;'>Agora Portal</h2>"
            "<p>Your desktop is offline. Select a local file on the left, or search indexed peers above.</p>"
            "</body>"
        )
        center_layout.addWidget(self.web_view)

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
        splitter.addWidget(center_widget)
        splitter.addWidget(right_widget)
        splitter.setSizes([250, 730, 300])

        self.setCentralWidget(splitter)

    def log(self, msg: str):
        self.log_box.append(msg)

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
            self.log("[OK] Connected to /run/agora/daemon.sock")

        self._run_async({"cmd": "status"}, _on_status)

    def refresh_local_files(self):
        def _on_list(resp):
            self.local_list.clear()
            if resp.get("ok"):
                for f in resp.get("files", []):
                    self.local_list.addItem(f)

        self._run_async({"cmd": "list"}, _on_list)

    def reindex_local(self):
        self.log("[...] Reindexing ~/Public...")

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

    def open_local_file(self, item: QListWidgetItem):
        path = item.text()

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