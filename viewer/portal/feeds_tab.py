"""Portal Feeds tab — Atom/RSS subscriptions over QUIC agora/svc/1 (plain-text only)."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (
    QCheckBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from portal.agora_feeds import (
    DEFAULT_POLL_INTERVAL,
    MAX_POLL_INTERVAL,
    MIN_POLL_INTERVAL,
    FeedError,
    FeedStore,
    poll_subscription,
    resolve_safe_post_url,
    validate_feed_path,
    validate_slug,
    validate_target,
)
from portal.ipc import fmt_ts, safe_int

SORT_ROLE = Qt.ItemDataRole.UserRole + 1
SCHEDULER_TICK_MS = 15_000


class _SortableItem(QTreeWidgetItem):
    def __lt__(self, other: QTreeWidgetItem) -> bool:
        col = self.treeWidget().sortColumn() if self.treeWidget() else 0
        a = self.data(col, SORT_ROLE)
        b = self.data(col, SORT_ROLE)
        if a is not None and b is not None:
            return a < b
        return self.text(col).lower() < other.text(col).lower()


class _FeedPollWorker(QThread):
    finished_batch = pyqtSignal(list)

    def __init__(self, store: FeedStore, sub_ids: list[int], *, is_auto: bool, private_client: bool) -> None:
        super().__init__()
        self._store = store
        self._sub_ids = list(sub_ids)
        self._is_auto = is_auto
        self._private_client = private_client

    def run(self) -> None:
        results: list[dict[str, Any]] = []
        for sid in self._sub_ids:
            if self.isInterruptionRequested():
                break
            results.append(poll_subscription(
                self._store,
                sid,
                is_auto=self._is_auto,
                private_client=self._private_client,
            ))
        self.finished_batch.emit(results)


class _FeedDialog(QDialog):
    """Add or edit a single agora:// service feed subscription."""

    def __init__(
        self,
        parent=None,
        *,
        existing: dict[str, Any] | None = None,
        suggestions: list[str] | None = None,
    ) -> None:
        super().__init__(parent)
        self._existing = existing
        self.setWindowTitle("Edit Feed Subscription" if existing else "Subscribe to Agora Feed")
        self.resize(460, 230)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.label_edit = QLineEdit()
        self.label_edit.setPlaceholderText("e.g. Node B Blog")
        self.target_edit = QLineEdit()
        self.target_edit.setPlaceholderText("local, contact alias, or EndpointTicket")
        if suggestions:
            comp = QCompleter(suggestions, self)
            comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            comp.setFilterMode(Qt.MatchFlag.MatchContains)
            self.target_edit.setCompleter(comp)
        self.slug_edit = QLineEdit("blog")
        self.path_edit = QLineEdit("/feed.xml")
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(MIN_POLL_INTERVAL, MAX_POLL_INTERVAL)
        self.interval_spin.setSingleStep(60)
        self.interval_spin.setSuffix(" sec")
        self.interval_spin.setValue(DEFAULT_POLL_INTERVAL)
        self.enabled_chk = QCheckBox("Enabled (auto-poll on interval)")
        self.enabled_chk.setChecked(True)

        if existing:
            self.label_edit.setText(str(existing.get("label") or ""))
            self.target_edit.setText(str(existing.get("target") or ""))
            self.target_edit.setEnabled(False)
            self.slug_edit.setText(str(existing.get("slug") or "blog"))
            self.slug_edit.setEnabled(False)
            self.path_edit.setText(str(existing.get("feed_path") or "/feed.xml"))
            self.path_edit.setEnabled(False)
            self.interval_spin.setValue(int(existing.get("poll_interval_sec") or DEFAULT_POLL_INTERVAL))
            self.enabled_chk.setChecked(bool(existing.get("enabled", 1)))

        form.addRow("Label:", self.label_edit)
        form.addRow("Node / Alias:", self.target_edit)
        form.addRow("Service slug:", self.slug_edit)
        form.addRow("Feed path:", self.path_edit)
        form.addRow("Poll interval:", self.interval_spin)
        form.addRow("", self.enabled_chk)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _validate_and_accept(self) -> None:
        if not self._existing:
            try:
                validate_target(self.target_edit.text())
                validate_slug(self.slug_edit.text())
                validate_feed_path(self.path_edit.text())
            except FeedError as exc:
                QMessageBox.warning(self, "Invalid Feed", str(exc))
                return
        self.accept()

    def values(self) -> dict[str, Any]:
        return {
            "label": self.label_edit.text().strip(),
            "target": self.target_edit.text().strip(),
            "slug": self.slug_edit.text().strip().lower(),
            "feed_path": self.path_edit.text().strip() or "/feed.xml",
            "poll_interval_sec": int(self.interval_spin.value()),
            "enabled": self.enabled_chk.isChecked(),
        }


class FeedsTab(QWidget):
    """Agora OS Atom/RSS reader strictly over QUIC agora/svc/1 with plain-text rendering."""

    log_message = pyqtSignal(str)
    unread_count_changed = pyqtSignal(int)
    open_agora_url = pyqtSignal(str)

    def __init__(self, *, is_private_client: bool = False, db_path=None, parent=None) -> None:
        super().__init__(parent)
        self._store = FeedStore(db_path)
        self._private_client = bool(is_private_client)
        self._contacts: list[dict] = []
        self._selected_sub_id: int | None = None
        self._current_item: dict[str, Any] | None = None
        self._worker: _FeedPollWorker | None = None

        self._build_ui()
        self._sync_privacy_banner()
        self.refresh_feeds(silent=True)

        self._scheduler = QTimer(self)
        self._scheduler.setInterval(SCHEDULER_TICK_MS)
        self._scheduler.timeout.connect(self._tick_due_polls)
        self._scheduler.start()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        top_bar = QHBoxLayout()
        hdr = QLabel("AGORA FEEDS (Atom/RSS over QUIC • Plain-Text)")
        hdr.setObjectName("sectionHeader")

        self.chk_offline = QCheckBox("Offline (pause polling)")
        self.chk_offline.setChecked(self._store.get_setting("offline_mode", "0") == "1")
        self.chk_offline.toggled.connect(self._on_offline_toggled)

        self.btn_add = QPushButton("+ Subscribe")
        self.btn_add.clicked.connect(self.add_subscription_dialog)
        self.btn_poll_all = QPushButton("Poll All")
        self.btn_poll_all.clicked.connect(lambda: self.poll_now(all_subs=True))
        self.btn_mark_all = QPushButton("Mark All Read")
        self.btn_mark_all.clicked.connect(self.mark_all_read)

        top_bar.addWidget(hdr)
        top_bar.addStretch()
        top_bar.addWidget(self.chk_offline)
        top_bar.addWidget(self.btn_add)
        top_bar.addWidget(self.btn_poll_all)
        top_bar.addWidget(self.btn_mark_all)
        layout.addLayout(top_bar)

        self.privacy_banner = QFrame()
        self.privacy_banner.setStyleSheet(
            "QFrame { background:#181310; border:1px solid #e06c3a; border-left:4px solid #e06c3a; }"
        )
        pb_layout = QHBoxLayout(self.privacy_banner)
        pb_layout.setContentsMargins(8, 5, 8, 5)
        self.privacy_label = QLabel(
            "Private Client mode: automatic polling of remote peer feeds is paused."
        )
        self.privacy_label.setTextFormat(Qt.TextFormat.PlainText)
        self.privacy_label.setStyleSheet("color:#f2a079;font-size:11px;border:none;")
        self.privacy_label.setWordWrap(True)
        self.chk_allow_private = QCheckBox("Allow manual remote poll")
        self.chk_allow_private.setChecked(self._store.get_setting("allow_private_remote", "0") == "1")
        self.chk_allow_private.toggled.connect(self._on_allow_private_toggled)
        pb_layout.addWidget(self.privacy_label, 1)
        pb_layout.addWidget(self.chk_allow_private)
        layout.addWidget(self.privacy_banner)

        main_split = QSplitter(Qt.Orientation.Vertical)
        top_split = QSplitter(Qt.Orientation.Horizontal)

        # Left: Subscriptions list
        sub_panel = QWidget()
        sub_layout = QVBoxLayout(sub_panel)
        sub_layout.setContentsMargins(0, 0, 0, 0)

        self.subs_tree = QTreeWidget()
        self.subs_tree.setColumnCount(3)
        self.subs_tree.setHeaderLabels(["Feed", "Unread", "Status"])
        self.subs_tree.setRootIsDecorated(False)
        self.subs_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.subs_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.subs_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.subs_tree.itemClicked.connect(self._on_sub_selected)
        sub_layout.addWidget(self.subs_tree, 1)

        sub_btns = QHBoxLayout()
        self.btn_sub_poll = QPushButton("Poll")
        self.btn_sub_poll.setEnabled(False)
        self.btn_sub_poll.clicked.connect(lambda: self.poll_now(all_subs=False))
        self.btn_sub_edit = QPushButton("Edit")
        self.btn_sub_edit.setEnabled(False)
        self.btn_sub_edit.clicked.connect(self.edit_subscription_dialog)
        self.btn_sub_del = QPushButton("Remove")
        self.btn_sub_del.setObjectName("dangerButton")
        self.btn_sub_del.setEnabled(False)
        self.btn_sub_del.clicked.connect(self.remove_selected_subscription)
        sub_btns.addWidget(self.btn_sub_poll)
        sub_btns.addWidget(self.btn_sub_edit)
        sub_btns.addWidget(self.btn_sub_del)
        sub_layout.addLayout(sub_btns)

        # Right: Entries list
        self.items_tree = QTreeWidget()
        self.items_tree.setColumnCount(4)
        self.items_tree.setHeaderLabels(["Status", "Feed", "Title", "Date"])
        self.items_tree.setRootIsDecorated(False)
        self.items_tree.setSortingEnabled(True)
        self.items_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.items_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        self.items_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.items_tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.items_tree.setColumnWidth(1, 130)
        self.items_tree.sortItems(3, Qt.SortOrder.DescendingOrder)
        self.items_tree.itemClicked.connect(self._on_item_selected)

        top_split.addWidget(sub_panel)
        top_split.addWidget(self.items_tree)
        top_split.setSizes([310, 560])

        # Bottom: Plain-text entry reader
        reader_panel = QWidget()
        reader_layout = QVBoxLayout(reader_panel)
        reader_layout.setContentsMargins(0, 0, 0, 0)

        reader_bar = QHBoxLayout()
        self.reader_meta = QLabel("Select a feed item to read (strictly plain text; no HTML/scripts executed).")
        self.reader_meta.setTextFormat(Qt.TextFormat.PlainText)
        self.reader_meta.setStyleSheet("color:#9ca3af;font-size:11px;")
        self.btn_open_post = QPushButton("Open in Portal")
        self.btn_open_post.setEnabled(False)
        self.btn_open_post.clicked.connect(self._open_current_post)
        self.btn_toggle_read = QPushButton("Mark Unread")
        self.btn_toggle_read.setEnabled(False)
        self.btn_toggle_read.clicked.connect(self._toggle_current_read)
        reader_bar.addWidget(self.reader_meta, 1)
        reader_bar.addWidget(self.btn_open_post)
        reader_bar.addWidget(self.btn_toggle_read)
        reader_layout.addLayout(reader_bar)

        self.reader = QTextEdit()
        self.reader.setReadOnly(True)
        self.reader.setPlaceholderText("No feed entry selected.")
        reader_layout.addWidget(self.reader, 1)

        main_split.addWidget(top_split)
        main_split.addWidget(reader_panel)
        main_split.setSizes([270, 310])
        layout.addWidget(main_split, 1)

    def set_directory(self, contacts: list[dict], _peers: list[dict]) -> None:
        self._contacts = list(contacts)

    def set_private_client(self, active: bool) -> None:
        self._private_client = bool(active)
        self._sync_privacy_banner()

    def _sync_privacy_banner(self) -> None:
        if self.chk_offline.isChecked():
            self.privacy_label.setText("Offline mode active: all remote feed polling is paused.")
            self.chk_allow_private.setVisible(False)
            self.privacy_banner.show()
        elif self._private_client:
            self.privacy_label.setText(
                "Private Client template active: automatic remote peer feed polling is paused."
            )
            self.chk_allow_private.setVisible(True)
            self.privacy_banner.show()
        else:
            self.privacy_banner.hide()

    def _on_offline_toggled(self, checked: bool) -> None:
        self._store.set_setting("offline_mode", "1" if checked else "0")
        self._sync_privacy_banner()
        self.log_message.emit(f"[FEEDS] Offline mode {'ON (polling paused)' if checked else 'OFF'}.")

    def _on_allow_private_toggled(self, checked: bool) -> None:
        self._store.set_setting("allow_private_remote", "1" if checked else "0")

    def _suggestions(self) -> list[str]:
        out = ["local"]
        for c in self._contacts:
            alias = str(c.get("alias") or "").strip()
            if alias and alias not in out:
                out.append(alias)
        return out

    def refresh_feeds(self, silent: bool = False) -> None:
        subs = self._store.list_subscriptions()
        total_unread = self._store.unread_total()

        self.subs_tree.clear()
        all_item = QTreeWidgetItem(["All Feeds", str(total_unread), ""])
        all_item.setData(0, Qt.ItemDataRole.UserRole, None)
        if total_unread > 0:
            all_item.setForeground(1, QColor("#3b82f6"))
        self.subs_tree.addTopLevelItem(all_item)
        selected_tree_item = all_item

        for s in subs:
            unread = int(s.get("unread_count") or 0)
            if not s.get("enabled"):
                status = "paused"
            elif s.get("last_error"):
                err = str(s["last_error"])
                status = "blocked" if "blocked" in err else "err"
            elif s.get("last_success_at"):
                status = "ok"
            else:
                status = "new"
            it = QTreeWidgetItem([str(s["label"]), str(unread), status])
            it.setData(0, Qt.ItemDataRole.UserRole, int(s["id"]))
            it.setToolTip(
                0,
                f"agora://service/{s['target']}/{s['slug']}{s['feed_path']}\n"
                f"Every {s['poll_interval_sec']}s"
                + (f"\nLast error: {s['last_error']}" if s.get("last_error") else ""),
            )
            if unread > 0:
                it.setForeground(1, QColor("#3b82f6"))
            if status in ("err", "blocked"):
                it.setForeground(2, QColor("#e06c3a"))
            elif status == "ok":
                it.setForeground(2, QColor("#7ee787"))
            self.subs_tree.addTopLevelItem(it)
            if self._selected_sub_id == int(s["id"]):
                selected_tree_item = it

        self.subs_tree.setCurrentItem(selected_tree_item)
        has_sub = self._selected_sub_id is not None
        self.btn_sub_poll.setEnabled(has_sub)
        self.btn_sub_edit.setEnabled(has_sub)
        self.btn_sub_del.setEnabled(has_sub)

        self._render_items()
        self.unread_count_changed.emit(total_unread)

    def _render_items(self) -> None:
        sel_id = self._current_item.get("id") if self._current_item else None
        sort_col = self.items_tree.sortColumn()
        sort_order = self.items_tree.header().sortIndicatorOrder()
        if sort_col < 0:
            sort_col, sort_order = 3, Qt.SortOrder.DescendingOrder

        self.items_tree.setSortingEnabled(False)
        self.items_tree.clear()

        bold = QFont()
        bold.setBold(True)
        items = self._store.list_items(self._selected_sub_id)
        reselect = None
        for row in items:
            is_unread = not bool(row.get("read"))
            tag = "NEW" if is_unread else "READ"
            ts_val = safe_int(row.get("published_at"))
            it = _SortableItem([
                tag,
                str(row.get("sub_label") or ""),
                str(row.get("title") or "(untitled)"),
                fmt_ts(ts_val),
            ])
            it.setData(0, Qt.ItemDataRole.UserRole, row)
            it.setData(0, SORT_ROLE, 0 if is_unread else 1)
            it.setData(1, SORT_ROLE, str(row.get("sub_label") or "").lower())
            it.setData(2, SORT_ROLE, str(row.get("title") or "").lower())
            it.setData(3, SORT_ROLE, ts_val)
            if is_unread:
                it.setForeground(0, QColor("#3b82f6"))
                it.setFont(0, bold)
                it.setFont(2, bold)
            self.items_tree.addTopLevelItem(it)
            if sel_id and row.get("id") == sel_id:
                reselect = it

        self.items_tree.setSortingEnabled(True)
        self.items_tree.sortItems(sort_col, sort_order)
        if reselect is not None:
            self.items_tree.setCurrentItem(reselect)

    def _on_sub_selected(self, item: QTreeWidgetItem, _col: int = 0) -> None:
        self._selected_sub_id = item.data(0, Qt.ItemDataRole.UserRole)
        has_sub = self._selected_sub_id is not None
        self.btn_sub_poll.setEnabled(has_sub)
        self.btn_sub_edit.setEnabled(has_sub)
        self.btn_sub_del.setEnabled(has_sub)
        self._render_items()

    def _on_item_selected(self, item: QTreeWidgetItem, _col: int = 0) -> None:
        row = item.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(row, dict):
            return
        self._current_item = row
        safe_url = resolve_safe_post_url(str(row["sub_target"]), str(row["sub_slug"]), str(row.get("link") or ""))
        self.btn_open_post.setEnabled(safe_url is not None)
        self.btn_toggle_read.setEnabled(True)

        link_disp = str(row.get("link") or "(none)")
        link_note = f"Openable: {safe_url}" if safe_url else "External/inert link (not opened automatically)"
        text = (
            f"Title:   {row.get('title', '')}\n"
            f"Feed:    {row.get('sub_label', '')} ({row.get('sub_target', '')}/{row.get('sub_slug', '')})\n"
            f"Date:    {fmt_ts(safe_int(row.get('published_at')))}\n"
            f"Link:    {link_disp}\n"
            f"Status:  {link_note}\n"
            f"{'-' * 60}\n\n"
            f"{row.get('summary', '') or '(no summary text)'}"
        )
        self.reader.setPlainText(text)
        self.reader_meta.setText(f"{row.get('sub_label', '')} — plain-text view")

        if not bool(row.get("read")):
            self._store.mark_item_read(int(row["id"]), True)
            row["read"] = 1
            self.btn_toggle_read.setText("Mark Unread")
            self.refresh_feeds(silent=True)
        else:
            self.btn_toggle_read.setText("Mark Unread")

    def _open_current_post(self) -> None:
        if not self._current_item:
            return
        url = resolve_safe_post_url(
            str(self._current_item["sub_target"]),
            str(self._current_item["sub_slug"]),
            str(self._current_item.get("link") or ""),
        )
        if url:
            self.open_agora_url.emit(url)

    def _toggle_current_read(self) -> None:
        if not self._current_item:
            return
        new_read = not bool(self._current_item.get("read"))
        self._store.mark_item_read(int(self._current_item["id"]), new_read)
        self._current_item["read"] = 1 if new_read else 0
        self.btn_toggle_read.setText("Mark Unread" if new_read else "Mark Read")
        self.refresh_feeds(silent=True)

    def add_subscription_dialog(self) -> None:
        dlg = _FeedDialog(self, suggestions=self._suggestions())
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        vals = dlg.values()
        try:
            sub_id = self._store.add_subscription(**vals)
        except Exception as exc:
            QMessageBox.warning(self, "Could Not Subscribe", str(exc))
            return
        self._selected_sub_id = sub_id
        self.log_message.emit(f"[FEEDS] Subscribed to {vals['target']}/{vals['slug']}{vals['feed_path']}.")
        self.refresh_feeds(silent=True)
        self._start_poll([sub_id], is_auto=False)

    def edit_subscription_dialog(self) -> None:
        if self._selected_sub_id is None:
            return
        sub = self._store.get_subscription(self._selected_sub_id)
        if not sub:
            return
        dlg = _FeedDialog(self, existing=sub)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        vals = dlg.values()
        self._store.update_subscription(
            self._selected_sub_id,
            label=vals["label"],
            poll_interval_sec=vals["poll_interval_sec"],
            enabled=vals["enabled"],
        )
        self.refresh_feeds(silent=True)

    def remove_selected_subscription(self) -> None:
        if self._selected_sub_id is None:
            return
        sub = self._store.get_subscription(self._selected_sub_id)
        if not sub:
            return
        reply = QMessageBox.question(
            self,
            "Remove Feed",
            f"Unsubscribe from '{sub['label']}' and delete cached entries?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._store.delete_subscription(self._selected_sub_id)
        self._selected_sub_id = None
        self._current_item = None
        self.reader.clear()
        self.btn_open_post.setEnabled(False)
        self.btn_toggle_read.setEnabled(False)
        self.refresh_feeds(silent=True)

    def mark_all_read(self) -> None:
        self._store.mark_all_read(self._selected_sub_id)
        self.refresh_feeds(silent=True)

    def poll_now(self, *, all_subs: bool) -> None:
        if all_subs:
            ids = [int(s["id"]) for s in self._store.list_subscriptions() if s.get("enabled")]
        elif self._selected_sub_id is not None:
            ids = [self._selected_sub_id]
        else:
            ids = []
        if ids:
            self._start_poll(ids, is_auto=False)

    def _tick_due_polls(self) -> None:
        if self._worker is not None:
            return
        if self.chk_offline.isChecked():
            return
        due = self._store.due_subscriptions()
        if self._private_client:
            due = [s for s in due if s.get("target") == "local"]
        if due:
            self._start_poll([int(s["id"]) for s in due], is_auto=True)

    def _start_poll(self, sub_ids: list[int], *, is_auto: bool) -> None:
        if self._worker is not None or not sub_ids:
            return
        self.btn_poll_all.setEnabled(False)
        self.btn_sub_poll.setEnabled(False)
        worker = _FeedPollWorker(
            self._store,
            sub_ids,
            is_auto=is_auto,
            private_client=self._private_client,
        )
        worker.finished_batch.connect(lambda res: self._on_poll_done(res, is_auto=is_auto))
        self._worker = worker
        worker.start()

    def _on_poll_done(self, results: list[dict[str, Any]], *, is_auto: bool) -> None:
        if self._worker is not None:
            self._worker.wait(1000)
            self._worker = None
        self.btn_poll_all.setEnabled(True)
        for r in results:
            if r.get("ok"):
                if r.get("new_items", 0) > 0 or not is_auto:
                    self.log_message.emit(
                        f"[FEEDS] {r.get('label', r.get('sub_id'))}: {r.get('new_items', 0)} new item(s)"
                    )
            elif not is_auto or r.get("skipped") not in ("offline", "private_client"):
                self.log_message.emit(
                    f"[FEEDS] {r.get('label', r.get('sub_id'))}: {r.get('error', 'poll failed')}"
                )
        self.refresh_feeds(silent=True)

    def stop_polling(self) -> None:
        if hasattr(self, "_scheduler"):
            self._scheduler.stop()
        if self._worker is not None:
            self._worker.requestInterruption()
            self._worker.wait(2000)
            self._worker = None
