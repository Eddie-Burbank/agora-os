"""Agora Portal — Published Services Manager & Live Health Monitor."""

from __future__ import annotations

import json
import os
import re
import socket
import stat
import subprocess
import sys
import time
from pathlib import Path

from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

sys.path.insert(0, "/opt/agora/daemon")
import agora_services as svc  # noqa: E402

DAEMON_SOCK = "/run/agora/daemon.sock"
ONION_BIN = "/usr/local/sbin/agora-onion"
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")


def _daemon_ipc(payload: dict, timeout: float = 2.5) -> dict | None:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as ctl:
            ctl.settimeout(timeout)
            ctl.connect(DAEMON_SOCK)
            ctl.sendall((json.dumps(payload) + "\n").encode("utf-8"))
            data = b""
            while not data.endswith(b"\n"):
                chunk = ctl.recv(4096)
                if not chunk:
                    break
                data += chunk
        resp = json.loads(data.decode("utf-8"))
        return resp if isinstance(resp, dict) else None
    except Exception:
        return None


def _socket_mode_str(sock_path: Path) -> str:
    try:
        st = os.lstat(sock_path)
        if not stat.S_ISSOCK(st.st_mode):
            return "not-a-socket"
        return f"0{stat.S_IMODE(st.st_mode):03o}"
    except OSError:
        return "missing"


def _probe_one_service(slug: str, ticket: str = "local", path: str = "/") -> dict:
    """Perform a single HTTP GET health probe through /run/agora/svc-bridge.sock."""
    t0 = time.monotonic()
    sock_path = svc.expected_socket_path(slug)
    mode_str = _socket_mode_str(sock_path)
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(6.0)
            s.connect(svc.SVC_BRIDGE_SOCK)
            s.sendall((json.dumps({"ticket": ticket, "service": slug}) + "\n").encode("utf-8"))
            f = s.makefile("rwb", buffering=0)
            ack_line = f.readline()
            if not ack_line:
                return {
                    "slug": slug,
                    "ok": False,
                    "summary": "bridge-eof",
                    "detail": "svc-bridge closed connection before handshake",
                    "ms": int((time.monotonic() - t0) * 1000),
                    "mode": mode_str,
                }
            ack = json.loads(ack_line.decode("utf-8"))
            if not ack.get("ok"):
                err = str(ack.get("error") or "bridge_error")
                return {
                    "slug": slug,
                    "ok": False,
                    "summary": err,
                    "detail": f"Bridge rejected probe ({ticket[:8]}): {err}",
                    "ms": int((time.monotonic() - t0) * 1000),
                    "mode": mode_str,
                }
            req = (
                f"GET {path} HTTP/1.1\r\n"
                f"Host: {slug}.agora.local\r\n"
                f"User-Agent: agora-portal-health/1.0\r\n"
                f"Connection: close\r\n\r\n"
            ).encode("utf-8")
            s.sendall(req)
            raw = s.recv(4096)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        first_line = raw.split(b"\r\n", 1)[0].decode("utf-8", errors="replace").strip()
        if first_line.startswith("HTTP/"):
            parts = first_line.split(" ", 2)
            code = parts[1] if len(parts) > 1 else "?"
            reason = parts[2] if len(parts) > 2 else ""
            is_ok = code.startswith(("2", "3"))
            return {
                "slug": slug,
                "ok": is_ok,
                "summary": f"HTTP {code} ({elapsed_ms} ms)",
                "detail": f"{first_line} | {elapsed_ms} ms | sock mode {mode_str}",
                "ms": elapsed_ms,
                "mode": mode_str,
            }
        return {
            "slug": slug,
            "ok": bool(raw),
            "summary": f"TCP/raw ({elapsed_ms} ms)" if raw else "empty-reply",
            "detail": f"Non-HTTP reply ({len(raw)} bytes) | sock mode {mode_str}",
            "ms": elapsed_ms,
            "mode": mode_str,
        }
    except Exception as e:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        return {
            "slug": slug,
            "ok": False,
            "summary": type(e).__name__,
            "detail": f"{type(e).__name__}: {e} | sock mode {mode_str}",
            "ms": elapsed_ms,
            "mode": mode_str,
        }


class _OnionCmdWorker(QThread):
    finished = pyqtSignal(dict)

    def __init__(self, action: str = "sync", slug: str | None = None):
        super().__init__()
        self._action = action
        self._slug = slug

    def run(self):
        cmd = ["sudo", "-n", ONION_BIN, self._action]
        if self._slug:
            cmd.append(self._slug)
        cmd.append("--json")
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
        except Exception as e:
            self.finished.emit({"ok": False, "action": self._action, "error": str(e)})
            return
        out = (res.stdout or "").strip()
        if out:
            try:
                data = json.loads(out)
                if isinstance(data, dict):
                    self.finished.emit(data)
                    return
            except ValueError:
                pass
        self.finished.emit(
            {
                "ok": False,
                "action": self._action,
                "error": (res.stderr or out or f"exit {res.returncode}").strip(),
            }
        )


class _HealthProbeWorker(QThread):
    result_ready = pyqtSignal(dict)
    all_done = pyqtSignal(int, int)

    def __init__(self, targets: list[tuple[str, bool]]):
        """targets: list of (slug, quic_enabled)."""
        super().__init__()
        self._targets = targets

    def run(self):
        st = _daemon_ipc({"cmd": "status"}) or {}
        self_ticket = str(st.get("ticket") or "")
        ok_count = 0
        total = len(self._targets)
        for slug, quic_enabled in self._targets:
            if self.isInterruptionRequested():
                break
            local_res = _probe_one_service(slug, ticket="local")
            quic_note = ""
            if self_ticket:
                q_res = _probe_one_service(slug, ticket=self_ticket)
                if quic_enabled:
                    quic_note = f" | QUIC: {q_res['summary']}"
                else:
                    gated = q_res["summary"] == "quic_disabled"
                    quic_note = " | QUIC: gated [OK]" if gated else f" | QUIC WARN: {q_res['summary']}"
            local_res["detail"] = local_res["detail"] + quic_note
            if local_res["ok"]:
                ok_count += 1
            self.result_ready.emit(local_res)
        self.all_done.emit(ok_count, total)


class ServicesDialog(QDialog):
    """Manage local Unix-socket published services, QUIC/.onion transports, and live health."""

    open_service_requested = pyqtSignal(str)
    log_message = pyqtSignal(str)

    def __init__(self, short_id: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Agora OS — Published Services & Health Monitor")
        self.setMinimumSize(940, 640)
        self.resize(980, 680)

        self._short_id = (short_id or "local").strip()
        self._onion_worker: _OnionCmdWorker | None = None
        self._probe_worker: _HealthProbeWorker | None = None
        self._rows: list[dict] = []
        self._health_cache: dict[str, tuple[bool, str, str]] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        # Top infrastructure health bar
        health_row = QHBoxLayout()
        health_row.setSpacing(8)
        self.lbl_daemon = self._make_badge("daemon: ...")
        self.lbl_bridge = self._make_badge("svc-bridge: ...")
        self.lbl_onion_unit = self._make_badge("agora-onion: ...")
        self.lbl_counts = QLabel("0/0 live")
        self.lbl_counts.setStyleSheet("color: #9ca3af; font-family: monospace; font-size: 11px;")
        self.chk_autorefresh = QCheckBox("Auto-refresh (5s)")
        self.chk_autorefresh.setChecked(True)
        self.chk_autorefresh.toggled.connect(self._toggle_autorefresh)

        for w in (self.lbl_daemon, self.lbl_bridge, self.lbl_onion_unit):
            health_row.addWidget(w)
        health_row.addStretch(1)
        health_row.addWidget(self.lbl_counts)
        health_row.addWidget(self.chk_autorefresh)
        root.addLayout(health_row)

        warn = QLabel(
            "Correlation warning: enabling both QUIC and .onion on the same slug lets visitors link "
            "your .onion address to your Agoranet node ID. Use .onion-only for server anonymity."
        )
        warn.setWordWrap(True)
        warn.setStyleSheet(
            "color: #f59e0b; background-color: #241d12; border: 1px solid #92400e; "
            "border-radius: 5px; padding: 6px 8px; font-size: 11px;"
        )
        root.addWidget(warn)

        # Services & health table
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            ["Slug", "Title", "Socket", "Enabled", "QUIC", ".onion", "Health", "Onion Address"]
        )
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col in (2, 3, 4, 5, 6):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        self.table.cellDoubleClicked.connect(lambda _r, _c: self._open_in_portal())
        root.addWidget(self.table, 3)

        # Service actions (Row 1: Health & Transport toggles, Row 2: Copy / Launch / Danger)
        act_row1 = QHBoxLayout()
        act_row1.setSpacing(6)
        self.btn_refresh = QPushButton("Refresh")
        self.btn_refresh.clicked.connect(self.refresh_table)
        self.btn_probe = QPushButton("Probe Selected")
        self.btn_probe.clicked.connect(self._probe_selected)
        self.btn_probe_all = QPushButton("Probe All")
        self.btn_probe_all.clicked.connect(self._probe_all)
        self.btn_toggle_en = QPushButton("Toggle Enabled")
        self.btn_toggle_en.clicked.connect(lambda: self._toggle_field("enabled", True, sync_onion=True))
        self.btn_toggle_quic = QPushButton("Toggle QUIC")
        self.btn_toggle_quic.clicked.connect(lambda: self._toggle_field("quic_enabled", True, sync_onion=False))
        self.btn_toggle_onion = QPushButton("Toggle .onion")
        self.btn_toggle_onion.clicked.connect(lambda: self._toggle_field("onion_enabled", False, sync_onion=True))
        self.btn_sync_onion = QPushButton("Sync .onion")
        self.btn_sync_onion.clicked.connect(lambda: self._run_onion_cmd("sync"))

        for b in (
            self.btn_refresh,
            self.btn_probe,
            self.btn_probe_all,
            self.btn_toggle_en,
            self.btn_toggle_quic,
            self.btn_toggle_onion,
            self.btn_sync_onion,
        ):
            act_row1.addWidget(b)
        root.addLayout(act_row1)

        act_row2 = QHBoxLayout()
        act_row2.setSpacing(6)
        self.btn_open = QPushButton("Open in Portal")
        self.btn_open.clicked.connect(self._open_in_portal)
        self.btn_copy_url = QPushButton("Copy agora:// URL")
        self.btn_copy_url.clicked.connect(self._copy_agora_url)
        self.btn_copy_onion = QPushButton("Copy .onion")
        self.btn_copy_onion.clicked.connect(self._copy_onion)
        self.btn_copy_sock = QPushButton("Copy Socket Path")
        self.btn_copy_sock.clicked.connect(self._copy_socket_path)
        self.btn_remove = QPushButton("Remove Service")
        self.btn_remove.clicked.connect(self._remove_selected)

        for b in (
            self.btn_open,
            self.btn_copy_url,
            self.btn_copy_onion,
            self.btn_copy_sock,
        ):
            act_row2.addWidget(b)
        act_row2.addStretch(1)
        act_row2.addWidget(self.btn_remove)
        root.addLayout(act_row2)

        # Register / Update Service form
        form_box = QGroupBox("Register / Update Service  (/run/agora-services/<slug>.sock)")
        form = QFormLayout(form_box)
        self.in_slug = QLineEdit()
        self.in_slug.setPlaceholderText("e.g. demo, forum, shop (1-48 lowercase letters, digits, hyphens)")
        self.in_title = QLineEdit()
        self.in_title.setPlaceholderText("Display title shown in directory / Portal")
        self.in_desc = QLineEdit()
        self.in_desc.setPlaceholderText("Optional short description")
        self.chk_quic = QCheckBox("QUIC (agora/svc/1)")
        self.chk_quic.setChecked(True)
        self.chk_onion = QCheckBox("Tor v3 .onion mirror")

        flags_row = QHBoxLayout()
        flags_row.addWidget(self.chk_quic)
        flags_row.addWidget(self.chk_onion)
        flags_row.addStretch(1)
        btn_clear = QPushButton("Clear")
        btn_clear.clicked.connect(self._clear_form)
        btn_save = QPushButton("Add / Update Service")
        btn_save.clicked.connect(self._save_service)
        flags_row.addWidget(btn_clear)
        flags_row.addWidget(btn_save)

        form.addRow("Slug:", self.in_slug)
        form.addRow("Title:", self.in_title)
        form.addRow("Description:", self.in_desc)
        form.addRow("Transports:", flags_row)
        self._fix_form_metrics(form)
        root.addWidget(form_box)

        # Compact live health & activity output
        self.health_log = QPlainTextEdit()
        self.health_log.setReadOnly(True)
        self.health_log.setMinimumHeight(78)
        self.health_log.setMaximumHeight(105)
        self.health_log.setStyleSheet("font-family: monospace; font-size: 11px;")
        self.health_log.setPlaceholderText("Health probe results and agora-onion sync logs appear here...")
        root.addWidget(self.health_log)

        self._sel_buttons = (
            self.btn_probe,
            self.btn_toggle_en,
            self.btn_toggle_quic,
            self.btn_toggle_onion,
            self.btn_open,
            self.btn_copy_url,
            self.btn_copy_onion,
            self.btn_copy_sock,
            self.btn_remove,
        )

        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(5000)
        self._refresh_timer.timeout.connect(self.refresh_table)

        self.refresh_table()
        self._refresh_timer.start()

    @staticmethod
    def _make_badge(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setStyleSheet(
            "font-family: monospace; font-size: 11px; padding: 3px 7px; "
            "border-radius: 4px; border: 1px solid #374151; color: #d1d5db; background: #1f2937;"
        )
        return lbl

    @staticmethod
    def _set_badge(lbl: QLabel, text: str, state: str) -> None:
        palette = {
            "ok": ("#4ade80", "#0f291a", "#166534"),
            "warn": ("#fbbf24", "#271e0f", "#92400e"),
            "off": ("#9ca3af", "#1f2937", "#374151"),
            "err": ("#f87171", "#2c1315", "#991b1b"),
        }
        fg, bg, border = palette.get(state, palette["off"])
        lbl.setText(text)
        lbl.setStyleSheet(
            f"font-family: monospace; font-size: 11px; padding: 3px 7px; "
            f"border-radius: 4px; border: 1px solid {border}; color: {fg}; background: {bg};"
        )

    @staticmethod
    def _fix_form_metrics(form: QFormLayout) -> None:
        form.setVerticalSpacing(8)
        form.setHorizontalSpacing(10)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        for row in range(form.rowCount()):
            lbl_item = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
            if lbl_item and lbl_item.widget():
                lbl_item.widget().setMinimumHeight(28)
            fld_item = form.itemAt(row, QFormLayout.ItemRole.FieldRole)
            if fld_item:
                w = fld_item.widget()
                if w is not None:
                    w.setMinimumHeight(30)
                elif fld_item.layout() is not None:
                    sub = fld_item.layout()
                    for idx in range(sub.count()):
                        sw = sub.itemAt(idx).widget()
                        if sw is not None:
                            sw.setMinimumHeight(28)

    def _append_log(self, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        self.health_log.appendPlainText(f"[{ts}] {msg}")
        self.log_message.emit(f"[SERVICES] {msg}")

    def _toggle_autorefresh(self, enabled: bool) -> None:
        if enabled:
            self._refresh_timer.start()
        else:
            self._refresh_timer.stop()

    def _update_infra_health(self, daemon_ok: bool) -> None:
        self._set_badge(self.lbl_daemon, "daemon: ONLINE" if daemon_ok else "daemon: OFFLINE", "ok" if daemon_ok else "err")

        bridge_live = svc.is_socket_live(Path(svc.SVC_BRIDGE_SOCK))
        self._set_badge(
            self.lbl_bridge,
            "svc-bridge: LIVE" if bridge_live else "svc-bridge: DOWN",
            "ok" if bridge_live else "err",
        )

        try:
            res = subprocess.run(
                ["systemctl", "is-active", "agora-onion.service"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            state = (res.stdout or "").strip() or "inactive"
        except Exception:
            state = "unknown"
        if state == "active":
            self._set_badge(self.lbl_onion_unit, "agora-onion: active", "ok")
        elif state in ("inactive", "deactivating"):
            self._set_badge(self.lbl_onion_unit, "agora-onion: idle", "off")
        else:
            self._set_badge(self.lbl_onion_unit, f"agora-onion: {state}", "warn")

    def _query_services(self) -> tuple[bool, list[dict]]:
        resp = _daemon_ipc({"cmd": "services_list"})
        if resp and resp.get("ok") and isinstance(resp.get("services"), list):
            return True, resp["services"]
        return False, svc.list_services(public_only=False)

    def refresh_table(self) -> None:
        prev_slug = (self._selected_item() or {}).get("slug")
        daemon_ok, rows = self._query_services()
        self._update_infra_health(daemon_ok)
        self._rows = rows

        self.table.blockSignals(True)
        self.table.setRowCount(len(self._rows))
        live_count = 0
        onion_count = 0
        select_row = -1

        for r, item in enumerate(self._rows):
            slug = str(item.get("slug", ""))
            if slug == prev_slug:
                select_row = r
            is_live = bool(item.get("live"))
            is_enabled = bool(item.get("enabled", True))
            is_quic = bool(item.get("quic_enabled", True))
            is_onion = bool(item.get("onion_enabled", False))
            onion_addr = str(item.get("onion_address") or "")
            if is_live:
                live_count += 1
            if is_onion and onion_addr:
                onion_count += 1

            sock_path = svc.expected_socket_path(slug)
            mode_str = _socket_mode_str(sock_path)

            health_entry = self._health_cache.get(slug)
            if health_entry is not None:
                h_ok, h_summary, h_detail = health_entry
            else:
                h_ok, h_summary, h_detail = (is_live, "unprobed" if is_live else "offline", "")

            vals = [
                slug,
                str(item.get("title") or slug),
                "LIVE" if is_live else "offline",
                "yes" if is_enabled else "no",
                "yes" if is_quic else "no",
                "yes" if is_onion else "no",
                h_summary,
                onion_addr or "-",
            ]
            for c, val in enumerate(vals):
                cell = QTableWidgetItem(val)
                if c in (2, 3, 4, 5, 6):
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if c == 2:
                    cell.setForeground(QColor("#4ade80" if is_live else "#9ca3af"))
                    cell.setToolTip(f"{sock_path} (mode: {mode_str})")
                elif c == 3 and not is_enabled:
                    cell.setForeground(QColor("#f87171"))
                elif c == 6:
                    if health_entry is not None:
                        cell.setForeground(QColor("#4ade80" if h_ok else "#f87171"))
                        cell.setToolTip(h_detail)
                    else:
                        cell.setForeground(QColor("#9ca3af"))
                elif c == 7 and onion_addr:
                    cell.setToolTip(f"http://{onion_addr}")
                self.table.setItem(r, c, cell)

        if select_row >= 0:
            self.table.selectRow(select_row)
        self.table.blockSignals(False)

        self.lbl_counts.setText(f"{live_count}/{len(self._rows)} sockets live | {onion_count} .onion")
        self._update_button_states()

    def _selected_item(self) -> dict | None:
        row = self.table.currentRow()
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def _update_button_states(self) -> None:
        has_sel = self._selected_item() is not None
        for b in self._sel_buttons:
            b.setEnabled(has_sel)
        self.btn_probe_all.setEnabled(bool(self._rows))

    def _on_selection_changed(self) -> None:
        self._update_button_states()
        item = self._selected_item()
        if not item:
            return
        self.in_slug.setText(str(item.get("slug", "")))
        self.in_title.setText(str(item.get("title", "")))
        self.in_desc.setText(str(item.get("description", "")))
        self.chk_quic.setChecked(bool(item.get("quic_enabled", True)))
        self.chk_onion.setChecked(bool(item.get("onion_enabled", False)))

    def _clear_form(self) -> None:
        self.table.clearSelection()
        self.in_slug.clear()
        self.in_title.clear()
        self.in_desc.clear()
        self.chk_quic.setChecked(True)
        self.chk_onion.setChecked(False)
        self.in_slug.setFocus()
        self._update_button_states()

    def _run_onion_cmd(self, action: str = "sync", slug: str | None = None) -> None:
        if self._onion_worker is not None and self._onion_worker.isRunning():
            self._append_log("agora-onion task already running; wait for completion.")
            return
        label = f"{action} {slug}" if slug else action
        self._append_log(f"Running agora-onion {label}...")
        w = _OnionCmdWorker(action=action, slug=slug)
        self._onion_worker = w

        def _done(resp: dict):
            self._onion_worker = None
            if resp.get("ok"):
                onions = resp.get("onions") or {}
                self._append_log(
                    f"agora-onion {action} OK — unit={resp.get('unit_state', '?')}, "
                    f"active hostnames={len(onions)}"
                )
            else:
                self._append_log(f"agora-onion {action} error: {resp.get('error') or 'failed'}")
            self.refresh_table()

        w.finished.connect(_done)
        w.start()

    def _start_probes(self, targets: list[tuple[str, bool]]) -> None:
        if not targets:
            return
        if self._probe_worker is not None and self._probe_worker.isRunning():
            self._append_log("Health probe already in progress.")
            return
        self.btn_probe.setEnabled(False)
        self.btn_probe_all.setEnabled(False)
        self._append_log(f"Probing {len(targets)} service(s) via svc-bridge...")

        w = _HealthProbeWorker(targets)
        self._probe_worker = w

        def _one(res: dict):
            slug = str(res.get("slug", ""))
            ok = bool(res.get("ok"))
            summary = str(res.get("summary", ""))
            detail = str(res.get("detail", ""))
            self._health_cache[slug] = (ok, summary, detail)
            tag = "OK" if ok else "FAIL"
            self._append_log(f"[{tag}] {slug}: {detail}")
            self.refresh_table()

        def _done(ok_count: int, total: int):
            self._probe_worker = None
            self._append_log(f"Probe complete: {ok_count}/{total} healthy.")
            self._update_button_states()

        w.result_ready.connect(_one)
        w.all_done.connect(_done)
        w.start()

    def _probe_selected(self) -> None:
        item = self._selected_item()
        if not item:
            return
        self._start_probes([(str(item["slug"]), bool(item.get("quic_enabled", True)))])

    def _probe_all(self) -> None:
        targets = [(str(i["slug"]), bool(i.get("quic_enabled", True))) for i in self._rows]
        self._start_probes(targets)

    def _save_service(self) -> None:
        slug = self.in_slug.text().strip().lower()
        if not SLUG_RE.match(slug):
            QMessageBox.warning(
                self,
                "Invalid Slug",
                "Use 1-48 lowercase letters, digits, or hyphens (must start with letter or digit).",
            )
            return
        sock_path = svc.expected_socket_path(slug)
        reg = svc.load_registry()
        prev = reg.get(slug, {})
        quic_on = self.chk_quic.isChecked()
        onion_on = self.chk_onion.isChecked()
        reg[slug] = {
            "title": self.in_title.text().strip() or slug,
            "description": self.in_desc.text().strip(),
            "socket": str(sock_path),
            "enabled": bool(prev.get("enabled", True)),
            "quic_enabled": quic_on,
            "onion_enabled": onion_on,
            "created_at": int(prev.get("created_at") or time.time()),
        }
        svc.save_registry(reg)
        self._health_cache.pop(slug, None)
        self._append_log(f"Saved '{slug}' (QUIC={quic_on}, .onion={onion_on}).")
        self.refresh_table()
        if onion_on or bool(prev.get("onion_enabled", False)):
            self._run_onion_cmd("sync")

    def _toggle_field(self, field: str, default: bool, *, sync_onion: bool) -> None:
        item = self._selected_item()
        if not item:
            return
        slug = str(item["slug"])
        reg = svc.load_registry()
        if slug not in reg:
            return
        new_val = not bool(reg[slug].get(field, default))
        reg[slug][field] = new_val
        svc.save_registry(reg)
        self._health_cache.pop(slug, None)
        self._append_log(f"Set {slug} {field}={new_val}.")
        self.refresh_table()
        if sync_onion:
            self._run_onion_cmd("sync")

    def _copy_agora_url(self) -> None:
        item = self._selected_item()
        if not item:
            return
        url = f"agora://service/{self._short_id or 'local'}/{item['slug']}"
        QGuiApplication.clipboard().setText(url)
        self._append_log(f"Copied {url}")

    def _copy_onion(self) -> None:
        item = self._selected_item()
        addr = (item or {}).get("onion_address") or ""
        if not addr:
            QMessageBox.information(self, "No .onion Address", "Enable .onion and wait for sync first.")
            return
        QGuiApplication.clipboard().setText(f"http://{addr}")
        self._append_log(f"Copied http://{addr}")

    def _copy_socket_path(self) -> None:
        item = self._selected_item()
        if not item:
            return
        path = str(svc.expected_socket_path(str(item["slug"])))
        QGuiApplication.clipboard().setText(path)
        self._append_log(f"Copied {path}")

    def _open_in_portal(self) -> None:
        item = self._selected_item()
        if not item:
            return
        if not item.get("enabled", True):
            QMessageBox.warning(self, "Service Disabled", f"'{item['slug']}' is currently disabled.")
            return
        if not item.get("quic_enabled", True):
            addr = item.get("onion_address") or ""
            msg = f"'{item['slug']}' is .onion-only (QUIC disabled)."
            if addr:
                msg += f"\n\nOpen http://{addr} in Tor Browser, or enable QUIC to view inside Agora Portal."
            QMessageBox.information(self, ".onion-Only Service", msg)
            return
        url = f"agora://service/{self._short_id or 'local'}/{item['slug']}"
        self.open_service_requested.emit(url)
        self.accept()

    def _remove_selected(self) -> None:
        item = self._selected_item()
        if not item:
            return
        slug = str(item["slug"])
        had_onion = bool(item.get("onion_enabled", False))

        box = QMessageBox(self)
        box.setWindowTitle("Remove Published Service")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(f"Unregister service '{slug}' from services.json?")
        purge_chk = None
        if had_onion:
            purge_chk = QCheckBox("Also permanently purge Tor v3 .onion keypair")
            purge_chk.setChecked(False)
            box.setCheckBox(purge_chk)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return

        reg = svc.load_registry()
        reg.pop(slug, None)
        svc.save_registry(reg)
        self._health_cache.pop(slug, None)
        self._append_log(f"Removed '{slug}' from registry.")
        self.refresh_table()

        if purge_chk is not None and purge_chk.isChecked():
            self._run_onion_cmd("purge", slug=slug)
        elif had_onion:
            self._run_onion_cmd("sync")

    def closeEvent(self, event) -> None:
        self._refresh_timer.stop()
        for worker in (self._probe_worker, self._onion_worker):
            if worker is not None and worker.isRunning():
                worker.requestInterruption()
                worker.wait(2000)
        super().closeEvent(event)
