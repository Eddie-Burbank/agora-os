import json
import subprocess

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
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

WIFI_HELPER = "/usr/local/sbin/agora-wifi"


class _WifiCmdWorker(QThread):
    done = pyqtSignal(dict)

    def __init__(self, args: list[str], stdin_payload: dict | None = None, timeout: int = 35):
        super().__init__()
        self._args = list(args)
        self._stdin_payload = stdin_payload
        self._timeout = timeout

    def run(self):
        cmd = ["sudo", "-n", WIFI_HELPER, *self._args]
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
            self.done.emit({"ok": False, "error": "Wi-Fi operation timed out."})
        except Exception as e:
            self.done.emit({"ok": False, "error": str(e)})


class WifiDialog(QDialog):
    """GUI dialog for scanning, joining, and managing Wi-Fi strictly inside agora-ns."""

    log_message = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Agora OS — Wi-Fi Networks (agora-ns)")
        self.resize(680, 560)
        self._workers: list[_WifiCmdWorker] = []
        self._networks: list[dict] = []
        self._saved: list[dict] = []
        self._status: dict = {}
        self._busy = False

        self._build_ui()
        self.refresh_status_and_saved(auto_scan=True)

    def _build_ui(self):
        root = QVBoxLayout(self)

        hdr = QLabel("WI-FI NETWORKS  //  ISOLATED INSIDE AGORA-NS")
        hdr.setObjectName("sectionHeader")
        root.addWidget(hdr)

        self.status_box = QLabel("Checking wireless hardware inside agora-ns...")
        self.status_box.setTextFormat(Qt.TextFormat.PlainText)
        self.status_box.setWordWrap(True)
        self.status_box.setStyleSheet(
            "background:#181818;border:1px solid #2e2e2e;padding:9px;"
            "font-family:monospace;font-size:11px;color:#35a854;"
        )
        root.addWidget(self.status_box)

        ctrl_row = QHBoxLayout()
        self.btn_scan = QPushButton("Scan Networks")
        self.btn_scan.clicked.connect(self.scan_networks)
        self.btn_sweep = QPushButton("Rescan Radios")
        self.btn_sweep.setToolTip("Sweep newly plugged-in USB Wi-Fi adapters into agora-ns")
        self.btn_sweep.clicked.connect(self.rescan_radios)
        self.btn_unblock = QPushButton("Enable Radio")
        self.btn_unblock.hide()
        self.btn_unblock.clicked.connect(self.unblock_radio)
        self.btn_disconnect = QPushButton("Disconnect")
        self.btn_disconnect.setEnabled(False)
        self.btn_disconnect.clicked.connect(self.disconnect_wifi)
        ctrl_row.addWidget(self.btn_scan)
        ctrl_row.addWidget(self.btn_sweep)
        ctrl_row.addWidget(self.btn_unblock)
        ctrl_row.addWidget(self.btn_disconnect)
        ctrl_row.addStretch()
        root.addLayout(ctrl_row)

        self.tabs = QTabWidget()

        # Tab 1: Available Networks
        avail_tab = QWidget()
        av_layout = QVBoxLayout(avail_tab)

        self.net_tree = QTreeWidget()
        self.net_tree.setColumnCount(5)
        self.net_tree.setHeaderLabels(["Network (SSID)", "Signal", "Band", "Security", "State"])
        self.net_tree.setRootIsDecorated(False)
        self.net_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3, 4):
            self.net_tree.header().setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.net_tree.currentItemChanged.connect(self._on_net_selected)
        self.net_tree.itemDoubleClicked.connect(lambda _i, _c: self._focus_connect_box())
        av_layout.addWidget(self.net_tree, 1)

        # Inline Connect Drawer
        conn_panel = QWidget()
        conn_panel.setStyleSheet("background:#161616;border:1px solid #2e2e2e;")
        cp_layout = QVBoxLayout(conn_panel)
        cp_layout.setContentsMargins(10, 8, 10, 8)
        cp_layout.setSpacing(6)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("SSID:"))
        self.ssid_input = QLineEdit()
        self.ssid_input.setPlaceholderText("Pick a network above or type a hidden SSID...")
        row1.addWidget(self.ssid_input, 1)

        row1.addWidget(QLabel("Security:"))
        self.sec_combo = QComboBox()
        self.sec_combo.addItem("WPA2 / Auto", "wpa2")
        self.sec_combo.addItem("WPA3 (SAE)", "wpa3")
        self.sec_combo.addItem("Open (no password)", "open")
        row1.addWidget(self.sec_combo)
        cp_layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Password:"))
        self.psk_input = QLineEdit()
        self.psk_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.psk_input.setPlaceholderText("Leave blank for Open or saved networks")
        self.psk_input.returnPressed.connect(self.connect_network)
        row2.addWidget(self.psk_input, 1)
        self.chk_show_pw = QCheckBox("Show")
        self.chk_show_pw.toggled.connect(
            lambda on: self.psk_input.setEchoMode(
                QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password
            )
        )
        row2.addWidget(self.chk_show_pw)
        self.btn_connect = QPushButton("Connect")
        self.btn_connect.clicked.connect(self.connect_network)
        row2.addWidget(self.btn_connect)
        cp_layout.addLayout(row2)

        row3 = QHBoxLayout()
        self.chk_save = QCheckBox("Save")
        self.chk_save.setChecked(True)
        self.chk_auto = QCheckBox("Auto-connect")
        self.chk_auto.setChecked(True)
        self.chk_rand_mac = QCheckBox("Randomize MAC")
        self.chk_rand_mac.setChecked(True)
        self.chk_hidden = QCheckBox("Hidden SSID")
        for cb in (self.chk_save, self.chk_auto, self.chk_rand_mac, self.chk_hidden):
            row3.addWidget(cb)
        row3.addStretch()
        cp_layout.addLayout(row3)

        av_layout.addWidget(conn_panel)
        self.tabs.addTab(avail_tab, "Available Networks")

        # Tab 2: Saved Networks
        saved_tab = QWidget()
        sv_layout = QVBoxLayout(saved_tab)
        self.saved_tree = QTreeWidget()
        self.saved_tree.setColumnCount(4)
        self.saved_tree.setHeaderLabels(["SSID", "Security", "Auto-Connect", "Random MAC"])
        self.saved_tree.setRootIsDecorated(False)
        self.saved_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3):
            self.saved_tree.header().setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        sv_layout.addWidget(self.saved_tree, 1)

        sv_btns = QHBoxLayout()
        btn_sv_conn = QPushButton("Connect")
        btn_sv_conn.clicked.connect(self._connect_selected_saved)
        btn_sv_auto = QPushButton("Toggle Auto-Connect")
        btn_sv_auto.clicked.connect(lambda: self._toggle_saved_flag("autoconnect"))
        btn_sv_mac = QPushButton("Toggle Random MAC")
        btn_sv_mac.clicked.connect(lambda: self._toggle_saved_flag("rand_mac"))
        btn_sv_forget = QPushButton("Forget")
        btn_sv_forget.clicked.connect(self._forget_selected_saved)
        for b in (btn_sv_conn, btn_sv_auto, btn_sv_mac, btn_sv_forget):
            sv_btns.addWidget(b)
        sv_btns.addStretch()
        sv_layout.addLayout(sv_btns)

        cc_row = QHBoxLayout()
        cc_row.addWidget(QLabel("Optional Regdom (2-letter ISO, e.g. AU / US / GB):"))
        self.country_input = QLineEdit()
        self.country_input.setMaximumWidth(64)
        self.country_input.setMaxLength(2)
        btn_cc = QPushButton("Save Region")
        btn_cc.clicked.connect(self._save_country)
        cc_row.addWidget(self.country_input)
        cc_row.addWidget(btn_cc)
        cc_row.addStretch()
        sv_layout.addLayout(cc_row)

        self.tabs.addTab(saved_tab, "Saved Networks")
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

    def _run_cmd(self, args: list[str], cb, stdin_payload: dict | None = None, timeout: int = 35):
        worker = _WifiCmdWorker(args, stdin_payload=stdin_payload, timeout=timeout)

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
        for b in (self.btn_scan, self.btn_sweep, self.btn_connect):
            b.setEnabled(not busy)

    def refresh_status_and_saved(self, auto_scan: bool = False):
        def _on_status(resp: dict):
            if not resp.get("ok"):
                self.status_box.setText(f"Wi-Fi helper error: {resp.get('error')}")
                self._set_feedback(str(resp.get("error", "")), is_err=True)
                return
            self._status = resp
            missing = resp.get("missing_tools") or []
            ifaces = resp.get("ifaces") or []
            rf = resp.get("rfkill") or {}
            self.btn_unblock.setVisible(bool(rf.get("soft_blocked")))
            self.btn_disconnect.setEnabled(bool(resp.get("connected")))

            if missing:
                self.status_box.setText(
                    f"Missing packages: {', '.join(missing)}\n"
                    "Install: sudo apt install iw wpasupplicant rfkill dhcpcd-base"
                )
                return
            if not ifaces:
                wired_note = "Wired Ethernet is active inside agora-ns." if resp.get("wired_connected") else "No active wired route."
                root_note = f"\nUnswept root Wi-Fi radio(s): {', '.join(resp['root_wifi_ifaces'])} — click Rescan Radios." if resp.get("root_wifi_ifaces") else ""
                self.status_box.setText(
                    f"No Wi-Fi adapter attached inside agora-ns.\n{wired_note}{root_note}\n"
                    "On VirtualBox, pass through a USB Wi-Fi dongle or run on bare metal."
                )
                self.btn_scan.setEnabled(False)
                self.btn_connect.setEnabled(False)
                return

            self.btn_scan.setEnabled(not self._busy)
            self.btn_connect.setEnabled(not self._busy)
            iface = resp.get("active_iface", ifaces[0])
            mac_tag = f"{resp.get('mac')} (random)" if resp.get("mac_randomized") else str(resp.get("mac", ""))
            if resp.get("connected"):
                dns_txt = ", ".join(resp.get("dns") or []) or "none"
                self.status_box.setText(
                    f"CONNECTED: {resp.get('ssid')}  ({resp.get('signal_pct', 0)}%)   |   {iface} ({resp.get('driver') or 'wireless'})\n"
                    f"IPv4: {resp.get('ipv4') or 'acquiring...'}   |   DNS: {dns_txt}   |   MAC: {mac_tag}"
                )
            else:
                rf_txt = "HARD-BLOCKED" if rf.get("hard_blocked") else ("SOFT-BLOCKED" if rf.get("soft_blocked") else "Ready")
                self.status_box.setText(
                    f"DISCONNECTED   |   {iface} ({resp.get('driver') or 'wireless'})   |   Radio: {rf_txt}\n"
                    f"MAC: {mac_tag}" + ("   |   Wired fallback active" if resp.get("wired_connected") else "")
                )

            if auto_scan and not rf.get("soft_blocked") and not rf.get("hard_blocked"):
                self.scan_networks()

        self._run_cmd(["status", "--json"], _on_status)
        self._refresh_saved()

    def _refresh_saved(self):
        def _on_saved(resp: dict):
            if not resp.get("ok"):
                return
            self._saved = list(resp.get("networks", []))
            self.country_input.setText(str(resp.get("country", "")))
            self.saved_tree.clear()
            for s in self._saved:
                item = QTreeWidgetItem([
                    s["ssid"],
                    str(s.get("security", "wpa2")).upper(),
                    "Yes" if s.get("autoconnect", True) else "No",
                    "Yes" if s.get("rand_mac", True) else "No",
                ])
                item.setData(0, Qt.ItemDataRole.UserRole, s)
                self.saved_tree.addTopLevelItem(item)
            self.tabs.setTabText(1, f"Saved Networks ({len(self._saved)})" if self._saved else "Saved Networks")

        self._run_cmd(["saved", "--json"], _on_saved)

    def scan_networks(self):
        if self._busy:
            return
        self._set_busy(True)
        self._set_feedback("Scanning Wi-Fi networks inside agora-ns...")

        def _on_scan(resp: dict):
            self._set_busy(False)
            if not resp.get("ok"):
                self._set_feedback(str(resp.get("error", "Scan failed")), is_err=True)
                return
            self._networks = list(resp.get("networks", []))
            cur_ssid = self._status.get("ssid", "") if self._status.get("connected") else ""
            self.net_tree.clear()
            for n in self._networks:
                flags = []
                if n["ssid"] == cur_ssid:
                    flags.append("Connected")
                if n.get("saved"):
                    flags.append("Saved")
                item = QTreeWidgetItem([
                    n["ssid"],
                    f"{n.get('signal_pct', 0)}% ({n.get('signal_dbm', '?')} dBm)",
                    n.get("band", ""),
                    n.get("security", ""),
                    ", ".join(flags),
                ])
                item.setData(0, Qt.ItemDataRole.UserRole, n)
                self.net_tree.addTopLevelItem(item)
            self._set_feedback(f"Found {len(self._networks)} network(s).")

        self._run_cmd(["scan", "--json"], _on_scan, timeout=30)

    def rescan_radios(self):
        self._set_feedback("Sweeping any new wireless adapters into agora-ns...")

        def _on_sweep(resp: dict):
            if not resp.get("ok"):
                self._set_feedback(str(resp.get("stderr") or resp.get("error") or "Sweep failed"), is_err=True)
            else:
                self._set_feedback("Radio sweep complete.")
            self.refresh_status_and_saved(auto_scan=True)

        self._run_cmd(["sweep", "--json"], _on_sweep, timeout=25)

    def unblock_radio(self):
        def _on_ub(resp: dict):
            if resp.get("ok"):
                self._set_feedback("Wi-Fi radio unblocked.")
                self.refresh_status_and_saved(auto_scan=True)
            else:
                self._set_feedback(str(resp.get("error", "Unblock failed")), is_err=True)

        self._run_cmd(["rfkill-unblock", "--json"], _on_ub)

    def _on_net_selected(self, cur: QTreeWidgetItem | None, _prev):
        if not cur:
            return
        n = cur.data(0, Qt.ItemDataRole.UserRole) or {}
        self.ssid_input.setText(str(n.get("ssid", "")))
        sec = str(n.get("security", "")).lower()
        if sec == "open":
            self.sec_combo.setCurrentIndex(2)
        elif sec == "wpa3":
            self.sec_combo.setCurrentIndex(1)
        else:
            self.sec_combo.setCurrentIndex(0)
        self.chk_hidden.setChecked(False)
        self.psk_input.clear()

    def _focus_connect_box(self):
        if self.sec_combo.currentData() == "open":
            self.connect_network()
        else:
            self.psk_input.setFocus()

    def connect_network(self):
        ssid = self.ssid_input.text().strip()
        if not ssid:
            self._set_feedback("Enter or select an SSID first.", is_err=True)
            return
        payload = {
            "ssid": ssid,
            "psk": self.psk_input.text(),
            "security": self.sec_combo.currentData(),
            "hidden": self.chk_hidden.isChecked(),
            "save": self.chk_save.isChecked(),
            "autoconnect": self.chk_auto.isChecked(),
            "rand_mac": self.chk_rand_mac.isChecked(),
            "unblock": True,
        }
        self._set_busy(True)
        self._set_feedback(f"Connecting to '{ssid}' inside agora-ns...")

        def _on_conn(resp: dict):
            self._set_busy(False)
            self.psk_input.clear()
            if not resp.get("ok"):
                self._set_feedback(str(resp.get("error", "Connection failed")), is_err=True)
                self.log_message.emit(f"[WIFI] Failed to connect '{ssid}': {resp.get('error')}")
                return
            warn = f" ({resp['warning']})" if resp.get("warning") else ""
            self._set_feedback(f"Connected to '{ssid}' — {resp.get('ipv4') or 'no IP'}{warn}")
            self.log_message.emit(
                f"[WIFI] Connected '{ssid}' on {resp.get('iface')} ({resp.get('ipv4') or 'no IP'}, "
                f"rand_mac={resp.get('mac_randomized')})"
            )
            self.refresh_status_and_saved(auto_scan=False)

        self._run_cmd(["connect", "--stdin-json", "--json"], _on_conn, stdin_payload=payload, timeout=55)

    def disconnect_wifi(self):
        def _on_disc(resp: dict):
            if resp.get("ok"):
                self._set_feedback("Wi-Fi disconnected.")
                self.log_message.emit("[WIFI] Disconnected.")
            else:
                self._set_feedback(str(resp.get("error", "Disconnect failed")), is_err=True)
            self.refresh_status_and_saved(auto_scan=False)

        self._run_cmd(["disconnect", "--json"], _on_disc)

    def _selected_saved(self) -> dict | None:
        it = self.saved_tree.currentItem()
        if not it:
            return None
        d = it.data(0, Qt.ItemDataRole.UserRole)
        return d if isinstance(d, dict) else None

    def _connect_selected_saved(self):
        s = self._selected_saved()
        if not s:
            return
        self.ssid_input.setText(s["ssid"])
        self.psk_input.clear()
        self.chk_hidden.setChecked(bool(s.get("hidden", False)))
        self.chk_auto.setChecked(bool(s.get("autoconnect", True)))
        self.chk_rand_mac.setChecked(bool(s.get("rand_mac", True)))
        sec = str(s.get("security", "wpa2")).lower()
        self.sec_combo.setCurrentIndex(2 if sec == "open" else (1 if sec == "wpa3" else 0))
        self.connect_network()

    def _toggle_saved_flag(self, field: str):
        s = self._selected_saved()
        if not s:
            return
        new_val = not bool(s.get(field, True))

        def _on_set(resp: dict):
            if not resp.get("ok"):
                self._set_feedback(str(resp.get("error", "Update failed")), is_err=True)
            self._refresh_saved()

        self._run_cmd(
            ["set-policy", "--stdin-json", "--json"],
            _on_set,
            stdin_payload={"ssid": s["ssid"], field: new_val},
        )

    def _forget_selected_saved(self):
        s = self._selected_saved()
        if not s:
            return

        def _on_fg(resp: dict):
            if resp.get("ok"):
                self._set_feedback(f"Forgot '{s['ssid']}'.")
                self.log_message.emit(f"[WIFI] Forgot saved network '{s['ssid']}'.")
            self._refresh_saved()

        self._run_cmd(["forget", "--stdin-json", "--json"], _on_fg, stdin_payload={"ssid": s["ssid"]})

    def _save_country(self):
        cc = self.country_input.text().strip().upper()

        def _on_cc(resp: dict):
            if resp.get("ok"):
                self._set_feedback(f"Saved regulatory domain: {cc or '(unset)'}")
            else:
                self._set_feedback(str(resp.get("error", "Invalid country code")), is_err=True)

        self._run_cmd(["set-policy", "--stdin-json", "--json"], _on_cc, stdin_payload={"country": cc})
