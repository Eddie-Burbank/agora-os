import datetime
import html
import uuid

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from portal.ipc import run_daemon_async
from portal.profile import default_username

STATE_POLL_MS = 1500


def _fmt_hhmm(ts: int) -> str:
    try:
        return datetime.datetime.fromtimestamp(int(ts)).strftime("%H:%M")
    except Exception:
        return "--:--"


class HostRoomDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Host Live Chat Room")
        self.resize(420, 230)
        layout = QVBoxLayout(self)

        form = QFormLayout()
        self.room_id_edit = QLineEdit()
        self.room_id_edit.setPlaceholderText("e.g. general, lounge, studio")
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("Optional display title")
        self.topic_edit = QLineEdit()
        self.topic_edit.setPlaceholderText("Optional short topic")
        self.chk_public = QCheckBox("Publicly discoverable by peers (respects Comms DND)")
        self.chk_public.setChecked(True)

        form.addRow("Room ID:", self.room_id_edit)
        form.addRow("Title:", self.title_edit)
        form.addRow("Topic:", self.topic_edit)
        form.addRow("", self.chk_public)
        layout.addLayout(form)

        note = QLabel("All messages stay in daemon RAM only and vanish when the room closes or daemon restarts.")
        note.setWordWrap(True)
        note.setStyleSheet("color:#888888;font-size:11px;")
        layout.addWidget(note)

        btns = QHBoxLayout()
        btns.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_create = QPushButton("Create Room")
        btn_create.clicked.connect(self.accept)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_create)
        layout.addLayout(btns)

    def result_fields(self) -> tuple[str, str, str, bool]:
        return (
            self.room_id_edit.text().strip(),
            self.title_edit.text().strip(),
            self.topic_edit.text().strip(),
            self.chk_public.isChecked(),
        )


class JoinRoomDialog(QDialog):
    def __init__(self, targets: list[tuple[str, str]], workers: list, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Join or Discover Chat Room")
        self.resize(480, 360)
        self._workers = workers

        layout = QVBoxLayout(self)

        form = QFormLayout()
        self.target_combo = QComboBox()
        self.target_combo.setEditable(True)
        for label, val in targets:
            self.target_combo.addItem(label, val)
        self.target_combo.lineEdit().setPlaceholderText("Saved alias or peer EndpointTicket...")

        self.room_edit = QLineEdit("general")
        self.room_edit.setPlaceholderText("Room ID (e.g. general)")
        form.addRow("Host Node:", self.target_combo)
        form.addRow("Room ID:", self.room_edit)
        layout.addLayout(form)

        disc_row = QHBoxLayout()
        self.btn_discover = QPushButton("Discover Public Rooms")
        self.btn_discover.clicked.connect(self._discover)
        self.disc_status = QLabel("Pick a host to list public rooms or enter a Room ID directly.")
        self.disc_status.setStyleSheet("color:#888888;font-size:11px;")
        disc_row.addWidget(self.btn_discover)
        disc_row.addWidget(self.disc_status, 1)
        layout.addLayout(disc_row)

        self.rooms_list = QListWidget()
        self.rooms_list.itemClicked.connect(self._pick_discovered)
        self.rooms_list.itemDoubleClicked.connect(self._pick_and_accept)
        layout.addWidget(self.rooms_list, 1)

        btns = QHBoxLayout()
        btns.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_join = QPushButton("Join Room")
        btn_join.clicked.connect(self.accept)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_join)
        layout.addLayout(btns)

    @staticmethod
    def _unpack_invite(raw: str) -> tuple[str, str]:
        text = raw.strip()
        if text.lower().startswith("agora://chat/"):
            rest = text[len("agora://chat/"):].lstrip("/")
            parts = rest.split("/", 1)
            host = parts[0].strip()
            room = parts[1].strip("/") if len(parts) > 1 else ""
            return host, room
        if text.lower().startswith("endpoint") and "/" in text:
            host, room = text.split("/", 1)
            return host.strip(), room.strip("/")
        if text.startswith("@"):
            return text[1:].strip(), ""
        return text, ""

    def _apply_invite_if_pasted(self):
        raw = self.target_combo.currentText().strip()
        if raw.lower().startswith("agora://chat/") or (raw.lower().startswith("endpoint") and "/" in raw):
            host, inv_room = self._unpack_invite(raw)
            if host:
                self.target_combo.setEditText(host)
            if inv_room:
                self.room_edit.setText(inv_room)

    def accept(self):
        self._apply_invite_if_pasted()
        super().accept()

    def _current_target(self) -> str:
        text = self.target_combo.currentText().strip()
        idx = self.target_combo.findText(text)
        if idx >= 0:
            data = self.target_combo.itemData(idx)
            if isinstance(data, str) and data:
                return data
        host, _ = self._unpack_invite(text)
        return host

    def _discover(self):
        self._apply_invite_if_pasted()
        target = self._current_target()
        if not target:
            self.disc_status.setText("Enter a saved alias or peer ticket first.")
            return
        self.btn_discover.setEnabled(False)
        self.disc_status.setText("Querying host over QUIC...")
        self.rooms_list.clear()

        def _on_disc(resp):
            self.btn_discover.setEnabled(True)
            if not resp.get("ok"):
                self.disc_status.setText(f"Failed: {resp.get('error', 'unknown')}")
                return
            rooms = resp.get("rooms", [])
            if not rooms:
                self.disc_status.setText("No public chat rooms hosted on that node.")
                return
            self.disc_status.setText(f"Found {len(rooms)} public room(s).")
            for r in rooms:
                rid = r.get("room_id", "")
                title = r.get("title", f"#{rid}")
                cnt = r.get("member_count", 0)
                topic = r.get("topic", "")
                line = f"#{rid} — {title} ({cnt} online)" + (f"  |  {topic}" if topic else "")
                item = QListWidgetItem(line)
                item.setData(Qt.ItemDataRole.UserRole, rid)
                self.rooms_list.addItem(item)

        run_daemon_async(self._workers, {"cmd": "chat_discover", "target": target}, _on_disc)

    def _pick_discovered(self, item: QListWidgetItem):
        rid = item.data(Qt.ItemDataRole.UserRole)
        if rid:
            self.room_edit.setText(str(rid))

    def _pick_and_accept(self, item: QListWidgetItem):
        self._pick_discovered(item)
        self.accept()

    def result_fields(self) -> tuple[str, str]:
        return self._current_target(), self.room_edit.text().strip()


class ChatTab(QWidget):
    """RAM-only Live P2P Chat Rooms (Host & Join) backed by agora-daemon."""
    log_message = pyqtSignal(str)
    activate_tab = pyqtSignal()
    mail_requested = pyqtSignal(str, str)
    save_contact_requested = pyqtSignal(dict)
    block_node_requested = pyqtSignal(str, str)
    unread_count_changed = pyqtSignal(int)

    def __init__(self, username: str | None = None, parent=None):
        super().__init__(parent)
        self.my_endpoint_id = ""
        self.my_ticket = ""
        self.my_username = username or default_username()
        self._contacts_by_id: dict[str, dict] = {}
        self._peers_by_id: dict[str, dict] = {}
        self._rooms_by_key: dict[str, dict] = {}
        self._active_key: str | None = None
        self._seen_seq: dict[str, int] = {}
        self._reset_seen: dict[str, int] = {}
        self._tab_active = False
        self._last_unread = -1
        self._last_render_sig = None
        self._state_loading = False
        self._workers: list = []

        self._build_ui()

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(STATE_POLL_MS)
        self._poll_timer.timeout.connect(self.refresh_state)
        self._poll_timer.start()

    def stop_polling(self):
        self._poll_timer.stop()

    def set_identity(self, endpoint_id: str, ticket: str):
        self.my_endpoint_id = endpoint_id
        self.my_ticket = ticket

    def set_username(self, username: str):
        self.my_username = username or default_username()

    def set_directory(self, contacts: list[dict], peers: list[dict]):
        self._contacts_by_id = {c["endpoint_id"]: c for c in contacts if c.get("endpoint_id")}
        self._peers_by_id = {p["endpoint_id"]: p for p in peers if p.get("endpoint_id")}
        self._last_render_sig = None

    def set_tab_active(self, active: bool):
        self._tab_active = bool(active)
        if active and self._active_key and self._active_key in self._rooms_by_key:
            self._seen_seq[self._active_key] = int(self._rooms_by_key[self._active_key].get("last_seq", 0))
            self._emit_unread()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # --- Left Sidebar: Hosted + Joined Rooms ---
        left = QWidget()
        l_layout = QVBoxLayout(left)
        l_layout.setContentsMargins(4, 4, 4, 4)

        lbl_hosted = QLabel("HOSTED ROOMS (RAM)")
        lbl_hosted.setObjectName("sectionHeader")
        l_layout.addWidget(lbl_hosted)

        self.hosted_list = QListWidget()
        self.hosted_list.itemClicked.connect(lambda it: self._select_room(it.data(Qt.ItemDataRole.UserRole)))
        l_layout.addWidget(self.hosted_list, 1)

        host_btns = QHBoxLayout()
        btn_host = QPushButton("+ Host Room")
        btn_host.clicked.connect(self.open_host_dialog)
        self.btn_close_room = QPushButton("Close")
        self.btn_close_room.setObjectName("dangerButton")
        self.btn_close_room.setEnabled(False)
        self.btn_close_room.clicked.connect(self.close_selected_room)
        host_btns.addWidget(btn_host)
        host_btns.addWidget(self.btn_close_room)
        l_layout.addLayout(host_btns)

        lbl_joined = QLabel("JOINED PEER ROOMS")
        lbl_joined.setObjectName("sectionHeader")
        l_layout.addWidget(lbl_joined)

        self.joined_list = QListWidget()
        self.joined_list.itemClicked.connect(lambda it: self._select_room(it.data(Qt.ItemDataRole.UserRole)))
        l_layout.addWidget(self.joined_list, 1)

        join_btns = QHBoxLayout()
        btn_join = QPushButton("+ Join / Discover")
        btn_join.clicked.connect(self.open_join_dialog)
        self.btn_leave_room = QPushButton("Leave")
        self.btn_leave_room.setObjectName("dangerButton")
        self.btn_leave_room.setEnabled(False)
        self.btn_leave_room.clicked.connect(self.leave_selected_room)
        join_btns.addWidget(btn_join)
        join_btns.addWidget(self.btn_leave_room)
        l_layout.addLayout(join_btns)

        # --- Center Pane: Header, Transcript & Input ---
        center = QWidget()
        c_layout = QVBoxLayout(center)
        c_layout.setContentsMargins(6, 4, 6, 4)

        hdr_row = QHBoxLayout()
        hdr_text = QVBoxLayout()
        hdr_text.setSpacing(1)
        self.room_title_lbl = QLabel("No room selected")
        self.room_title_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.room_title_lbl.setStyleSheet("font-weight:bold;font-size:15px;color:#35a854;")
        self.room_topic_lbl = QLabel("Host a room on this node or join a friend's room over QUIC.")
        self.room_topic_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.room_topic_lbl.setStyleSheet("color:#888888;font-size:11px;")
        hdr_text.addWidget(self.room_title_lbl)
        hdr_text.addWidget(self.room_topic_lbl)

        self.room_status_lbl = QLabel("")
        self.room_status_lbl.setStyleSheet("color:#888888;font-family:monospace;font-size:11px;")
        self.btn_copy_invite = QPushButton("Copy Invite")
        self.btn_copy_invite.setEnabled(False)
        self.btn_copy_invite.clicked.connect(self.copy_invite_link)

        hdr_row.addLayout(hdr_text, 1)
        hdr_row.addWidget(self.room_status_lbl)
        hdr_row.addWidget(self.btn_copy_invite)
        c_layout.addLayout(hdr_row)

        self.transcript = QTextEdit()
        self.transcript.setReadOnly(True)
        self.transcript.setPlaceholderText("Messages appear here (RAM-only, escaped plain text)...")
        c_layout.addWidget(self.transcript, 1)

        msg_row = QHBoxLayout()
        self.msg_input = QLineEdit()
        self.msg_input.setMaxLength(2000)
        self.msg_input.setPlaceholderText("Write a message... (Enter to send)")
        self.msg_input.setEnabled(False)
        self.msg_input.returnPressed.connect(self.send_message)
        self.btn_send = QPushButton("Send")
        self.btn_send.setEnabled(False)
        self.btn_send.clicked.connect(self.send_message)
        msg_row.addWidget(self.msg_input, 1)
        msg_row.addWidget(self.btn_send)
        c_layout.addLayout(msg_row)

        # --- Right Sidebar: Members & Actions ---
        right = QWidget()
        r_layout = QVBoxLayout(right)
        r_layout.setContentsMargins(4, 4, 4, 4)

        self.lbl_members = QLabel("MEMBERS (0)")
        self.lbl_members.setObjectName("sectionHeader")
        r_layout.addWidget(self.lbl_members)

        self.members_list = QListWidget()
        self.members_list.itemSelectionChanged.connect(self._update_member_buttons)
        r_layout.addWidget(self.members_list, 1)

        self.btn_member_mail = QPushButton("Mail")
        self.btn_member_save = QPushButton("Save Contact")
        self.btn_member_block = QPushButton("Block")
        self.btn_member_kick = QPushButton("Kick (Host)")
        self.btn_member_kick.setObjectName("dangerButton")

        self.btn_member_mail.clicked.connect(self._mail_selected_member)
        self.btn_member_save.clicked.connect(self._save_selected_member)
        self.btn_member_block.clicked.connect(self._block_selected_member)
        self.btn_member_kick.clicked.connect(self._kick_selected_member)

        for b in (self.btn_member_mail, self.btn_member_save, self.btn_member_block, self.btn_member_kick):
            b.setEnabled(False)
            r_layout.addWidget(b)

        splitter.addWidget(left)
        splitter.addWidget(center)
        splitter.addWidget(right)
        splitter.setSizes([235, 560, 195])
        layout.addWidget(splitter)

    # --- Formatting helpers ---
    def _display_sender(self, eid: str, handle: str = "") -> str:
        if eid == self.my_endpoint_id:
            return f"{self.my_username} (you)"
        c = self._contacts_by_id.get(eid) if eid else None
        if c and c.get("alias"):
            return f"@{c['alias']}"
        if handle:
            return f"~{handle} [{eid[:6]}]" if eid else f"~{handle}"
        return f"[{eid[:8]}]" if eid else "unknown"

    def _display_host(self, room: dict) -> str:
        if room.get("is_host"):
            return "local"
        hid = room.get("host_id", "")
        c = self._contacts_by_id.get(hid) if hid else None
        if c and c.get("alias"):
            return f"@{c['alias']}"
        return str(room.get("host_label") or hid[:8] or "peer")

    def _room_unread(self, room: dict) -> int:
        key = room["room_key"]
        if self._tab_active and key == self._active_key:
            return 0
        seen = self._seen_seq.get(key, 0)
        return sum(
            1 for m in room.get("messages", [])
            if m.get("seq", 0) > seen
            and m.get("kind") == "chat"
            and m.get("sender_id") != self.my_endpoint_id
        )

    def _emit_unread(self):
        total = sum(self._room_unread(r) for r in self._rooms_by_key.values())
        if total != self._last_unread:
            self._last_unread = total
            self.unread_count_changed.emit(total)

    # --- Room actions ---
    def open_host_dialog(self):
        dlg = HostRoomDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        rid, title, topic, public = dlg.result_fields()
        if not rid:
            return

        def _on_created(resp):
            if not resp.get("ok"):
                self.log_message.emit(f"[ERR] Host room failed: {resp.get('error')}")
                return
            room = resp["room"]
            key = room["room_key"]
            self._seen_seq[key] = int(room.get("last_seq", 0))
            self._active_key = key
            self.log_message.emit(f"[CHAT] Hosting #{room['room_id']} (RAM-only, public={room['public']})")
            self.refresh_state()

        run_daemon_async(
            self._workers,
            {"cmd": "chat_create", "room_id": rid, "title": title, "topic": topic, "public": public},
            _on_created,
        )

    def open_join_dialog(self):
        targets: list[tuple[str, str]] = []
        seen: set[str] = {self.my_endpoint_id} if self.my_endpoint_id else set()
        for eid, c in sorted(self._contacts_by_id.items(), key=lambda kv: kv[1].get("alias", "").lower()):
            if eid in seen:
                continue
            seen.add(eid)
            alias = c.get("alias") or eid[:8]
            targets.append((f"Contact: @{alias}", alias))
        for eid, p in self._peers_by_id.items():
            if eid in seen or p.get("block_scope") == "all":
                continue
            seen.add(eid)
            lbl = p.get("handle") or eid[:10]
            targets.append((f"Peer: ~{lbl}", p.get("ticket") or eid))

        dlg = JoinRoomDialog(targets, self._workers, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        target, room_id = dlg.result_fields()
        if target and room_id:
            self.join_target(target, room_id)

    def join_target(self, target: str, room_id: str = "general"):
        self.activate_tab.emit()
        self.log_message.emit(f"[CHAT] Joining #{room_id} on {target[:20]}...")

        def _on_join(resp):
            if not resp.get("ok"):
                self.log_message.emit(f"[ERR] Join chat failed: {resp.get('error')}")
                return
            key = resp["room_key"]
            self._seen_seq[key] = int(resp.get("last_seq", 0))
            self._active_key = key
            self.log_message.emit(f"[CHAT] Joined room {key}")
            self.refresh_state()

        run_daemon_async(
            self._workers,
            {"cmd": "chat_join", "target": target, "room_id": room_id},
            _on_join,
        )

    def close_selected_room(self):
        room = self._rooms_by_key.get(self._active_key or "")
        if not room or not room.get("is_host"):
            return
        rid = room["room_id"]
        confirm = QMessageBox.question(
            self,
            "Close Hosted Room",
            f"Close #{rid} and wipe its RAM message buffer for everyone?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        def _on_closed(resp):
            if resp.get("ok"):
                self.log_message.emit(f"[CHAT] Closed hosted room #{rid}.")
                self._rooms_by_key.pop(room["room_key"], None)
                self._seen_seq.pop(room["room_key"], None)
                self._active_key = None
                self._last_render_sig = None
                self.refresh_state()
            else:
                self.log_message.emit(f"[ERR] Close room failed: {resp.get('error')}")

        run_daemon_async(self._workers, {"cmd": "chat_close", "room_id": rid}, _on_closed)

    def leave_selected_room(self):
        room = self._rooms_by_key.get(self._active_key or "")
        if not room or room.get("is_host"):
            return
        key = room["room_key"]
        rid = room["room_id"]

        def _on_left(resp):
            if resp.get("ok"):
                self.log_message.emit(f"[CHAT] Left #{rid}.")
                self._rooms_by_key.pop(key, None)
                self._seen_seq.pop(key, None)
                self._active_key = None
                self._last_render_sig = None
                self.refresh_state()
            else:
                self.log_message.emit(f"[ERR] Leave failed: {resp.get('error')}")

        run_daemon_async(self._workers, {"cmd": "chat_leave", "room_key": key}, _on_left)

    def copy_invite_link(self):
        room = self._rooms_by_key.get(self._active_key or "")
        if not room:
            return
        target = room.get("host_ticket") or self.my_ticket
        if not target:
            return
        link = f"agora://chat/{target}/{room['room_id']}"
        QApplication.clipboard().setText(link)
        self.log_message.emit(f"[CHAT] Invite link copied for #{room['room_id']}.")

    def send_message(self):
        room = self._rooms_by_key.get(self._active_key or "")
        if not room:
            return
        text = self.msg_input.text().strip()
        if not text:
            return
        self.btn_send.setEnabled(False)
        key = room["room_key"]
        cid = uuid.uuid4().hex

        def _on_sent(resp):
            self.btn_send.setEnabled(not room.get("closed", False))
            if resp.get("ok"):
                self.msg_input.clear()
                self.refresh_state()
            else:
                self.log_message.emit(f"[ERR] Chat send failed: {resp.get('error')}")

        run_daemon_async(
            self._workers,
            {"cmd": "chat_send", "room_key": key, "text": text, "client_msg_id": cid},
            _on_sent,
        )

    # --- State Sync & Rendering ---
    def refresh_state(self):
        if self._state_loading:
            return
        self._state_loading = True

        def _on_state(resp):
            self._state_loading = False
            if not resp.get("ok"):
                return
            all_rooms = list(resp.get("hosted", [])) + list(resp.get("joined", []))
            self._rooms_by_key = {r["room_key"]: r for r in all_rooms}

            for r in all_rooms:
                key = r["room_key"]
                rc = int(r.get("reset_counter", 0))
                if rc != self._reset_seen.get(key, 0):
                    self._reset_seen[key] = rc
                    self._seen_seq[key] = 0
                elif key not in self._seen_seq:
                    self._seen_seq[key] = int(r.get("last_seq", 0))

            if self._active_key not in self._rooms_by_key:
                self._active_key = all_rooms[0]["room_key"] if all_rooms else None
                self._last_render_sig = None

            if self._tab_active and self._active_key and self._active_key in self._rooms_by_key:
                self._seen_seq[self._active_key] = int(self._rooms_by_key[self._active_key].get("last_seq", 0))

            self._render_room_lists(resp.get("hosted", []), resp.get("joined", []))
            self._render_active_room()
            self._emit_unread()

        run_daemon_async(self._workers, {"cmd": "chat_state"}, _on_state)

    def _select_room(self, room_key: str):
        if not room_key or room_key not in self._rooms_by_key:
            return
        self._active_key = room_key
        if self._tab_active:
            self._seen_seq[room_key] = int(self._rooms_by_key[room_key].get("last_seq", 0))
        self._last_render_sig = None
        self._render_active_room()
        self._emit_unread()

    def _render_room_lists(self, hosted: list[dict], joined: list[dict]):
        self.hosted_list.blockSignals(True)
        self.hosted_list.clear()
        for r in hosted:
            u = self._room_unread(r)
            vis = "pub" if r.get("public") else "priv"
            badge = f" ({u})" if u else ""
            item = QListWidgetItem(f"#{r['room_id']} [{vis}]{badge}")
            item.setData(Qt.ItemDataRole.UserRole, r["room_key"])
            self.hosted_list.addItem(item)
            if r["room_key"] == self._active_key:
                self.hosted_list.setCurrentItem(item)
        self.hosted_list.blockSignals(False)

        self.joined_list.blockSignals(True)
        self.joined_list.clear()
        for r in joined:
            u = self._room_unread(r)
            host = self._display_host(r)
            st = "CLOSED" if r.get("closed") else ("OFF" if not r.get("connected") else "")
            st_tag = f" [{st}]" if st else ""
            badge = f" ({u})" if u else ""
            item = QListWidgetItem(f"#{r['room_id']} ({host}){st_tag}{badge}")
            item.setData(Qt.ItemDataRole.UserRole, r["room_key"])
            self.joined_list.addItem(item)
            if r["room_key"] == self._active_key:
                self.joined_list.setCurrentItem(item)
        self.joined_list.blockSignals(False)

    def _render_active_room(self):
        room = self._rooms_by_key.get(self._active_key or "")
        if not room:
            self.room_title_lbl.setText("No room selected")
            self.room_topic_lbl.setText("Host a room on this node or join a friend's room over QUIC.")
            self.room_status_lbl.setText("")
            self.btn_close_room.setEnabled(False)
            self.btn_leave_room.setEnabled(False)
            self.btn_copy_invite.setEnabled(False)
            self.msg_input.setEnabled(False)
            self.btn_send.setEnabled(False)
            self.transcript.clear()
            self.members_list.clear()
            self.lbl_members.setText("MEMBERS (0)")
            self._update_member_buttons()
            return

        is_host = bool(room.get("is_host"))
        is_closed = bool(room.get("closed"))
        connected = bool(room.get("connected"))
        self.btn_close_room.setEnabled(is_host)
        self.btn_leave_room.setEnabled(not is_host)
        self.btn_copy_invite.setEnabled(bool(room.get("host_ticket") or self.my_ticket))
        self.msg_input.setEnabled(not is_closed)
        self.btn_send.setEnabled(not is_closed)

        self.room_title_lbl.setText(f"#{room['room_id']} — {room.get('title') or room['room_id']}")
        self.room_topic_lbl.setText(room.get("topic") or ("Hosted locally (RAM-only)." if is_host else f"Hosted by {self._display_host(room)}"))

        if is_host:
            self.room_status_lbl.setText("HOSTING")
            self.room_status_lbl.setStyleSheet("color:#35a854;font-family:monospace;font-size:11px;")
        elif is_closed:
            self.room_status_lbl.setText(room.get("error") or "CLOSED")
            self.room_status_lbl.setStyleSheet("color:#d9534f;font-family:monospace;font-size:11px;")
        elif connected:
            self.room_status_lbl.setText("CONNECTED")
            self.room_status_lbl.setStyleSheet("color:#35a854;font-family:monospace;font-size:11px;")
        else:
            self.room_status_lbl.setText("RECONNECTING")
            self.room_status_lbl.setStyleSheet("color:#f0ad4e;font-family:monospace;font-size:11px;")

        msgs = room.get("messages", [])
        members = room.get("members", [])
        sig = (
            room["room_key"],
            len(msgs),
            room.get("last_seq", 0),
            connected,
            is_closed,
            tuple((m.get("endpoint_id"), m.get("handle")) for m in members),
        )
        if sig == self._last_render_sig:
            return
        switched_room = not self._last_render_sig or self._last_render_sig[0] != room["room_key"]
        self._last_render_sig = sig

        sb = self.transcript.verticalScrollBar()
        was_bottom = switched_room or (sb.value() >= sb.maximum() - 24)
        prev_val = sb.value()

        chunks = []
        for m in msgs:
            t_str = _fmt_hhmm(m.get("ts", 0))
            raw_text = html.escape(str(m.get("text", ""))).replace("\n", "<br>")
            if m.get("kind") == "system":
                chunks.append(
                    f"<div style='color:#888888;font-style:italic;font-size:12px;margin:2px 0;'>"
                    f"[{t_str}] * {raw_text}</div>"
                )
            else:
                sid = str(m.get("sender_id", ""))
                s_disp = html.escape(self._display_sender(sid, str(m.get("sender_handle", ""))))
                color = "#35a854" if sid == self.my_endpoint_id else (
                    "#5cb85c" if sid in self._contacts_by_id else "#6cb4ee"
                )
                chunks.append(
                    f"<div style='margin:3px 0;'>"
                    f"<span style='color:#666666;font-family:monospace;font-size:11px;'>[{t_str}]</span> "
                    f"<b style='color:{color};'>{s_disp}:</b> "
                    f"<span style='color:#e0e0e0;'>{raw_text}</span></div>"
                )

        body = "".join(chunks) or "<div style='color:#666666;'>No messages yet.</div>"
        self.transcript.setHtml(
            f"<div style='background:#1a1a1a;color:#e0e0e0;font-family:sans-serif;font-size:13px;'>{body}</div>"
        )
        sb.setValue(sb.maximum() if was_bottom else prev_val)

        # Update member sidebar preserving selection by endpoint_id
        prev_sel = self._selected_member()
        prev_eid = prev_sel.get("endpoint_id") if prev_sel else None
        self.lbl_members.setText(f"MEMBERS ({len(members)})")
        self.members_list.blockSignals(True)
        self.members_list.clear()
        for m in members:
            eid = str(m.get("endpoint_id", ""))
            star = "* " if m.get("is_host") else ""
            item = QListWidgetItem(f"{star}{self._display_sender(eid, str(m.get('handle', '')))}")
            item.setData(Qt.ItemDataRole.UserRole, m)
            self.members_list.addItem(item)
            if prev_eid and eid == prev_eid:
                self.members_list.setCurrentItem(item)
        self.members_list.blockSignals(False)
        self._update_member_buttons()

    def _selected_member(self) -> dict | None:
        item = self.members_list.currentItem()
        if not item:
            return None
        data = item.data(Qt.ItemDataRole.UserRole)
        return data if isinstance(data, dict) else None

    def _update_member_buttons(self):
        m = self._selected_member()
        room = self._rooms_by_key.get(self._active_key or "")
        valid = bool(m and m.get("endpoint_id"))
        is_self = valid and m.get("endpoint_id") == self.my_endpoint_id
        is_host = bool(room and room.get("is_host"))
        self.btn_member_mail.setEnabled(valid and not is_self)
        self.btn_member_save.setEnabled(valid and not is_self)
        self.btn_member_block.setEnabled(valid and not is_self)
        self.btn_member_kick.setEnabled(valid and not is_self and is_host)

    def _mail_selected_member(self):
        m = self._selected_member()
        if not m:
            return
        eid = str(m.get("endpoint_id", ""))
        c = self._contacts_by_id.get(eid)
        target = (c["alias"] if c else "") or m.get("ticket", "")
        if target:
            self.mail_requested.emit(target, "main")

    def _save_selected_member(self):
        m = self._selected_member()
        if not m:
            return
        eid = str(m.get("endpoint_id", ""))
        c = self._contacts_by_id.get(eid)
        self.save_contact_requested.emit({
            "endpoint_id": eid,
            "ticket": m.get("ticket", ""),
            "alias": (c["alias"] if c else "") or m.get("handle", ""),
            "handle": m.get("handle", ""),
        })

    def _block_selected_member(self):
        m = self._selected_member()
        if not m:
            return
        eid = str(m.get("endpoint_id", ""))
        lbl = self._display_sender(eid, str(m.get("handle", "")))
        self.block_node_requested.emit(eid, lbl)

    def _kick_selected_member(self):
        m = self._selected_member()
        room = self._rooms_by_key.get(self._active_key or "")
        if not m or not room or not room.get("is_host"):
            return
        eid = str(m.get("endpoint_id", ""))
        rid = room["room_id"]

        def _on_kick(resp):
            if resp.get("ok"):
                self.log_message.emit(f"[CHAT] Kicked {eid[:8]} from #{rid}.")
                self.refresh_state()
            else:
                self.log_message.emit(f"[ERR] Kick failed: {resp.get('error')}")

        run_daemon_async(self._workers, {"cmd": "chat_kick", "room_id": rid, "endpoint_id": eid}, _on_kick)