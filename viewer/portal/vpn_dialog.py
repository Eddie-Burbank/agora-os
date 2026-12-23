import json
import re
import subprocess
from pathlib import Path

from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

VPN_HELPER = "/usr/local/sbin/agora-vpn"
MAX_CONF_BYTES = 65536


def _fmt_bytes(num: int) -> str:
    val = float(max(0, int(num or 0)))
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if val < 1024.0 or unit == "TiB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return "0 B"


def _fmt_age(sec: int | None) -> str:
    if sec is None:
        return "pending"
    s = max(0, int(sec))
    if s < 60:
        return f"{s}s ago"
    m, rem = divmod(s, 60)
    if m < 60:
        return f"{m}m {rem}s ago"
    h, rem_m = divmod(m, 60)
    return f"{h}h {rem_m}m ago"


def _sanitize_profile_name(raw: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "-", (raw or "").strip()).strip("._-")
    return clean[:64]


class _VpnCmdWorker(QThread):
    done = pyqtSignal(dict)

    def __init__(self, args: list[str], stdin_payload: dict | None = None, timeout: int = 35):
        super().__init__()
        self._args = list(args)
        self._stdin_payload = stdin_payload
        self._timeout = timeout

    def run(self):
        cmd = ["sudo", "-n", VPN_HELPER, *self._args]
        inp = json.dumps(self._stdin_payload) if self._stdin_payload is not None else None
        try:
            proc = subprocess.run(
                cmd,
                input=inp,
                capture_output=True,
                text=True,
                timeout=self._timeout,
            )
            out = (proc.stdout or "").strip()
            if out:
                try:
                    data = json.loads(out)
                    if isinstance(data, dict):
                        self.done.emit(data)
                        return
                except json.JSONDecodeError:
                    pass
            err = (proc.stderr or proc.stdout or f"Exit code {proc.returncode}").strip()
            self.done.emit({"ok": False, "error": err})
        except subprocess.TimeoutExpired:
            self.done.emit({"ok": False, "error": "VPN operation timed out."})
        except Exception as e:
            self.done.emit({"ok": False, "error": str(e)})


class VpnDialog(QDialog):
    """GUI dialog for importing and managing bring-your-own WireGuard VPNs strictly inside agora-ns."""

    log_message = pyqtSignal(str)
    status_changed = pyqtSignal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Agora OS — VPN Tunnel (agora-ns)")
        self.resize(700, 580)
        self._workers: list[_VpnCmdWorker] = []
        self._profiles: list[dict] = []
        self._status: dict = {}
        self._busy = False

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(5000)
        self._poll_timer.timeout.connect(self._poll_live_stats)

        self._build_ui()
        self.refresh_all()

    def _build_ui(self):
        root = QVBoxLayout(self)

        hdr = QLabel("WIREGUARD VPN  //  ISOLATED INSIDE AGORA-NS")
        hdr.setObjectName("sectionHeader")
        root.addWidget(hdr)

        self.status_box = QLabel("Checking WireGuard tunnel state inside agora-ns...")
        self.status_box.setTextFormat(Qt.TextFormat.PlainText)
        self.status_box.setWordWrap(True)
        self.status_box.setStyleSheet(
            "background:#181818;border:1px solid #2e2e2e;padding:9px;"
            "font-family:monospace;font-size:11px;color:#b0b0b0;"
        )
        root.addWidget(self.status_box)

        ctrl_row = QHBoxLayout()
        self.btn_refresh = QPushButton("Refresh")
        self.btn_refresh.clicked.connect(self.refresh_all)
        self.btn_disconnect = QPushButton("Disconnect")
        self.btn_disconnect.setEnabled(False)
        self.btn_disconnect.clicked.connect(lambda: self.disconnect_vpn(keep_killswitch=False))
        self.btn_lockdown = QPushButton("Disconnect (Keep Kill Switch)")
        self.btn_lockdown.setToolTip("Tear down wg0 while keeping the nftables fail-closed lockdown armed")
        self.btn_lockdown.setEnabled(False)
        self.btn_lockdown.clicked.connect(lambda: self.disconnect_vpn(keep_killswitch=True))
        self.btn_disarm = QPushButton("Disarm Lockdown")
        self.btn_disarm.setToolTip("Release fail-closed lockdown and restore clearnet DHCP DNS")
        self.btn_disarm.hide()
        self.btn_disarm.clicked.connect(lambda: self.disconnect_vpn(keep_killswitch=False))
        for b in (self.btn_refresh, self.btn_disconnect, self.btn_lockdown, self.btn_disarm):
            ctrl_row.addWidget(b)
        ctrl_row.addStretch()
        root.addLayout(ctrl_row)

        self.tabs = QTabWidget()

        # Tab 1: Saved Profiles
        prof_tab = QWidget()
        pr_layout = QVBoxLayout(prof_tab)

        self.prof_tree = QTreeWidget()
        self.prof_tree.setColumnCount(5)
        self.prof_tree.setHeaderLabels(["Profile", "Endpoint", "Tunnel IP", "DNS", "State"])
        self.prof_tree.setRootIsDecorated(False)
        self.prof_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3, 4):
            self.prof_tree.header().setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.prof_tree.itemDoubleClicked.connect(lambda _i, _c: self.connect_selected())
        pr_layout.addWidget(self.prof_tree, 1)

        pr_btns = QHBoxLayout()
        self.btn_connect = QPushButton("Connect")
        self.btn_connect.clicked.connect(self.connect_selected)
        self.btn_set_auto = QPushButton("Toggle Auto-Connect Profile")
        self.btn_set_auto.clicked.connect(self.toggle_selected_autoconnect)
        self.btn_delete = QPushButton("Delete")
        self.btn_delete.clicked.connect(self.delete_selected)
        for b in (self.btn_connect, self.btn_set_auto, self.btn_delete):
            pr_btns.addWidget(b)
        pr_btns.addStretch()
        pr_layout.addLayout(pr_btns)

        policy_panel = QWidget()
        policy_panel.setStyleSheet("background:#161616;border:1px solid #2e2e2e;")
        pol_layout = QHBoxLayout(policy_panel)
        pol_layout.setContentsMargins(10, 8, 10, 8)
        self.chk_killswitch = QCheckBox("Fail-closed nftables Kill Switch")
        self.chk_killswitch.setToolTip(
            "Drops all non-wg0 egress inside agora-ns (except encrypted UDP to the VPN endpoint and DHCPv4)"
        )
        self.chk_killswitch.toggled.connect(self._on_killswitch_toggled)
        self.chk_autoconnect = QCheckBox("Auto-connect on boot")
        self.chk_autoconnect.toggled.connect(self._on_autoconnect_toggled)
        pol_layout.addWidget(self.chk_killswitch)
        pol_layout.addSpacing(16)
        pol_layout.addWidget(self.chk_autoconnect)
        pol_layout.addStretch()
        pr_layout.addWidget(policy_panel)

        self.tabs.addTab(prof_tab, "Profiles")

        # Tab 2: Import .conf
        imp_tab = QWidget()
        im_layout = QVBoxLayout(imp_tab)

        note = QLabel(
            "Bring your own WireGuard .conf from any provider (e.g. Mullvad, IVPN, Proton, or self-hosted).\n"
            "Shell hooks (PreUp / PostUp / PreDown / PostDown) and custom routing tables are rejected for security."
        )
        note.setTextFormat(Qt.TextFormat.PlainText)
        note.setWordWrap(True)
        note.setStyleSheet("color:#b0b0b0;font-size:11px;")
        im_layout.addWidget(note)

        name_row = QHBoxLayout()
        name_row.addWidget(QLabel("Profile Name:"))
        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("e.g. mullvad-adl")
        name_row.addWidget(self.name_input, 1)
        self.btn_browse = QPushButton("Load .conf File...")
        self.btn_browse.clicked.connect(self._browse_conf_file)
        name_row.addWidget(self.btn_browse)
        im_layout.addLayout(name_row)

        self.conf_edit = QPlainTextEdit()
        self.conf_edit.setPlaceholderText(
            "[Interface]\nPrivateKey = ...\nAddress = ...\nDNS = ...\n\n"
            "[Peer]\nPublicKey = ...\nEndpoint = ...\nAllowedIPs = 0.0.0.0/0"
        )
        self.conf_edit.setStyleSheet("font-family:monospace;font-size:11px;")
        im_layout.addWidget(self.conf_edit, 1)

        imp_btns = QHBoxLayout()
        self.btn_import = QPushButton("Import Profile")
        self.btn_import.clicked.connect(self.import_profile)
        self.btn_import_connect = QPushButton("Import && Connect")
        self.btn_import_connect.clicked.connect(lambda: self.import_profile(connect_after=True))
        btn_clear = QPushButton("Clear")
        btn_clear.clicked.connect(self._clear_import_form)
        for b in (self.btn_import, self.btn_import_connect, btn_clear):
            imp_btns.addWidget(b)
        imp_btns.addStretch()
        im_layout.addLayout(imp_btns)

        self.tabs.addTab(imp_tab, "Import (.conf)")
        root.addWidget(self.tabs, 1)

        foot = QHBoxLayout()
        self.feedback_lbl = QLabel("")
        self.feedback_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.feedback_lbl.setWordWrap(True)
        self.feedback_lbl.setStyleSheet("color:#b0b0b0;font-size:11px;")
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.close)
        foot.addWidget(self.feedback_lbl, 1)
        foot.addWidget(btn_close)
        root.addLayout(foot)

    def closeEvent(self, event):
        self._poll_timer.stop()
        super().closeEvent(event)

    def _run_cmd(self, args: list[str], cb, stdin_payload: dict | None = None, timeout: int = 35):
        worker = _VpnCmdWorker(args, stdin_payload=stdin_payload, timeout=timeout)

        def _finish(resp: dict):
            if worker in self._workers:
                self._workers.remove(worker)
            worker.wait(500)
            cb(resp)

        worker.done.connect(_finish)
        self._workers.append(worker)
        worker.start()

    def _set_feedback(self, msg: str, is_err: bool = False):
        self.feedback_lbl.setText(msg)
        self.feedback_lbl.setStyleSheet(
            f"color:{'#f2a6a6' if is_err else '#35a854'};font-size:11px;"
        )

    def _set_busy(self, busy: bool):
        self._busy = busy
        for b in (
            self.btn_refresh,
            self.btn_connect,
            self.btn_set_auto,
            self.btn_delete,
            self.btn_import,
            self.btn_import_connect,
        ):
            b.setEnabled(not busy)
        if busy:
            self.btn_disconnect.setEnabled(False)
            self.btn_lockdown.setEnabled(False)
            self.btn_disarm.setEnabled(False)
        else:
            st = self._status.get("state", "disconnected")
            self.btn_disconnect.setEnabled(st == "connected")
            self.btn_lockdown.setEnabled(st == "connected")
            self.btn_disarm.setEnabled(st == "killswitch_lockdown")

    def _poll_live_stats(self):
        if self._busy or not self.isVisible():
            return
        self._refresh_status(emit_change=False)

    def refresh_all(self):
        self._refresh_status(emit_change=True)
        self._refresh_list()

    def _refresh_status(self, emit_change: bool = True):
        def _on_status(resp: dict):
            if not resp.get("ok"):
                self.status_box.setText(f"VPN helper error: {resp.get('error')}")
                self._set_feedback(str(resp.get("error", "")), is_err=True)
                return
            self._status = resp
            if emit_change:
                self.status_changed.emit(resp)

            missing = resp.get("missing_tools") or []
            ns_ok = bool(resp.get("netns_ready"))
            st = str(resp.get("state", "disconnected"))
            ks_armed = bool(resp.get("kill_switch_armed"))

            self.chk_killswitch.blockSignals(True)
            self.chk_killswitch.setChecked(bool(resp.get("kill_switch_enabled", True)))
            self.chk_killswitch.blockSignals(False)

            self.chk_autoconnect.blockSignals(True)
            self.chk_autoconnect.setChecked(bool(resp.get("autoconnect", False)))
            auto_prof = str(resp.get("autoconnect_profile", ""))
            self.chk_autoconnect.setText(
                f"Auto-connect on boot ({auto_prof})" if auto_prof else "Auto-connect on boot"
            )
            self.chk_autoconnect.blockSignals(False)

            self.btn_disconnect.setEnabled((not self._busy) and st == "connected")
            self.btn_lockdown.setEnabled((not self._busy) and st == "connected")
            self.btn_disarm.setVisible(st == "killswitch_lockdown")
            self.btn_disarm.setEnabled((not self._busy) and st == "killswitch_lockdown")

            if missing:
                self._poll_timer.stop()
                self._set_status_style("#f2a6a6")
                self.status_box.setText(
                    f"Missing required tools: {', '.join(missing)}\n"
                    "Install: sudo agora-connect apt install --no-install-recommends wireguard-tools"
                )
                self.btn_connect.setEnabled(False)
                return

            if not ns_ok:
                self._poll_timer.stop()
                self._set_status_style("#f2a6a6")
                self.status_box.setText(f"Network namespace '{resp.get('netns')}' is not active.")
                self.btn_connect.setEnabled(False)
                return

            if st == "connected":
                hs_ok = bool(resp.get("handshake_ok"))
                self._set_status_style("#35a854" if hs_ok else "#e5b567")
                ep = f"{resp.get('endpoint_ip') or resp.get('endpoint_host')}:{resp.get('endpoint_port')}"
                addrs = ", ".join(x for x in (resp.get("ipv4"), resp.get("ipv6")) if x) or "none"
                dns_txt = ", ".join(resp.get("dns") or []) or "none"
                ks_txt = "ARMED" if ks_armed else "OFF"
                hs_txt = _fmt_age(resp.get("handshake_age_sec")) if hs_ok else "waiting..."
                rx_txt = _fmt_bytes(resp.get("rx_bytes", 0))
                tx_txt = _fmt_bytes(resp.get("tx_bytes", 0))
                self.status_box.setText(
                    f"CONNECTED: {resp.get('active_profile')}   |   {resp.get('iface')} -> {ep}   |   Kill Switch: {ks_txt}\n"
                    f"Tunnel IP: {addrs}   |   DNS: {dns_txt}\n"
                    f"Handshake: {hs_txt}   |   RX: {rx_txt}   |   TX: {tx_txt}"
                )
                if not self._poll_timer.isActive():
                    self._poll_timer.start()
            elif st == "killswitch_lockdown":
                self._poll_timer.stop()
                self._set_status_style("#e5b567")
                self.status_box.setText(
                    "LOCKDOWN ARMED (DISCONNECTED)   |   Kill Switch: BLOCKING ALL CLEARNET EGRESS\n"
                    "Connect a VPN profile or click 'Disarm Lockdown' to restore clearnet access."
                )
            else:
                self._poll_timer.stop()
                self._set_status_style("#b0b0b0")
                dns_txt = ", ".join(resp.get("dns") or []) or "none"
                self.status_box.setText(
                    f"DISCONNECTED (CLEARNET ACTIVE)   |   Saved profiles: {resp.get('saved_count', 0)}\n"
                    f"Current agora-ns DNS: {dns_txt}"
                )

        self._run_cmd(["status", "--json"], _on_status, timeout=15)

    def _set_status_style(self, color: str):
        self.status_box.setStyleSheet(
            f"background:#181818;border:1px solid #2e2e2e;padding:9px;"
            f"font-family:monospace;font-size:11px;color:{color};"
        )

    def _refresh_list(self):
        def _on_list(resp: dict):
            if not resp.get("ok"):
                return
            self._profiles = list(resp.get("profiles", []))
            auto_prof = str(resp.get("autoconnect_profile", ""))
            auto_on = bool(resp.get("autoconnect", False))
            self.prof_tree.clear()
            for p in self._profiles:
                flags = []
                if p.get("active"):
                    flags.append("Connected")
                if auto_prof and p["name"] == auto_prof:
                    flags.append("Auto-connect" if auto_on else "Default")
                ep = f"{p.get('endpoint_host', '')}:{p.get('endpoint_port', '')}"
                addrs = ", ".join((p.get("ipv4_addresses") or []) + (p.get("ipv6_addresses") or []))
                dns_txt = ", ".join(p.get("dns") or []) or "(none)"
                item = QTreeWidgetItem([p["name"], ep, addrs, dns_txt, ", ".join(flags)])
                item.setData(0, Qt.ItemDataRole.UserRole, p)
                self.prof_tree.addTopLevelItem(item)
            self.tabs.setTabText(0, f"Profiles ({len(self._profiles)})" if self._profiles else "Profiles")

        self._run_cmd(["list", "--json"], _on_list, timeout=15)

    def _selected_profile(self) -> dict | None:
        it = self.prof_tree.currentItem()
        if not it:
            return None
        d = it.data(0, Qt.ItemDataRole.UserRole)
        return d if isinstance(d, dict) else None

    def connect_selected(self):
        if self._busy:
            return
        prof = self._selected_profile()
        if not prof:
            self._set_feedback("Select a VPN profile first (or import one in the Import tab).", is_err=True)
            return
        self._connect_profile(prof["name"])

    def _connect_profile(self, name: str):
        self._set_busy(True)
        self._set_feedback(f"Bringing up WireGuard tunnel '{name}' inside agora-ns...")

        def _on_conn(resp: dict):
            self._set_busy(False)
            if not resp.get("ok"):
                self._set_feedback(str(resp.get("error", "VPN connection failed")), is_err=True)
                self.log_message.emit(f"[VPN] Failed to connect '{name}': {resp.get('error')}")
                self.refresh_all()
                return
            warn = f" — {resp['warning']}" if resp.get("warning") else ""
            hs = "handshake OK" if resp.get("handshake_ok") else "waiting for handshake"
            self._set_feedback(
                f"Connected '{name}' ({resp.get('endpoint_ip')}:{resp.get('endpoint_port')}, {hs}){warn}"
            )
            self.log_message.emit(
                f"[VPN] Connected '{name}' on {resp.get('iface')} "
                f"({resp.get('endpoint_ip')}:{resp.get('endpoint_port')}, ks={resp.get('kill_switch_armed')})"
            )
            self.refresh_all()

        self._run_cmd(
            ["connect", "--stdin-json", "--json"],
            _on_conn,
            stdin_payload={"name": name},
            timeout=30,
        )

    def disconnect_vpn(self, keep_killswitch: bool = False):
        if self._busy:
            return
        self._set_busy(True)
        self._set_feedback(
            "Dropping wg0 while keeping kill-switch lockdown armed..."
            if keep_killswitch
            else "Disconnecting VPN and restoring DHCP DNS..."
        )
        args = ["disconnect", "--json"]
        if keep_killswitch:
            args.insert(1, "--keep-killswitch")

        def _on_disc(resp: dict):
            self._set_busy(False)
            if not resp.get("ok"):
                self._set_feedback(str(resp.get("error", "Disconnect failed")), is_err=True)
                return
            if keep_killswitch:
                self._set_feedback("Tunnel closed. Fail-closed kill switch remains armed.")
                self.log_message.emit("[VPN] Disconnected (kill-switch lockdown armed).")
            else:
                self._set_feedback("VPN disconnected. Clearnet and DHCP DNS restored.")
                self.log_message.emit("[VPN] Disconnected (clearnet restored).")
            self.refresh_all()

        self._run_cmd(args, _on_disc, timeout=20)

    def delete_selected(self):
        if self._busy:
            return
        prof = self._selected_profile()
        if not prof:
            self._set_feedback("Select a profile to delete.", is_err=True)
            return
        name = prof["name"]
        reply = QMessageBox.question(
            self,
            "Delete VPN Profile",
            f"Delete saved WireGuard profile '{name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self._set_busy(True)

        def _on_del(resp: dict):
            self._set_busy(False)
            if resp.get("ok"):
                self._set_feedback(f"Deleted profile '{name}'.")
                self.log_message.emit(f"[VPN] Deleted profile '{name}'.")
            else:
                self._set_feedback(str(resp.get("error", "Delete failed")), is_err=True)
            self.refresh_all()

        self._run_cmd(["delete", "--stdin-json", "--json"], _on_del, stdin_payload={"name": name})

    def toggle_selected_autoconnect(self):
        if self._busy:
            return
        prof = self._selected_profile()
        if not prof:
            self._set_feedback("Select a profile first.", is_err=True)
            return
        cur_auto = bool(self._status.get("autoconnect"))
        cur_prof = str(self._status.get("autoconnect_profile", ""))
        if cur_auto and cur_prof == prof["name"]:
            payload = {"autoconnect": False}
            msg = f"Disabled boot auto-connect for '{prof['name']}'."
        else:
            payload = {"autoconnect_profile": prof["name"], "autoconnect": True}
            msg = f"Enabled boot auto-connect for '{prof['name']}'."

        def _on_pol(resp: dict):
            if resp.get("ok"):
                self._set_feedback(msg)
            else:
                self._set_feedback(str(resp.get("error", "Policy update failed")), is_err=True)
            self.refresh_all()

        self._run_cmd(["set-policy", "--stdin-json", "--json"], _on_pol, stdin_payload=payload)

    def _on_killswitch_toggled(self, checked: bool):
        def _on_pol(resp: dict):
            if resp.get("ok"):
                self._set_feedback(
                    "Fail-closed nftables kill switch enabled."
                    if checked
                    else "Fail-closed nftables kill switch disabled."
                )
            else:
                self._set_feedback(str(resp.get("error", "Failed to update kill switch")), is_err=True)
            self._refresh_status(emit_change=True)

        self._run_cmd(
            ["set-policy", "--stdin-json", "--json"],
            _on_pol,
            stdin_payload={"kill_switch": bool(checked)},
        )

    def _on_autoconnect_toggled(self, checked: bool):
        if not checked:
            payload = {"autoconnect": False}
        else:
            sel = self._selected_profile()
            target = (
                (sel["name"] if sel else "")
                or str(self._status.get("autoconnect_profile") or "")
                or str(self._status.get("active_profile") or "")
                or (self._profiles[0]["name"] if self._profiles else "")
            )
            if not target:
                self.chk_autoconnect.blockSignals(True)
                self.chk_autoconnect.setChecked(False)
                self.chk_autoconnect.blockSignals(False)
                self._set_feedback("Import or select a VPN profile before enabling auto-connect.", is_err=True)
                return
            payload = {"autoconnect_profile": target, "autoconnect": True}

        def _on_pol(resp: dict):
            if resp.get("ok"):
                self._set_feedback("Updated boot auto-connect policy.")
            else:
                self._set_feedback(str(resp.get("error", "Policy update failed")), is_err=True)
            self.refresh_all()

        self._run_cmd(["set-policy", "--stdin-json", "--json"], _on_pol, stdin_payload=payload)

    def _browse_conf_file(self):
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Select WireGuard Configuration",
            str(Path.home()),
            "WireGuard Config (*.conf);;All Files (*)",
        )
        if not path_str:
            return
        p = Path(path_str)
        try:
            if p.stat().st_size > MAX_CONF_BYTES:
                self._set_feedback("File exceeds 64 KiB WireGuard config limit.", is_err=True)
                return
            text = p.read_text(encoding="utf-8", errors="strict")
        except Exception as e:
            self._set_feedback(f"Could not read file: {e}", is_err=True)
            return

        self.conf_edit.setPlainText(text)
        if not self.name_input.text().strip():
            self.name_input.setText(_sanitize_profile_name(p.stem))
        self._set_feedback(f"Loaded '{p.name}'. Review and click Import Profile.")

    def _clear_import_form(self):
        self.name_input.clear()
        self.conf_edit.clear()

    def import_profile(self, connect_after: bool = False):
        if self._busy:
            return
        name = self.name_input.text().strip()
        conf_text = self.conf_edit.toPlainText().strip()
        if not name:
            self._set_feedback("Enter a profile name first.", is_err=True)
            return
        if not conf_text:
            self._set_feedback("Load a .conf file or paste a WireGuard configuration.", is_err=True)
            return

        self._set_busy(True)
        self._set_feedback(f"Validating and importing '{name}'...")

        def _on_imp(resp: dict):
            self._set_busy(False)
            if not resp.get("ok"):
                self._set_feedback(str(resp.get("error", "Import rejected")), is_err=True)
                self.log_message.emit(f"[VPN] Import failed for '{name}': {resp.get('error')}")
                return
            saved_name = resp.get("profile", {}).get("name", name)
            self._clear_import_form()
            self.tabs.setCurrentIndex(0)
            self._set_feedback(f"Imported WireGuard profile '{saved_name}'.")
            self.log_message.emit(f"[VPN] Imported profile '{saved_name}'.")
            self.refresh_all()
            if connect_after:
                self._connect_profile(saved_name)

        self._run_cmd(
            ["import", "--stdin-json", "--json"],
            _on_imp,
            stdin_payload={"name": name, "conf": conf_text},
        )