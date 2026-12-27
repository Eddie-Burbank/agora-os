#!/usr/bin/env python3
"""Agora-Store — Standalone curated, sandboxed application & service store for Agora OS."""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from PyQt6.QtCore import QProcess, QSize, Qt, QTimer
from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

STORE_CTL_BIN = "/usr/local/sbin/agora-store-ctl"
LAUNCH_BIN = "/usr/local/bin/agora-launch"
PKEXEC_BIN = "/usr/bin/pkexec"
SVC_BRIDGE_SOCK = "/run/agora/svc-bridge.sock"
LOGO_PATH = Path("/opt/agora/viewer/assets/agora-logo.png")
SANDBOX_ROOT = Path.home() / ".agora-sandboxes"

STORE_STYLE = """
QMainWindow, QWidget, QDialog {
    background-color: #121212;
    color: #e0e0e0;
    font-family: 'Liberation Sans', sans-serif;
    font-size: 13px;
}
QLineEdit, QPlainTextEdit {
    background-color: #1a1a1a;
    color: #e0e0e0;
    border: 1px solid #2e2e2e;
    padding: 6px 8px;
}
QLineEdit:focus {
    border-color: #35a854;
}
QScrollArea {
    border: none;
    background-color: #121212;
}
QPushButton {
    background-color: #222222;
    color: #e0e0e0;
    border: 1px solid #3a3a3a;
    padding: 6px 12px;
}
QPushButton:hover {
    background-color: #2b593f;
    border-color: #35a854;
}
QPushButton:disabled {
    color: #666666;
    border-color: #262626;
    background-color: #181818;
}
QPushButton#primaryButton {
    background-color: #2b593f;
    border: 1px solid #35a854;
    color: #ffffff;
    font-weight: bold;
}
QPushButton#primaryButton:hover {
    background-color: #35a854;
    color: #0d1610;
}
QPushButton#primaryButton:disabled {
    background-color: #181818;
    border-color: #262626;
    color: #666666;
}
QPushButton#dangerButton:hover {
    background-color: #5a2222;
    border-color: #d9534f;
}
QPushButton#categoryTab {
    background-color: #1a1a1a;
    color: #b0b0b0;
    border: 1px solid #2e2e2e;
    padding: 6px 14px;
}
QPushButton#categoryTab:hover {
    border-color: #35a854;
    color: #ffffff;
}
QPushButton#categoryTab[active="true"] {
    background-color: #2b593f;
    border: 1px solid #35a854;
    color: #ffffff;
    font-weight: bold;
}
QFrame#appCard {
    background-color: #1a1a1a;
    border: 1px solid #2e2e2e;
}
QFrame#appCard:hover {
    border-color: #3a5f47;
}
QFrame#appCard[installed="true"] {
    border-left: 3px solid #35a854;
}
QFrame#topHeader {
    background-color: #181818;
    border-bottom: 1px solid #2e2e2e;
}
QLabel#sectionHeader {
    font-weight: bold;
    color: #35a854;
}
QCheckBox {
    spacing: 8px;
}
QCheckBox::indicator {
    width: 14px;
    height: 14px;
    border: 1px solid #3a3a3a;
    background-color: #1a1a1a;
}
QCheckBox::indicator:checked {
    background-color: #35a854;
    border-color: #35a854;
}
"""

BADGE_PALETTE = {
    "ok": ("#4ade80", "#0f291a", "#166534"),
    "warn": ("#fbbf24", "#271e0f", "#92400e"),
    "info": ("#93c5fd", "#132033", "#1e40af"),
    "off": ("#9ca3af", "#1f2937", "#374151"),
    "err": ("#f87171", "#2c1315", "#991b1b"),
}


def make_badge(text: str, state: str = "off", tooltip: str = "") -> QLabel:
    fg, bg, border = BADGE_PALETTE.get(state, BADGE_PALETTE["off"])
    lbl = QLabel(text)
    lbl.setStyleSheet(
        f"font-family: monospace; font-size: 11px; padding: 2px 7px; "
        f"border-radius: 3px; border: 1px solid {border}; color: {fg}; background-color: {bg};"
    )
    if tooltip:
        lbl.setToolTip(tooltip)
    return lbl


def probe_published_service(slug: str) -> tuple[bool, str]:
    t0 = time.monotonic()
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(5.0)
            s.connect(SVC_BRIDGE_SOCK)
            s.sendall((json.dumps({"ticket": "local", "service": slug}) + "\n").encode("utf-8"))
            f = s.makefile("rwb", buffering=0)
            ack_line = f.readline()
            if not ack_line:
                return False, "svc-bridge closed connection before handshake"
            ack = json.loads(ack_line.decode("utf-8"))
            if not ack.get("ok"):
                return False, f"bridge rejected: {ack.get('error', 'unknown')}"
            req = (
                f"GET / HTTP/1.1\r\n"
                f"Host: {slug}.agora.local\r\n"
                f"User-Agent: agora-store-probe/1.0\r\n"
                f"Connection: close\r\n\r\n"
            ).encode("utf-8")
            s.sendall(req)
            raw = s.recv(2048)
        ms = int((time.monotonic() - t0) * 1000)
        first = raw.split(b"\r\n", 1)[0].decode("utf-8", errors="replace").strip()
        ok = first.startswith("HTTP/") and any(f" {c}" in first for c in ("2", "3"))
        return ok, f"{first or 'empty reply'} ({ms} ms)"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


class AppCard(QFrame):
    def __init__(self, item: dict, callbacks: dict, busy: bool = False, parent=None):
        super().__init__(parent)
        self.item = item
        self.setObjectName("appCard")
        self.setProperty("installed", "true" if item.get("installed") else "false")

        outer = QHBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(14)

        # App icon (system theme icon or crisp monogram fallback)
        icon_lbl = QLabel()
        icon_lbl.setFixedSize(48, 48)
        icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qicon = QIcon.fromTheme(str(item.get("icon", "")))
        if not qicon.isNull():
            icon_lbl.setPixmap(qicon.pixmap(QSize(40, 40)))
            icon_lbl.setStyleSheet("background-color: #141414; border: 1px solid #2e2e2e;")
        else:
            initials = "".join(w[0] for w in str(item.get("name", "?")).split()[:2]).upper() or "AG"
            icon_lbl.setText(initials)
            icon_lbl.setStyleSheet(
                "background-color: #141414; border: 1px solid #35a854; "
                "color: #35a854; font-weight: bold; font-size: 16px;"
            )
        outer.addWidget(icon_lbl, 0, Qt.AlignmentFlag.AlignTop)

        # Center metadata column
        mid = QVBoxLayout()
        mid.setSpacing(5)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        name_lbl = QLabel(str(item.get("name", item["id"])))
        name_lbl.setStyleSheet("font-weight: bold; font-size: 15px; color: #f0f0f0;")
        title_row.addWidget(name_lbl)

        cat_lbl = QLabel(f"[{item.get('category', 'Other')}]")
        cat_lbl.setStyleSheet("color: #888888; font-size: 11px; font-family: monospace;")
        title_row.addWidget(cat_lbl)

        ver = item.get("installed_version")
        cand = item.get("candidate_version")
        if item.get("type") == "published-service":
            sock_text = item.get("socket_path", "")
            ver_lbl = QLabel(sock_text)
            ver_lbl.setStyleSheet("color: #888888; font-size: 11px; font-family: monospace;")
            title_row.addWidget(ver_lbl)
        elif ver:
            vtxt = f"v{ver}" + (f" -> {cand}" if item.get("upgradable") and cand else "")
            ver_lbl = QLabel(vtxt)
            ver_lbl.setStyleSheet(
                f"color: {'#fbbf24' if item.get('upgradable') else '#888888'}; "
                "font-size: 11px; font-family: monospace;"
            )
            title_row.addWidget(ver_lbl)

        title_row.addStretch(1)
        mid.addLayout(title_row)

        desc_lbl = QLabel(str(item.get("summary", "")))
        desc_lbl.setWordWrap(True)
        desc_lbl.setStyleSheet("color: #c0c0c0; font-size: 12px;")
        mid.addWidget(desc_lbl)

        # Sandbox / capability badges
        badges = QHBoxLayout()
        badges.setSpacing(6)
        net_mode = str(item.get("net_mode", "none"))
        if net_mode == "none":
            badges.addWidget(make_badge("OFFLINE (unshare-net)", "ok", "Zero network access inside bubblewrap."))
        elif net_mode == "agora-ns":
            badges.addWidget(make_badge("CAGED (agora-ns)", "warn", "Routed strictly through agora-ns network namespace."))
        elif net_mode == "svc-bridge":
            badges.addWidget(make_badge("BRIDGE (svc-bridge)", "info", "Offline except /run/agora/svc-bridge.sock."))
        elif net_mode == "published-service":
            badges.addWidget(make_badge("PUBLISHED SERVICE", "info", "Zero-TCP Unix socket service."))

        if item.get("type") == "desktop":
            badges.addWidget(make_badge(f"HOME: ~/.agora-sandboxes/{item['id']}", "off"))
            if item.get("audio"):
                badges.addWidget(make_badge("Audio", "off"))
            if item.get("gpu"):
                badges.addWidget(make_badge("GPU/DRI", "off"))
            if item.get("installed") and item.get("desktop_override_active"):
                badges.addWidget(make_badge("Menu Sandboxed", "ok"))
        else:
            if item.get("installed"):
                badges.addWidget(make_badge("SOCKET LIVE" if item.get("socket_exists") else "UNIT ACTIVE", "ok"))
            else:
                badges.addWidget(make_badge("STOPPED", "off"))

        badges.addStretch(1)
        mid.addLayout(badges)
        outer.addLayout(mid, 1)

        # Right action buttons
        act = QVBoxLayout()
        act.setSpacing(6)
        act.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        aid = str(item["id"])
        installed = bool(item.get("installed"))

        if item.get("type") == "published-service":
            if not installed:
                btn_enable = QPushButton("Enable Service")
                btn_enable.setObjectName("primaryButton")
                btn_enable.setFixedWidth(132)
                btn_enable.setEnabled(not busy)
                btn_enable.clicked.connect(lambda: callbacks["install"](aid))
                act.addWidget(btn_enable)
            else:
                btn_probe = QPushButton("Probe Health")
                btn_probe.setObjectName("primaryButton")
                btn_probe.setFixedWidth(132)
                btn_probe.setEnabled(not busy)
                btn_probe.clicked.connect(lambda: callbacks["probe"](item))
                act.addWidget(btn_probe)

                btn_disable = QPushButton("Disable")
                btn_disable.setObjectName("dangerButton")
                btn_disable.setFixedWidth(132)
                btn_disable.setEnabled(not busy)
                btn_disable.clicked.connect(lambda: callbacks["remove"](item))
                act.addWidget(btn_disable)
        else:
            if not installed:
                btn_install = QPushButton("Install")
                btn_install.setObjectName("primaryButton")
                btn_install.setFixedWidth(120)
                btn_install.setEnabled(not busy)
                btn_install.clicked.connect(lambda: callbacks["install"](aid))
                act.addWidget(btn_install)
            else:
                btn_launch = QPushButton("Launch")
                btn_launch.setObjectName("primaryButton")
                btn_launch.setFixedWidth(120)
                btn_launch.clicked.connect(lambda: callbacks["launch"](aid))
                act.addWidget(btn_launch)

                if item.get("upgradable"):
                    btn_upd = QPushButton("Update")
                    btn_upd.setFixedWidth(120)
                    btn_upd.setEnabled(not busy)
                    btn_upd.clicked.connect(lambda: callbacks["update"](aid))
                    act.addWidget(btn_upd)

                btn_rm = QPushButton("Remove")
                btn_rm.setObjectName("dangerButton")
                btn_rm.setFixedWidth(120)
                btn_rm.setEnabled(not busy)
                btn_rm.clicked.connect(lambda: callbacks["remove"](item))
                act.addWidget(btn_rm)

        outer.addLayout(act, 0)


class AgoraStoreWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Agora-Store — Curated Sandboxed Apps")
        self.setMinimumSize(860, 620)
        self.resize(960, 700)
        if LOGO_PATH.is_file():
            self.setWindowIcon(QIcon(str(LOGO_PATH)))

        self._items: list[dict] = []
        self._active_category = "All"
        self._category_buttons: dict[str, QPushButton] = {}
        self._proc: QProcess | None = None
        self._active_task_label = ""

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header bar
        header = QFrame()
        header.setObjectName("topHeader")
        h_lay = QHBoxLayout(header)
        h_lay.setContentsMargins(14, 10, 14, 10)
        h_lay.setSpacing(10)

        if LOGO_PATH.is_file():
            logo_lbl = QLabel()
            logo_lbl.setPixmap(QPixmap(str(LOGO_PATH)).scaled(28, 28, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            h_lay.addWidget(logo_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(0)
        title_lbl = QLabel("Agora-Store")
        title_lbl.setStyleSheet("font-weight: bold; font-size: 16px; color: #35a854;")
        sub_lbl = QLabel("Allowlisted catalog • bubblewrap sandboxing • agora-ns apt isolation")
        sub_lbl.setStyleSheet("color: #888888; font-size: 11px;")
        title_col.addWidget(title_lbl)
        title_col.addWidget(sub_lbl)
        h_lay.addLayout(title_col)

        h_lay.addStretch(1)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search catalog...")
        self.search_input.setFixedWidth(220)
        self.search_input.textChanged.connect(self._render_cards)
        h_lay.addWidget(self.search_input)

        self.btn_check_updates = QPushButton("Check Updates")
        self.btn_check_updates.clicked.connect(self._on_refresh_apt)
        h_lay.addWidget(self.btn_check_updates)

        self.btn_update_all = QPushButton("Update All")
        self.btn_update_all.clicked.connect(self._on_update_all)
        h_lay.addWidget(self.btn_update_all)

        root.addWidget(header)

        # Main content area
        body = QVBoxLayout()
        body.setContentsMargins(14, 10, 14, 12)
        body.setSpacing(10)

        # Category strip + summary count
        cat_row = QHBoxLayout()
        cat_row.setSpacing(6)
        for cat in ("All", "Installed", "Security", "Creative", "Media", "Network", "Dev & Audit", "Services"):
            btn = QPushButton(cat)
            btn.setObjectName("categoryTab")
            btn.setProperty("active", "true" if cat == self._active_category else "false")
            btn.clicked.connect(lambda _checked=False, c=cat: self._select_category(c))
            self._category_buttons[cat] = btn
            cat_row.addWidget(btn)
        cat_row.addStretch(1)
        self.lbl_summary = QLabel("Loading catalog...")
        self.lbl_summary.setStyleSheet("color: #9ca3af; font-family: monospace; font-size: 11px;")
        cat_row.addWidget(self.lbl_summary)
        body.addLayout(cat_row)

        # Scrollable card container
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.cards_host = QWidget()
        self.cards_layout = QVBoxLayout(self.cards_host)
        self.cards_layout.setContentsMargins(0, 0, 4, 0)
        self.cards_layout.setSpacing(8)
        self.cards_layout.addStretch(1)
        self.scroll.setWidget(self.cards_host)
        body.addWidget(self.scroll, 1)

        # Compact activity console
        console_hdr = QHBoxLayout()
        self.lbl_task_status = QLabel("Idle")
        self.lbl_task_status.setStyleSheet("color: #9ca3af; font-family: monospace; font-size: 11px;")
        btn_clear_log = QPushButton("Clear Log")
        btn_clear_log.setFixedHeight(24)
        btn_clear_log.setStyleSheet("font-size: 11px; padding: 2px 8px;")
        btn_clear_log.clicked.connect(lambda: self.log_view.clear())
        console_hdr.addWidget(QLabel("ACTIVITY LOG"))
        console_hdr.itemAt(0).widget().setObjectName("sectionHeader")
        console_hdr.addSpacing(10)
        console_hdr.addWidget(self.lbl_task_status, 1)
        console_hdr.addWidget(btn_clear_log)
        body.addLayout(console_hdr)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(90)
        self.log_view.setMaximumHeight(135)
        self.log_view.setStyleSheet("font-family: monospace; font-size: 11px;")
        self.log_view.setPlaceholderText("Install, update, sandbox launch, and health probe logs appear here...")
        body.addWidget(self.log_view)

        root.addLayout(body, 1)

        QTimer.singleShot(50, self.refresh_catalog)

    def _log(self, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        self.log_view.appendPlainText(f"[{ts}] {msg}")

    def _is_busy(self) -> bool:
        return self._proc is not None and self._proc.state() != QProcess.ProcessState.NotRunning

    def _select_category(self, cat: str) -> None:
        self._active_category = cat
        for name, btn in self._category_buttons.items():
            btn.setProperty("active", "true" if name == cat else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._render_cards()

    def refresh_catalog(self) -> None:
        try:
            res = subprocess.run(
                [STORE_CTL_BIN, "status", "--json"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if res.returncode != 0:
                self._log(f"ERROR reading catalog status: {(res.stderr or res.stdout).strip()}")
                return
            data = json.loads(res.stdout)
            self._items = list(data.get("apps", []))
        except Exception as exc:
            self._log(f"ERROR querying agora-store-ctl: {exc}")
            return

        installed_cnt = sum(1 for i in self._items if i.get("installed"))
        upgradable_cnt = sum(1 for i in self._items if i.get("upgradable"))
        self.lbl_summary.setText(f"{installed_cnt}/{len(self._items)} active • {upgradable_cnt} update(s)")
        self.btn_update_all.setText(f"Update All ({upgradable_cnt})" if upgradable_cnt else "Update All")
        self._update_toolbar_state()
        self._render_cards()

    def _update_toolbar_state(self) -> None:
        busy = self._is_busy()
        self.btn_check_updates.setEnabled(not busy)
        self.btn_update_all.setEnabled(not busy)

    def _render_cards(self) -> None:
        while self.cards_layout.count():
            child = self.cards_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        query = self.search_input.text().strip().lower()
        busy = self._is_busy()
        callbacks = {
            "install": self._on_install,
            "remove": self._on_remove,
            "update": self._on_update_one,
            "launch": self._on_launch,
            "probe": self._on_probe_service,
        }

        shown = 0
        for item in self._items:
            if self._active_category == "Installed" and not item.get("installed"):
                continue
            elif self._active_category not in ("All", "Installed") and item.get("category") != self._active_category:
                continue

            if query:
                hay = f"{item.get('id','')} {item.get('name','')} {item.get('summary','')} {item.get('category','')} {item.get('net_mode','')}".lower()
                if query not in hay:
                    continue

            card = AppCard(item, callbacks, busy=busy, parent=self.cards_host)
            self.cards_layout.addWidget(card)
            shown += 1

        if shown == 0:
            empty = QLabel("No catalog entries match the current filter.")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("color: #777777; padding: 40px;")
            self.cards_layout.addWidget(empty)

        self.cards_layout.addStretch(1)

    def _run_privileged(self, ctl_args: list[str], label: str, post_hook=None) -> None:
        if self._is_busy():
            self._log("Another privileged operation is already running.")
            return

        self._active_task_label = label
        self.lbl_task_status.setText(f"Running: {label}...")
        self.lbl_task_status.setStyleSheet("color: #fbbf24; font-family: monospace; font-size: 11px;")
        self._log(f"Starting: {label}")

        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self._proc = proc
        self._update_toolbar_state()
        self._render_cards()

        def _on_output():
            raw = bytes(proc.readAllStandardOutput()).decode("utf-8", errors="replace")
            for line in raw.splitlines():
                if line.strip():
                    self.log_view.appendPlainText(f"  {line}")

        def _on_finished(exit_code: int, _exit_status):
            _on_output()
            self._proc = None
            if exit_code == 0:
                self.lbl_task_status.setText(f"Done: {label}")
                self.lbl_task_status.setStyleSheet("color: #4ade80; font-family: monospace; font-size: 11px;")
                self._log(f"Completed: {label}")
                if post_hook:
                    post_hook()
            else:
                self.lbl_task_status.setText(f"Failed ({exit_code}): {label}")
                self.lbl_task_status.setStyleSheet("color: #f87171; font-family: monospace; font-size: 11px;")
                self._log(f"FAILED (exit {exit_code}): {label}")
            self.refresh_catalog()

        proc.readyReadStandardOutput.connect(_on_output)
        proc.finished.connect(_on_finished)
        proc.start(PKEXEC_BIN, [STORE_CTL_BIN, *ctl_args])

    def _on_refresh_apt(self) -> None:
        self._run_privileged(["refresh"], "Check catalog updates (apt-get update in agora-ns)")

    def _on_update_all(self) -> None:
        self._run_privileged(["update"], "Update all installed catalog apps")

    def _on_update_one(self, app_id: str) -> None:
        self._run_privileged(["update", app_id], f"Update {app_id}")

    def _on_install(self, app_id: str) -> None:
        self._run_privileged(["install", app_id], f"Install {app_id}")

    def _on_remove(self, item: dict) -> None:
        aid = str(item["id"])
        name = str(item.get("name", aid))
        is_service = item.get("type") == "published-service"

        box = QMessageBox(self)
        box.setWindowTitle(f"Remove {name}")
        box.setIcon(QMessageBox.Icon.Question)
        wipe_chk = None
        if is_service:
            box.setText(f"Stop and unregister '{name}'?")
        else:
            box.setText(f"Uninstall '{name}' and remove its sandboxed menu launcher?")
            sb_dir = SANDBOX_ROOT / aid
            if sb_dir.exists():
                wipe_chk = QCheckBox(f"Also wipe sandbox profile ({sb_dir})")
                wipe_chk.setChecked(False)
                box.setCheckBox(wipe_chk)

        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return

        wipe_sandbox = bool(wipe_chk and wipe_chk.isChecked())

        def _after_remove():
            if wipe_sandbox:
                sb_dir = SANDBOX_ROOT / aid
                if sb_dir.exists():
                    try:
                        shutil.rmtree(sb_dir)
                        self._log(f"Wiped sandbox directory: {sb_dir}")
                    except Exception as exc:
                        self._log(f"WARNING: could not wipe {sb_dir}: {exc}")

        self._run_privileged(["remove", aid], f"Remove {aid}", post_hook=_after_remove)

    def _on_launch(self, app_id: str) -> None:
        self._log(f"Launching '{app_id}' via agora-launch...")
        ok = QProcess.startDetached(LAUNCH_BIN, [app_id])
        if not ok:
            self._log(f"ERROR: failed to spawn {LAUNCH_BIN} {app_id}")
            QMessageBox.warning(self, "Launch Failed", f"Could not start {app_id} via {LAUNCH_BIN}.")

    def _on_probe_service(self, item: dict) -> None:
        slug = str(item.get("service_slug", item["id"]))
        ok, detail = probe_published_service(slug)
        tag = "OK" if ok else "FAIL"
        self._log(f"[PROBE {tag}] {slug}: {detail}")
        self.lbl_task_status.setText(f"Probe {slug}: {detail}")
        self.lbl_task_status.setStyleSheet(
            f"color: {'#4ade80' if ok else '#f87171'}; font-family: monospace; font-size: 11px;"
        )


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("Agora-Store")
    app.setStyleSheet(STORE_STYLE)
    win = AgoraStoreWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
