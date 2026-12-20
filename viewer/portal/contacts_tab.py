from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from portal.ipc import fmt_ts, run_daemon_async


class ContactDialog(QDialog):
    """Add or edit a petname contact, with live QUIC peer_profile lookup."""

    def __init__(self, initial: dict | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Save Contact (Petname)")
        self.setMinimumWidth(460)
        self._workers: list = []
        data = initial or {}

        root = QVBoxLayout(self)

        ticket_row = QHBoxLayout()
        self.ticket_edit = QLineEdit(str(data.get("ticket") or ""))
        self.ticket_edit.setPlaceholderText("Paste EndpointTicket (optional if already known)...")
        self.btn_fetch = QPushButton("Fetch Profile")
        self.btn_fetch.clicked.connect(self._fetch_profile)
        ticket_row.addWidget(self.ticket_edit, 1)
        ticket_row.addWidget(self.btn_fetch)

        form = QFormLayout()
        form.addRow("Ticket:", ticket_row)

        self.alias_edit = QLineEdit(str(data.get("alias") or data.get("handle") or ""))
        self.alias_edit.setMaxLength(32)
        self.alias_edit.setPlaceholderText("Local petname (e.g. billy, camelot-shop)")
        form.addRow("Alias (Petname):", self.alias_edit)

        self.eid_edit = QLineEdit(str(data.get("endpoint_id") or ""))
        self.eid_edit.setPlaceholderText("64-char Ed25519 Endpoint ID")
        form.addRow("Endpoint ID:", self.eid_edit)

        self.handle_edit = QLineEdit(str(data.get("handle") or ""))
        self.handle_edit.setMaxLength(32)
        self.handle_edit.setPlaceholderText("Node's self-reported username")
        form.addRow("Remote Handle:", self.handle_edit)

        self.bio_edit = QLineEdit(str(data.get("bio") or ""))
        self.bio_edit.setMaxLength(280)
        self.bio_edit.setPlaceholderText("Peer bio / description")
        form.addRow("Bio:", self.bio_edit)

        self.notes_edit = QLineEdit(str(data.get("notes") or ""))
        self.notes_edit.setMaxLength(500)
        self.notes_edit.setPlaceholderText("Personal notes (never shared)")
        form.addRow("Private Notes:", self.notes_edit)
        root.addLayout(form)

        self.status_lbl = QLabel("")
        self.status_lbl.setStyleSheet("color:#888888;font-size:11px;")
        root.addWidget(self.status_lbl)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _fetch_profile(self):
        ticket = self.ticket_edit.text().strip()
        if not ticket:
            self.status_lbl.setText("Paste a peer EndpointTicket first.")
            return
        self.btn_fetch.setEnabled(False)
        self.status_lbl.setText("Querying peer profile over QUIC...")

        def _on_profile(resp):
            self.btn_fetch.setEnabled(True)
            if not resp.get("ok"):
                self.status_lbl.setText(f"Lookup failed: {resp.get('error')}")
                return
            eid = str(resp.get("endpoint_id") or "")
            uname = str(resp.get("username") or "")
            bio = str(resp.get("bio") or "")
            if eid:
                self.eid_edit.setText(eid)
            if uname:
                self.handle_edit.setText(uname)
                if not self.alias_edit.text().strip():
                    self.alias_edit.setText(uname)
            if bio:
                self.bio_edit.setText(bio)
            self.status_lbl.setText(f"Fetched profile for {uname or eid[:12]}.")

        run_daemon_async(self._workers, {"cmd": "peer_profile", "ticket": ticket}, _on_profile)

    def _validate_and_accept(self):
        if not self.eid_edit.text().strip():
            self.status_lbl.setText("Endpoint ID is required (click Fetch Profile if you only have a ticket).")
            return
        if not self.alias_edit.text().strip():
            self.status_lbl.setText("Please enter a local alias / petname.")
            return
        self.accept()

    def payload(self) -> dict:
        return {
            "cmd": "contact_save",
            "endpoint_id": self.eid_edit.text().strip(),
            "alias": self.alias_edit.text().strip(),
            "ticket": self.ticket_edit.text().strip(),
            "handle": self.handle_edit.text().strip(),
            "bio": self.bio_edit.text().strip(),
            "notes": self.notes_edit.text().strip(),
        }


class BlockDialog(QDialog):
    """Block a node completely ('all') or block incoming mail/chat only ('comms')."""

    def __init__(self, endpoint_id: str = "", label: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Block Node")
        self.setMinimumWidth(420)

        root = QVBoxLayout(self)
        if label:
            info = QLabel(f"Target: {label}")
            info.setStyleSheet("color:#35a854;font-weight:bold;")
            root.addWidget(info)

        form = QFormLayout()
        self.eid_edit = QLineEdit(endpoint_id)
        self.eid_edit.setPlaceholderText("64-char Ed25519 Endpoint ID")
        form.addRow("Endpoint ID:", self.eid_edit)

        self.scope_combo = QComboBox()
        self.scope_combo.addItem("Full Node Block (files, crawls, search & comms)", "all")
        self.scope_combo.addItem("Comms Only (block mail & chat, allow files)", "comms")
        form.addRow("Block Scope:", self.scope_combo)

        self.reason_edit = QLineEdit()
        self.reason_edit.setMaxLength(200)
        self.reason_edit.setPlaceholderText("Optional local note (e.g. spam, unwanted)")
        form.addRow("Reason:", self.reason_edit)
        root.addLayout(form)

        self.chk_purge = QCheckBox("Purge already-indexed files from this node (Full Block)")
        self.chk_purge.setChecked(True)
        root.addWidget(self.chk_purge)

        self.err_lbl = QLabel("")
        self.err_lbl.setStyleSheet("color:#d9534f;font-size:11px;")
        root.addWidget(self.err_lbl)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _validate_and_accept(self):
        if not self.eid_edit.text().strip():
            self.err_lbl.setText("Endpoint ID is required.")
            return
        self.accept()

    def payload(self) -> dict:
        return {
            "cmd": "block_set",
            "endpoint_id": self.eid_edit.text().strip(),
            "scope": self.scope_combo.currentData(),
            "reason": self.reason_edit.text().strip(),
            "purge_index": self.chk_purge.isChecked(),
        }


class ContactsTab(QWidget):
    """Tier B directory: Petname Contacts, Known Indexed Peers, and Node Blocklist."""
    log_message = pyqtSignal(str)
    visit_target = pyqtSignal(str)
    crawl_target = pyqtSignal(str)
    mail_target = pyqtSignal(str, str)
    directory_changed = pyqtSignal(list, list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.my_endpoint_id = ""
        self._workers: list = []
        self._contacts: list[dict] = []
        self._peers: list[dict] = []
        self._blocked: list[dict] = []

        self._build_ui()

    def set_identity(self, endpoint_id: str):
        self.my_endpoint_id = endpoint_id

    def _build_ui(self):
        layout = QVBoxLayout(self)

        top_bar = QHBoxLayout()
        lbl = QLabel("CONTACTS (PETNAMES), KNOWN PEERS & BLOCKLIST")
        lbl.setObjectName("sectionHeader")
        btn_refresh = QPushButton("Refresh All")
        btn_refresh.clicked.connect(self.refresh_all)
        top_bar.addWidget(lbl)
        top_bar.addStretch()
        top_bar.addWidget(btn_refresh)
        layout.addLayout(top_bar)

        self.subtabs = QTabWidget()

        # --- Sub-tab 1: Saved Contacts ---
        c_tab = QWidget()
        c_layout = QVBoxLayout(c_tab)
        c_actions = QHBoxLayout()
        btn_add = QPushButton("Add Contact")
        btn_add.clicked.connect(lambda: self.open_save_contact_dialog())
        self.btn_c_visit = QPushButton("Visit")
        self.btn_c_visit.clicked.connect(self._visit_selected_contact)
        self.btn_c_mail = QPushButton("Mail")
        self.btn_c_mail.clicked.connect(self._mail_selected_contact)
        self.btn_c_crawl = QPushButton("Crawl")
        self.btn_c_crawl.clicked.connect(self._crawl_selected_contact)
        self.btn_c_edit = QPushButton("Edit")
        self.btn_c_edit.clicked.connect(self._edit_selected_contact)
        self.btn_c_block = QPushButton("Block")
        self.btn_c_block.clicked.connect(self._block_selected_contact)
        self.btn_c_del = QPushButton("Delete")
        self.btn_c_del.clicked.connect(self._delete_selected_contact)
        for b in (btn_add, self.btn_c_visit, self.btn_c_mail, self.btn_c_crawl, self.btn_c_edit, self.btn_c_block, self.btn_c_del):
            c_actions.addWidget(b)
        c_actions.addStretch()
        c_layout.addLayout(c_actions)

        self.contacts_tree = QTreeWidget()
        self.contacts_tree.setColumnCount(5)
        self.contacts_tree.setHeaderLabels(["Alias", "Mail Address", "Remote Handle", "Endpoint ID", "Bio / Notes"])
        self.contacts_tree.setRootIsDecorated(False)
        self.contacts_tree.setSortingEnabled(True)
        self.contacts_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.contacts_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.contacts_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.contacts_tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.contacts_tree.header().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.contacts_tree.itemDoubleClicked.connect(lambda _i, _c: self._visit_selected_contact())
        c_layout.addWidget(self.contacts_tree, 1)
        self.subtabs.addTab(c_tab, "Contacts")

        # --- Sub-tab 2: Known Peers ---
        p_tab = QWidget()
        p_layout = QVBoxLayout(p_tab)
        p_actions = QHBoxLayout()
        btn_p_save = QPushButton("Save as Contact")
        btn_p_save.clicked.connect(self._save_selected_peer)
        btn_p_visit = QPushButton("Visit")
        btn_p_visit.clicked.connect(self._visit_selected_peer)
        btn_p_mail = QPushButton("Mail")
        btn_p_mail.clicked.connect(self._mail_selected_peer)
        btn_p_crawl = QPushButton("Re-Crawl")
        btn_p_crawl.clicked.connect(self._crawl_selected_peer)
        btn_p_block = QPushButton("Block")
        btn_p_block.clicked.connect(self._block_selected_peer)
        for b in (btn_p_save, btn_p_visit, btn_p_mail, btn_p_crawl, btn_p_block):
            p_actions.addWidget(b)
        p_actions.addStretch()
        p_layout.addLayout(p_actions)

        self.peers_tree = QTreeWidget()
        self.peers_tree.setColumnCount(5)
        self.peers_tree.setHeaderLabels(["Alias", "Handle", "Endpoint ID", "Last Seen", "Status"])
        self.peers_tree.setRootIsDecorated(False)
        self.peers_tree.setSortingEnabled(True)
        self.peers_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.peers_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.peers_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.peers_tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.peers_tree.header().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        p_layout.addWidget(self.peers_tree, 1)
        self.subtabs.addTab(p_tab, "Known Peers")

        # --- Sub-tab 3: Blocked Nodes ---
        b_tab = QWidget()
        b_layout = QVBoxLayout(b_tab)
        b_actions = QHBoxLayout()
        btn_b_add = QPushButton("Block Node ID")
        btn_b_add.clicked.connect(lambda: self.open_block_dialog())
        btn_b_unblock = QPushButton("Unblock Selected")
        btn_b_unblock.clicked.connect(self._unblock_selected)
        b_actions.addWidget(btn_b_add)
        b_actions.addWidget(btn_b_unblock)
        b_actions.addStretch()
        b_layout.addLayout(b_actions)

        self.blocked_tree = QTreeWidget()
        self.blocked_tree.setColumnCount(5)
        self.blocked_tree.setHeaderLabels(["Scope", "Node", "Endpoint ID", "Reason", "Blocked At"])
        self.blocked_tree.setRootIsDecorated(False)
        self.blocked_tree.setSortingEnabled(True)
        self.blocked_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.blocked_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.blocked_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.blocked_tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.blocked_tree.header().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        b_layout.addWidget(self.blocked_tree, 1)
        self.subtabs.addTab(b_tab, "Blocked")

        layout.addWidget(self.subtabs, 1)

    # --- Refreshing ---
    def refresh_all(self):
        def _on_contacts(resp):
            if not resp.get("ok"):
                self.log_message.emit(f"[ERR] Contacts load failed: {resp.get('error')}")
                return
            self._contacts = resp.get("contacts", [])
            self._populate_contacts()
            self.directory_changed.emit(self._contacts, self._peers)

        def _on_peers(resp):
            if not resp.get("ok"):
                self.log_message.emit(f"[ERR] Peers load failed: {resp.get('error')}")
                return
            self._peers = resp.get("peers", [])
            self._populate_peers()
            self.directory_changed.emit(self._contacts, self._peers)

        def _on_blocked(resp):
            if not resp.get("ok"):
                self.log_message.emit(f"[ERR] Blocklist load failed: {resp.get('error')}")
                return
            self._blocked = resp.get("blocked", [])
            self._populate_blocked()

        run_daemon_async(self._workers, {"cmd": "contacts_list"}, _on_contacts)
        run_daemon_async(self._workers, {"cmd": "peers_list"}, _on_peers)
        run_daemon_async(self._workers, {"cmd": "block_list"}, _on_blocked)

    def _populate_contacts(self):
        self.contacts_tree.setSortingEnabled(False)
        self.contacts_tree.clear()
        self.subtabs.setTabText(0, f"Contacts ({len(self._contacts)})")
        for c in self._contacts:
            eid = c.get("endpoint_id", "")
            alias = c.get("alias", "")
            handle = c.get("handle", "")
            mail_addr = f"{alias}@{eid[:8]}" if alias and eid else eid[:8]
            desc = " — ".join(x for x in (c.get("bio", ""), c.get("notes", "")) if x)
            item = QTreeWidgetItem([alias, mail_addr, handle, f"{eid[:14]}...", desc])
            item.setData(0, Qt.ItemDataRole.UserRole, c)
            self.contacts_tree.addTopLevelItem(item)
        self.contacts_tree.setSortingEnabled(True)

    def _populate_peers(self):
        self.peers_tree.setSortingEnabled(False)
        self.peers_tree.clear()
        remote_peers = [p for p in self._peers if p.get("endpoint_id") != self.my_endpoint_id]
        self.subtabs.setTabText(1, f"Known Peers ({len(remote_peers)})")
        for p in remote_peers:
            eid = p.get("endpoint_id", "")
            alias = p.get("alias", "") or "-"
            handle = p.get("handle", "") or "-"
            scope = p.get("block_scope", "")
            status = f"BLOCKED ({scope.upper()})" if scope else "OK"
            item = QTreeWidgetItem([alias, handle, f"{eid[:18]}...", fmt_ts(p.get("last_seen", 0)), status])
            item.setData(0, Qt.ItemDataRole.UserRole, p)
            self.peers_tree.addTopLevelItem(item)
        self.peers_tree.setSortingEnabled(True)

    def _populate_blocked(self):
        self.blocked_tree.setSortingEnabled(False)
        self.blocked_tree.clear()
        self.subtabs.setTabText(2, f"Blocked ({len(self._blocked)})")
        for b in self._blocked:
            eid = b.get("endpoint_id", "")
            scope = str(b.get("scope", "all")).upper()
            label = b.get("alias") or (f"~{b['handle']}" if b.get("handle") else "-")
            item = QTreeWidgetItem([scope, label, f"{eid[:18]}...", b.get("reason", ""), fmt_ts(b.get("created_at", 0))])
            item.setData(0, Qt.ItemDataRole.UserRole, b)
            self.blocked_tree.addTopLevelItem(item)
        self.blocked_tree.setSortingEnabled(True)

    # --- Public Dialog Triggers (used by MailTab & BrowserTab too) ---
    def open_save_contact_dialog(self, initial: dict | None = None):
        dlg = ContactDialog(initial, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        payload = dlg.payload()

        def _on_saved(resp):
            if resp.get("ok"):
                c = resp.get("contact", {})
                self.log_message.emit(f"[CONTACT] Saved petname '{c.get('alias')}' ({c.get('endpoint_id', '')[:10]}...).")
                self.refresh_all()
            else:
                self.log_message.emit(f"[ERR] Save contact failed: {resp.get('error')}")

        run_daemon_async(self._workers, payload, _on_saved)

    def open_block_dialog(self, endpoint_id: str = "", label: str = ""):
        if endpoint_id and endpoint_id == self.my_endpoint_id:
            self.log_message.emit("[ERR] Refusing to block your own node.")
            return
        dlg = BlockDialog(endpoint_id, label, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        payload = dlg.payload()

        def _on_blocked(resp):
            if resp.get("ok"):
                b = resp.get("blocked", {})
                self.log_message.emit(
                    f"[BLOCK] Node {b.get('endpoint_id', '')[:12]}... blocked ({b.get('scope', 'all').upper()})."
                )
                self.refresh_all()
            else:
                self.log_message.emit(f"[ERR] Block failed: {resp.get('error')}")

        run_daemon_async(self._workers, payload, _on_blocked)

    # --- Selection Helpers & Actions ---
    def _selected_data(self, tree: QTreeWidget) -> dict | None:
        item = tree.currentItem()
        if not item:
            return None
        data = item.data(0, Qt.ItemDataRole.UserRole)
        return data if isinstance(data, dict) else None

    def _visit_selected_contact(self):
        c = self._selected_data(self.contacts_tree)
        if not c:
            return
        target = c.get("ticket") or c.get("alias")
        if target:
            self.visit_target.emit(f"agora://visit/{target}/index.html")

    def _mail_selected_contact(self):
        c = self._selected_data(self.contacts_tree)
        if c and c.get("alias"):
            self.mail_target.emit(c["alias"], "main")

    def _crawl_selected_contact(self):
        c = self._selected_data(self.contacts_tree)
        if c and (c.get("ticket") or c.get("alias")):
            self.crawl_target.emit(c.get("ticket") or c["alias"])

    def _edit_selected_contact(self):
        c = self._selected_data(self.contacts_tree)
        if c:
            self.open_save_contact_dialog(c)

    def _block_selected_contact(self):
        c = self._selected_data(self.contacts_tree)
        if c:
            self.open_block_dialog(c.get("endpoint_id", ""), c.get("alias", ""))

    def _delete_selected_contact(self):
        c = self._selected_data(self.contacts_tree)
        if not c:
            return
        eid = c.get("endpoint_id", "")
        alias = c.get("alias", "")

        def _on_del(resp):
            if resp.get("ok"):
                self.log_message.emit(f"[CONTACT] Deleted '{alias}'.")
                self.refresh_all()
            else:
                self.log_message.emit(f"[ERR] Delete failed: {resp.get('error')}")

        run_daemon_async(self._workers, {"cmd": "contact_delete", "endpoint_id": eid}, _on_del)

    def _save_selected_peer(self):
        p = self._selected_data(self.peers_tree)
        if p:
            self.open_save_contact_dialog({
                "endpoint_id": p.get("endpoint_id", ""),
                "ticket": p.get("ticket", ""),
                "alias": p.get("alias") or p.get("handle") or "",
                "handle": p.get("handle", ""),
            })

    def _visit_selected_peer(self):
        p = self._selected_data(self.peers_tree)
        if p and p.get("ticket"):
            self.visit_target.emit(f"agora://visit/{p['ticket']}/index.html")

    def _mail_selected_peer(self):
        p = self._selected_data(self.peers_tree)
        if p:
            target = p.get("alias") or (f"{p['handle']}@{p['endpoint_id'][:8]}" if p.get("handle") else p.get("ticket", ""))
            if target:
                self.mail_target.emit(target, "main")

    def _crawl_selected_peer(self):
        p = self._selected_data(self.peers_tree)
        if p and p.get("ticket"):
            self.crawl_target.emit(p["ticket"])

    def _block_selected_peer(self):
        p = self._selected_data(self.peers_tree)
        if p:
            lbl = p.get("alias") or p.get("handle") or p.get("endpoint_id", "")[:12]
            self.open_block_dialog(p.get("endpoint_id", ""), lbl)

    def _unblock_selected(self):
        b = self._selected_data(self.blocked_tree)
        if not b:
            return
        eid = b.get("endpoint_id", "")

        def _on_unblock(resp):
            if resp.get("ok"):
                self.log_message.emit(f"[BLOCK] Unblocked {eid[:12]}...")
                self.refresh_all()
            else:
                self.log_message.emit(f"[ERR] Unblock failed: {resp.get('error')}")

        run_daemon_async(self._workers, {"cmd": "block_remove", "endpoint_id": eid}, _on_unblock)