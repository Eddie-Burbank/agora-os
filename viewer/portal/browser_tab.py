import base64
import html
import json
import secrets
import shutil
import subprocess
import time
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

from PyQt6.QtCore import Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from portal.config import AUDIO_EXTS, HOME_HTML, VIDEO_EXTS
from portal.ipc import DownloadWorker, MetaWorker, run_daemon_async
from portal.media_bridge import (
    build_media_url,
    build_site_url,
    is_media,
    is_pdf,
    is_playable_av,
    launch_external_player,
    register_site_session,
)

TEXT_VIEW_EXTS = {
    ".html", ".htm", ".txt", ".md", ".markdown", ".rst", ".nfo", ".log",
    ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".csv",
    ".tsv", ".xml", ".css", ".js", ".mjs", ".ts", ".py", ".sh", ".bash",
    ".zsh", ".c", ".h", ".cpp", ".hpp", ".rs", ".go", ".java", ".sql",
    ".nft", ".service", ".desktop", ".asc", ".sig", ".sha256", ".pub",
    ".patch", ".diff", ".env",
}
TEXT_VIEW_NAMES = {
    "readme", "license", "copying", "changelog", "authors", "notice",
    "makefile", "dockerfile", "sha256sums", "md5sums", "todo",
}
FILE_BADGE_MAP = {
    ".deb": "DEBIAN PACKAGE",
    ".rpm": "RPM PACKAGE",
    ".appimage": "LINUX APPIMAGE",
    ".ova": "VIRTUAL APPLIANCE",
    ".iso": "DISK IMAGE",
    ".zip": "ZIP ARCHIVE",
    ".7z": "7-ZIP ARCHIVE",
    ".rar": "RAR ARCHIVE",
    ".tar": "TAR ARCHIVE",
    ".gz": "GZIP ARCHIVE",
    ".tgz": "TAR.GZ ARCHIVE",
    ".xz": "XZ ARCHIVE",
    ".zst": "ZSTD ARCHIVE",
    ".bz2": "BZIP2 ARCHIVE",
    ".exe": "WINDOWS EXECUTABLE",
    ".msi": "WINDOWS INSTALLER",
    ".apk": "ANDROID PACKAGE",
    ".whl": "PYTHON WHEEL",
    ".jar": "JAVA ARCHIVE",
    ".epub": "EBOOK (EPUB)",
    ".odt": "LIBREOFFICE DOCUMENT",
    ".ods": "LIBREOFFICE SPREADSHEET",
    ".docx": "WORD DOCUMENT",
    ".xlsx": "EXCEL SPREADSHEET",
    ".gpg": "PGP ENCRYPTED FILE",
    ".torrent": "TORRENT FILE",
}
META_CACHE_TTL_SEC = 60.0


def _is_inline_text(rel_path: str) -> bool:
    p = PurePosixPath(rel_path.replace("\\", "/"))
    ext = p.suffix.lower()
    if ext in TEXT_VIEW_EXTS:
        return True
    if not ext and p.name.lower() in TEXT_VIEW_NAMES:
        return True
    return False


def _file_type_label(rel_path: str) -> str:
    low = rel_path.lower()
    for compound, lbl in (
        (".tar.gz", "TAR.GZ ARCHIVE"),
        (".tar.xz", "TAR.XZ ARCHIVE"),
        (".tar.zst", "TAR.ZST ARCHIVE"),
        (".tar.bz2", "TAR.BZ2 ARCHIVE"),
    ):
        if low.endswith(compound):
            return lbl
    ext = PurePosixPath(low).suffix
    if ext in FILE_BADGE_MAP:
        return FILE_BADGE_MAP[ext]
    return f"{ext.lstrip('.').upper()} FILE" if ext else "BINARY FILE"


def _fmt_size(n: int) -> str:
    val = float(max(0, int(n)))
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024.0 or unit == "GB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{n} B"


from portal.service_proxy import ServiceProxyManager, validate_slug as _validate_service_slug


class AgoraWebPage(QWebEnginePage):
    """Intercepts agora:// links inside QWebEngineView without touching the network."""
    agoraLinkClicked = pyqtSignal(str)

    def acceptNavigationRequest(self, url: QUrl, _type, isMainFrame: bool) -> bool:
        scheme = url.scheme().lower()
        if scheme == "agora":
            self.agoraLinkClicked.emit(url.toString())
            return False
        if scheme in ("http", "https") and url.host() != "127.0.0.1":
            return False
        return super().acceptNavigationRequest(url, _type, isMainFrame)


class BrowserTab(QWidget):
    """Files & Media tab: petnames, scoped/live search, Peer card, PDF/media streaming, view-only."""
    log_message = pyqtSignal(str)
    activate_tab = pyqtSignal()
    mail_requested = pyqtSignal(str, str)
    save_contact_requested = pyqtSignal(dict)
    block_node_requested = pyqtSignal(str, str)
    browse_peer_requested = pyqtSignal(str, str)
    chat_requested = pyqtSignal(str, str)

    def __init__(self, media_port: int, external_player: tuple[str | None, str | None], parent=None):
        super().__init__(parent)
        self.media_port = media_port
        self.external_player = external_player
        self.my_endpoint_id = ""
        self.my_ticket = ""
        self._local_files: set[str] = set()
        self._contacts_by_id: dict[str, dict] = {}
        self._peers_by_id: dict[str, dict] = {}
        self._peer_profile_cache: dict[str, dict] = {}
        self._active_peer: dict | None = None
        self._workers: list = []
        self._service_proxy = ServiceProxyManager()
        self.destroyed.connect(self._service_proxy.shutdown)
        self._dl_started_at = 0.0
        self._dl_filename = ""
        self._dl_timer = QTimer(self)
        self._dl_timer.setInterval(1000)
        self._dl_timer.timeout.connect(self._tick_download_status)
        self.current_file = None  # tuple: (rel_path, ticket_or_None)
        self.current_downloadable = True
        self._pdf_toolbar_hidden = False
        self._meta_seq = 0
        self._page_seq = 0
        self._ui_action_token = ""
        self._meta_cache: dict[tuple[str, str], tuple[float, dict]] = {}
        self._known_meta_dirs: dict[str, set[str]] = {}
        self._nav_history: list[str] = []
        self._nav_index = -1
        self._nav_from_history = False

        self._build_ui()
        self.go_home(record=True)

    def set_identity(self, endpoint_id: str, ticket: str):
        self.my_endpoint_id = endpoint_id
        self.my_ticket = ticket
        self._refresh_search_scopes()

    def set_local_files(self, files: set[str]):
        self._local_files = set(files)

    def set_known_node_files(self, ticket: str | None, raw_files: list[str]):
        """Record which directories on a node contain .agora-meta.json to skip needless QUIC probes."""
        key = ticket or "LOCAL"
        meta_dirs: set[str] = set()
        for rel in raw_files:
            p = PurePosixPath(rel.replace("\\", "/"))
            if p.name == ".agora-meta.json":
                parent = p.parent.as_posix()
                meta_dirs.add("" if parent == "." else parent)
        self._known_meta_dirs[key] = meta_dirs

    def _has_known_meta(self, path: str, ticket: str | None) -> bool | None:
        key = ticket or "LOCAL"
        if key not in self._known_meta_dirs:
            return None
        meta_dirs = self._known_meta_dirs[key]
        if not meta_dirs:
            return False
        cur = PurePosixPath(path.replace("\\", "/")).parent
        while True:
            cur_str = "" if cur.as_posix() in (".", "") else cur.as_posix()
            if cur_str in meta_dirs:
                return True
            if not cur_str:
                return False
            cur = cur.parent

    def set_directory(self, contacts: list[dict], peers: list[dict]):
        self._contacts_by_id = {c["endpoint_id"]: c for c in contacts if c.get("endpoint_id")}
        self._peers_by_id = {p["endpoint_id"]: p for p in peers if p.get("endpoint_id")}
        self._refresh_search_scopes()
        if self._active_peer and self._active_peer.get("ticket"):
            self._render_peer_banner(self._active_peer)

    def _display_host_for_peer(self, endpoint_id: str, ticket: str, fallback: str | None = None) -> str:
        if fallback:
            return fallback
        c = self._contacts_by_id.get(endpoint_id) if endpoint_id else None
        if c and c.get("alias"):
            return c["alias"]
        for contact in self._contacts_by_id.values():
            if contact.get("ticket") == ticket and contact.get("alias"):
                return contact["alias"]
        return ticket

    def _build_ui(self):
        layout = QVBoxLayout(self)

        # Node Connect / URL Bar
        connect_row = QHBoxLayout()
        self.btn_back = QPushButton("<")
        self.btn_back.setFixedWidth(30)
        self.btn_back.setToolTip("Back")
        self.btn_back.setEnabled(False)
        self.btn_back.clicked.connect(lambda: self._navigate_history(-1))

        self.btn_forward = QPushButton(">")
        self.btn_forward.setFixedWidth(30)
        self.btn_forward.setToolTip("Forward")
        self.btn_forward.setEnabled(False)
        self.btn_forward.clicked.connect(lambda: self._navigate_history(1))

        btn_home = QPushButton("Home")
        btn_home.clicked.connect(lambda: self.go_home(record=True))

        self.connect_input = QLineEdit()
        self.connect_input.setPlaceholderText("Connect: alias, alias/page.html, agora://..., local file, or ticket...")
        self.connect_input.returnPressed.connect(self.connect_to_address)

        btn_go = QPushButton("Go")
        btn_go.clicked.connect(self.connect_to_address)

        connect_row.addWidget(self.btn_back)
        connect_row.addWidget(self.btn_forward)
        connect_row.addWidget(btn_home)
        connect_row.addWidget(self.connect_input, 1)
        connect_row.addWidget(btn_go)
        layout.addLayout(connect_row)

        # Scoped FTS5 + Live peer_search Bar
        search_row = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search Agora (all indexed, local, or single peer)...")
        self.search_input.returnPressed.connect(self.run_search)

        self.search_scope = QComboBox()
        self.search_scope.setMinimumWidth(160)
        self.search_scope.currentIndexChanged.connect(self._on_scope_changed)

        self.chk_live_search = QCheckBox("Live QUIC")
        self.chk_live_search.setToolTip("Query the selected remote node directly via peer_search without crawling")
        self.chk_live_search.setEnabled(False)

        btn_search = QPushButton("Search")
        btn_search.clicked.connect(self.run_search)

        search_row.addWidget(self.search_input, 1)
        search_row.addWidget(self.search_scope)
        search_row.addWidget(self.chk_live_search)
        search_row.addWidget(btn_search)
        layout.addLayout(search_row)

        self.search_results = QListWidget()
        self.search_results.setMaximumHeight(160)
        self.search_results.itemClicked.connect(self.open_search_result)
        self.search_results.hide()
        layout.addWidget(self.search_results)

        # Contextual Remote Peer Bar (shown only when visiting a remote node)
        self.peer_banner = QWidget()
        self.peer_banner.setStyleSheet("background-color:#181818;border:1px solid #2e2e2e;")
        pb_row = QHBoxLayout(self.peer_banner)
        pb_row.setContentsMargins(8, 6, 8, 6)
        self.peer_avatar_lbl = QLabel("PR")
        self.peer_avatar_lbl.setFixedSize(36, 36)
        self.peer_avatar_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.peer_avatar_lbl.setStyleSheet(
            "background-color:#121212;border:1px solid #35a854;color:#35a854;font-weight:bold;"
        )
        pb_text = QVBoxLayout()
        pb_text.setSpacing(1)
        self.peer_name_lbl = QLabel("")
        self.peer_name_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.peer_name_lbl.setStyleSheet("font-weight:bold;color:#35a854;border:none;")
        self.peer_bio_lbl = QLabel("")
        self.peer_bio_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.peer_bio_lbl.setStyleSheet("color:#b0b0b0;font-size:11px;border:none;")
        pb_text.addWidget(self.peer_name_lbl)
        pb_text.addWidget(self.peer_bio_lbl)

        self.btn_peer_browse = QPushButton("Browse Files")
        self.btn_peer_browse.clicked.connect(self._browse_active_peer)
        self.btn_peer_mail = QPushButton("Mail")
        self.btn_peer_mail.clicked.connect(self._mail_active_peer)
        self.btn_peer_save = QPushButton("Save Contact")
        self.btn_peer_save.clicked.connect(self._save_active_peer)
        self.btn_peer_block = QPushButton("Block")
        self.btn_peer_block.clicked.connect(self._block_active_peer)

        pb_row.addWidget(self.peer_avatar_lbl)
        pb_row.addLayout(pb_text, 1)
        pb_row.addWidget(self.btn_peer_browse)
        pb_row.addWidget(self.btn_peer_mail)
        pb_row.addWidget(self.btn_peer_save)
        pb_row.addWidget(self.btn_peer_block)
        self.peer_banner.hide()
        layout.addWidget(self.peer_banner)

        # Locked-height Action Bar
        action_bar = QWidget()
        action_row = QHBoxLayout(action_bar)
        action_row.setContentsMargins(0, 0, 0, 0)
        self.current_file_label = QLabel("No file selected")
        player_label = f"Open in {self.external_player[1]}" if self.external_player[1] else "Open in Player"
        self.btn_open_external = QPushButton(player_label)
        self.btn_open_external.setEnabled(False)
        self.btn_open_external.clicked.connect(self.open_in_external_player)
        self.btn_download = QPushButton("Download to ~/Downloads")
        self.btn_download.setEnabled(False)
        self.btn_download.clicked.connect(self.download_current_file)
        action_row.addWidget(self.current_file_label)
        action_row.addStretch()
        action_row.addWidget(self.btn_open_external)
        action_row.addWidget(self.btn_download)
        action_bar.setFixedHeight(max(36, self.btn_download.sizeHint().height()))
        layout.addWidget(action_bar)

        self.web_view = QWebEngineView()
        self.web_page = AgoraWebPage(self.web_view)
        settings = self.web_page.settings()
        for attr_name in ("PluginsEnabled", "PdfViewerEnabled"):
            attr = getattr(QWebEngineSettings.WebAttribute, attr_name, None)
            if attr is not None:
                settings.setAttribute(attr, True)
        self.web_page.agoraLinkClicked.connect(self.handle_agora_url)
        self.web_page.loadFinished.connect(lambda _ok: self._apply_view_only_dom())
        self.web_view.setPage(self.web_page)
        layout.addWidget(self.web_view, 1)

        self.view_only_label = QLabel(
            "VIEW-ONLY — Downloads and external playback disabled by publisher (.agora-meta.json)"
        )
        self.view_only_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.view_only_label.setStyleSheet(
            "color: #35a854; background-color: #1a1a1a; "
            "border: 1px solid #2e2e2e; padding: 6px; font-size: 12px;"
        )
        self.view_only_label.hide()
        layout.addWidget(self.view_only_label)
        
        # Collapsible Download Status Bar (hidden until a download starts)
        self.dl_bar = QWidget()
        self.dl_bar.setStyleSheet(
            "background-color: #181818; border: 1px solid #2e2e2e;"
        )
        dl_row = QHBoxLayout(self.dl_bar)
        dl_row.setContentsMargins(10, 6, 10, 6)
        dl_row.setSpacing(10)

        self.dl_status_label = QLabel("")
        self.dl_status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.dl_status_label.setStyleSheet(
            "color: #e0e0e0; font-family: monospace; font-size: 12px; border: none;"
        )

        self.dl_progress = QProgressBar()
        self.dl_progress.setFixedHeight(14)
        self.dl_progress.setMinimumWidth(180)
        self.dl_progress.setMaximumWidth(260)
        self.dl_progress.setTextVisible(False)
        self.dl_progress.setStyleSheet(
            "QProgressBar { background-color: #121212; border: 1px solid #2e2e2e; }"
            "QProgressBar::chunk { background-color: #35a854; }"
        )

        self.btn_dl_open_folder = QPushButton("Open ~/Downloads")
        self.btn_dl_open_folder.clicked.connect(self._open_downloads_folder)
        self.btn_dl_open_folder.hide()

        self.btn_dl_dismiss = QPushButton("x")
        self.btn_dl_dismiss.setFixedWidth(26)
        self.btn_dl_dismiss.setToolTip("Dismiss")
        self.btn_dl_dismiss.clicked.connect(self.dl_bar.hide)
        self.btn_dl_dismiss.hide()

        dl_row.addWidget(self.dl_status_label, 1)
        dl_row.addWidget(self.dl_progress)
        dl_row.addWidget(self.btn_dl_open_folder)
        dl_row.addWidget(self.btn_dl_dismiss)
        self.dl_bar.hide()
        layout.addWidget(self.dl_bar)

        self._refresh_search_scopes()

    # --- Search Scope Dropdown ---
    def _refresh_search_scopes(self):
        prev = self.search_scope.currentData()
        self.search_scope.blockSignals(True)
        self.search_scope.clear()
        self.search_scope.addItem("All Indexed Nodes", {"mode": "all"})
        if self.my_endpoint_id:
            self.search_scope.addItem("Local Only", {"mode": "local", "endpoint_id": self.my_endpoint_id})

        seen: set[str] = {self.my_endpoint_id} if self.my_endpoint_id else set()
        for eid, c in sorted(self._contacts_by_id.items(), key=lambda kv: kv[1].get("alias", "").lower()):
            if eid in seen:
                continue
            seen.add(eid)
            self.search_scope.addItem(
                f"Contact: {c.get('alias', eid[:8])}",
                {"mode": "peer", "endpoint_id": eid, "ticket": c.get("ticket", ""), "label": c.get("alias", eid[:8])},
            )
        for eid, p in self._peers_by_id.items():
            if eid in seen or p.get("block_scope") == "all":
                continue
            seen.add(eid)
            lbl = p.get("handle") or eid[:10]
            self.search_scope.addItem(
                f"Peer: ~{lbl}",
                {"mode": "peer", "endpoint_id": eid, "ticket": p.get("ticket", ""), "label": lbl},
            )
        if self._active_peer and self._active_peer.get("ticket"):
            act_eid = self._active_peer.get("endpoint_id", "")
            if not act_eid or act_eid not in seen:
                lbl = self._active_peer.get("username") or self._active_peer["ticket"][:10]
                self.search_scope.addItem(
                    f"Current Peer: {lbl}",
                    {"mode": "peer", "endpoint_id": act_eid, "ticket": self._active_peer["ticket"], "label": lbl},
                )

        if isinstance(prev, dict):
            for i in range(self.search_scope.count()):
                d = self.search_scope.itemData(i)
                if d and d.get("mode") == prev.get("mode") and d.get("endpoint_id") == prev.get("endpoint_id"):
                    self.search_scope.setCurrentIndex(i)
                    break
        self.search_scope.blockSignals(False)
        self._on_scope_changed()

    def _on_scope_changed(self):
        d = self.search_scope.currentData() or {}
        is_remote = d.get("mode") == "peer" and bool(d.get("ticket"))
        self.chk_live_search.setEnabled(is_remote)
        if not is_remote:
            self.chk_live_search.setChecked(False)

    # --- Peer Banner ---
    def _clear_peer_banner(self):
        self._active_peer = None
        self.peer_banner.hide()

    def _load_peer_banner(self, ticket: str):
        cached = self._peer_profile_cache.get(ticket)
        if cached:
            self._active_peer = cached
            self._render_peer_banner(cached)
            return

        placeholder = {"ticket": ticket, "endpoint_id": "", "username": "", "bio": ""}
        self._active_peer = placeholder
        self._render_peer_banner(placeholder)

        def _on_prof(resp):
            if not resp.get("ok"):
                return
            info = dict(resp)
            info["ticket"] = ticket
            self._peer_profile_cache[ticket] = info
            if self.current_file and self.current_file[1] == ticket:
                self._active_peer = info
                self._render_peer_banner(info)
                self._refresh_search_scopes()

        run_daemon_async(self._workers, {"cmd": "peer_profile", "ticket": ticket}, _on_prof)

    def _render_peer_banner(self, info: dict):
        eid = str(info.get("endpoint_id") or "")
        contact = self._contacts_by_id.get(eid) if eid else None
        alias = contact["alias"] if contact else ""
        uname = str(info.get("username") or "")
        bio = str(info.get("bio") or "").strip()

        if alias:
            title = f"{alias} ({alias}@{eid[:8]})"
            self.btn_peer_save.setText("Edit Contact")
        elif uname and eid:
            title = f"~{uname} [{eid[:8]}]  (unsaved peer)"
            self.btn_peer_save.setText("Save Contact")
        elif eid:
            title = f"Peer [{eid[:12]}...]"
            self.btn_peer_save.setText("Save Contact")
        else:
            title = f"Connecting to peer {info.get('ticket', '')[:12]}..."
            self.btn_peer_save.setText("Save Contact")

        self.peer_name_lbl.setText(title)
        self.peer_bio_lbl.setText(bio or "No peer bio published.")

        av_b64 = info.get("avatar_b64", "")
        if av_b64:
            try:
                pm = QPixmap()
                pm.loadFromData(base64.b64decode(av_b64))
                if not pm.isNull():
                    self.peer_avatar_lbl.setPixmap(
                        pm.scaled(34, 34, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                    )
                else:
                    self._set_peer_initials(alias or uname or "PR")
            except Exception:
                self._set_peer_initials(alias or uname or "PR")
        else:
            self._set_peer_initials(alias or uname or "PR")

        is_self = bool(eid and eid == self.my_endpoint_id)
        self.btn_peer_save.setEnabled(not is_self)
        self.btn_peer_block.setEnabled(bool(eid) and not is_self)
        self.peer_banner.show()

    def _set_peer_initials(self, name: str):
        self.peer_avatar_lbl.clear()
        self.peer_avatar_lbl.setText((name.strip()[:2] or "PR").upper())

    def _browse_active_peer(self):
        if not self._active_peer or not self._active_peer.get("ticket"):
            return
        ticket = self._active_peer["ticket"]
        eid = self._active_peer.get("endpoint_id", "")
        label = self._display_host_for_peer(eid, ticket, self._active_peer.get("username") or None)
        self.browse_peer_requested.emit(ticket, label)

    def _mail_active_peer(self):
        if not self._active_peer:
            return
        eid = self._active_peer.get("endpoint_id", "")
        c = self._contacts_by_id.get(eid) if eid else None
        target = (c["alias"] if c else "") or self._active_peer.get("ticket", "")
        if target:
            self.mail_requested.emit(target, "main")

    def _save_active_peer(self):
        if not self._active_peer:
            return
        eid = self._active_peer.get("endpoint_id", "")
        c = self._contacts_by_id.get(eid) if eid else None
        self.save_contact_requested.emit({
            "endpoint_id": eid,
            "ticket": self._active_peer.get("ticket", ""),
            "alias": (c["alias"] if c else "") or self._active_peer.get("username", ""),
            "handle": self._active_peer.get("username", ""),
            "bio": self._active_peer.get("bio", ""),
            "notes": c.get("notes", "") if c else "",
        })

    def _block_active_peer(self):
        if not self._active_peer or not self._active_peer.get("endpoint_id"):
            return
        eid = self._active_peer["endpoint_id"]
        lbl = self._active_peer.get("username") or eid[:12]
        self.block_node_requested.emit(eid, lbl)

    # --- Navigation / History ---
    def _update_nav_buttons(self):
        self.btn_back.setEnabled(self._nav_index > 0)
        self.btn_forward.setEnabled(self._nav_index < len(self._nav_history) - 1)

    def record_nav(self, url_str: str):
        self.connect_input.setText(url_str)
        if self._nav_from_history:
            return
        if self._nav_index >= 0 and self._nav_history[self._nav_index] == url_str:
            return
        self._nav_history = self._nav_history[: self._nav_index + 1]
        self._nav_history.append(url_str)
        self._nav_index = len(self._nav_history) - 1
        self._update_nav_buttons()

    def _navigate_history(self, delta: int):
        new_idx = self._nav_index + delta
        if not (0 <= new_idx < len(self._nav_history)):
            return
        self._nav_index = new_idx
        self._update_nav_buttons()
        target = self._nav_history[new_idx]
        self.connect_input.setText(target)
        self._nav_from_history = True
        try:
            self.handle_agora_url(target)
        finally:
            self._nav_from_history = False

    def go_home(self, record: bool = True):
        self.current_file = None
        self.current_downloadable = True
        self._pdf_toolbar_hidden = False
        self._ui_action_token = ""
        self._meta_seq += 1
        self._page_seq += 1
        self._clear_peer_banner()
        self.current_file_label.setText("No file selected")
        self.btn_download.setVisible(True)
        self.btn_download.setEnabled(False)
        self.btn_open_external.setVisible(True)
        self.btn_open_external.setEnabled(False)
        self.view_only_label.setVisible(False)
        self.web_view.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)
        self.web_view.setHtml(HOME_HTML)
        self.activate_tab.emit()
        if record:
            self.record_nav("agora://home")

    def connect_to_address(self):
        raw = self.connect_input.text().strip()
        if not raw:
            return

        low = raw.lower()
        if low in ("home", "agora://home"):
            self.go_home(record=True)
            return

        if low.startswith("agora://"):
            self.handle_agora_url(raw)
            return

        if low.startswith("local://"):
            rel = raw[8:].lstrip("/")
            if rel:
                self.handle_agora_url(f"agora://local/{rel}")
            return

        stripped = raw.lstrip("/")
        if stripped in self._local_files:
            self.handle_agora_url(f"agora://local/{stripped}")
            return

        if " " not in raw:
            parts = raw.split("/", 1)
            first_seg = parts[0]
            subpath = parts[1] if len(parts) > 1 and parts[1] else "index.html"
            if len(first_seg) >= 40:
                self.handle_agora_url(f"agora://visit/{first_seg}/{subpath}")
                return

            def _on_resolved(resp):
                if resp.get("ok") and resp.get("ticket"):
                    self._visit_resolved_peer(resp["ticket"], subpath, display_target=resp.get("alias") or first_seg)
                else:
                    self.search_input.setText(raw)
                    self.activate_tab.emit()
                    self.log_message.emit(f"[CONNECT] Searching index for '{raw}'")
                    self.run_search()

            run_daemon_async(self._workers, {"cmd": "resolve_peer", "query": first_seg}, _on_resolved)
            return

        self.search_input.setText(raw)
        self.activate_tab.emit()
        self.log_message.emit(f"[CONNECT] Searching index for '{raw}'")
        self.run_search()

    # --- Crawling & agora:// Protocol ---
    def crawl_ticket(self, target: str):
        target = target.strip()
        if not target:
            return
        self.log_message.emit(f"[...] Crawling peer {target[:16]}... over QUIC...")

        def _on_crawl(resp):
            if resp.get("ok"):
                uname = f" ({resp['username']})" if resp.get("username") else ""
                self.log_message.emit(
                    f"[OK] Indexed {resp.get('indexed_files')} file(s) from {resp.get('peer_id', '')[:12]}...{uname}"
                )
            else:
                self.log_message.emit(f"[ERR] Crawl failed: {resp.get('error')}")

        run_daemon_async(self._workers, {"cmd": "crawl", "ticket": target}, _on_crawl)

    def crawl_all_on_page(self):
        js = r"""
        Array.from(document.querySelectorAll('a[href^="agora://crawl/"]'))
             .map(a => a.getAttribute('href').replace(/^agora:\/\/crawl\//i, '').replace(/\/+$/, '').trim())
             .filter(Boolean);
        """

        def _on_links(tickets):
            if not tickets:
                self.log_message.emit("[CRAWL] No agora://crawl/ links found on this page.")
                return
            unique = list(dict.fromkeys(tickets))
            dispatched = 0
            for t in unique:
                if t == self.my_ticket:
                    self.log_message.emit("[SKIP] Skipping own node ticket.")
                    continue
                self.crawl_ticket(t)
                dispatched += 1
            self.log_message.emit(f"[CRAWL] Dispatched {dispatched} peer crawl(s) from page.")

        self.web_page.runJavaScript(js, _on_links)

    def _render_peer_directory(self, ticket: str, nav_host: str):
        def _on_list(resp):
            if not resp.get("ok"):
                self.log_message.emit(f"[ERR] Directory listing failed: {resp.get('error')}")
                return
            raw_files = list(resp.get("files", []))
            self.set_known_node_files(ticket, raw_files)
            files = [
                f for f in raw_files
                if Path(f).name not in (".agora-meta.json", ".agora-site.json")
            ]
            items_html = "".join(
                f"<li style='margin:6px 0;'>"
                f"<a style='color:#35a854;text-decoration:none;' "
                f"href='agora://visit/{html.escape(nav_host)}/{html.escape(f)}'>"
                f"{html.escape(f)}</a></li>"
                for f in files
            ) or "<li style='color:#888;'>No public files shared.</li>"
            safe_host = html.escape(nav_host)
            self._ui_action_token = ""
            self.web_view.setHtml(
                f"<body style='background:#121212;color:#e0e0e0;font-family:sans-serif;padding:24px;'>"
                f"<h2 style='color:#35a854;'>Index of {safe_host}</h2>"
                f"<p style='color:#888;font-size:12px;'>No root index.html found — showing public files.</p>"
                f"<ul style='list-style:none;padding-left:0;font-family:monospace;'>{items_html}</ul>"
                f"</body>"
            )
            self.activate_tab.emit()
            self.log_message.emit(f"[DIR] Listed {len(files)} file(s) from {nav_host}")

        run_daemon_async(self._workers, {"cmd": "peer_list", "ticket": ticket}, _on_list)

    def open_peer_path(self, ticket: str, rel_path: str, display_target: str | None = None):
        self._visit_resolved_peer(ticket, rel_path, display_target=display_target)

    def _visit_resolved_peer(self, ticket: str, rel_path: str, display_target: str | None = None):
        nav_host = self._display_host_for_peer("", ticket, display_target)
        self.record_nav(f"agora://visit/{nav_host}/{rel_path}")
        self._load_peer_banner(ticket)
        if is_pdf(rel_path):
            self._render_pdf(rel_path, ticket)
            return
        if is_media(rel_path):
            self._render_media(rel_path, ticket)
            return
        if not _is_inline_text(rel_path):
            self._render_download_card(rel_path, ticket, nav_host=nav_host)
            return
        self.log_message.emit(f"[...] Visiting {rel_path} on peer {nav_host[:16]}...")
        self._set_current_file(rel_path, ticket)
        self._open_html_or_site(rel_path, ticket, nav_host=nav_host)

    def handle_agora_url(self, url_str: str):
        parsed = urlparse(url_str)
        action = parsed.netloc.lower()
        rest = parsed.path.lstrip("/")

        if action == "ui":
            parts = rest.split("/", 1)
            if len(parts) == 2 and self._ui_action_token and secrets.compare_digest(parts[0], self._ui_action_token):
                subcmd = parts[1].strip("/").lower()
                if subcmd == "open-external":
                    self.open_in_external_player()
                elif subcmd == "download":
                    self.download_current_file()
            return

        if action == "home":
            self.go_home(record=not self._nav_from_history)
            return

        if action == "crawl":
            self.crawl_ticket(rest.strip("/"))
            return

        if action == "mail":
            parts = rest.split("/", 1)
            target = parts[0].strip()
            mailbox = parts[1].strip("/") if len(parts) > 1 and parts[1].strip("/") else "main"
            if target:
                self.mail_requested.emit(target, mailbox)
            return

        if action == "chat":
            parts = rest.split("/", 1)
            target = parts[0].strip()
            room_id = parts[1].strip("/") if len(parts) > 1 and parts[1].strip("/") else "general"
            if target:
                self.chat_requested.emit(target, room_id)
            return

        if action == "contact":
            ticket = rest.strip("/")
            if ticket:
                self.save_contact_requested.emit({"ticket": ticket})
            return

        if action == "local":
            if not rest:
                return
            self._clear_peer_banner()
            self.record_nav(f"agora://local/{rest}")
            if is_pdf(rest):
                self._render_pdf(rest)
                return
            if is_media(rest):
                self._render_media(rest)
                return
            if not _is_inline_text(rest):
                self._render_download_card(rest, None, nav_host="LOCAL")
                return
            self._set_current_file(rest, None)
            self._open_html_or_site(rest, None, nav_host="LOCAL")
            return

        if action == "visit":
            parts = rest.split("/", 1)
            target = parts[0].strip()
            rel_path = parts[1] if len(parts) > 1 and parts[1] else "index.html"
            if not target:
                return
            if len(target) >= 40 and "@" not in target:
                self._visit_resolved_peer(target, rel_path)
            else:
                def _on_res(resp):
                    if resp.get("ok") and resp.get("ticket"):
                        self._visit_resolved_peer(
                            resp["ticket"],
                            rel_path,
                            display_target=resp.get("alias") or target,
                        )
                    else:
                        self.log_message.emit(f"[ERR] Could not resolve node '{target}'.")

                run_daemon_async(self._workers, {"cmd": "resolve_peer", "query": target}, _on_res)
            return

        if action in ("service", "services"):
            parts = rest.split("/", 2)
            target = parts[0].strip() if len(parts) >= 1 else ""
            slug = parts[1].strip() if len(parts) >= 2 else ""
            subpath = parts[2] if len(parts) >= 3 else ""
            if parsed.query:
                subpath = f"{subpath}?{parsed.query}"
            if parsed.fragment:
                subpath = f"{subpath}#{parsed.fragment}"
            if not target:
                target = "local"

            is_local = target.lower() in ("local", "self")

            if action == "services" or not slug:
                if is_local:
                    self._render_services_directory("local", display_target="local")
                elif len(target) >= 40 and "@" not in target:
                    self._render_services_directory(target)
                else:
                    def _on_svc_dir_res(resp):
                        if resp.get("ok") and resp.get("ticket"):
                            self._render_services_directory(
                                resp["ticket"],
                                display_target=resp.get("alias") or target,
                            )
                        else:
                            self.log_message.emit(f"[ERR] Could not resolve node '{target}'.")

                    run_daemon_async(self._workers, {"cmd": "resolve_peer", "query": target}, _on_svc_dir_res)
                return

            if is_local:
                self._open_service_resolved("local", slug, subpath=subpath, display_target="local")
            elif len(target) >= 40 and "@" not in target:
                self._open_service_resolved(target, slug, subpath=subpath)
            else:
                def _on_svc_res(resp):
                    if resp.get("ok") and resp.get("ticket"):
                        self._open_service_resolved(
                            resp["ticket"],
                            slug,
                            subpath=subpath,
                            display_target=resp.get("alias") or target,
                        )
                    else:
                        self.log_message.emit(f"[ERR] Could not resolve node '{target}'.")

                run_daemon_async(self._workers, {"cmd": "resolve_peer", "query": target}, _on_svc_res)
            return

        self.log_message.emit(f"[ERR] Unknown agora:// action: {url_str}")

    def _open_service_resolved(
        self,
        ticket: str,
        slug: str,
        subpath: str = "",
        display_target: str | None = None,
    ):
        try:
            clean_slug = _validate_service_slug(slug)
        except ValueError as e:
            self.log_message.emit(f"[ERR] {e}")
            return

        if ticket == "local":
            self._clear_peer_banner()
            nav_host = "local"
        else:
            nav_host = self._display_host_for_peer("", ticket, display_target)
            self._load_peer_banner(ticket)

        clean_sub = subpath.lstrip("/")
        nav_url = f"agora://service/{nav_host}/{clean_slug}"
        if clean_sub:
            nav_url = f"{nav_url}/{clean_sub}" if not clean_sub.startswith(("?", "#")) else f"{nav_url}{clean_sub}"
        self.record_nav(nav_url)

        try:
            port = self._service_proxy.ensure_proxy(ticket, clean_slug)
        except Exception as e:
            self.log_message.emit(f"[ERR] Failed to start service proxy for '{clean_slug}': {e}")
            return

        target_url = f"http://127.0.0.1:{port}/{clean_sub}"
        self.current_file = None
        self.btn_open_external.setEnabled(False)
        self.view_only_label.setVisible(False)
        self.web_view.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)
        self.activate_tab.emit()
        self.web_view.load(QUrl(target_url))
        self.log_message.emit(f"[SVC] Opened '{clean_slug}' on {nav_host[:16]} (127.0.0.1:{port})")

    def _render_services_directory(self, ticket: str, display_target: str | None = None):
        if ticket == "local":
            self._clear_peer_banner()
            nav_host = "local"
            cmd = {"cmd": "services_list"}
        else:
            nav_host = self._display_host_for_peer("", ticket, display_target)
            self._load_peer_banner(ticket)
            cmd = {"cmd": "peer_services_list", "ticket": ticket}

        self.record_nav(f"agora://services/{nav_host}")
        self.current_file = None
        self.btn_open_external.setEnabled(False)
        self.view_only_label.setVisible(False)
        self.web_view.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)
        self.activate_tab.emit()
        self.log_message.emit(f"[...] Fetching published services on {nav_host[:16]}...")

        def _on_services(resp):
            if not resp.get("ok"):
                err = html.escape(str(resp.get("error", "Unknown error")))
                self.web_view.setHtml(
                    "<!doctype html><html><body style='background:#0d0d0f;color:#e6e6eb;font-family:monospace;padding:36px;'>"
                    f"<h2 style='color:#ff7b72;'>Failed to fetch services</h2><p>{err}</p></body></html>"
                )
                return

            services = resp.get("services") or []
            cards = []
            for item in services:
                slug = str(item.get("slug", ""))
                title = html.escape(str(item.get("title") or slug))
                desc = html.escape(str(item.get("description") or "No description"))
                live = bool(item.get("live"))
                enabled = bool(item.get("enabled", True))
                badge_color = "#7ee787" if (live and enabled) else "#8b949e"
                badge_text = "LIVE" if (live and enabled) else ("DISABLED" if not enabled else "OFFLINE")
                href = f"agora://service/{html.escape(nav_host)}/{html.escape(slug)}"
                cards.append(
                    "<div style='border:1px solid #2b2b33;border-radius:8px;padding:16px;margin-bottom:12px;background:#141418;'>"
                    f"<div style='display:flex;justify-content:space-between;align-items:center;'>"
                    f"<strong style='font-size:15px;color:#f0f6fc;'>{title}</strong>"
                    f"<span style='color:{badge_color};font-size:12px;'>&#9679; {badge_text}</span></div>"
                    f"<div style='color:#8b949e;margin:6px 0 12px 0;'>{desc}</div>"
                    f"<a href='{href}' style='display:inline-block;padding:6px 12px;border-radius:5px;"
                    "background:#238636;color:#ffffff;text-decoration:none;'>Open Service</a>"
                    f"<span style='margin-left:12px;color:#79c0ff;font-size:12px;'>{href}</span>"
                    "</div>"
                )

            body_html = "".join(cards) if cards else (
                "<p style='color:#8b949e;'>No published services registered on this node.</p>"
            )
            page = (
                "<!doctype html><html><head><meta charset='utf-8'></head>"
                "<body style='background:#0d0d0f;color:#e6e6eb;font-family:monospace;max-width:760px;margin:32px auto;padding:0 20px;'>"
                f"<h2 style='color:#7ee787;margin-top:0;'>Published Services // {html.escape(nav_host)}</h2>"
                f"{body_html}</body></html>"
            )
            self.web_view.setHtml(page)

        run_daemon_async(self._workers, cmd, _on_services)

    # --- File Opening, Scoped/Live Search & Rendering ---
    def open_local_path(self, path: str):
        self._clear_peer_banner()
        self.record_nav(f"agora://local/{path}")
        if is_pdf(path):
            self._render_pdf(path)
            return
        if is_media(path):
            self._render_media(path)
            return
        if not _is_inline_text(path):
            self._render_download_card(path, None, nav_host="LOCAL")
            return

        self._set_current_file(path, None)
        self._open_html_or_site(path, None, nav_host="LOCAL")

    def run_search(self):
        query = self.search_input.text().strip()
        if not query:
            self.search_results.hide()
            return

        scope = self.search_scope.currentData() or {"mode": "all"}
        mode = scope.get("mode", "all")

        if mode == "peer" and self.chk_live_search.isChecked() and scope.get("ticket"):
            payload = {"cmd": "peer_search", "ticket": scope["ticket"], "query": query, "limit": 25}
            tag_prefix = f"LIVE:{scope.get('label', 'peer')}"
        else:
            payload = {"cmd": "search", "query": query, "limit": 25}
            if mode in ("local", "peer") and scope.get("endpoint_id"):
                payload["endpoint_id"] = scope["endpoint_id"]
            tag_prefix = "SEARCH"

        def _on_search(resp):
            self.search_results.clear()
            if not resp.get("ok"):
                self.log_message.emit(f"[ERR] Search failed: {resp.get('error')}")
                return
            results = resp.get("results", [])
            self.log_message.emit(f"[{tag_prefix}] '{query}' -> {len(results)} result(s)")
            for r in results:
                eid = r.get("endpoint_id", "")
                local_contact = self._contacts_by_id.get(eid)
                if eid == self.my_endpoint_id:
                    tag = "LOCAL"
                elif local_contact and local_contact.get("alias"):
                    tag = f"@{local_contact['alias']}"
                elif r.get("alias"):
                    tag = f"@{r['alias']}"
                elif r.get("handle"):
                    tag = f"~{r['handle']}"
                else:
                    tag = f"PEER:{eid[:8]}"
                item = QListWidgetItem(f"[{tag}] {r['title']}  ({r['path']})")
                item.setData(Qt.ItemDataRole.UserRole, r)
                self.search_results.addItem(item)
            self.search_results.show()

        run_daemon_async(self._workers, payload, _on_search)

    def open_search_result(self, item: QListWidgetItem):
        meta = item.data(Qt.ItemDataRole.UserRole)
        path = meta["path"]
        is_local = meta["endpoint_id"] == self.my_endpoint_id

        if is_local:
            self.open_local_path(path)
        else:
            disp = self._display_host_for_peer(meta.get("endpoint_id", ""), meta["ticket"], meta.get("alias"))
            self._visit_resolved_peer(meta["ticket"], path, display_target=disp)

    def _open_html_or_site(self, rel_path: str, ticket: str | None, nav_host: str = "LOCAL"):
        self._ui_action_token = ""
        self._page_seq += 1
        seq = self._page_seq

        def _fallback_get():
            if seq != self._page_seq:
                return
            if ticket:
                def _on_peer_get(r):
                    if seq != self._page_seq:
                        return
                    if r.get("ok"):
                        self._render_content(rel_path, r["content"])
                    elif rel_path == "index.html" and "not found" in str(r.get("error", "")).lower():
                        self._render_peer_directory(ticket, nav_host)
                    else:
                        self.log_message.emit(f"[ERR] {r.get('error')}")
                run_daemon_async(
                    self._workers,
                    {"cmd": "peer_get", "ticket": ticket, "path": rel_path},
                    _on_peer_get,
                )
            else:
                def _on_local_get(resp):
                    if seq != self._page_seq:
                        return
                    if resp.get("ok"):
                        self._render_content(rel_path, resp["content"])
                        self.log_message.emit(f"[VIEW] local://{rel_path}")
                    else:
                        self.log_message.emit(f"[ERR] {resp.get('error')}")
                run_daemon_async(self._workers, {"cmd": "get", "path": rel_path}, _on_local_get)

        if not rel_path.lower().endswith((".html", ".htm")):
            _fallback_get()
            return

        parent = PurePosixPath(rel_path.replace("\\", "/")).parent.as_posix()
        if parent in ("", "."):
            _fallback_get()
            return

        info_req = (
            {"cmd": "peer_site_info", "ticket": ticket, "site": parent}
            if ticket
            else {"cmd": "site_info", "site": parent}
        )

        def _on_site_info(resp):
            if seq != self._page_seq:
                return
            if resp.get("ok"):
                site_root = str(resp.get("site_id") or parent)
                page_rel = rel_path[len(site_root) + 1:] if rel_path.startswith(site_root + "/") else PurePosixPath(rel_path).name
                token = register_site_session(site_root, ticket)
                url = build_site_url(self.media_port, token, page_rel)
                self.web_view.load(QUrl(url))
                self.activate_tab.emit()
                tag = "LOCAL" if not ticket else nav_host[:16]
                self.log_message.emit(f"[SITE] {site_root}/{page_rel} ({tag})")
            else:
                _fallback_get()

        run_daemon_async(self._workers, info_req, _on_site_info)

    def _render_content(self, path: str, content: str):
        if path.lower().endswith((".html", ".htm")):
            self.web_view.setHtml(content)
        else:
            escaped = html.escape(content)
            self.web_view.setHtml(
                f"<body style='background:#121212;color:#e0e0e0;padding:16px;'>"
                f"<pre style='white-space:pre-wrap;font-family:monospace;'>{escaped}</pre></body>"
            )
        self.activate_tab.emit()

    def _render_download_card(self, path: str, ticket: str | None = None, nav_host: str = "LOCAL"):
        self._page_seq += 1
        seq = self._page_seq
        self._ui_action_token = secrets.token_hex(16)
        tok = self._ui_action_token

        self._set_current_file(path, ticket, instant_download=True)

        name = PurePosixPath(path.replace("\\", "/")).name
        badge = _file_type_label(path)
        source_disp = "LOCAL" if not ticket else nav_host
        safe_name = html.escape(name)
        safe_path = html.escape(path)
        safe_badge = html.escape(badge)
        safe_source = html.escape(source_disp[:36])

        self.web_view.setHtml(
            f"""<!doctype html>
            <html><body style='background:#121212;color:#e0e0e0;font-family:sans-serif;padding:36px;margin:0;'>
              <div style='max-width:680px;margin:24px auto;background:#181818;border:1px solid #2e2e2e;padding:28px;'>
                <div style='display:inline-block;background:#102316;border:1px solid #35a854;color:#35a854;
                            font-family:monospace;font-size:11px;font-weight:bold;padding:3px 9px;letter-spacing:1px;'>
                  {safe_badge}
                </div>
                <h2 style='color:#f2f2f2;margin:14px 0 8px 0;font-size:24px;word-break:break-word;'>{safe_name}</h2>
                <div style='font-family:monospace;font-size:12px;color:#9a9a9a;margin-bottom:20px;line-height:1.7;'>
                  <div>Path: <span style='color:#d4d4d4;'>{safe_path}</span></div>
                  <div>Host: <span style='color:#35a854;'>{safe_source}</span></div>
                  <div id='agora-size-row'>Size: <span id='agora-file-size' style='color:#d4d4d4;'>Checking...</span></div>
                </div>
                <div class='agora-dl-ui'>
                  <a href='agora://ui/{tok}/download'
                     style='display:inline-block;background:#35a854;color:#0e0e0e;text-decoration:none;
                            font-weight:bold;padding:10px 18px;font-size:13px;'>
                    Download to ~/Downloads
                  </a>
                </div>
                <p style='color:#777;font-size:12px;margin-top:20px;margin-bottom:0;'>
                  Binary and package files are not rendered inline. Download locally and verify checksums before installing.
                </p>
              </div>
            </body></html>"""
        )
        self.activate_tab.emit()
        self.log_message.emit(f"[FILE] {path} ({source_disp[:16]})")

        stat_req = {"cmd": "peer_stat", "ticket": ticket, "path": path} if ticket else {"cmd": "stat", "path": path}
        
        def _on_stat(resp):
            if seq != self._page_seq:
                return
            size_val = resp.get("size", resp.get("bytes"))
            if resp.get("ok") and size_val is not None:
                txt = json.dumps(_fmt_size(size_val))
                self.web_page.runJavaScript(
                    f"var el = document.getElementById('agora-file-size'); if (el) el.textContent = {txt};"
                )
            else:
                self.web_page.runJavaScript(
                    "var row = document.getElementById('agora-size-row'); if (row) row.style.display = 'none';"
                )

        run_daemon_async(self._workers, stat_req, _on_stat)

    def _render_pdf(self, path: str, ticket: str | None = None):
        self._ui_action_token = ""
        self._page_seq += 1
        self._pdf_toolbar_hidden = False
        self._set_current_file(path, ticket)
        url = build_media_url(self.media_port, path, ticket)
        self.web_view.load(QUrl(url))
        self.activate_tab.emit()
        self.log_message.emit(f"[PDF] {path} (127.0.0.1:{self.media_port})")

    def _render_media(self, path: str, ticket: str | None = None):
        self._page_seq += 1
        self._ui_action_token = secrets.token_hex(16)
        tok = self._ui_action_token
        self._set_current_file(path, ticket)
        url = build_media_url(self.media_port, path, ticket)
        safe_title = html.escape(path)
        low = path.lower()

        if low.endswith(AUDIO_EXTS):
            body = (
                f"<h3 style='color:#35a854;margin-bottom:16px;'>{safe_title}</h3>"
                f"<audio controls autoplay style='width:100%;' src='{url}'></audio>"
            )
        elif low.endswith(VIDEO_EXTS):
            player_name = html.escape(self.external_player[1] or "External Player")
            ext_btn_html = (
                f"<div class='agora-dl-ui'>"
                f"<a href='agora://ui/{tok}/open-external' "
                f"style='display:inline-block;margin-top:12px;background:#35a854;color:#0e0e0e;"
                f"text-decoration:none;font-weight:bold;padding:9px 16px;font-size:13px;'>"
                f"Open in {player_name}</a></div>"
                if self.external_player[0]
                else ""
            )
            body = f"""
            <h3 style='color:#35a854;margin-bottom:12px;'>{safe_title}</h3>
            <video id='agora-vid' controls autoplay playsinline
                   style='width:100%;max-height:76vh;background:#000;display:block;' src='{url}'></video>
            <div id='agora-vid-fallback'
                 style='display:none;margin-top:14px;background:#181818;border:1px solid #35a854;padding:18px;'>
              <div style='color:#e5b567;font-weight:bold;font-size:14px;margin-bottom:6px;'>
                Video codec not supported in the embedded viewer
              </div>
              <div style='color:#b8b8b8;font-size:13px;line-height:1.5;'>
                Debian's embedded Chromium viewer plays open web codecs (VP8/VP9/AV1 WebM) natively, while
                proprietary codecs (such as H.264/HEVC MP4) stream audio-only here. Launch the stream in
                {player_name} for full video playback.
              </div>
              {ext_btn_html}
            </div>
            <script>
            (function() {{
              var v = document.getElementById('agora-vid');
              var fb = document.getElementById('agora-vid-fallback');
              if (!v || !fb) return;
              var shown = false;
              function showFallback() {{
                if (shown) return;
                shown = true;
                fb.style.display = 'block';
                v.style.height = '54px';
              }}
              function checkCodec() {{
                if (v.videoWidth > 0 && v.videoHeight > 0) return;
                if (v.readyState >= 2 || v.currentTime > 0.15) {{
                  showFallback();
                }}
              }}
              v.addEventListener('loadedmetadata', function() {{ setTimeout(checkCodec, 350); }});
              v.addEventListener('playing', function() {{ setTimeout(checkCodec, 250); }});
              v.addEventListener('timeupdate', function() {{ if (v.currentTime > 0.25) checkCodec(); }});
              v.addEventListener('error', showFallback);
            }})();
            </script>
            """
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
        self.activate_tab.emit()
        self.log_message.emit(f"[STREAM] {path} (127.0.0.1:{self.media_port})")

    # --- .agora-meta.json View-Only Controls ---
    def _apply_view_only_dom(self):
        if self.current_downloadable:
            js = """
            document.oncontextmenu = null;
            document.querySelectorAll('.agora-dl-ui').forEach(el => { el.style.display = ''; });
            document.querySelectorAll('video, audio').forEach(el => {
                el.removeAttribute('controlslist');
                el.oncontextmenu = null;
            });
            document.querySelectorAll('img').forEach(el => {
                el.setAttribute('draggable', 'true');
                el.style.webkitUserDrag = '';
                el.style.userSelect = '';
                el.oncontextmenu = null;
            });
            if (document.body) {
                document.body.style.userSelect = '';
            }
            """
        else:
            js = """
            document.oncontextmenu = e => { e.preventDefault(); return false; };
            document.querySelectorAll('.agora-dl-ui').forEach(el => { el.style.display = 'none'; });
            document.querySelectorAll('video, audio').forEach(el => {
                el.setAttribute('controlslist', 'nodownload');
                el.oncontextmenu = e => { e.preventDefault(); return false; };
            });
            document.querySelectorAll('img').forEach(el => {
                el.setAttribute('draggable', 'false');
                el.style.webkitUserDrag = 'none';
                el.style.userSelect = 'none';
                el.oncontextmenu = e => { e.preventDefault(); return false; };
            });
            if (document.body) {
                document.body.style.userSelect = 'none';
            }
            """
        self.web_page.runJavaScript(js)

    def _apply_file_controls(self):
        if not self.current_file:
            return
        path, ticket = self.current_file
        source = "LOCAL" if not ticket else f"PEER:{ticket[:10]}..."
        self.current_file_label.setText(f"[{source}] {path}")

        if self.current_downloadable:
            self.btn_download.setVisible(True)
            self.btn_download.setEnabled(True)
            self.btn_open_external.setVisible(True)
            self.btn_open_external.setEnabled(
                bool(self.external_player[0]) and is_playable_av(path)
            )
            self.view_only_label.setVisible(False)
            self.web_view.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)
        else:
            self.btn_download.setVisible(False)
            self.btn_download.setEnabled(False)
            self.btn_open_external.setVisible(False)
            self.btn_open_external.setEnabled(False)
            self.view_only_label.setVisible(True)
            self.web_view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
            if is_pdf(path) and not self._pdf_toolbar_hidden:
                self._pdf_toolbar_hidden = True
                url = build_media_url(self.media_port, path, ticket)
                self.web_view.load(QUrl(f"{url}#toolbar=0&navpanes=0"))

        self._apply_view_only_dom()

    def _set_current_file(self, path: str, ticket: str | None = None, instant_download: bool = False):
        self.current_file = (path, ticket)
        self._meta_seq += 1
        seq = self._meta_seq
        self.current_downloadable = True
        self.view_only_label.setVisible(False)

        source = "LOCAL" if not ticket else f"PEER:{ticket[:10]}..."
        self.current_file_label.setText(f"[{source}] {path}")

        # Fast path 1: tree already loaded and has no .agora-meta.json in path's folder or ancestors
        if self._has_known_meta(path, ticket) is False:
            self._apply_file_controls()
            return

        # Fast path 2: recent cached metadata result
        cache_key = (ticket or "LOCAL", path)
        cached = self._meta_cache.get(cache_key)
        if cached and (time.monotonic() - cached[0]) < META_CACHE_TTL_SEC:
            self.current_downloadable = bool(cached[1].get("downloadable", True))
            self._apply_file_controls()
            return

        # For binary package cards, activate Download right away while verifying metadata in background
        self.btn_download.setEnabled(instant_download)
        self.btn_open_external.setEnabled(False)

        worker = MetaWorker(seq, path, ticket)

        def _on_meta(done_seq: int, meta: dict):
            if worker in self._workers:
                self._workers.remove(worker)
            worker.wait(500)
            self._meta_cache[cache_key] = (time.monotonic(), dict(meta))
            if done_seq != self._meta_seq:
                return
            self.current_downloadable = bool(meta.get("downloadable", True))
            self._apply_file_controls()
            if not self.current_downloadable:
                self.log_message.emit(f"[META] {path} marked view-only (.agora-meta.json)")

        worker.finished.connect(_on_meta)
        self._workers.append(worker)
        worker.start()

    # --- External Player & Downloads ---
    def open_in_external_player(self):
        if not self.current_file or not self.external_player[0] or not self.current_downloadable:
            return
        rel_path, ticket = self.current_file
        exe, name = self.external_player
        url = build_media_url(self.media_port, rel_path, ticket)

        self.web_page.runJavaScript(
            "document.querySelectorAll('video, audio').forEach(el => el.pause());"
        )
        try:
            launch_external_player(exe, name, url, rel_path)
            self.log_message.emit(f"[PLAYER] Opened {rel_path} in {name} (127.0.0.1:{self.media_port})")
        except Exception as e:
            self.log_message.emit(f"[ERR] Could not launch {name}: {e}")

    def _tick_download_status(self):
        if self.dl_progress.maximum() == 0:
            elapsed = max(1, int(time.monotonic() - self._dl_started_at))
            self.dl_status_label.setText(f"Downloading {self._dl_filename}... ({elapsed}s)")

    def _on_download_progress(self, done: int, total: int):
        if total > 0:
            self.dl_progress.setRange(0, total)
            self.dl_progress.setValue(min(done, total))
            pct = int((min(done, total) / total) * 100)
            self.dl_status_label.setText(
                f"Downloading {self._dl_filename}... {_fmt_size(done)} / {_fmt_size(total)} ({pct}%)"
            )
        else:
            self.dl_status_label.setText(f"Downloading {self._dl_filename}... {_fmt_size(done)}")

    def _open_downloads_folder(self):
        dl_dir = Path.home() / "Downloads"
        dl_dir.mkdir(parents=True, exist_ok=True)
        opener = shutil.which("xdg-open")
        if not opener:
            self.log_message.emit(f"[INFO] Downloads folder: {dl_dir}")
            return
        try:
            subprocess.Popen(
                [opener, str(dl_dir)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception as e:
            self.log_message.emit(f"[ERR] Could not open {dl_dir}: {e}")

    def download_current_file(self):
        if not self.current_downloadable or not self.current_file:
            return
        rel_path, ticket = self.current_file
        self.btn_download.setEnabled(False)
        self.log_message.emit(f"[...] Downloading {rel_path} to ~/Downloads...")

        self._dl_filename = PurePosixPath(rel_path.replace("\\", "/")).name
        self._dl_started_at = time.monotonic()
        self.dl_status_label.setStyleSheet(
            "color: #e0e0e0; font-family: monospace; font-size: 12px; border: none;"
        )
        self.dl_status_label.setText(f"Downloading {self._dl_filename}...")
        self.dl_progress.setRange(0, 0)  # pulsing bar until chunk progress or completion
        self.btn_dl_open_folder.hide()
        self.btn_dl_dismiss.hide()
        self.dl_bar.show()
        self._dl_timer.start()

        worker = DownloadWorker(rel_path, ticket, Path.home() / "Downloads")
        if hasattr(worker, "progress"):
            worker.progress.connect(self._on_download_progress)

        def _on_done(resp):
            self._dl_timer.stop()
            self.btn_download.setEnabled(self.current_downloadable)
            if resp.get("ok"):
                nbytes = int(resp.get("bytes", 0) or 0)
                kb = nbytes / 1024
                self.dl_progress.setRange(0, 100)
                self.dl_progress.setValue(100)
                self.dl_status_label.setStyleSheet(
                    "color: #35a854; font-family: monospace; font-size: 12px; border: none;"
                )
                self.dl_status_label.setText(f"Saved {self._dl_filename} ({_fmt_size(nbytes)})")
                self.btn_dl_open_folder.show()
                self.btn_dl_dismiss.show()
                self.log_message.emit(f"[SAVED] {resp['dest']} ({kb:.1f} KB)")
            else:
                err = resp.get("error", "Unknown error")
                self.dl_progress.setRange(0, 100)
                self.dl_progress.setValue(0)
                self.dl_status_label.setStyleSheet(
                    "color: #e5b567; font-family: monospace; font-size: 12px; border: none;"
                )
                self.dl_status_label.setText(f"Download failed ({self._dl_filename}): {err}")
                self.btn_dl_open_folder.hide()
                self.btn_dl_dismiss.show()
                self.log_message.emit(f"[ERR] Download failed: {err}")
            if worker in self._workers:
                self._workers.remove(worker)
            worker.wait(500)

        worker.finished.connect(_on_done)
        self._workers.append(worker)
        worker.start()

        def _on_done(resp):
            self.btn_download.setEnabled(self.current_downloadable)
            if resp.get("ok"):
                kb = resp.get("bytes", 0) / 1024
                self.log_message.emit(f"[SAVED] {resp['dest']} ({kb:.1f} KB)")
            else:
                self.log_message.emit(f"[ERR] Download failed: {resp.get('error')}")
            if worker in self._workers:
                self._workers.remove(worker)
            worker.wait(500)

        worker.finished.connect(_on_done)
        self._workers.append(worker)
        worker.start()