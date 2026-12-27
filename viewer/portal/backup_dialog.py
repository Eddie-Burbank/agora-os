"""Agora Portal — Encrypted Identity Backup, Verification & Restore Dialog."""

from __future__ import annotations

import datetime
import json
import subprocess
from pathlib import Path

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

BACKUP_BIN = "/usr/local/sbin/agora-backup"
MIN_PASSPHRASE_LEN = 8


def _fmt_bytes(n: int) -> str:
    val = float(max(0, int(n)))
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024.0 or unit == "GB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{n} B"


class _BackupCmdWorker(QThread):
    """Runs pkexec /usr/local/sbin/agora-backup off the GUI thread with stdin passphrase."""

    finished = pyqtSignal(dict)

    def __init__(self, args: list[str], passphrase: str):
        super().__init__()
        self._args = args
        self._passphrase = passphrase

    def run(self):
        cmd = ["pkexec", BACKUP_BIN, *self._args, "--passphrase-stdin", "--json"]
        try:
            res = subprocess.run(
                cmd,
                input=self._passphrase + "\n",
                capture_output=True,
                text=True,
                timeout=300,
                check=False,
            )
        except subprocess.TimeoutExpired:
            self.finished.emit({"ok": False, "error": "Backup operation timed out."})
            return
        except Exception as e:
            self.finished.emit({"ok": False, "error": str(e)})
            return

        stdout = (res.stdout or "").strip()
        stderr = (res.stderr or "").strip()

        if stdout:
            try:
                data = json.loads(stdout)
                if isinstance(data, dict):
                    self.finished.emit(data)
                    return
            except ValueError:
                pass

        if res.returncode in (126, 127):
            self.finished.emit({"ok": False, "error": "Authentication cancelled or denied."})
            return

        err_msg = stderr or stdout or f"Command exited with code {res.returncode}"
        self.finished.emit({"ok": False, "error": err_msg})


class BackupDialog(QDialog):
    """Modal dialog for exporting, inspecting, and restoring .agorabak archives."""

    identity_restored = pyqtSignal(dict)

    def __init__(self, short_id: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Agora OS — Identity Backup & Restore")
        self.setMinimumSize(640, 600)
        self.resize(660, 620)
        self._short_id = (short_id or "node").strip()[:16]
        self._worker: _BackupCmdWorker | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        header = QLabel(
            "Backups are encrypted locally with Scrypt + AES-256-GCM (AGORABK1). "
            "Your Ed25519 private key never touches disk unencrypted."
        )
        header.setWordWrap(True)
        header.setStyleSheet("color: #9ca3af; font-size: 12px;")
        root.addWidget(header)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_export_tab(), "Export Backup")
        self.tabs.addTab(self._build_inspect_tab(), "Verify / Inspect")
        self.tabs.addTab(self._build_restore_tab(), "Restore Identity")
        root.addWidget(self.tabs, 1)

        self.status_out = QPlainTextEdit()
        self.status_out.setReadOnly(True)
        self.status_out.setMinimumHeight(80)
        self.status_out.setMaximumHeight(105)
        self.status_out.setPlaceholderText("Status & verification details will appear here...")
        root.addWidget(self.status_out)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_close)
        root.addLayout(btn_row)

    # --- Tabs ---

    def _build_export_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)

        info = QLabel(
            "Snapshots your Ed25519 key (secret.key), contacts & index DB, P2P mail DB, "
            "all [SITE] SQLite databases, published services registry, Tor service keys (if any), "
            "and Portal config."
        )
        info.setWordWrap(True)
        lay.addWidget(info)

        form = QFormLayout()
        form.setSpacing(8)

        today = datetime.date.today().strftime("%Y%m%d")
        default_path = str(Path.home() / f"agora-identity-{self._short_id}-{today}.agorabak")
        self.exp_path = QLineEdit(default_path)
        btn_browse = QPushButton("Browse...")
        btn_browse.clicked.connect(self._browse_export_path)
        row_path = QHBoxLayout()
        row_path.addWidget(self.exp_path, 1)
        row_path.addWidget(btn_browse)
        form.addRow("Save to:", row_path)

        self.exp_pw1 = QLineEdit()
        self.exp_pw1.setEchoMode(QLineEdit.EchoMode.Password)
        self.exp_pw1.setPlaceholderText(f"Minimum {MIN_PASSPHRASE_LEN} characters")
        form.addRow("Passphrase:", self.exp_pw1)

        self.exp_pw2 = QLineEdit()
        self.exp_pw2.setEchoMode(QLineEdit.EchoMode.Password)
        self.exp_pw2.setPlaceholderText("Confirm passphrase")
        form.addRow("Confirm:", self.exp_pw2)

        self._fix_form_metrics(form)
        lay.addLayout(form)

        self.exp_include_public = QCheckBox("Also include ~/Agora shared files (can make archive much larger)")
        lay.addWidget(self.exp_include_public)

        self.exp_show_pw = QCheckBox("Show passphrase")
        self.exp_show_pw.toggled.connect(
            lambda checked: self._toggle_echo([self.exp_pw1, self.exp_pw2], checked)
        )
        lay.addWidget(self.exp_show_pw)

        lay.addStretch(1)

        self.btn_export = QPushButton("Export Encrypted Backup")
        self.btn_export.setStyleSheet(
            "background-color: #238636; color: #ffffff; font-weight: bold; padding: 8px 14px;"
        )
        self.btn_export.clicked.connect(self._run_export)
        lay.addWidget(self.btn_export)
        return w

    def _build_inspect_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)

        info = QLabel(
            "Decrypts in RAM (/dev/shm) and verifies every SHA-256 checksum, key match, "
            "and SQLite database integrity without modifying your live node."
        )
        info.setWordWrap(True)
        lay.addWidget(info)

        form = QFormLayout()
        form.setSpacing(8)

        self.ins_path = QLineEdit()
        self.ins_path.setPlaceholderText("Select an .agorabak archive...")
        btn_browse = QPushButton("Browse...")
        btn_browse.clicked.connect(lambda: self._browse_open_path(self.ins_path))
        row_path = QHBoxLayout()
        row_path.addWidget(self.ins_path, 1)
        row_path.addWidget(btn_browse)
        form.addRow("Archive:", row_path)

        self.ins_pw = QLineEdit()
        self.ins_pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.ins_pw.setPlaceholderText("Backup passphrase")
        form.addRow("Passphrase:", self.ins_pw)

        self._fix_form_metrics(form)
        lay.addLayout(form)

        self.ins_show_pw = QCheckBox("Show passphrase")
        self.ins_show_pw.toggled.connect(lambda checked: self._toggle_echo([self.ins_pw], checked))
        lay.addWidget(self.ins_show_pw)

        lay.addStretch(1)

        self.btn_inspect = QPushButton("Verify Archive Integrity")
        self.btn_inspect.clicked.connect(self._run_inspect)
        lay.addWidget(self.btn_inspect)
        return w

    def _build_restore_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)

        warn = QLabel(
            "WARNING: Restoring replaces this machine's current node identity (secret.key), "
            "contacts/index, P2P mail, [SITE] databases, and service registry, then restarts agora-daemon. "
            "Export your current identity first if you want to keep it."
        )
        warn.setWordWrap(True)
        warn.setStyleSheet(
            "color: #ffb4a9; background-color: #2b1619; border: 1px solid #8b2c2c; "
            "border-radius: 6px; padding: 8px;"
        )
        lay.addWidget(warn)

        form = QFormLayout()
        form.setSpacing(8)

        self.res_path = QLineEdit()
        self.res_path.setPlaceholderText("Select an .agorabak archive...")
        btn_browse = QPushButton("Browse...")
        btn_browse.clicked.connect(lambda: self._browse_open_path(self.res_path))
        row_path = QHBoxLayout()
        row_path.addWidget(self.res_path, 1)
        row_path.addWidget(btn_browse)
        form.addRow("Archive:", row_path)

        self.res_pw = QLineEdit()
        self.res_pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.res_pw.setPlaceholderText("Backup passphrase")
        form.addRow("Passphrase:", self.res_pw)

        self._fix_form_metrics(form)
        lay.addLayout(form)

        self.res_include_public = QCheckBox("Also restore ~/Agora shared files (if included in archive)")
        lay.addWidget(self.res_include_public)

        self.res_show_pw = QCheckBox("Show passphrase")
        self.res_show_pw.toggled.connect(lambda checked: self._toggle_echo([self.res_pw], checked))
        lay.addWidget(self.res_show_pw)

        lay.addStretch(1)

        self.btn_restore = QPushButton("Restore Identity & Restart Daemon")
        self.btn_restore.setObjectName("dangerButton")
        self.btn_restore.setStyleSheet(
            "background-color: #8b2c2c; color: #ffffff; font-weight: bold; padding: 8px 14px;"
        )
        self.btn_restore.clicked.connect(self._run_restore)
        lay.addWidget(self.btn_restore)
        return w

    # --- Helpers ---

    @staticmethod
    def _fix_form_metrics(form: QFormLayout):
        form.setVerticalSpacing(10)
        form.setHorizontalSpacing(10)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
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
                            sw.setMinimumHeight(30)

    @staticmethod
    def _toggle_echo(edits: list[QLineEdit], show: bool):
        mode = QLineEdit.EchoMode.Normal if show else QLineEdit.EchoMode.Password
        for ed in edits:
            ed.setEchoMode(mode)

    def _browse_export_path(self):
        cur = self.exp_path.text().strip() or str(Path.home())
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Encrypted Agora Identity Backup",
            cur,
            "Agora Backup (*.agorabak);;All Files (*)",
        )
        if path:
            if not path.endswith(".agorabak"):
                path += ".agorabak"
            self.exp_path.setText(path)

    def _browse_open_path(self, target_edit: QLineEdit):
        cur = target_edit.text().strip() or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Agora Identity Backup",
            cur,
            "Agora Backup (*.agorabak);;All Files (*)",
        )
        if path:
            target_edit.setText(path)

    def _set_busy(self, busy: bool, msg: str = ""):
        for btn in (self.btn_export, self.btn_inspect, self.btn_restore, self.btn_close):
            btn.setEnabled(not busy)
        self.tabs.setEnabled(not busy)
        if msg:
            self.status_out.setPlainText(msg)

    def _start_worker(self, args: list[str], passphrase: str, busy_msg: str, on_done):
        if self._worker is not None and self._worker.isRunning():
            return
        self._set_busy(True, busy_msg)
        w = _BackupCmdWorker(args, passphrase)
        self._worker = w

        def _finish(resp: dict):
            self._set_busy(False)
            self._worker = None
            on_done(resp)

        w.finished.connect(_finish)
        w.start()

    # --- Actions ---

    def _run_export(self):
        out_path = self.exp_path.text().strip()
        pw1 = self.exp_pw1.text()
        pw2 = self.exp_pw2.text()
        if not out_path:
            QMessageBox.warning(self, "Missing Path", "Choose a destination file path for the backup.")
            return
        if len(pw1) < MIN_PASSPHRASE_LEN:
            QMessageBox.warning(
                self,
                "Passphrase Too Short",
                f"Use a passphrase of at least {MIN_PASSPHRASE_LEN} characters.",
            )
            return
        if pw1 != pw2:
            QMessageBox.warning(self, "Passphrase Mismatch", "The two passphrases do not match.")
            return

        args = ["export", "-o", out_path]
        if self.exp_include_public.isChecked():
            args.append("--include-public")

        def _done(resp: dict):
            self.exp_pw1.clear()
            self.exp_pw2.clear()
            if resp.get("ok"):
                text = (
                    f"[OK] Encrypted backup saved!\n"
                    f"File    : {resp.get('path')}\n"
                    f"Size    : {_fmt_bytes(resp.get('archive_bytes', 0))}\n"
                    f"Node ID : {resp.get('endpoint_id')} (agora@{resp.get('short_id')})\n"
                    f"Files   : {resp.get('file_count')} (public share included: {resp.get('include_public')})"
                )
                self.status_out.setPlainText(text)
            else:
                self.status_out.setPlainText(f"[ERR] Export failed: {resp.get('error')}")

        self._start_worker(
            args,
            pw1,
            "Waiting for administrator authentication and encrypting backup...",
            _done,
        )

    def _run_inspect(self):
        in_path = self.ins_path.text().strip()
        pw = self.ins_pw.text()
        if not in_path or not pw:
            QMessageBox.warning(self, "Missing Input", "Select an archive and enter its passphrase.")
            return

        def _done(resp: dict):
            self.ins_pw.clear()
            if resp.get("ok"):
                sites = ", ".join(resp.get("site_dbs") or []) or "none"
                tor_svcs = ", ".join(resp.get("tor_services") or []) or "none"
                text = (
                    f"[OK] Archive verified (AGORABK1 / Scrypt + AES-256-GCM)\n"
                    f"Node ID : {resp.get('endpoint_id')} (agora@{resp.get('short_id')})\n"
                    f"Created : {resp.get('created_at')} (Agora OS {resp.get('agora_version')})\n"
                    f"Files   : {resp.get('file_count')} ({_fmt_bytes(resp.get('total_uncompressed_bytes', 0))} uncompressed)\n"
                    f"Sites   : {sites}\n"
                    f"Onions  : {tor_svcs}\n"
                    f"Public  : {resp.get('public_file_count', 0)} file(s)"
                )
                self.status_out.setPlainText(text)
            else:
                self.status_out.setPlainText(f"[ERR] Verification failed: {resp.get('error')}")

        self._start_worker(
            ["inspect", "-i", in_path],
            pw,
            "Waiting for administrator authentication and verifying archive...",
            _done,
        )

    def _run_restore(self):
        in_path = self.res_path.text().strip()
        pw = self.res_pw.text()
        if not in_path or not pw:
            QMessageBox.warning(self, "Missing Input", "Select an archive and enter its passphrase.")
            return

        confirm = QMessageBox.warning(
            self,
            "Confirm Identity Restore",
            "This will overwrite this machine's current node key, contacts, mail, site databases, "
            "and published services registry, then restart agora-daemon.\n\n"
            "Proceed with restore?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        args = ["restore", "-i", in_path, "--yes"]
        if self.res_include_public.isChecked():
            args.append("--restore-public")

        def _done(resp: dict):
            self.res_pw.clear()
            if resp.get("ok"):
                text = (
                    f"[OK] Identity restored!\n"
                    f"Node ID : {resp.get('endpoint_id')} (agora@{resp.get('short_id')})\n"
                    f"Daemon  : {'ONLINE' if resp.get('daemon_online') else 'STARTING'}\n"
                    f"Public  : {resp.get('restored_public_files', 0)} file(s) restored"
                )
                self.status_out.setPlainText(text)
                self.identity_restored.emit(resp)
            else:
                self.status_out.setPlainText(f"[ERR] Restore failed: {resp.get('error')}")

        self._start_worker(
            args,
            pw,
            "Waiting for administrator authentication, verifying archive, and restoring node...",
            _done,
        )
