from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QTextCursor
from PyQt6.QtWidgets import (
    QComboBox,
    QCompleter,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from portal.config import MAILBOX_PRESETS
from portal.ipc import fmt_ts, run_daemon_async, safe_int
from portal.profile import default_username

SORT_ROLE = Qt.ItemDataRole.UserRole + 1
AUTO_REFRESH_MS = 60_000


class SortableTreeItem(QTreeWidgetItem):
    """QTreeWidgetItem that sorts using SORT_ROLE values (e.g., epoch timestamps)."""

    def __lt__(self, other: QTreeWidgetItem) -> bool:
        col = self.treeWidget().sortColumn() if self.treeWidget() else 0
        a = self.data(col, SORT_ROLE)
        b = other.data(col, SORT_ROLE)
        if a is not None and b is not None:
            return a < b
        return self.text(col).lower() < other.text(col).lower()


class MailTab(QWidget):
    """P2P Mail tab: friendly addresses, mailbox dropdown, delete, 60s auto-refresh, unread badge."""
    log_message = pyqtSignal(str)
    activate_tab = pyqtSignal()
    save_contact_requested = pyqtSignal(dict)
    block_node_requested = pyqtSignal(str, str)
    unread_count_changed = pyqtSignal(int)

    def __init__(self, username: str | None = None, parent=None):
        super().__init__(parent)
        self.my_endpoint_id = ""
        self.my_ticket = ""
        self.my_mail_address = ""
        self.my_username = username or default_username()
        self.current_inbox_msg: dict | None = None
        self.current_outbox_msg: dict | None = None
        self._all_inbox_msgs: list[dict] = []
        self._contacts: list[dict] = []
        self._workers: list = []
        self._inbox_loading = False
        self._outbox_loading = False

        self._build_ui()

        self._auto_timer = QTimer(self)
        self._auto_timer.setInterval(AUTO_REFRESH_MS)
        self._auto_timer.timeout.connect(lambda: self.refresh_mail(silent=True))
        self._auto_timer.start()

    def set_identity(self, endpoint_id: str, ticket: str, mail_address: str = ""):
        self.my_endpoint_id = endpoint_id
        self.my_ticket = ticket
        self.my_mail_address = mail_address
        self._rebuild_completer()

    def set_username(self, username: str):
        self.my_username = username or default_username()
        if self.my_endpoint_id:
            self.my_mail_address = f"{self.my_username}@{self.my_endpoint_id[:8]}"
            self._rebuild_completer()

    def set_directory(self, contacts: list[dict], _peers: list[dict]):
        self._contacts = list(contacts)
        self._rebuild_completer()

    def _rebuild_completer(self):
        entries: list[str] = []
        if self.my_mail_address:
            entries.append(self.my_mail_address)
        for c in self._contacts:
            alias = c.get("alias", "")
            eid = c.get("endpoint_id", "")
            if alias:
                entries.append(alias)
                if eid:
                    entries.append(f"{alias}@{eid[:8]}")
                    entries.append(f"orders@{alias}")
        unique = list(dict.fromkeys(entries))
        comp = QCompleter(unique, self)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        self.mail_to_input.setCompleter(comp)

    def _build_ui(self):
        layout = QVBoxLayout(self)

        top_bar = QHBoxLayout()
        lbl_mail = QLabel("AGORA P2P MAIL (Ed25519 Signed Dead-Drops)")
        lbl_mail.setObjectName("sectionHeader")
        self.mailbox_filter = QComboBox()
        self.mailbox_filter.addItem("All Mailboxes", "")
        self.mailbox_filter.currentIndexChanged.connect(self._render_inbox_tree)
        btn_refresh = QPushButton("Refresh Mail")
        btn_refresh.setToolTip("Auto-refreshes every 60 seconds")
        btn_refresh.clicked.connect(lambda: self.refresh_mail(silent=False))
        top_bar.addWidget(lbl_mail)
        top_bar.addStretch()
        top_bar.addWidget(QLabel("Mailbox:"))
        top_bar.addWidget(self.mailbox_filter)
        top_bar.addWidget(btn_refresh)
        layout.addLayout(top_bar)

        self.mail_subtabs = QTabWidget()

        # --- Inbox Sub-tab ---
        inbox_tab = QWidget()
        inbox_layout = QVBoxLayout(inbox_tab)
        inbox_split = QSplitter(Qt.Orientation.Vertical)

        self.inbox_tree = QTreeWidget()
        self.inbox_tree.setColumnCount(5)
        self.inbox_tree.setHeaderLabels(["Status", "From", "Mailbox", "Subject", "Date"])
        self.inbox_tree.setRootIsDecorated(False)
        self.inbox_tree.setSortingEnabled(True)
        self.inbox_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.inbox_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        self.inbox_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.inbox_tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.inbox_tree.header().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.inbox_tree.setColumnWidth(1, 185)
        self.inbox_tree.sortItems(4, Qt.SortOrder.DescendingOrder)
        self.inbox_tree.itemClicked.connect(self.open_inbox_message)

        inbox_reader_pane = QWidget()
        inbox_reader_layout = QVBoxLayout(inbox_reader_pane)
        inbox_reader_layout.setContentsMargins(0, 0, 0, 0)
        inbox_actions = QHBoxLayout()
        self.btn_save_sender = QPushButton("Save Contact")
        self.btn_save_sender.setEnabled(False)
        self.btn_save_sender.clicked.connect(self._save_current_sender)
        self.btn_block_sender = QPushButton("Block Sender")
        self.btn_block_sender.setEnabled(False)
        self.btn_block_sender.clicked.connect(self._block_current_sender)
        self.btn_delete_inbox = QPushButton("Delete")
        self.btn_delete_inbox.setObjectName("dangerButton")
        self.btn_delete_inbox.setEnabled(False)
        self.btn_delete_inbox.clicked.connect(self.delete_inbox_message)
        self.btn_reply = QPushButton("Reply")
        self.btn_reply.setEnabled(False)
        self.btn_reply.clicked.connect(self.reply_to_inbox_message)
        inbox_actions.addStretch()
        inbox_actions.addWidget(self.btn_save_sender)
        inbox_actions.addWidget(self.btn_block_sender)
        inbox_actions.addWidget(self.btn_delete_inbox)
        inbox_actions.addWidget(self.btn_reply)
        inbox_reader_layout.addLayout(inbox_actions)

        self.inbox_reader = QTextEdit()
        self.inbox_reader.setReadOnly(True)
        self.inbox_reader.setPlaceholderText("Select a message to read...")
        inbox_reader_layout.addWidget(self.inbox_reader)

        inbox_split.addWidget(self.inbox_tree)
        inbox_split.addWidget(inbox_reader_pane)
        inbox_split.setSizes([240, 340])
        inbox_layout.addWidget(inbox_split)
        self.mail_subtabs.addTab(inbox_tab, "Inbox")

        # --- Outbox Sub-tab ---
        outbox_tab = QWidget()
        outbox_layout = QVBoxLayout(outbox_tab)
        outbox_split = QSplitter(Qt.Orientation.Vertical)

        self.outbox_tree = QTreeWidget()
        self.outbox_tree.setColumnCount(5)
        self.outbox_tree.setHeaderLabels(["Status", "Mailbox", "Subject", "To", "Created"])
        self.outbox_tree.setRootIsDecorated(False)
        self.outbox_tree.setSortingEnabled(True)
        self.outbox_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.outbox_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.outbox_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.outbox_tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        self.outbox_tree.header().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.outbox_tree.setColumnWidth(3, 180)
        self.outbox_tree.sortItems(4, Qt.SortOrder.DescendingOrder)
        self.outbox_tree.itemClicked.connect(self.open_outbox_message)

        outbox_reader_pane = QWidget()
        outbox_reader_layout = QVBoxLayout(outbox_reader_pane)
        outbox_reader_layout.setContentsMargins(0, 0, 0, 0)
        outbox_actions = QHBoxLayout()
        self.btn_delete_outbox = QPushButton("Delete Message")
        self.btn_delete_outbox.setObjectName("dangerButton")
        self.btn_delete_outbox.setToolTip("Removes locally; if still QUEUED, cancels automatic retries")
        self.btn_delete_outbox.setEnabled(False)
        self.btn_delete_outbox.clicked.connect(self.delete_outbox_message)
        outbox_actions.addStretch()
        outbox_actions.addWidget(self.btn_delete_outbox)
        outbox_reader_layout.addLayout(outbox_actions)

        self.outbox_reader = QTextEdit()
        self.outbox_reader.setReadOnly(True)
        self.outbox_reader.setPlaceholderText("Select an outgoing message to inspect delivery status...")
        outbox_reader_layout.addWidget(self.outbox_reader)

        outbox_split.addWidget(self.outbox_tree)
        outbox_split.addWidget(outbox_reader_pane)
        outbox_split.setSizes([240, 340])
        outbox_layout.addWidget(outbox_split)
        self.mail_subtabs.addTab(outbox_tab, "Outbox")

        # --- Compose Sub-tab ---
        compose_tab = QWidget()
        compose_layout = QVBoxLayout(compose_tab)

        to_row = QHBoxLayout()
        self.mail_to_input = QLineEdit()
        self.mail_to_input.setPlaceholderText("To: alias, mailbox@alias, handle@shortid, or EndpointTicket...")
        self.mail_mailbox_combo = QComboBox()
        self.mail_mailbox_combo.setEditable(True)
        self.mail_mailbox_combo.addItems(MAILBOX_PRESETS)
        self.mail_mailbox_combo.setMinimumWidth(135)
        self.mail_mailbox_combo.setToolTip("Pick a mailbox preset or type a custom tag (e.g. prints)")
        btn_self = QPushButton("Use My Address")
        btn_self.clicked.connect(
            lambda: self.mail_to_input.setText(self.my_mail_address or self.my_ticket)
        )
        to_row.addWidget(self.mail_to_input, 1)
        to_row.addWidget(QLabel("Box:"))
        to_row.addWidget(self.mail_mailbox_combo)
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

    def compose_to(self, target: str, mailbox: str = "main"):
        self.mail_to_input.setText(target.strip())
        self.mail_mailbox_combo.setCurrentText((mailbox or "main").strip())
        self.mail_subtabs.setCurrentIndex(2)
        self.activate_tab.emit()
        self.mail_subject_input.setFocus()

    def _format_sender(self, m: dict) -> str:
        sid = str(m.get("sender_id") or "")
        if sid and sid == self.my_endpoint_id:
            return f"{self.my_username} (you)"
        alias = str(m.get("sender_alias") or "").strip()
        if alias:
            return f"{alias} <{alias}@{sid[:8]}>"
        handle = str(m.get("sender_handle") or "").strip()
        if handle:
            return f"~{handle} [{sid[:8]}]"
        return f"[{sid[:12]}...]" if len(sid) > 12 else sid

    def _update_mailbox_filter_options(self):
        current = self.mailbox_filter.currentData() or ""
        boxes = sorted({str(m.get("mailbox") or "main") for m in self._all_inbox_msgs})
        self.mailbox_filter.blockSignals(True)
        self.mailbox_filter.clear()
        self.mailbox_filter.addItem("All Mailboxes", "")
        for b in boxes:
            self.mailbox_filter.addItem(b, b)
        idx = self.mailbox_filter.findData(current)
        self.mailbox_filter.setCurrentIndex(idx if idx >= 0 else 0)
        self.mailbox_filter.blockSignals(False)

    def _render_inbox_tree(self):
        active_box = self.mailbox_filter.currentData() or ""
        selected_id = self.current_inbox_msg.get("msg_id") if self.current_inbox_msg else None
        sort_col = self.inbox_tree.sortColumn()
        sort_order = self.inbox_tree.header().sortIndicatorOrder()
        if sort_col < 0:
            sort_col, sort_order = 4, Qt.SortOrder.DescendingOrder

        self.inbox_tree.setSortingEnabled(False)
        self.inbox_tree.clear()

        filtered = [
            m for m in self._all_inbox_msgs
            if not active_box or str(m.get("mailbox") or "main") == active_box
        ]
        unread = sum(1 for m in self._all_inbox_msgs if not m.get("read"))
        self.mail_subtabs.setTabText(
            0, f"Inbox ({unread} new)" if unread else f"Inbox ({len(self._all_inbox_msgs)})"
        )
        self.unread_count_changed.emit(unread)

        reselect_item = None
        for m in filtered:
            is_unread = not m.get("read")
            tag = "NEW" if is_unread else "READ"
            sender_disp = self._format_sender(m)
            mailbox = str(m.get("mailbox") or "main")
            subject = m.get("subject", "")
            ts_val = safe_int(m.get("received_at"))
            date_str = fmt_ts(ts_val)

            item = SortableTreeItem([tag, sender_disp, mailbox, subject, date_str])
            item.setData(0, Qt.ItemDataRole.UserRole, m)
            item.setData(0, SORT_ROLE, 0 if is_unread else 1)
            item.setData(1, SORT_ROLE, sender_disp.lower())
            item.setData(2, SORT_ROLE, mailbox.lower())
            item.setData(3, SORT_ROLE, subject.lower())
            item.setData(4, SORT_ROLE, ts_val)
            self.inbox_tree.addTopLevelItem(item)
            if selected_id and m.get("msg_id") == selected_id:
                reselect_item = item

        self.inbox_tree.setSortingEnabled(True)
        self.inbox_tree.sortItems(sort_col, sort_order)
        if reselect_item is not None:
            self.inbox_tree.setCurrentItem(reselect_item)

    def refresh_mail(self, silent: bool = False):
        if not self._inbox_loading:
            self._inbox_loading = True

            def _on_inbox(resp):
                self._inbox_loading = False
                if not resp.get("ok"):
                    if not silent:
                        self.inbox_tree.clear()
                        self.log_message.emit(f"[ERR] Inbox load failed: {resp.get('error')}")
                    return
                self._all_inbox_msgs = resp.get("messages", [])
                self._update_mailbox_filter_options()
                self._render_inbox_tree()

            run_daemon_async(self._workers, {"cmd": "mail_inbox"}, _on_inbox)

        if not self._outbox_loading:
            self._outbox_loading = True

            def _on_outbox(resp):
                self._outbox_loading = False
                if not resp.get("ok"):
                    if not silent:
                        self.outbox_tree.clear()
                        self.log_message.emit(f"[ERR] Outbox load failed: {resp.get('error')}")
                    return

                selected_id = self.current_outbox_msg.get("msg_id") if self.current_outbox_msg else None
                sort_col = self.outbox_tree.sortColumn()
                sort_order = self.outbox_tree.header().sortIndicatorOrder()
                if sort_col < 0:
                    sort_col, sort_order = 4, Qt.SortOrder.DescendingOrder

                self.outbox_tree.setSortingEnabled(False)
                self.outbox_tree.clear()
                msgs = resp.get("messages", [])
                self.mail_subtabs.setTabText(1, f"Outbox ({len(msgs)})")

                reselect_item = None
                for m in msgs:
                    status = m.get("status", "queued").upper()
                    mailbox = str(m.get("mailbox") or "main")
                    subject = m.get("subject", "")
                    label = str(m.get("recipient_label") or "").strip()
                    recip = str(m.get("recipient_ticket") or "")
                    recip_disp = label or (f"{recip[:24]}..." if len(recip) > 24 else recip)
                    ts_val = safe_int(m.get("created_at"))
                    date_str = fmt_ts(ts_val)

                    item = SortableTreeItem([status, mailbox, subject, recip_disp, date_str])
                    item.setData(0, Qt.ItemDataRole.UserRole, m)
                    item.setData(0, SORT_ROLE, status.lower())
                    item.setData(1, SORT_ROLE, mailbox.lower())
                    item.setData(2, SORT_ROLE, subject.lower())
                    item.setData(3, SORT_ROLE, recip_disp.lower())
                    item.setData(4, SORT_ROLE, ts_val)
                    self.outbox_tree.addTopLevelItem(item)
                    if selected_id and m.get("msg_id") == selected_id:
                        reselect_item = item

                self.outbox_tree.setSortingEnabled(True)
                self.outbox_tree.sortItems(sort_col, sort_order)
                if reselect_item is not None:
                    self.outbox_tree.setCurrentItem(reselect_item)

            run_daemon_async(self._workers, {"cmd": "mail_outbox"}, _on_outbox)

    def open_inbox_message(self, item: QTreeWidgetItem, _column: int = 0):
        m = item.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(m, dict):
            return
        self.current_inbox_msg = m
        is_self = m.get("sender_id") == self.my_endpoint_id
        self.btn_reply.setEnabled(True)
        self.btn_delete_inbox.setEnabled(True)
        self.btn_save_sender.setEnabled(not is_self)
        self.btn_block_sender.setEnabled(not is_self)

        badge = "VERIFIED Ed25519" if m.get("verified") else "UNVERIFIED"
        trust = "SAVED CONTACT" if m.get("sender_alias") else ("SELF" if is_self else "UNKNOWN SENDER")
        addr = m.get("sender_address") or m.get("sender_id", "")
        text = (
            f"Subject:  {m.get('subject', '')}\n"
            f"From:     {self._format_sender(m)}  [{trust}]\n"
            f"Address:  {addr}\n"
            f"Node ID:  {m.get('sender_id', '')}\n"
            f"Mailbox:  {m.get('mailbox', 'main')}\n"
            f"Received: {fmt_ts(m.get('received_at', 0))}\n"
            f"Crypto:   [{badge}]\n"
            f"{'-' * 60}\n\n"
            f"{m.get('body', '')}"
        )
        self.inbox_reader.setPlainText(text)
        if not m.get("read"):
            m["read"] = 1
            run_daemon_async(
                self._workers,
                {"cmd": "mail_read", "msg_id": m["msg_id"]},
                lambda _: self.refresh_mail(silent=True),
            )

    def delete_inbox_message(self):
        m = self.current_inbox_msg
        if not m:
            return
        msg_id = m.get("msg_id", "")
        subj = m.get("subject", "(no subject)")
        confirm = QMessageBox.question(
            self,
            "Delete Message",
            f"Delete '{subj}' from your Inbox?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        def _on_del(resp):
            if resp.get("ok"):
                self.log_message.emit(f"[MAIL] Deleted inbox message {msg_id[:8]}...")
                self.current_inbox_msg = None
                self.inbox_reader.clear()
                self.btn_reply.setEnabled(False)
                self.btn_delete_inbox.setEnabled(False)
                self.btn_save_sender.setEnabled(False)
                self.btn_block_sender.setEnabled(False)
                self.refresh_mail(silent=True)
            else:
                self.log_message.emit(f"[ERR] Delete failed: {resp.get('error')}")

        run_daemon_async(self._workers, {"cmd": "mail_delete", "box": "inbox", "msg_id": msg_id}, _on_del)

    def delete_outbox_message(self):
        m = self.current_outbox_msg
        if not m:
            return
        msg_id = m.get("msg_id", "")
        subj = m.get("subject", "(no subject)")
        is_queued = str(m.get("status", "")).lower() == "queued"
        prompt = (
            f"Cancel delivery retries and delete '{subj}' from your Outbox?"
            if is_queued
            else f"Delete '{subj}' from your local Outbox?"
        )
        confirm = QMessageBox.question(
            self,
            "Delete Outbox Message",
            prompt,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        def _on_del(resp):
            if resp.get("ok"):
                self.log_message.emit(f"[MAIL] Deleted outbox message {msg_id[:8]}...")
                self.current_outbox_msg = None
                self.outbox_reader.clear()
                self.btn_delete_outbox.setEnabled(False)
                self.refresh_mail(silent=True)
            else:
                self.log_message.emit(f"[ERR] Outbox delete failed: {resp.get('error')}")

        run_daemon_async(self._workers, {"cmd": "mail_delete", "box": "outbox", "msg_id": msg_id}, _on_del)

    def _save_current_sender(self):
        m = self.current_inbox_msg
        if not m:
            return
        self.save_contact_requested.emit({
            "endpoint_id": m.get("sender_id", ""),
            "ticket": m.get("sender_ticket", ""),
            "alias": m.get("sender_alias") or m.get("sender_handle") or "",
            "handle": m.get("sender_handle", ""),
        })

    def _block_current_sender(self):
        m = self.current_inbox_msg
        if not m:
            return
        self.block_node_requested.emit(m.get("sender_id", ""), self._format_sender(m))

    def reply_to_inbox_message(self):
        m = self.current_inbox_msg
        if not m:
            return
        subj = str(m.get("subject") or "").strip()
        if subj.lower().startswith("re:"):
            re_subj = subj
        elif subj:
            re_subj = f"Re: {subj}"
        else:
            re_subj = "Re:"

        sender_id = str(m.get("sender_id") or "")
        if sender_id == self.my_endpoint_id:
            reply_to = self.my_mail_address or self.my_ticket
        elif m.get("sender_alias"):
            reply_to = str(m["sender_alias"])
        elif m.get("sender_ticket"):
            reply_to = str(m["sender_ticket"])
        else:
            reply_to = ""

        quoted_lines = "\n".join(f"> {line}" for line in str(m.get("body") or "").splitlines())
        header_sender = self._format_sender(m)
        quote_block = (
            f"\n\n--- On {fmt_ts(m.get('received_at', 0))}, {header_sender} wrote ---\n"
            f"{quoted_lines}\n"
        )

        self.mail_to_input.setText(reply_to)
        self.mail_mailbox_combo.setCurrentText("main")
        self.mail_subject_input.setText(re_subj)
        self.mail_body_input.setPlainText(quote_block)
        cur = self.mail_body_input.textCursor()
        cur.movePosition(QTextCursor.MoveOperation.Start)
        self.mail_body_input.setTextCursor(cur)
        self.mail_subtabs.setCurrentIndex(2)
        self.mail_body_input.setFocus()

        if not reply_to:
            self.log_message.emit(
                f"[MAIL] Legacy v1 message has no sender_ticket — paste EndpointTicket for {header_sender}."
            )

    def open_outbox_message(self, item: QTreeWidgetItem, _column: int = 0):
        m = item.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(m, dict):
            return
        self.current_outbox_msg = m
        self.btn_delete_outbox.setEnabled(True)
        err_line = f"Last Err: {m['last_error']}\n" if m.get("last_error") else ""
        label = m.get("recipient_label") or f"{m.get('recipient_ticket', '')[:48]}..."
        text = (
            f"Subject:  {m.get('subject', '')}\n"
            f"Status:   {m.get('status', 'queued').upper()} (attempts: {m.get('attempts', 0)})\n"
            f"Mailbox:  {m.get('mailbox', 'main')}\n"
            f"Created:  {fmt_ts(m.get('created_at', 0))}\n"
            f"To:       {label}\n"
            f"{err_line}"
            f"{'-' * 60}\n\n"
            f"{m.get('body', '')}"
        )
        self.outbox_reader.setPlainText(text)

    def send_mail(self):
        target = self.mail_to_input.text().strip()
        mailbox = self.mail_mailbox_combo.currentText().strip() or "main"
        subject = self.mail_subject_input.text().strip()
        body = self.mail_body_input.toPlainText().strip()
        if not target or not body:
            self.log_message.emit("[ERR] Mail requires a recipient (alias/address/ticket) and a message body.")
            return

        payload = {"cmd": "mail_send", "to": target, "subject": subject, "body": body}
        if mailbox.lower() != "main" or "@" not in target:
            payload["mailbox"] = mailbox

        self.log_message.emit(f"[...] Signing and dispatching dead-drop to {target[:28]}...")

        def _on_send(resp):
            if resp.get("ok"):
                st = resp.get("status", "queued")
                mb = resp.get("mailbox", "main")
                self.log_message.emit(f"[MAIL] Message {resp.get('msg_id', '')[:8]}... ({mb}) -> {st.upper()}")
                self.mail_subject_input.clear()
                self.mail_body_input.clear()
                self.refresh_mail(silent=True)
                self.mail_subtabs.setCurrentIndex(1)
            else:
                self.log_message.emit(f"[ERR] Mail send failed: {resp.get('error')}")

        run_daemon_async(self._workers, payload, _on_send)