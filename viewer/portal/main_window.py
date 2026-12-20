import base64
from pathlib import PurePosixPath

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from portal.browser_tab import BrowserTab
from portal.config import PROFILE_DIR
from portal.contacts_tab import ContactsTab
from portal.ipc import run_daemon_async
from portal.mail_tab import MailTab
from portal.media_bridge import MediaBridge, detect_external_player
from portal.profile import (
    ProfileDialog,
    default_username,
    get_avatar_path,
    load_profile,
    save_profile,
)

HIDDEN_META_FILES = {".agora-meta.json", ".agora-site.json"}


class AgoraPortal(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Agora Portal")
        self.resize(1320, 780)
        self.my_endpoint_id = ""
        self.my_ticket = ""
        self.my_mail_address = ""
        self._raw_local_files: list[str] = []
        self._daemon_avatar_bytes: bytes | None = None
        self._presence_synced = False
        self._workers: list = []
        self.profile = load_profile()

        self._media_bridge = MediaBridge()
        self._media_bridge.start()
        self.external_player = detect_external_player()

        self._build_ui()
        self._apply_profile_ui()
        self.refresh_status()
        self.refresh_local_files()
        self.mail_tab.refresh_mail()
        self.contacts_tab.refresh_all()

    def closeEvent(self, event):
        self._media_bridge.stop()
        super().closeEvent(event)

    def log(self, msg: str):
        self.log_box.append(msg)

    def _build_ui(self):
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # --- LEFT PANE: Local ~/Agora & Peer Crawler ---
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)

        lbl_local = QLabel("LOCAL ~/Agora")
        lbl_local.setObjectName("sectionHeader")
        left_layout.addWidget(lbl_local)

        self.local_tree = QTreeWidget()
        self.local_tree.setHeaderHidden(True)
        self.local_tree.itemClicked.connect(self.open_local_file)
        left_layout.addWidget(self.local_tree)

        self.chk_show_site_files = QCheckBox("Show site internal files")
        self.chk_show_site_files.setToolTip(
            "When unchecked, folders containing index.html collapse into a single [SITE] entry"
        )
        self.chk_show_site_files.toggled.connect(self._populate_local_tree)
        left_layout.addWidget(self.chk_show_site_files)

        btn_reindex = QPushButton("Reindex Local Files")
        btn_reindex.clicked.connect(self.reindex_local)
        left_layout.addWidget(btn_reindex)

        lbl_crawl = QLabel("CRAWL REMOTE PEER")
        lbl_crawl.setObjectName("sectionHeader")
        left_layout.addWidget(lbl_crawl)

        self.crawl_input = QLineEdit()
        self.crawl_input.setPlaceholderText("Paste peer ticket or saved alias...")
        left_layout.addWidget(self.crawl_input)

        btn_crawl = QPushButton("Crawl & Index Peer")
        btn_crawl.clicked.connect(self.crawl_peer)
        left_layout.addWidget(btn_crawl)

        btn_crawl_page = QPushButton("Crawl All Links on Page")
        left_layout.addWidget(btn_crawl_page)

        # --- CENTER PANE: Tabs (Files & Media | P2P Mail | Contacts & Blocks) ---
        self.center_tabs = QTabWidget()

        self.browser_tab = BrowserTab(self._media_bridge.port, self.external_player)
        self.browser_tab.log_message.connect(self.log)
        self.browser_tab.activate_tab.connect(lambda: self.center_tabs.setCurrentWidget(self.browser_tab))
        btn_crawl_page.clicked.connect(self.browser_tab.crawl_all_on_page)
        self.center_tabs.addTab(self.browser_tab, "Files & Media")

        self.mail_tab = MailTab(username=self.profile.get("username") or default_username())
        self.mail_tab.log_message.connect(self.log)
        self.mail_tab.activate_tab.connect(lambda: self.center_tabs.setCurrentWidget(self.mail_tab))
        self.center_tabs.addTab(self.mail_tab, "P2P Mail")

        self.contacts_tab = ContactsTab()
        self.contacts_tab.log_message.connect(self.log)
        self.center_tabs.addTab(self.contacts_tab, "Contacts & Blocks")

        # Cross-tab signal wiring (zero circular imports)
        self.browser_tab.mail_requested.connect(self.mail_tab.compose_to)
        self.browser_tab.save_contact_requested.connect(self.contacts_tab.open_save_contact_dialog)
        self.browser_tab.block_node_requested.connect(self.contacts_tab.open_block_dialog)

        self.mail_tab.save_contact_requested.connect(self.contacts_tab.open_save_contact_dialog)
        self.mail_tab.block_node_requested.connect(self.contacts_tab.open_block_dialog)

        self.contacts_tab.visit_target.connect(self.browser_tab.handle_agora_url)
        self.contacts_tab.crawl_target.connect(self.browser_tab.crawl_ticket)
        self.contacts_tab.mail_target.connect(self.mail_tab.compose_to)
        self.contacts_tab.directory_changed.connect(self.mail_tab.set_directory)
        self.contacts_tab.directory_changed.connect(self.browser_tab.set_directory)
        self.contacts_tab.directory_changed.connect(lambda _c, _p: self.mail_tab.refresh_mail())

        # --- RIGHT PANE: Profile, Presence, Node Identity & Activity Log ---
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)

        lbl_node = QLabel("NODE IDENTITY")
        lbl_node.setObjectName("sectionHeader")
        right_layout.addWidget(lbl_node)

        profile_row = QHBoxLayout()
        self.avatar_label = QLabel("AG")
        self.avatar_label.setFixedSize(64, 64)
        self.avatar_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.avatar_label.setStyleSheet(
            "background-color:#1a1a1a;border:1px solid #35a854;"
            "color:#35a854;font-weight:bold;font-size:18px;"
        )
        identity_col = QVBoxLayout()
        self.username_label = QLabel(default_username())
        self.username_label.setTextFormat(Qt.TextFormat.PlainText)
        self.username_label.setStyleSheet("font-weight:bold;font-size:15px;color:#35a854;")
        self.mail_addr_label = QLabel("")
        self.mail_addr_label.setTextFormat(Qt.TextFormat.PlainText)
        self.mail_addr_label.setStyleSheet("font-size:12px;color:#e0e0e0;font-family:monospace;")
        self.status_label = QLabel("Connecting to daemon...")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("font-size:11px;color:#999999;")
        identity_col.addWidget(self.username_label)
        identity_col.addWidget(self.mail_addr_label)
        identity_col.addWidget(self.status_label)
        identity_col.addStretch()
        profile_row.addWidget(self.avatar_label)
        profile_row.addLayout(identity_col, 1)
        right_layout.addLayout(profile_row)

        self.bio_label = QLabel()
        self.bio_label.setTextFormat(Qt.TextFormat.PlainText)
        self.bio_label.setWordWrap(True)
        right_layout.addWidget(self.bio_label)

        id_btns = QHBoxLayout()
        btn_copy_mail = QPushButton("Copy Mail")
        btn_copy_mail.clicked.connect(self.copy_mail_address)
        btn_copy_ticket = QPushButton("Copy Ticket")
        btn_copy_ticket.clicked.connect(self.copy_ticket)
        btn_edit_profile = QPushButton("Edit Profile")
        btn_edit_profile.clicked.connect(self.edit_profile)
        id_btns.addWidget(btn_copy_mail)
        id_btns.addWidget(btn_copy_ticket)
        id_btns.addWidget(btn_edit_profile)
        right_layout.addLayout(id_btns)

        lbl_presence = QLabel("PRESENCE")
        lbl_presence.setObjectName("sectionHeader")
        right_layout.addWidget(lbl_presence)

        self.chk_node_online = QCheckBox("Node Sharing: Online")
        self.chk_node_online.toggled.connect(self._on_presence_toggled)
        self.chk_chat_online = QCheckBox("Chat / Comms: Accepting")
        self.chk_chat_online.toggled.connect(self._on_presence_toggled)
        self.presence_hint = QLabel()
        self.presence_hint.setStyleSheet("color:#888888;font-size:11px;")
        right_layout.addWidget(self.chk_node_online)
        right_layout.addWidget(self.chk_chat_online)
        right_layout.addWidget(self.presence_hint)

        lbl_log = QLabel("ACTIVITY LOG")
        lbl_log.setObjectName("sectionHeader")
        right_layout.addWidget(lbl_log)

        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        right_layout.addWidget(self.log_box, 1)

        splitter.addWidget(left_widget)
        splitter.addWidget(self.center_tabs)
        splitter.addWidget(right_widget)
        splitter.setSizes([240, 790, 290])

        self.setCentralWidget(splitter)

    # --- Profile & Presence Sync ---
    def _apply_profile_ui(self):
        username = self.profile.get("username") or default_username()
        bio = self.profile.get("bio", "").strip()
        self.username_label.setText(username)
        self.mail_tab.set_username(username)
        if self.my_mail_address:
            self.mail_addr_label.setText(self.my_mail_address)

        if bio:
            self.bio_label.setText(bio)
            self.bio_label.setStyleSheet("color:#c8c8c8;font-size:12px;")
        else:
            self.bio_label.setText("No bio set yet.")
            self.bio_label.setStyleSheet("color:#777777;font-size:12px;font-style:italic;")

        pm = QPixmap()
        if self._daemon_avatar_bytes:
            pm.loadFromData(self._daemon_avatar_bytes)
        else:
            av = get_avatar_path(self.profile)
            if av:
                pm = QPixmap(str(av))

        if not pm.isNull():
            self.avatar_label.setPixmap(
                pm.scaled(
                    62,
                    62,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        else:
            self.avatar_label.clear()
            self.avatar_label.setText((username[:2] or "AG").upper())

        node_on = bool(self.profile.get("node_online", True))
        chat_on = bool(self.profile.get("chat_online", True))
        self.chk_node_online.blockSignals(True)
        self.chk_chat_online.blockSignals(True)
        self.chk_node_online.setChecked(node_on)
        self.chk_chat_online.setChecked(chat_on)
        self.chk_node_online.blockSignals(False)
        self.chk_chat_online.blockSignals(False)
        self._update_presence_hint()

    def _update_presence_hint(self):
        n_txt = "ON" if self.profile.get("node_online", True) else "OFF"
        c_txt = "ON" if self.profile.get("chat_online", True) else "DND"
        sync = "live on daemon" if self._presence_synced else "local"
        self.presence_hint.setText(f"Sharing: {n_txt}  |  Comms: {c_txt}  ({sync})")

    def _push_local_profile_to_daemon(self):
        payload: dict = {
            "cmd": "set_profile",
            "username": self.profile.get("username") or default_username(),
            "bio": self.profile.get("bio", ""),
        }
        av = get_avatar_path(self.profile)
        if av:
            payload["avatar_b64"] = base64.b64encode(av.read_bytes()).decode("ascii")
            payload["avatar_ext"] = av.suffix.lower()

        def _on_migrated(resp):
            if resp.get("ok"):
                self.my_mail_address = resp.get("mail_address", self.my_mail_address)
                self.mail_tab.set_identity(self.my_endpoint_id, self.my_ticket, self.my_mail_address)
                self._apply_profile_ui()
                self.log(f"[PROFILE] Synced existing local profile to daemon ({self.my_mail_address}).")

        run_daemon_async(self._workers, payload, _on_migrated)
        run_daemon_async(
            self._workers,
            {
                "cmd": "set_presence",
                "node_online": bool(self.profile.get("node_online", True)),
                "chat_online": bool(self.profile.get("chat_online", True)),
            },
            lambda r: self._on_presence_ack(r, silent=True),
        )

    def _on_presence_ack(self, resp: dict, silent: bool = False):
        if resp.get("ok"):
            self._presence_synced = True
            self.profile["node_online"] = bool(resp.get("node_online", True))
            self.profile["chat_online"] = bool(resp.get("chat_online", True))
            save_profile(self.profile)
            self._update_presence_hint()
            if not silent:
                n_state = "ONLINE" if self.profile["node_online"] else "OFFLINE"
                c_state = "ACCEPTING" if self.profile["chat_online"] else "DND"
                self.log(f"[PRESENCE] Live on daemon -> Node={n_state} Chat={c_state}")
        else:
            self.log(f"[ERR] Presence sync failed: {resp.get('error')}")

    def _on_presence_toggled(self):
        self.profile["node_online"] = self.chk_node_online.isChecked()
        self.profile["chat_online"] = self.chk_chat_online.isChecked()
        save_profile(self.profile)
        self._update_presence_hint()
        run_daemon_async(
            self._workers,
            {
                "cmd": "set_presence",
                "node_online": self.profile["node_online"],
                "chat_online": self.profile["chat_online"],
            },
            self._on_presence_ack,
        )

    def edit_profile(self):
        dlg = ProfileDialog(self.profile, get_avatar_path(self.profile), self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        username, bio = dlg.result_fields()
        self.profile["username"] = username
        self.profile["bio"] = bio

        daemon_payload: dict = {"cmd": "set_profile", "username": username, "bio": bio}

        if dlg.avatar_cleared:
            old = get_avatar_path(self.profile)
            if old:
                old.unlink(missing_ok=True)
            self.profile["avatar_file"] = ""
            self._daemon_avatar_bytes = None
            daemon_payload["clear_avatar"] = True
        elif dlg.pending_avatar_bytes and dlg.pending_avatar_ext:
            PROFILE_DIR.mkdir(parents=True, exist_ok=True)
            old = get_avatar_path(self.profile)
            if old:
                old.unlink(missing_ok=True)
            dest_name = f"avatar{dlg.pending_avatar_ext}"
            (PROFILE_DIR / dest_name).write_bytes(dlg.pending_avatar_bytes)
            self.profile["avatar_file"] = dest_name
            self._daemon_avatar_bytes = dlg.pending_avatar_bytes
            daemon_payload["avatar_b64"] = base64.b64encode(dlg.pending_avatar_bytes).decode("ascii")
            daemon_payload["avatar_ext"] = dlg.pending_avatar_ext

        save_profile(self.profile)
        self._apply_profile_ui()

        def _on_saved(resp):
            if resp.get("ok"):
                self.my_mail_address = resp.get("mail_address", self.my_mail_address)
                self.mail_tab.set_identity(self.my_endpoint_id, self.my_ticket, self.my_mail_address)
                self._apply_profile_ui()
                self.log(f"[PROFILE] Saved & published to daemon ({self.my_mail_address}).")
            else:
                self.log(f"[ERR] Daemon profile sync failed: {resp.get('error')}")

        run_daemon_async(self._workers, daemon_payload, _on_saved)

    # --- Daemon Status, Local Tree (with My Sites collapsing) & Actions ---
    def refresh_status(self):
        def _on_status(resp):
            if not resp.get("ok"):
                self.status_label.setText(f"Daemon offline: {resp.get('error')}")
                self.log(f"[ERR] {resp.get('error')}")
                return
            self.my_endpoint_id = resp.get("endpoint_id", "")
            self.my_ticket = resp.get("ticket", "")
            self.my_mail_address = resp.get("mail_address", "")

            self.browser_tab.set_identity(self.my_endpoint_id, self.my_ticket)
            self.mail_tab.set_identity(self.my_endpoint_id, self.my_ticket, self.my_mail_address)
            self.contacts_tab.set_identity(self.my_endpoint_id)

            daemon_is_default = (
                resp.get("username", "citizen") == "citizen"
                and not resp.get("bio")
                and not resp.get("avatar_b64")
            )
            local_has_custom = (
                self.profile.get("username", "citizen") != "citizen"
                or bool(self.profile.get("bio"))
                or bool(get_avatar_path(self.profile))
            )

            if daemon_is_default and local_has_custom:
                self._push_local_profile_to_daemon()
            else:
                self.profile["username"] = resp.get("username") or self.profile["username"]
                self.profile["bio"] = resp.get("bio", "")
                self.profile["node_online"] = bool(resp.get("node_online", True))
                self.profile["chat_online"] = bool(resp.get("chat_online", True))
                if resp.get("avatar_b64"):
                    try:
                        self._daemon_avatar_bytes = base64.b64decode(resp["avatar_b64"])
                    except Exception:
                        self._daemon_avatar_bytes = None
                self._presence_synced = True
                save_profile(self.profile)
                self._apply_profile_ui()

            short_id = f"{self.my_endpoint_id[:10]}...{self.my_endpoint_id[-6:]}"
            self.status_label.setText(
                f"Online (agora-ns) | ID: {short_id} | Files: {resp.get('public_files', 0)}"
            )
            self.log(f"[OK] Connected to /run/agora/daemon.sock ({self.my_mail_address})")

        run_daemon_async(self._workers, {"cmd": "status"}, _on_status)

    def refresh_local_files(self):
        def _on_list(resp):
            if not resp.get("ok"):
                self._raw_local_files = []
                self.local_tree.clear()
                self.browser_tab.set_local_files(set())
                return
            self._raw_local_files = list(resp.get("files", []))
            self._populate_local_tree()

        run_daemon_async(self._workers, {"cmd": "list"}, _on_list)

    def _populate_local_tree(self):
        self.local_tree.clear()
        local_files: set[str] = set()
        show_internals = self.chk_show_site_files.isChecked()

        # Detect subdirectories containing index.html or .agora-site.json as collapsible Sites
        site_roots: dict[str, str] = {}
        if not show_internals:
            for rel_path in self._raw_local_files:
                p = PurePosixPath(rel_path)
                parent_str = p.parent.as_posix()
                if parent_str != "." and p.name in ("index.html", ".agora-site.json"):
                    if parent_str not in site_roots or p.name == "index.html":
                        site_roots[parent_str] = f"{parent_str}/index.html"

        # Keep only outermost site roots (nested subfolders inside a site collapse with it)
        collapsed_roots: dict[str, str] = {}
        for folder in sorted(site_roots, key=lambda s: s.count("/")):
            if not any(folder.startswith(r + "/") for r in collapsed_roots):
                collapsed_roots[folder] = site_roots[folder]

        visible_entries: list[tuple[str, str, bool]] = []  # (display_path, target_path, is_site)
        added_sites: set[str] = set()

        for rel_path in self._raw_local_files:
            name = PurePosixPath(rel_path).name
            if name in HIDDEN_META_FILES:
                continue
            local_files.add(rel_path)

            matched_site = None
            for root_dir in collapsed_roots:
                if rel_path.startswith(root_dir + "/"):
                    matched_site = root_dir
                    break

            if matched_site:
                if matched_site not in added_sites:
                    added_sites.add(matched_site)
                    entry_file = collapsed_roots[matched_site]
                    if entry_file not in self._raw_local_files:
                        entry_file = rel_path
                    visible_entries.append((matched_site, entry_file, True))
            else:
                visible_entries.append((rel_path, rel_path, False))

        visible_entries.sort(key=lambda e: (e[0].count("/") == 0, e[0].lower()))
        folder_nodes: dict[tuple[str, ...], QTreeWidgetItem] = {}

        for disp_path, target_path, is_site in visible_entries:
            parts = disp_path.split("/")
            parent = self.local_tree.invisibleRootItem()

            for i in range(len(parts) - 1):
                key = tuple(parts[: i + 1])
                if key not in folder_nodes:
                    dir_item = QTreeWidgetItem([f"{parts[i]}/"])
                    dir_item.setData(0, Qt.ItemDataRole.UserRole, None)
                    parent.addChild(dir_item)
                    folder_nodes[key] = dir_item
                parent = folder_nodes[key]

            label = f"[SITE] {parts[-1]}" if is_site else parts[-1]
            item = QTreeWidgetItem([label])
            item.setData(0, Qt.ItemDataRole.UserRole, target_path)
            parent.addChild(item)

        self.browser_tab.set_local_files(local_files)

    def reindex_local(self):
        self.log("[...] Reindexing ~/Agora...")

        def _on_reindex(resp):
            if resp.get("ok"):
                self.log(f"[OK] Indexed {resp.get('indexed_files')} local file(s).")
                self.refresh_local_files()
            else:
                self.log(f"[ERR] Reindex failed: {resp.get('error')}")

        run_daemon_async(self._workers, {"cmd": "reindex"}, _on_reindex)

    def open_local_file(self, item: QTreeWidgetItem, _column: int = 0):
        path = item.data(0, Qt.ItemDataRole.UserRole)
        if not path:
            item.setExpanded(not item.isExpanded())
            return
        self.browser_tab.open_local_path(path)

    def crawl_peer(self):
        ticket = self.crawl_input.text().strip()
        if ticket:
            self.crawl_input.clear()
            self.browser_tab.crawl_ticket(ticket)

    def copy_mail_address(self):
        if self.my_mail_address:
            QApplication.clipboard().setText(self.my_mail_address)
            self.log(f"[OK] Mail address copied: {self.my_mail_address}")

    def copy_ticket(self):
        if self.my_ticket:
            QApplication.clipboard().setText(self.my_ticket)
            self.log("[OK] Ticket copied to clipboard.")