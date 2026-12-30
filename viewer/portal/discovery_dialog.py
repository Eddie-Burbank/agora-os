"""Opt-in decentralized agora-card Node Discovery dialog for Agora Portal."""

from __future__ import annotations

import sys
from typing import Any

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from portal.ipc import fmt_ts, run_daemon_async, safe_int

STYLE = """
QDialog#discDialog { background:#0d0d0f; color:#e4e4e7; font-family:"Inter","DejaVu Sans",sans-serif; font-size:12px; }
QLabel#title { color:#f4f4f5; font-size:15px; font-weight:700; }
QLabel#muted { color:#9ca3af; font-size:11px; }
QFrame#warnBox { background:#181310; border:1px solid #e06c3a; border-left:4px solid #e06c3a; border-radius:2px; }
QLabel#warnText { color:#f2a079; font-size:11px; }
QFrame#lockBox { background:#261414; border:1px solid #8b2c2c; border-left:4px solid #ff7b72; border-radius:2px; }
QLabel#lockText { color:#ff7b72; font-size:11px; font-weight:600; }
QTableWidget { background:#121212; alternate-background-color:#16161a; color:#e4e4e7; border:1px solid #26262a; gridline-color:#222226; selection-background-color:#1f2b22; }
QHeaderView::section { background:#181818; color:#9ca3af; border:none; border-right:1px solid #26262a; border-bottom:1px solid #26262a; padding:5px 7px; font-weight:600; font-size:11px; }
QPlainTextEdit, QSpinBox { background:#181818; color:#f4f4f5; border:1px solid #2e2e33; padding:4px 6px; border-radius:2px; font-family:"JetBrains Mono","DejaVu Sans Mono",monospace; font-size:11px; }
QPushButton { background:#181818; border:1px solid #33333a; padding:5px 11px; color:#e4e4e7; font-weight:600; border-radius:2px; }
QPushButton:hover:enabled { background:#222228; border-color:#52525b; }
QPushButton:disabled { color:#52525b; border-color:#222226; background:#121212; }
QPushButton#primary { background:#1a3b24; border:1px solid #35a854; color:#7ee787; }
QPushButton#primary:hover:enabled { background:#235231; border-color:#7ee787; }
QPushButton#danger { background:#2b1414; border:1px solid #8b2c2c; color:#ff7b72; }
"""


class DiscoveryDialog(QDialog):
    log_message = pyqtSignal(str)
    open_service_requested = pyqtSignal(str)
    save_contact_requested = pyqtSignal(dict)
    block_node_requested = pyqtSignal(str, str)

    def __init__(self, *, private_client: bool = False, parent=None, auto_load: bool = True) -> None:
        super().__init__(parent)
        self.setObjectName("discDialog")
        self.setWindowTitle("Agora OS — Decentralized Node Discovery (agora-card)")
        self.resize(840, 620)
        self.setStyleSheet(STYLE)
        self._private_client = bool(private_client)
        self._was_enabled = False
        self._was_dht = False
        self._workers: list = []
        self._build_ui()
        if auto_load:
            self.refresh_all()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        hdr = QLabel("NODE DISCOVERY // OPT-IN agora-card DIRECTORY")
        hdr.setObjectName("title")
        root.addWidget(hdr)

        warn = QFrame()
        warn.setObjectName("warnBox")
        wl = QVBoxLayout(warn)
        wl.setContentsMargins(9, 6, 9, 6)
        wtxt = QLabel(
            "Privacy Disclosure (THREAT_MODEL §4.1): Agoranet (iroh QUIC) is NOT an anonymity network. "
            "Opting in publishes your EndpointTicket (relay/IP metadata), username, short bio, and public QUIC service slugs. "
            "Tor v3 .onion addresses are intentionally excluded. Enabling Mainline DHT (BEP-5) also sends your exit IP and "
            "UDP port to public BitTorrent DHT nodes."
        )
        wtxt.setObjectName("warnText")
        wtxt.setTextFormat(Qt.TextFormat.PlainText)
        wtxt.setWordWrap(True)
        wl.addWidget(wtxt)
        root.addWidget(warn)

        self.lock_frame = QFrame()
        self.lock_frame.setObjectName("lockBox")
        ll = QVBoxLayout(self.lock_frame)
        ll.setContentsMargins(9, 6, 9, 6)
        ltxt = QLabel("Locked OFF: Private Client template is active. Switch Node Template to opt in.")
        ltxt.setObjectName("lockText")
        ltxt.setTextFormat(Qt.TextFormat.PlainText)
        ll.addWidget(ltxt)
        self.lock_frame.setVisible(self._private_client)
        root.addWidget(self.lock_frame)

        opts_row = QHBoxLayout()
        self.chk_enabled = QCheckBox("Enable agora-card Discovery")
        self.chk_enabled.toggled.connect(self._sync_enabled_controls)
        self.chk_lan = QCheckBox("LAN Multicast (239.255.77.88:44788)")
        self.chk_dht = QCheckBox("Mainline DHT (BEP-5, public IP)")
        self.spin_interval = QSpinBox()
        self.spin_interval.setRange(30, 600)
        self.spin_interval.setSingleStep(30)
        self.spin_interval.setSuffix("s")
        self.spin_interval.setValue(60)
        opts_row.addWidget(self.chk_enabled)
        opts_row.addWidget(self.chk_lan)
        opts_row.addWidget(self.chk_dht)
        opts_row.addStretch(1)
        opts_row.addWidget(QLabel("Interval:"))
        opts_row.addWidget(self.spin_interval)
        root.addLayout(opts_row)

        lbl_bs = QLabel("Optional agora/1 PEX Bootstrap Peers (one EndpointTicket or alias per line, max 16):")
        lbl_bs.setObjectName("muted")
        lbl_bs.setTextFormat(Qt.TextFormat.PlainText)
        root.addWidget(lbl_bs)

        self.bootstrap_edit = QPlainTextEdit()
        self.bootstrap_edit.setMaximumHeight(68)
        self.bootstrap_edit.setPlaceholderText("endpoint... or saved-contact-alias")
        root.addWidget(self.bootstrap_edit)

        ctl_row = QHBoxLayout()
        self.status_lbl = QLabel("Status: loading...")
        self.status_lbl.setObjectName("muted")
        self.status_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.btn_save = QPushButton("Save Settings")
        self.btn_save.setObjectName("primary")
        self.btn_save.clicked.connect(self.save_settings)
        self.btn_sync = QPushButton("Sync Now")
        self.btn_sync.clicked.connect(self.sync_now)
        self.btn_refresh = QPushButton("Refresh")
        self.btn_refresh.clicked.connect(self.refresh_all)
        ctl_row.addWidget(self.status_lbl, 1)
        ctl_row.addWidget(self.btn_save)
        ctl_row.addWidget(self.btn_sync)
        ctl_row.addWidget(self.btn_refresh)
        root.addLayout(ctl_row)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Handle", "Node ID", "Services", "Source", "Seen"])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        hv = self.table.horizontalHeader()
        hv.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hv.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hv.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hv.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hv.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._sync_row_btns)
        root.addWidget(self.table, 1)

        row_btns = QHBoxLayout()
        self.btn_open_card = QPushButton("Open Card")
        self.btn_open_card.setObjectName("primary")
        self.btn_open_card.clicked.connect(self._open_selected_card)
        self.btn_save_contact = QPushButton("Save Contact")
        self.btn_save_contact.clicked.connect(self._save_selected_contact)
        self.btn_block = QPushButton("Block Node")
        self.btn_block.setObjectName("danger")
        self.btn_block.clicked.connect(self._block_selected_node)
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.close)
        row_btns.addWidget(self.btn_open_card)
        row_btns.addWidget(self.btn_save_contact)
        row_btns.addWidget(self.btn_block)
        row_btns.addStretch(1)
        row_btns.addWidget(btn_close)
        root.addLayout(row_btns)

        self._sync_enabled_controls()
        self._sync_row_btns()

    def _sync_enabled_controls(self) -> None:
        locked = self._private_client
        en = (not locked) and self.chk_enabled.isChecked()
        self.lock_frame.setVisible(locked)
        self.chk_enabled.setEnabled(not locked)
        self.chk_lan.setEnabled(en)
        self.chk_dht.setEnabled(en)
        self.spin_interval.setEnabled(not locked)
        self.bootstrap_edit.setEnabled(not locked)
        self.btn_save.setEnabled(not locked)
        self.btn_sync.setEnabled(en)

    def _selected_entry(self) -> dict[str, Any] | None:
        items = self.table.selectedItems()
        if not items:
            return None
        data = self.table.item(items[0].row(), 0).data(Qt.ItemDataRole.UserRole)
        return data if isinstance(data, dict) else None

    def _sync_row_btns(self) -> None:
        has = self._selected_entry() is not None
        self.btn_open_card.setEnabled(has)
        self.btn_save_contact.setEnabled(has)
        self.btn_block.setEnabled(has)

    def refresh_all(self) -> None:
        def _on_status(resp: dict[str, Any]) -> None:
            if not resp.get("ok"):
                self.status_lbl.setText(f"Status error: {resp.get('error')}")
                return
            self._private_client = bool(resp.get("private_client", False))
            self._was_enabled = bool(resp.get("enabled", False))
            self._was_dht = bool(resp.get("dht_enabled", False))
            self.chk_enabled.blockSignals(True)
            self.chk_enabled.setChecked(self._was_enabled)
            self.chk_enabled.blockSignals(False)
            self.chk_lan.setChecked(bool(resp.get("lan_enabled", False)))
            self.chk_dht.setChecked(self._was_dht)
            self.spin_interval.setValue(int(resp.get("announce_interval_sec") or 60))
            self.bootstrap_edit.setPlainText("\n".join(resp.get("bootstrap_peers") or []))
            state_txt = "ACTIVE" if resp.get("active") else ("LOCKED (Private Client)" if self._private_client else "OFF")
            adv_txt = "advertising" if resp.get("advertising") else "not advertising"
            self.status_lbl.setText(f"State: {state_txt} ({adv_txt})  •  Cached: {resp.get('cached_count', 0)}")
            self._sync_enabled_controls()

        def _on_list(resp: dict[str, Any]) -> None:
            if not resp.get("ok"):
                return
            entries = resp.get("entries") or []
            self.table.setRowCount(len(entries))
            for r, ent in enumerate(entries):
                uname = QTableWidgetItem(str(ent.get("username") or "agora"))
                uname.setData(Qt.ItemDataRole.UserRole, ent)
                nid = QTableWidgetItem(str(ent.get("endpoint_id") or "")[:12])
                svcs = QTableWidgetItem(", ".join(ent.get("services") or []) or "(none)")
                src = QTableWidgetItem(str(ent.get("source") or "quic"))
                seen = QTableWidgetItem(fmt_ts(safe_int(ent.get("ts"))))
                self.table.setItem(r, 0, uname)
                self.table.setItem(r, 1, nid)
                self.table.setItem(r, 2, svcs)
                self.table.setItem(r, 3, src)
                self.table.setItem(r, 4, seen)
            self._sync_row_btns()

        run_daemon_async(self._workers, {"cmd": "disc_status"}, _on_status)
        run_daemon_async(self._workers, {"cmd": "disc_list"}, _on_list)

    def save_settings(self) -> None:
        want_en = self.chk_enabled.isChecked()
        want_dht = want_en and self.chk_dht.isChecked()
        if (want_en and not self._was_enabled) or (want_dht and not self._was_dht):
            note = (
                "Enabling discovery shares your EndpointTicket (IP/relay metadata), username, short bio, "
                "and public service slugs with peers."
            )
            if want_dht:
                note += "\n\nMainline DHT (BEP-5) will also send your exit IP and UDP port to public BitTorrent DHT routers."
            reply = QMessageBox.question(
                self, "Confirm Opt-In Disclosure", note + "\n\nEnable now?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        peers = [ln.strip() for ln in self.bootstrap_edit.toPlainText().splitlines() if ln.strip()]
        patch = {
            "enabled": want_en,
            "lan_enabled": want_en and self.chk_lan.isChecked(),
            "dht_enabled": want_dht,
            "announce_interval_sec": int(self.spin_interval.value()),
            "bootstrap_peers": peers,
        }

        def _on_saved(resp: dict[str, Any]) -> None:
            if resp.get("ok"):
                self.log_message.emit(f"[DISC] Saved (active={resp.get('active')}).")
                self.refresh_all()
            else:
                QMessageBox.warning(self, "Discovery Settings Error", str(resp.get("error")))

        run_daemon_async(self._workers, {"cmd": "disc_set", "patch": patch}, _on_saved)

    def sync_now(self) -> None:
        self.btn_sync.setEnabled(False)
        self.status_lbl.setText("Syncing agora-card directory...")

        def _on_sync(resp: dict[str, Any]) -> None:
            self.btn_sync.setEnabled(self.chk_enabled.isChecked() and not self._private_client)
            if resp.get("ok"):
                self.log_message.emit(f"[DISC] Sync done (+{resp.get('added', 0)} new, {resp.get('cached_count', 0)} cached).")
            else:
                self.log_message.emit(f"[DISC] Sync error: {resp.get('error')}")
            self.refresh_all()

        run_daemon_async(self._workers, {"cmd": "disc_sync"}, _on_sync)

    def _open_selected_card(self) -> None:
        ent = self._selected_entry()
        if ent and ent.get("ticket"):
            self.open_service_requested.emit(f"agora://service/{ent['ticket']}/card")

    def _save_selected_contact(self) -> None:
        ent = self._selected_entry()
        if ent:
            self.save_contact_requested.emit({
                "endpoint_id": ent.get("endpoint_id", ""),
                "ticket": ent.get("ticket", ""),
                "alias": ent.get("username", ""),
                "handle": ent.get("username", ""),
                "bio": ent.get("bio", ""),
                "notes": "Discovered via agora-card directory",
            })

    def _block_selected_node(self) -> None:
        ent = self._selected_entry()
        if ent and ent.get("endpoint_id"):
            self.block_node_requested.emit(ent["endpoint_id"], ent.get("username") or ent["endpoint_id"][:12])


def main() -> int:
    app = QApplication(sys.argv)
    dlg = DiscoveryDialog()
    dlg.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
