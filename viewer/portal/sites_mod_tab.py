import json

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QBrush, QColor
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
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from portal.ipc import fmt_ts, run_daemon_async


def _summarize_record(data: dict) -> str:
    if not isinstance(data, dict):
        return ""
    has_img = False
    parts: list[str] = []
    for key in ("title", "name", "product_name", "body", "description", "delivery", "note"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            parts.append(" ".join(val.strip().split()))
            if len(parts) >= 2:
                break
    for val in data.values():
        if isinstance(val, str) and val.startswith("data:image/"):
            has_img = True
            break
    if not parts:
        for k, val in data.items():
            if isinstance(val, str) and val.strip() and not val.startswith("data:image/"):
                parts.append(f"{k}: {' '.join(val.strip().split())}")
                break
    text = " — ".join(parts)[:110]
    if has_img:
        text = f"[IMG] {text}" if text else "[IMG]"
    return text or "(empty)"


def _sanitize_data_for_display(data: dict) -> dict:
    cleaned = {}
    for k, v in (data or {}).items():
        if isinstance(v, str) and v.startswith("data:image/"):
            approx_kb = max(1, int(len(v) * 0.75 / 1024))
            cleaned[k] = f"[embedded image: ~{approx_kb} KB]"
        elif isinstance(v, str) and len(v) > 2000:
            cleaned[k] = v[:2000] + f"... [+{len(v) - 2000} chars]"
        else:
            cleaned[k] = v
    return cleaned


class BlockAuthorDialog(QDialog):
    """Block a node locally and optionally hide or purge their posts on the selected site."""

    def __init__(self, endpoint_id: str, label: str, site_id: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Block Author & Clean Up Site")
        self.setMinimumWidth(460)
        self._endpoint_id = endpoint_id
        self._site_id = site_id

        root = QVBoxLayout(self)
        hdr = QLabel(f"Target: {label or endpoint_id[:14]}")
        hdr.setTextFormat(Qt.TextFormat.PlainText)
        hdr.setStyleSheet("color:#f2a6a6;font-weight:bold;")
        root.addWidget(hdr)

        form = QFormLayout()
        eid_lbl = QLineEdit(endpoint_id)
        eid_lbl.setReadOnly(True)
        form.addRow("Endpoint ID:", eid_lbl)

        self.scope_combo = QComboBox()
        self.scope_combo.addItem("Comms Only (block posts, orders, mail & chat)", "comms")
        self.scope_combo.addItem("Full Node Block (also drop files, crawls & search)", "all")
        form.addRow("Node Block Scope:", self.scope_combo)

        self.site_action_combo = QComboBox()
        self.site_action_combo.addItem("Hide all posts on this site (reversible)", "hide_author")
        self.site_action_combo.addItem("Purge all posts & replies on this site (permanent)", "purge_author")
        self.site_action_combo.addItem("Blocklist only (keep existing records)", "none")
        form.addRow(f"On '{site_id}':", self.site_action_combo)

        self.reason_edit = QLineEdit()
        self.reason_edit.setMaxLength(200)
        self.reason_edit.setPlaceholderText("Mod note / reason (stored locally only)")
        form.addRow("Reason:", self.reason_edit)
        root.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def payload(self) -> dict:
        return {
            "cmd": "site_block_author",
            "site": self._site_id,
            "endpoint_id": self._endpoint_id,
            "scope": self.scope_combo.currentData(),
            "reason": self.reason_edit.text().strip(),
            "site_action": self.site_action_combo.currentData(),
        }


class SitesModTab(QWidget):
    """Portal-level moderation console across all local [SITE] apps."""

    log_message = pyqtSignal(str)
    attention_count_changed = pyqtSignal(int)
    open_site_requested = pyqtSignal(str)
    blocklist_changed = pyqtSignal()
    open_blocklist_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._workers: list = []
        self._sites: list[dict] = []
        self._selected_site_id = ""
        self._site_info: dict | None = None
        self._records: list[dict] = []
        self._flags: list[dict] = []
        self._policy_col_widgets: dict[str, dict] = {}
        self._attention_total = 0

        self._build_ui()

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(60000)
        self._poll_timer.timeout.connect(lambda: self.refresh_sites(silent=True))
        self._poll_timer.start()

    def stop_polling(self):
        self._poll_timer.stop()

    def _build_ui(self):
        root = QVBoxLayout(self)

        # Header & Global Summary
        top = QHBoxLayout()
        hdr = QLabel("LOCAL SITE MODERATION OVERVIEW")
        hdr.setObjectName("sectionHeader")
        self.summary_label = QLabel("Loading local sites...")
        self.summary_label.setStyleSheet("color:#b0b0b0;font-family:monospace;font-size:11px;")
        btn_blocklist = QPushButton("Open Blocklist")
        btn_blocklist.clicked.connect(self.open_blocklist_requested.emit)
        btn_refresh = QPushButton("Refresh All")
        btn_refresh.clicked.connect(lambda: self.refresh_sites(silent=False, reload_selected=True))
        top.addWidget(hdr)
        top.addSpacing(10)
        top.addWidget(self.summary_label, 1)
        top.addWidget(btn_blocklist)
        top.addWidget(btn_refresh)
        root.addLayout(top)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # --- LEFT: Local Sites Table ---
        left = QWidget()
        l_layout = QVBoxLayout(left)
        l_layout.setContentsMargins(0, 0, 4, 0)

        self.sites_tree = QTreeWidget()
        self.sites_tree.setColumnCount(4)
        self.sites_tree.setHeaderLabels(["Site", "Pend", "Flags", "Hid"])
        self.sites_tree.setRootIsDecorated(False)
        self.sites_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3):
            self.sites_tree.header().setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.sites_tree.currentItemChanged.connect(self._on_site_selected)
        l_layout.addWidget(self.sites_tree, 1)

        s_btns = QHBoxLayout()
        self.btn_open_site = QPushButton("Open Site")
        self.btn_open_site.setEnabled(False)
        self.btn_open_site.clicked.connect(self._open_selected_site)
        self.btn_lockdown = QPushButton("Lock Down Site")
        self.btn_lockdown.setEnabled(False)
        self.btn_lockdown.setStyleSheet(
            "QPushButton { border:1px solid #8b2c2c; color:#f2a6a6; }"
            "QPushButton:hover { background:#5a1d1d; color:#fff; }"
            "QPushButton:disabled { border-color:#333; color:#666; }"
        )
        self.btn_lockdown.clicked.connect(self._lockdown_selected_site)
        s_btns.addWidget(self.btn_open_site)
        s_btns.addWidget(self.btn_lockdown)
        l_layout.addLayout(s_btns)

        # --- RIGHT: Selected Site Details ---
        right = QWidget()
        r_layout = QVBoxLayout(right)
        r_layout.setContentsMargins(4, 0, 0, 0)

        self.site_header_lbl = QLabel("Select a local [SITE] on the left to inspect queues, flags, and policy.")
        self.site_header_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.site_header_lbl.setWordWrap(True)
        self.site_header_lbl.setStyleSheet(
            "background:#181818;border:1px solid #2e2e2e;padding:7px;font-family:monospace;font-size:11px;color:#35a854;"
        )
        r_layout.addWidget(self.site_header_lbl)

        self.detail_tabs = QTabWidget()

        # Sub-tab 1: Records Inspector
        rec_tab = QWidget()
        rec_layout = QVBoxLayout(rec_tab)
        rec_filters = QHBoxLayout()
        rec_filters.addWidget(QLabel("Collection:"))
        self.col_combo = QComboBox()
        self.col_combo.setMinimumWidth(130)
        self.col_combo.currentIndexChanged.connect(lambda _i: self.reload_records())
        rec_filters.addWidget(self.col_combo)

        rec_filters.addWidget(QLabel("Status:"))
        self.status_combo = QComboBox()
        self.status_combo.addItem("Active (Approved + Pending)", "")
        self.status_combo.addItem("Pending Queue", "pending")
        self.status_combo.addItem("Flagged Only", "flagged")
        self.status_combo.addItem("Hidden", "hidden")
        self.status_combo.addItem("All (incl. Hidden)", "all")
        self.status_combo.currentIndexChanged.connect(lambda _i: self.reload_records())
        rec_filters.addWidget(self.status_combo)

        btn_rec_reload = QPushButton("Reload")
        btn_rec_reload.clicked.connect(self.reload_records)
        rec_filters.addWidget(btn_rec_reload)
        rec_filters.addStretch()
        rec_layout.addLayout(rec_filters)

        rec_split = QSplitter(Qt.Orientation.Vertical)
        self.records_tree = QTreeWidget()
        self.records_tree.setColumnCount(5)
        self.records_tree.setHeaderLabels(["Status", "Author", "Flags", "Preview", "Created"])
        self.records_tree.setRootIsDecorated(False)
        self.records_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.records_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.records_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.records_tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.records_tree.header().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.records_tree.currentItemChanged.connect(self._on_record_selected)
        rec_split.addWidget(self.records_tree)

        self.record_preview = QTextEdit()
        self.record_preview.setReadOnly(True)
        self.record_preview.setMaximumHeight(165)
        self.record_preview.setStyleSheet("font-family:monospace;font-size:11px;")
        self.record_preview.setPlaceholderText("Select a record to inspect plain-text fields and metadata...")
        rec_split.addWidget(self.record_preview)
        rec_layout.addWidget(rec_split, 1)

        rec_actions = QHBoxLayout()
        self.btn_r_approve = QPushButton("Approve / Restore")
        self.btn_r_approve.clicked.connect(lambda: self._moderate_selected_record("restore"))
        self.btn_r_hide = QPushButton("Hide")
        self.btn_r_hide.clicked.connect(lambda: self._moderate_selected_record("hide"))
        self.btn_r_dismiss = QPushButton("Dismiss Flags")
        self.btn_r_dismiss.clicked.connect(lambda: self._moderate_selected_record("dismiss_flags"))
        self.btn_r_pin = QPushButton("Pin")
        self.btn_r_pin.clicked.connect(self._toggle_pin_selected)
        self.btn_r_lock = QPushButton("Lock")
        self.btn_r_lock.clicked.connect(self._toggle_lock_selected)
        self.btn_r_block = QPushButton("Block Author")
        self.btn_r_block.clicked.connect(self._block_selected_record_author)
        self.btn_r_delete = QPushButton("Delete")
        self.btn_r_delete.setStyleSheet(
            "QPushButton { border:1px solid #8b2c2c; color:#f2a6a6; }"
            "QPushButton:hover { background:#5a1d1d; color:#fff; }"
            "QPushButton:disabled { border-color:#333; color:#666; }"
        )
        self.btn_r_delete.clicked.connect(self._delete_selected_record)
        for b in (
            self.btn_r_approve,
            self.btn_r_hide,
            self.btn_r_dismiss,
            self.btn_r_pin,
            self.btn_r_lock,
            self.btn_r_block,
            self.btn_r_delete,
        ):
            b.setEnabled(False)
            rec_actions.addWidget(b)
        rec_actions.addStretch()
        rec_layout.addLayout(rec_actions)
        self.detail_tabs.addTab(rec_tab, "Records")

        # Sub-tab 2: Flags Queue
        flag_tab = QWidget()
        f_layout = QVBoxLayout(flag_tab)
        f_top = QHBoxLayout()
        f_top.addWidget(QLabel("Flag Status:"))
        self.flag_status_combo = QComboBox()
        self.flag_status_combo.addItem("Open", "open")
        self.flag_status_combo.addItem("Resolved", "resolved")
        self.flag_status_combo.addItem("Dismissed", "dismissed")
        self.flag_status_combo.addItem("All", "all")
        self.flag_status_combo.currentIndexChanged.connect(lambda _i: self.reload_flags())
        btn_f_reload = QPushButton("Reload Flags")
        btn_f_reload.clicked.connect(self.reload_flags)
        f_top.addWidget(self.flag_status_combo)
        f_top.addWidget(btn_f_reload)
        f_top.addStretch()
        f_layout.addLayout(f_top)

        self.flags_tree = QTreeWidget()
        self.flags_tree.setColumnCount(6)
        self.flags_tree.setHeaderLabels(["Collection", "Record", "State", "Reporter", "Reason", "Time"])
        self.flags_tree.setRootIsDecorated(False)
        for col in (0, 1, 2, 3, 5):
            self.flags_tree.header().setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.flags_tree.header().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.flags_tree.currentItemChanged.connect(lambda _c, _p: self._update_flag_buttons())
        f_layout.addWidget(self.flags_tree, 1)

        f_actions = QHBoxLayout()
        self.btn_f_inspect = QPushButton("Inspect Record")
        self.btn_f_inspect.clicked.connect(self._inspect_selected_flag)
        self.btn_f_dismiss = QPushButton("Dismiss")
        self.btn_f_dismiss.clicked.connect(lambda: self._moderate_selected_flag("dismiss_flags"))
        self.btn_f_hide = QPushButton("Hide Post")
        self.btn_f_hide.clicked.connect(lambda: self._moderate_selected_flag("hide"))
        self.btn_f_block = QPushButton("Block Author")
        self.btn_f_block.clicked.connect(self._block_selected_flag_author)
        self.btn_f_delete = QPushButton("Delete Post")
        self.btn_f_delete.clicked.connect(self._delete_selected_flag_record)
        for b in (
            self.btn_f_inspect,
            self.btn_f_dismiss,
            self.btn_f_hide,
            self.btn_f_block,
            self.btn_f_delete,
        ):
            b.setEnabled(False)
            f_actions.addWidget(b)
        f_actions.addStretch()
        f_layout.addLayout(f_actions)
        self.detail_tabs.addTab(flag_tab, "Flags")

        # Sub-tab 3: Live Policy (SQLite overrides — leaves .agora-site.json untouched)
        pol_tab = QWidget()
        p_layout = QVBoxLayout(pol_tab)

        g_row = QHBoxLayout()
        self.pol_hide_blocked = QCheckBox("Hide blocked authors from visitors")
        self.pol_hide_blocked.setChecked(True)
        g_row.addWidget(self.pol_hide_blocked)
        g_row.addSpacing(12)
        g_row.addWidget(QLabel("Flag Mailbox:"))
        self.pol_flag_mailbox = QLineEdit()
        self.pol_flag_mailbox.setMaximumWidth(140)
        self.pol_flag_mailbox.setPlaceholderText("moderation")
        g_row.addWidget(self.pol_flag_mailbox)
        g_row.addStretch()
        p_layout.addLayout(g_row)

        pol_scroll = QScrollArea()
        pol_scroll.setWidgetResizable(True)
        self._pol_container = QWidget()
        self._policy_cols_layout = QVBoxLayout(self._pol_container)
        self._policy_cols_layout.setContentsMargins(6, 6, 6, 6)
        self._policy_cols_layout.setSpacing(6)
        pol_scroll.setWidget(self._pol_container)
        p_layout.addWidget(pol_scroll, 1)

        pol_btns = QHBoxLayout()
        pol_note = QLabel("Saved in /var/lib/agora/sites/*.db — applies immediately without editing .agora-site.json.")
        pol_note.setStyleSheet("color:#888;font-size:11px;")
        self.btn_save_policy = QPushButton("Save Policy")
        self.btn_save_policy.setEnabled(False)
        self.btn_save_policy.clicked.connect(self._save_policy)
        pol_btns.addWidget(pol_note, 1)
        pol_btns.addWidget(self.btn_save_policy)
        p_layout.addLayout(pol_btns)
        self.detail_tabs.addTab(pol_tab, "Policy")

        # Sub-tab 4: Audit Log
        log_tab = QWidget()
        al_layout = QVBoxLayout(log_tab)
        al_top = QHBoxLayout()
        btn_al_reload = QPushButton("Reload Log")
        btn_al_reload.clicked.connect(self.reload_mod_log)
        al_top.addStretch()
        al_top.addWidget(btn_al_reload)
        al_layout.addLayout(al_top)

        self.mod_log_tree = QTreeWidget()
        self.mod_log_tree.setColumnCount(5)
        self.mod_log_tree.setHeaderLabels(["Time", "Action", "Collection", "Target", "Detail"])
        self.mod_log_tree.setRootIsDecorated(False)
        for col in (0, 1, 2, 3):
            self.mod_log_tree.header().setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.mod_log_tree.header().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        al_layout.addWidget(self.mod_log_tree, 1)
        self.detail_tabs.addTab(log_tab, "Audit Log")

        r_layout.addWidget(self.detail_tabs, 1)

        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([270, 610])
        root.addWidget(splitter, 1)

        boundary = QLabel(
            "Local sites are moderated directly on this node; remote bad-actor nodes are cut off via Full Block + index purge in Contacts & Blocks."
        )
        boundary.setStyleSheet("color:#777;font-size:11px;")
        root.addWidget(boundary)

    # --- Sites List & Selection ---
    def refresh_sites(self, silent: bool = False, reload_selected: bool = False):
        def _on_sites(resp):
            if not resp.get("ok"):
                err = str(resp.get("error", "Daemon offline"))
                self.summary_label.setText(f"Waiting for daemon ({err})")
                if not silent:
                    self.log_message.emit(f"[ERR] sites_list failed: {err}")
                return

            self._sites = list(resp.get("sites", []))
            total_pend = sum(int(s.get("pending_count", 0)) for s in self._sites)
            total_flags = sum(int(s.get("open_flags_count", 0)) for s in self._sites)
            total_hid = sum(int(s.get("hidden_count", 0)) for s in self._sites)
            self._attention_total = total_pend + total_flags
            self.attention_count_changed.emit(self._attention_total)

            self.summary_label.setText(
                f"{len(self._sites)} site(s) | {total_pend} pending | {total_flags} open flag(s) | {total_hid} hidden"
            )
            self._populate_sites_tree()

            if self._selected_site_id and any(s["site_id"] == self._selected_site_id for s in self._sites):
                if reload_selected:
                    self._load_site_details(self._selected_site_id)
            elif self._sites:
                self._selected_site_id = self._sites[0]["site_id"]
                first = self.sites_tree.topLevelItem(0)
                if first is not None:
                    self.sites_tree.blockSignals(True)
                    self.sites_tree.setCurrentItem(first)
                    self.sites_tree.blockSignals(False)
                self._load_site_details(self._selected_site_id)
            else:
                self._selected_site_id = ""
                self._clear_site_details()

        run_daemon_async(self._workers, {"cmd": "sites_list"}, _on_sites)

    def _populate_sites_tree(self):
        self.sites_tree.blockSignals(True)
        self.sites_tree.clear()
        amber = QBrush(QColor("#e06c3a"))
        reselect = None
        for s in self._sites:
            pend = int(s.get("pending_count", 0))
            flags = int(s.get("open_flags_count", 0))
            hid = int(s.get("hidden_count", 0))
            item = QTreeWidgetItem([
                f"{s.get('name') or s['site_id']} ({s['site_id']})",
                str(pend),
                str(flags),
                str(hid),
            ])
            item.setData(0, Qt.ItemDataRole.UserRole, s)
            if pend > 0:
                item.setForeground(1, amber)
            if flags > 0:
                item.setForeground(2, amber)
            self.sites_tree.addTopLevelItem(item)
            if s["site_id"] == self._selected_site_id:
                reselect = item
        if reselect is not None:
            self.sites_tree.setCurrentItem(reselect)
        self.sites_tree.blockSignals(False)

    def _on_site_selected(self, current: QTreeWidgetItem | None, _prev):
        if not current:
            return
        data = current.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(data, dict):
            return
        sid = data.get("site_id", "")
        if sid:
            self._selected_site_id = sid
            self._load_site_details(sid)

    def _clear_site_details(self):
        self._site_info = None
        self.btn_open_site.setEnabled(False)
        self.btn_lockdown.setEnabled(False)
        self.btn_save_policy.setEnabled(False)
        self.site_header_lbl.setText("No local [SITE] folders found in ~/Agora yet.")
        self.col_combo.clear()
        self.records_tree.clear()
        self.record_preview.clear()
        self.flags_tree.clear()
        self.mod_log_tree.clear()
        self._clear_policy_widgets()
        self._update_record_buttons()
        self._update_flag_buttons()

    def _load_site_details(self, site_id: str):
        def _on_info(resp):
            if site_id != self._selected_site_id:
                return
            if not resp.get("ok"):
                self.site_header_lbl.setText(f"Error loading '{site_id}': {resp.get('error')}")
                self.btn_open_site.setEnabled(False)
                self.btn_lockdown.setEnabled(False)
                self.btn_save_policy.setEnabled(False)
                return

            self._site_info = resp
            self.btn_open_site.setEnabled(True)
            cols = resp.get("collections") or {}
            has_cols = bool(cols)
            self.btn_lockdown.setEnabled(has_cols)
            self.btn_save_policy.setEnabled(has_cols)

            open_flags = int(resp.get("open_flags", 0))
            self.detail_tabs.setTabText(1, f"Flags ({open_flags})" if open_flags else "Flags")

            col_summary = ", ".join(sorted(cols.keys())) if has_cols else "none (static site)"
            self.site_header_lbl.setText(
                f"{resp.get('name')}  [{site_id}]  |  template: {resp.get('template')}  |  "
                f"collections: {col_summary}  |  flag mailbox: {resp.get('flag_mailbox')}@"
            )

            prev_col = self.col_combo.currentText()
            self.col_combo.blockSignals(True)
            self.col_combo.clear()
            for cname in sorted(cols.keys()):
                self.col_combo.addItem(cname)
            if prev_col and prev_col in cols:
                self.col_combo.setCurrentText(prev_col)
            self.col_combo.blockSignals(False)

            self._populate_policy_form(resp)
            self.reload_records()
            self.reload_flags()
            self.reload_mod_log()

        run_daemon_async(self._workers, {"cmd": "site_info", "site": site_id}, _on_info)

    def _open_selected_site(self):
        if self._selected_site_id:
            self.open_site_requested.emit(f"{self._selected_site_id}/index.html")

    def _lockdown_selected_site(self):
        if not self._site_info or not self._selected_site_id:
            return
        cols = self._site_info.get("collections") or {}
        if not cols:
            return
        name = self._site_info.get("name") or self._selected_site_id
        ans = QMessageBox.question(
            self,
            "Lock Down Site",
            f"Switch every collection in '{name}' to Pre-Moderated and Host-Only writes?\n\n"
            "Visitors will no longer be able to submit new posts, replies, or orders until you relax Policy.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        patch = {
            "collections": {
                cname: {"moderation": "pre_moderated", "write": "owner_only"}
                for cname in cols
            }
        }

        def _on_locked(resp):
            if not resp.get("ok"):
                self.log_message.emit(f"[ERR] Lock down failed: {resp.get('error')}")
                return
            self.log_message.emit(f"[MOD] Locked down site '{self._selected_site_id}' (owner_only + pre_moderated).")
            self._load_site_details(self._selected_site_id)
            self.refresh_sites(silent=True)

        run_daemon_async(
            self._workers,
            {"cmd": "site_policy", "site": self._selected_site_id, "patch": patch},
            _on_locked,
        )

    # --- Records Sub-Tab ---
    def reload_records(self, select_record_id: str = ""):
        site_id = self._selected_site_id
        collection = self.col_combo.currentText().strip()
        self.records_tree.clear()
        self.record_preview.clear()
        self._records = []
        self._update_record_buttons()
        if not site_id or not collection:
            return

        status_val = self.status_combo.currentData()
        req: dict = {
            "cmd": "site_query",
            "site": site_id,
            "collection": collection,
            "order": "desc",
            "limit": 150,
        }
        if status_val == "flagged":
            req["flagged_only"] = True
        elif status_val:
            req["status"] = status_val

        def _on_query(resp):
            if site_id != self._selected_site_id or collection != self.col_combo.currentText().strip():
                return
            if not resp.get("ok"):
                self.log_message.emit(f"[ERR] site_query failed: {resp.get('error')}")
                return
            self._records = list(resp.get("records", []))
            self.records_tree.clear()
            amber = QBrush(QColor("#e06c3a"))
            red = QBrush(QColor("#f2a6a6"))
            target_item = None
            for r in self._records:
                badges = [str(r.get("status", "approved")).upper()]
                if r.get("pinned"):
                    badges.append("PIN")
                if r.get("locked"):
                    badges.append("LOCK")
                if r.get("author_blocked"):
                    badges.append("BLK")
                fcnt = int(r.get("flag_count", 0))
                author = f"{r.get('author_handle') or 'peer'}@{str(r.get('author_id', ''))[:8]}"
                item = QTreeWidgetItem([
                    " ".join(badges),
                    author,
                    str(fcnt) if fcnt else "",
                    _summarize_record(r.get("data", {})),
                    fmt_ts(r.get("created_at", 0)),
                ])
                item.setData(0, Qt.ItemDataRole.UserRole, r)
                if fcnt > 0:
                    item.setForeground(2, amber)
                if r.get("status") == "hidden" or r.get("author_blocked"):
                    item.setForeground(0, red)
                elif r.get("status") == "pending":
                    item.setForeground(0, amber)
                self.records_tree.addTopLevelItem(item)
                if select_record_id and r.get("id") == select_record_id:
                    target_item = item
            if target_item is not None:
                self.records_tree.setCurrentItem(target_item)
            self._update_record_buttons()

        run_daemon_async(self._workers, req, _on_query)

    def _selected_record(self) -> dict | None:
        item = self.records_tree.currentItem()
        if not item:
            return None
        d = item.data(0, Qt.ItemDataRole.UserRole)
        return d if isinstance(d, dict) else None

    def _on_record_selected(self, _cur, _prev):
        rec = self._selected_record()
        if not rec:
            self.record_preview.clear()
            self._update_record_buttons()
            return
        lines = [
            f"ID: {rec.get('id')}   |   Collection: {rec.get('collection')}   |   Status: {rec.get('status')}",
            f"Author: {rec.get('author_handle') or 'peer'} ({rec.get('author_id')})"
            + ("   [BLOCKED]" if rec.get("author_blocked") else ""),
            f"Flags: {rec.get('flag_count', 0)}   |   Pinned: {rec.get('pinned')}   |   Locked: {rec.get('locked')}",
        ]
        if rec.get("host_note"):
            lines.append(f"Host Note: {rec['host_note']}")
        lines.append("")
        lines.append(json.dumps(_sanitize_data_for_display(rec.get("data", {})), indent=2, ensure_ascii=False))
        self.record_preview.setPlainText("\n".join(lines))
        self._update_record_buttons()

    def _update_record_buttons(self):
        rec = self._selected_record()
        has = rec is not None
        self.btn_r_approve.setEnabled(has and rec.get("status") != "approved")
        self.btn_r_hide.setEnabled(has and rec.get("status") != "hidden")
        self.btn_r_dismiss.setEnabled(has and int(rec.get("flag_count", 0)) > 0)
        self.btn_r_pin.setEnabled(has)
        self.btn_r_lock.setEnabled(has)
        self.btn_r_block.setEnabled(has and bool(rec.get("author_id")))
        self.btn_r_delete.setEnabled(has)
        if has:
            self.btn_r_pin.setText("Unpin" if rec.get("pinned") else "Pin")
            self.btn_r_lock.setText("Unlock" if rec.get("locked") else "Lock")
        else:
            self.btn_r_pin.setText("Pin")
            self.btn_r_lock.setText("Lock")

    def _moderate_selected_record(self, action: str):
        rec = self._selected_record()
        if not rec or not self._selected_site_id:
            return
        self._run_moderate(rec["collection"], rec["id"], action)

    def _toggle_pin_selected(self):
        rec = self._selected_record()
        if rec:
            self._run_moderate(rec["collection"], rec["id"], "unpin" if rec.get("pinned") else "pin")

    def _toggle_lock_selected(self):
        rec = self._selected_record()
        if rec:
            self._run_moderate(rec["collection"], rec["id"], "unlock" if rec.get("locked") else "lock")

    def _delete_selected_record(self):
        rec = self._selected_record()
        if not rec:
            return
        ans = QMessageBox.question(
            self,
            "Delete Record",
            f"Permanently delete {rec['collection']} record {rec['id'][:8]} (and any child replies)?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self._run_moderate(rec["collection"], rec["id"], "delete")

    def _block_selected_record_author(self):
        rec = self._selected_record()
        if not rec:
            return
        label = f"{rec.get('author_handle') or 'peer'}@{str(rec.get('author_id', ''))[:8]}"
        self._open_block_author_dialog(rec.get("author_id", ""), label)

    # --- Flags Sub-Tab ---
    def reload_flags(self):
        site_id = self._selected_site_id
        self.flags_tree.clear()
        self._flags = []
        self._update_flag_buttons()
        if not site_id:
            return
        f_status = self.flag_status_combo.currentData() or "open"

        def _on_flags(resp):
            if site_id != self._selected_site_id:
                return
            if not resp.get("ok"):
                self.log_message.emit(f"[ERR] site_flags failed: {resp.get('error')}")
                return
            self._flags = list(resp.get("flags", []))
            self.flags_tree.clear()
            for f in self._flags:
                rep = f"{f.get('reporter_handle') or 'peer'}@{str(f.get('reporter_id', ''))[:8]}"
                item = QTreeWidgetItem([
                    str(f.get("collection", "")),
                    str(f.get("record_id", ""))[:10],
                    f"{f.get('status', '')} ({f.get('record_status', '')})",
                    rep,
                    str(f.get("reason", "")),
                    fmt_ts(f.get("created_at", 0)),
                ])
                item.setData(0, Qt.ItemDataRole.UserRole, f)
                self.flags_tree.addTopLevelItem(item)
            self._update_flag_buttons()

        run_daemon_async(
            self._workers,
            {"cmd": "site_flags", "site": site_id, "collection": "", "status": f_status},
            _on_flags,
        )

    def _selected_flag(self) -> dict | None:
        item = self.flags_tree.currentItem()
        if not item:
            return None
        d = item.data(0, Qt.ItemDataRole.UserRole)
        return d if isinstance(d, dict) else None

    def _update_flag_buttons(self):
        f = self._selected_flag()
        has = f is not None
        self.btn_f_inspect.setEnabled(has and f.get("record_status") != "deleted")
        self.btn_f_dismiss.setEnabled(has and f.get("status") == "open")
        self.btn_f_hide.setEnabled(has and f.get("record_status") != "deleted")
        self.btn_f_block.setEnabled(has and bool(f.get("target_author_id")))
        self.btn_f_delete.setEnabled(has and f.get("record_status") != "deleted")

    def _inspect_selected_flag(self):
        f = self._selected_flag()
        if not f:
            return
        col = str(f.get("collection", ""))
        rid = str(f.get("record_id", ""))
        self.detail_tabs.setCurrentIndex(0)
        self.col_combo.blockSignals(True)
        if col:
            self.col_combo.setCurrentText(col)
        self.col_combo.blockSignals(False)
        self.status_combo.blockSignals(True)
        idx = self.status_combo.findData("all")
        if idx >= 0:
            self.status_combo.setCurrentIndex(idx)
        self.status_combo.blockSignals(False)
        self.reload_records(select_record_id=rid)

    def _moderate_selected_flag(self, action: str):
        f = self._selected_flag()
        if f:
            self._run_moderate(f["collection"], f["record_id"], action)

    def _delete_selected_flag_record(self):
        f = self._selected_flag()
        if not f:
            return
        ans = QMessageBox.question(
            self,
            "Delete Flagged Record",
            f"Permanently delete flagged {f['collection']} record {f['record_id'][:8]}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self._run_moderate(f["collection"], f["record_id"], "delete")

    def _block_selected_flag_author(self):
        f = self._selected_flag()
        if not f:
            return
        eid = str(f.get("target_author_id", ""))
        label = f"{f.get('target_author_handle') or 'peer'}@{eid[:8]}"
        self._open_block_author_dialog(eid, label)

    # --- Policy Sub-Tab ---
    def _clear_policy_widgets(self):
        self._policy_col_widgets.clear()
        while self._policy_cols_layout.count():
            item = self._policy_cols_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _populate_policy_form(self, info: dict):
        self._clear_policy_widgets()
        self.pol_hide_blocked.setChecked(bool(info.get("hide_blocked", True)))
        self.pol_flag_mailbox.setText(str(info.get("flag_mailbox") or "moderation"))

        cols = info.get("collections") or {}
        if not cols:
            lbl = QLabel("Static site — no database collections declared in .agora-site.json.")
            lbl.setStyleSheet("color:#888;font-size:12px;")
            self._policy_cols_layout.addWidget(lbl)
            self._policy_cols_layout.addStretch()
            return

        for cname in sorted(cols.keys()):
            spec = cols[cname]
            row_w = QWidget()
            row_w.setStyleSheet("background:#181818;border:1px solid #2c2c2c;")
            rl = QHBoxLayout(row_w)
            rl.setContentsMargins(8, 6, 8, 6)

            name_lbl = QLabel(cname)
            name_lbl.setMinimumWidth(90)
            name_lbl.setStyleSheet("color:#35a854;font-weight:bold;font-family:monospace;border:none;")

            read_cb = QComboBox()
            for v in ("public", "signed_peers", "contacts_only", "owner_or_author", "owner_only"):
                read_cb.addItem(v, v)
            read_cb.setCurrentText(str(spec.get("read", "public")))

            write_cb = QComboBox()
            for v in ("signed_peers", "contacts_only", "owner_only"):
                write_cb.addItem(v, v)
            write_cb.setCurrentText(str(spec.get("write", "owner_only")))

            mod_cb = QComboBox()
            for v in ("open", "pre_moderated"):
                mod_cb.addItem(v, v)
            mod_cb.setCurrentText(str(spec.get("moderation", "open")))

            rate_sp = QSpinBox()
            rate_sp.setRange(0, 86400)
            rate_sp.setSuffix("s")
            rate_sp.setValue(int(spec.get("rate_limit_sec", 5)))

            rl.addWidget(name_lbl)
            rl.addWidget(QLabel("Read:"))
            rl.addWidget(read_cb)
            rl.addWidget(QLabel("Write:"))
            rl.addWidget(write_cb)
            rl.addWidget(QLabel("Mode:"))
            rl.addWidget(mod_cb)
            rl.addWidget(QLabel("Cooldown:"))
            rl.addWidget(rate_sp)
            rl.addStretch()

            self._policy_cols_layout.addWidget(row_w)
            self._policy_col_widgets[cname] = {
                "read": read_cb,
                "write": write_cb,
                "moderation": mod_cb,
                "rate_limit_sec": rate_sp,
            }
        self._policy_cols_layout.addStretch()

    def _save_policy(self):
        if not self._selected_site_id:
            return
        col_patch = {}
        for cname, ws in self._policy_col_widgets.items():
            col_patch[cname] = {
                "read": ws["read"].currentData(),
                "write": ws["write"].currentData(),
                "moderation": ws["moderation"].currentData(),
                "rate_limit_sec": ws["rate_limit_sec"].value(),
            }
        patch = {
            "hide_blocked": self.pol_hide_blocked.isChecked(),
            "flag_mailbox": self.pol_flag_mailbox.text().strip() or "moderation",
            "collections": col_patch,
        }

        def _on_saved(resp):
            if not resp.get("ok"):
                self.log_message.emit(f"[ERR] Policy save failed: {resp.get('error')}")
                return
            self.log_message.emit(f"[MOD] Saved policy for '{self._selected_site_id}'.")
            self._load_site_details(self._selected_site_id)
            self.refresh_sites(silent=True)

        run_daemon_async(
            self._workers,
            {"cmd": "site_policy", "site": self._selected_site_id, "patch": patch},
            _on_saved,
        )

    # --- Audit Log Sub-Tab ---
    def reload_mod_log(self):
        site_id = self._selected_site_id
        self.mod_log_tree.clear()
        if not site_id:
            return

        def _on_log(resp):
            if site_id != self._selected_site_id:
                return
            if not resp.get("ok"):
                return
            self.mod_log_tree.clear()
            for e in resp.get("entries", []):
                self.mod_log_tree.addTopLevelItem(QTreeWidgetItem([
                    fmt_ts(e.get("created_at", 0)),
                    str(e.get("action", "")),
                    str(e.get("collection", "")),
                    str(e.get("target_id", ""))[:14],
                    str(e.get("detail", "")),
                ]))

        run_daemon_async(self._workers, {"cmd": "site_mod_log", "site": site_id, "limit": 150}, _on_log)

    # --- Shared Daemon Helpers ---
    def _run_moderate(self, collection: str, record_id: str, action: str):
        site_id = self._selected_site_id

        def _on_done(resp):
            if not resp.get("ok"):
                self.log_message.emit(f"[ERR] Moderation '{action}' failed: {resp.get('error')}")
                return
            self.log_message.emit(f"[MOD] {site_id} {collection}:{record_id[:8]} -> {action}")
            self._load_site_details(site_id)
            self.refresh_sites(silent=True)

        run_daemon_async(
            self._workers,
            {
                "cmd": "site_moderate",
                "site": site_id,
                "collection": collection,
                "record_id": record_id,
                "action": action,
            },
            _on_done,
        )

    def _open_block_author_dialog(self, endpoint_id: str, label: str):
        if not endpoint_id or not self._selected_site_id:
            return
        dlg = BlockAuthorDialog(endpoint_id, label, self._selected_site_id, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        payload = dlg.payload()

        def _on_blocked(resp):
            if not resp.get("ok"):
                self.log_message.emit(f"[ERR] Block author failed: {resp.get('error')}")
                return
            affected = (resp.get("site_result") or {}).get("affected", 0)
            self.log_message.emit(
                f"[MOD] Blocked {endpoint_id[:12]}... ({payload['scope'].upper()}, "
                f"{payload['site_action']}: {affected} record(s))."
            )
            self.blocklist_changed.emit()
            self._load_site_details(self._selected_site_id)
            self.refresh_sites(silent=True)

        run_daemon_async(self._workers, payload, _on_blocked)
