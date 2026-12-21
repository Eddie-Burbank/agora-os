import base64
import shutil
import subprocess
from pathlib import Path, PurePosixPath

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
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
from portal.chat_tab import ChatTab
from portal.media_bridge import MediaBridge, detect_external_player
from portal.onboarding import (
    AGORA_ROOT,
    NodeTemplateDialog,
    WelcomeDialog,
    apply_node_template,
    load_node_setup,
    save_node_setup,
    template_display_name,
)
from portal.profile import (
    ProfileDialog,
    default_username,
    get_avatar_path,
    load_profile,
    save_profile,
)

HIDDEN_META_FILES = {".agora-meta.json", ".agora-site.json"}


def _make_dot_icon(color_hex: str = "#3b82f6", size: int = 10) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(color_hex))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(1, 1, size - 2, size - 2)
    painter.end()
    return QIcon(pm)


class AgoraPortal(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Agora Portal")
        self.resize(1340, 790)
        self.my_endpoint_id = ""
        self.my_ticket = ""
        self.my_mail_address = ""
        self._raw_local_files: list[str] = []
        self._raw_peer_files: list[str] = []
        self._tree_peer: dict | None = None
        self._contacts_cache: list[dict] = []
        self._peers_cache: list[dict] = []
        self._daemon_avatar_bytes: bytes | None = None
        self._presence_synced = False
        self._unread_dot_icon = _make_dot_icon("#3b82f6", 10)
        self._welcome_dlg: WelcomeDialog | None = None
        self._workers: list = []
        self.profile = load_profile()
        self.node_setup = load_node_setup()

        self._media_bridge = MediaBridge()
        self._media_bridge.start()
        self.external_player = detect_external_player()

        self._build_menu_bar()
        self._build_ui()
        self._apply_profile_ui()
        self.refresh_status()
        self.refresh_local_files()
        self.mail_tab.refresh_mail()
        self.contacts_tab.refresh_all()

        QTimer.singleShot(450, self._maybe_show_welcome)

    def closeEvent(self, event):
        if self._welcome_dlg is not None:
            self._welcome_dlg.close()
        self._media_bridge.stop()
        self.chat_tab.stop_polling()
        super().closeEvent(event)

    def log(self, msg: str):
        self.log_box.append(msg)

    def _build_menu_bar(self):
        menu = self.menuBar().addMenu("Node")
        act_welcome = menu.addAction("Getting Started...")
        act_welcome.triggered.connect(self.open_getting_started)
        act_tmpl = menu.addAction("Node Templates...")
        act_tmpl.triggered.connect(self.open_node_templates)
        menu.addSeparator()
        act_open_dir = menu.addAction("Open ~/Agora Folder")
        act_open_dir.triggered.connect(self.open_agora_folder)
        act_reindex = menu.addAction("Reindex Local Files")
        act_reindex.triggered.connect(self.reindex_local)
        menu.addSeparator()
        act_quit = menu.addAction("Quit")
        act_quit.triggered.connect(self.close)

    def _build_ui(self):
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # --- LEFT PANE: Local / Peer Folder Trees & Peer Crawler ---
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)

        self.left_tabs = QTabWidget()

        local_tab = QWidget()
        local_layout = QVBoxLayout(local_tab)
        local_layout.setContentsMargins(6, 6, 6, 6)

        self.local_tree = QTreeWidget()
        self.local_tree.setHeaderHidden(True)
        self.local_tree.itemClicked.connect(self.open_local_file)
        local_layout.addWidget(self.local_tree, 1)

        self.chk_show_site_files = QCheckBox("Show site internal files")
        self.chk_show_site_files.setToolTip(
            "When unchecked, folders containing index.html or .agora-site.json collapse into [SITE]"
        )
        self.chk_show_site_files.toggled.connect(self._populate_local_tree)
        local_layout.addWidget(self.chk_show_site_files)

        btn_reindex = QPushButton("Reindex Local Files")
        btn_reindex.clicked.connect(self.reindex_local)
        local_layout.addWidget(btn_reindex)
        self.left_tabs.addTab(local_tab, "Local")

        peer_tab = QWidget()
        peer_layout = QVBoxLayout(peer_tab)
        peer_layout.setContentsMargins(6, 6, 6, 6)

        peer_pick_row = QHBoxLayout()
        self.peer_tree_combo = QComboBox()
        self.peer_tree_combo.setMinimumWidth(120)
        btn_load_peer = QPushButton("Load")
        btn_load_peer.clicked.connect(self.load_selected_peer_tree)
        peer_pick_row.addWidget(self.peer_tree_combo, 1)
        peer_pick_row.addWidget(btn_load_peer)
        peer_layout.addLayout(peer_pick_row)

        self.peer_tree_status = QLabel("Pick a peer and click Load.")
        self.peer_tree_status.setWordWrap(True)
        self.peer_tree_status.setStyleSheet("color:#888888;font-size:11px;")
        peer_layout.addWidget(self.peer_tree_status)

        self.peer_tree = QTreeWidget()
        self.peer_tree.setHeaderHidden(True)
        self.peer_tree.itemClicked.connect(self.open_peer_tree_file)
        peer_layout.addWidget(self.peer_tree, 1)

        self.chk_show_peer_site_files = QCheckBox("Show site internal files")
        self.chk_show_peer_site_files.toggled.connect(self._populate_peer_tree)
        peer_layout.addWidget(self.chk_show_peer_site_files)
        self.left_tabs.addTab(peer_tab, "Peer")

        left_layout.addWidget(self.left_tabs, 1)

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
        self.mail_tab.unread_count_changed.connect(self._update_mail_tab_badge)
        self.center_tabs.addTab(self.mail_tab, "P2P Mail")
        
        self.chat_tab = ChatTab(username=self.profile.get("username") or default_username())
        self.chat_tab.log_message.connect(self.log)
        self.chat_tab.activate_tab.connect(lambda: self.center_tabs.setCurrentWidget(self.chat_tab))
        self.chat_tab.unread_count_changed.connect(self._update_chat_tab_badge)
        self.center_tabs.addTab(self.chat_tab, "Live Chat")
        self.center_tabs.currentChanged.connect(
            lambda _idx: self.chat_tab.set_tab_active(self.center_tabs.currentWidget() is self.chat_tab))

        self.contacts_tab = ContactsTab()
        self.contacts_tab.log_message.connect(self.log)
        self.center_tabs.addTab(self.contacts_tab, "Contacts & Blocks")

        # Cross-tab signal wiring (zero circular imports)
        self.browser_tab.mail_requested.connect(self.mail_tab.compose_to)
        self.browser_tab.save_contact_requested.connect(self.contacts_tab.open_save_contact_dialog)
        self.browser_tab.block_node_requested.connect(self.contacts_tab.open_block_dialog)
        self.browser_tab.browse_peer_requested.connect(self.load_peer_tree_for)

        self.mail_tab.save_contact_requested.connect(self.contacts_tab.open_save_contact_dialog)
        self.mail_tab.block_node_requested.connect(self.contacts_tab.open_block_dialog)

        self.contacts_tab.visit_target.connect(self.browser_tab.handle_agora_url)
        self.contacts_tab.crawl_target.connect(self.browser_tab.crawl_ticket)
        self.contacts_tab.mail_target.connect(self.mail_tab.compose_to)
        self.contacts_tab.directory_changed.connect(self._on_directory_changed)
        
        self.browser_tab.chat_requested.connect(self.chat_tab.join_target)
        self.chat_tab.mail_requested.connect(self.mail_tab.compose_to)
        self.chat_tab.save_contact_requested.connect(self.contacts_tab.open_save_contact_dialog)
        self.chat_tab.block_node_requested.connect(self.contacts_tab.open_block_dialog)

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
        self.template_label = QLabel("")
        self.template_label.setStyleSheet("font-size:11px;color:#35a854;font-family:monospace;")
        self.status_label = QLabel("Connecting to daemon...")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("font-size:11px;color:#999999;")
        identity_col.addWidget(self.username_label)
        identity_col.addWidget(self.mail_addr_label)
        identity_col.addWidget(self.template_label)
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
        splitter.setSizes([250, 800, 290])

        self.setCentralWidget(splitter)
        self._update_template_label()

    # --- Onboarding & Node Templates ---
    def _update_template_label(self):
        t_name = template_display_name(self.node_setup.get("template_id", "universal"))
        self.template_label.setText(f"Template: {t_name}")
        if self._welcome_dlg is not None:
            self._welcome_dlg.update_identity(
                self.profile.get("username") or default_username(),
                self.my_mail_address,
                t_name,
            )

    def _maybe_show_welcome(self):
        if self.node_setup.get("show_welcome_on_startup", True):
            self.open_getting_started()

    def open_getting_started(self):
        if self._welcome_dlg is None:
            dlg = WelcomeDialog(
                show_on_startup=bool(self.node_setup.get("show_welcome_on_startup", True)),
                parent=self,
            )
            dlg.action_requested.connect(self._on_welcome_action)
            dlg.startup_toggled.connect(self._on_welcome_startup_toggled)
            dlg.finished.connect(lambda _r: setattr(self, "_welcome_dlg", None))
            self._welcome_dlg = dlg
        self._update_template_label()
        self._welcome_dlg.show()
        self._welcome_dlg.raise_()
        self._welcome_dlg.activateWindow()

    def _on_welcome_startup_toggled(self, checked: bool):
        self.node_setup["show_welcome_on_startup"] = bool(checked)
        save_node_setup(self.node_setup)

    def _on_welcome_action(self, action: str):
        if action == "edit_profile":
            self.edit_profile()
        elif action == "templates":
            self.open_node_templates()
        elif action == "copy_ticket":
            self.copy_ticket()
        elif action == "add_contact":
            self.center_tabs.setCurrentWidget(self.contacts_tab)
            self.contacts_tab.open_save_contact_dialog({"ticket": ""})
        elif action == "open_folder":
            self.open_agora_folder()
        elif action == "reindex":
            self.reindex_local()

    def open_node_templates(self):
        dlg = NodeTemplateDialog(self.node_setup.get("template_id", "universal"), self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        tid, create_root_index, overwrite = dlg.result_options()
        try:
            created, skipped, (node_on, chat_on) = apply_node_template(
                tid,
                self.profile.get("username") or default_username(),
                self.my_mail_address,
                self.my_ticket,
                create_root_index=create_root_index,
                overwrite=overwrite,
            )
        except Exception as e:
            self.log(f"[ERR] Template apply failed: {e}")
            return

        self.node_setup["template_id"] = tid
        self.node_setup["template_applied"] = True
        save_node_setup(self.node_setup)
        self._update_template_label()

        # Sync presence posture live on daemon
        self.profile["node_online"] = node_on
        self.profile["chat_online"] = chat_on
        self.chk_node_online.blockSignals(True)
        self.chk_chat_online.blockSignals(True)
        self.chk_node_online.setChecked(node_on)
        self.chk_chat_online.setChecked(chat_on)
        self.chk_node_online.blockSignals(False)
        self.chk_chat_online.blockSignals(False)
        save_profile(self.profile)
        self._update_presence_hint()
        run_daemon_async(
            self._workers,
            {"cmd": "set_presence", "node_online": node_on, "chat_online": chat_on},
            self._on_presence_ack,
        )

        t_name = template_display_name(tid)
        self.log(f"[TEMPLATE] Applied '{t_name}' ({len(created)} created, {len(skipped)} kept).")
        if created:
            self.reindex_local()
        else:
            self.refresh_local_files()

    def open_agora_folder(self):
        AGORA_ROOT.mkdir(parents=True, exist_ok=True)
        opener = shutil.which("xdg-open")
        if not opener:
            self.log(f"[INFO] Shared folder path: {AGORA_ROOT} (xdg-open not found)")
            return
        try:
            subprocess.Popen(
                [opener, str(AGORA_ROOT)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            self.log(f"[OK] Opened {AGORA_ROOT}")
        except Exception as e:
            self.log(f"[ERR] Could not open {AGORA_ROOT}: {e}")

    def _update_mail_tab_badge(self, unread: int):
        idx = self.center_tabs.indexOf(self.mail_tab)
        if idx < 0:
            return
        if unread > 0:
            self.center_tabs.setTabIcon(idx, self._unread_dot_icon)
            self.center_tabs.setTabText(idx, f"P2P Mail ({unread})")
        else:
            self.center_tabs.setTabIcon(idx, QIcon())
            self.center_tabs.setTabText(idx, "P2P Mail")
            
    def _update_chat_tab_badge(self, unread: int):
     idx = self.center_tabs.indexOf(self.chat_tab)
     if idx < 0:
         return
     if unread > 0:
         self.center_tabs.setTabIcon(idx, self._unread_dot_icon)
         self.center_tabs.setTabText(idx, f"Live Chat ({unread})")
     else:
         self.center_tabs.setTabIcon(idx, QIcon())
         self.center_tabs.setTabText(idx, "Live Chat")

    def _on_directory_changed(self, contacts: list, peers: list):
        self._contacts_cache = list(contacts)
        self._peers_cache = list(peers)
        self.mail_tab.set_directory(contacts, peers)
        self.browser_tab.set_directory(contacts, peers)
        self.mail_tab.refresh_mail(silent=True)
        self._refresh_peer_tree_combo()
        self.chat_tab.set_directory(contacts, peers)

    def _refresh_peer_tree_combo(self):
        prev = self.peer_tree_combo.currentData()
        prev_ticket = prev.get("ticket") if isinstance(prev, dict) else ""

        self.peer_tree_combo.blockSignals(True)
        self.peer_tree_combo.clear()
        seen: set[str] = {self.my_endpoint_id} if self.my_endpoint_id else set()

        for c in sorted(self._contacts_cache, key=lambda x: x.get("alias", "").lower()):
            eid = c.get("endpoint_id", "")
            ticket = c.get("ticket", "")
            if not ticket or eid in seen:
                continue
            seen.add(eid)
            alias = c.get("alias") or eid[:8]
            self.peer_tree_combo.addItem(f"@{alias}", {"ticket": ticket, "label": alias, "endpoint_id": eid})

        for p in self._peers_cache:
            eid = p.get("endpoint_id", "")
            ticket = p.get("ticket", "")
            if not ticket or eid in seen or p.get("block_scope") == "all":
                continue
            seen.add(eid)
            lbl = p.get("handle") or eid[:10]
            self.peer_tree_combo.addItem(f"~{lbl}", {"ticket": ticket, "label": lbl, "endpoint_id": eid})

        if prev_ticket:
            for i in range(self.peer_tree_combo.count()):
                d = self.peer_tree_combo.itemData(i)
                if isinstance(d, dict) and d.get("ticket") == prev_ticket:
                    self.peer_tree_combo.setCurrentIndex(i)
                    break
        self.peer_tree_combo.blockSignals(False)

    # --- Profile & Presence Sync ---
    def _apply_profile_ui(self):
        username = self.profile.get("username") or default_username()
        bio = self.profile.get("bio", "").strip()
        self.username_label.setText(username)
        self.mail_tab.set_username(username)
        self.chat_tab.set_username(username)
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
        self._update_template_label()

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

    # --- Daemon Status, Shared Tree Builder (Local + Peer) & Actions ---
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
            self.chat_tab.set_identity(self.my_endpoint_id, self.my_ticket)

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

    def _populate_file_tree(
        self,
        tree: QTreeWidget,
        raw_files: list[str],
        show_internals: bool,
    ) -> set[str]:
        tree.clear()
        found_files: set[str] = set()

        site_roots: dict[str, str] = {}
        if not show_internals:
            for rel_path in raw_files:
                p = PurePosixPath(rel_path)
                parent_str = p.parent.as_posix()
                if parent_str != "." and p.name in ("index.html", ".agora-site.json"):
                    if parent_str not in site_roots or p.name == "index.html":
                        site_roots[parent_str] = f"{parent_str}/index.html"

        collapsed_roots: dict[str, str] = {}
        for folder in sorted(site_roots, key=lambda s: s.count("/")):
            if not any(folder.startswith(r + "/") for r in collapsed_roots):
                collapsed_roots[folder] = site_roots[folder]

        visible_entries: list[tuple[str, str, bool]] = []
        added_sites: set[str] = set()

        for rel_path in raw_files:
            name = PurePosixPath(rel_path).name
            if name in HIDDEN_META_FILES:
                continue
            found_files.add(rel_path)

            matched_site = None
            for root_dir in collapsed_roots:
                if rel_path.startswith(root_dir + "/"):
                    matched_site = root_dir
                    break

            if matched_site:
                if matched_site not in added_sites:
                    added_sites.add(matched_site)
                    entry_file = collapsed_roots[matched_site]
                    if entry_file not in raw_files:
                        entry_file = rel_path
                    visible_entries.append((matched_site, entry_file, True))
            else:
                visible_entries.append((rel_path, rel_path, False))

        visible_entries.sort(key=lambda e: (e[0].count("/") == 0, e[0].lower()))
        folder_nodes: dict[tuple[str, ...], QTreeWidgetItem] = {}

        for disp_path, target_path, is_site in visible_entries:
            parts = disp_path.split("/")
            parent = tree.invisibleRootItem()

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

        return found_files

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
        found = self._populate_file_tree(
            self.local_tree,
            self._raw_local_files,
            self.chk_show_site_files.isChecked(),
        )
        self.browser_tab.set_local_files(found)

    def load_selected_peer_tree(self):
        data = self.peer_tree_combo.currentData()
        if not isinstance(data, dict) or not data.get("ticket"):
            self.peer_tree_status.setText("No peer selected (save a contact or crawl a peer first).")
            return
        self.load_peer_tree_for(data["ticket"], data.get("label") or data["ticket"][:10])

    def load_peer_tree_for(self, ticket: str, label: str):
        self.left_tabs.setCurrentIndex(1)
        self._tree_peer = {"ticket": ticket, "label": label}
        self.peer_tree.clear()
        self.peer_tree_status.setText(f"Loading files from {label} over QUIC...")

        found_idx = -1
        for i in range(self.peer_tree_combo.count()):
            d = self.peer_tree_combo.itemData(i)
            if isinstance(d, dict) and d.get("ticket") == ticket:
                found_idx = i
                break
        if found_idx < 0:
            self.peer_tree_combo.blockSignals(True)
            self.peer_tree_combo.addItem(f"~{label[:16]}", {"ticket": ticket, "label": label})
            self.peer_tree_combo.setCurrentIndex(self.peer_tree_combo.count() - 1)
            self.peer_tree_combo.blockSignals(False)
        else:
            self.peer_tree_combo.setCurrentIndex(found_idx)

        def _on_list(resp):
            if not resp.get("ok"):
                self._raw_peer_files = []
                self.peer_tree.clear()
                err = resp.get("error", "Unknown error")
                self.peer_tree_status.setText(f"Failed: {err}")
                self.log(f"[ERR] Peer file tree ({label}) failed: {err}")
                return
            self._raw_peer_files = list(resp.get("files", []))
            self._populate_peer_tree()
            visible = sum(
                1 for p in self._raw_peer_files if PurePosixPath(p).name not in HIDDEN_META_FILES
            )
            self.peer_tree_status.setText(f"{label} — {visible} public file(s)")
            self.log(f"[TREE] Loaded {visible} file(s) from {label}")

        run_daemon_async(self._workers, {"cmd": "peer_list", "ticket": ticket}, _on_list)

    def _populate_peer_tree(self):
        self._populate_file_tree(
            self.peer_tree,
            self._raw_peer_files,
            self.chk_show_peer_site_files.isChecked(),
        )

    def open_peer_tree_file(self, item: QTreeWidgetItem, _column: int = 0):
        path = item.data(0, Qt.ItemDataRole.UserRole)
        if not path:
            item.setExpanded(not item.isExpanded())
            return
        if self._tree_peer and self._tree_peer.get("ticket"):
            self.browser_tab.open_peer_path(
                self._tree_peer["ticket"],
                path,
                display_target=self._tree_peer.get("label"),
            )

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