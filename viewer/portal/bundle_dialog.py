"""Compact dark brutalist PyQt6 dialog wrapping /usr/local/bin/agora-bundle."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PyQt6.QtCore import QProcess, Qt
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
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

BUNDLE_BIN = "/usr/local/bin/agora-bundle"

STYLE = """
QDialog#bundleDialog { background:#0d0d0f; color:#e4e4e7; font-family:"Inter","DejaVu Sans",sans-serif; font-size:12px; }
QLabel#title { color:#f4f4f5; font-size:15px; font-weight:700; }
QLabel#muted { color:#9ca3af; font-size:11px; }
QTabWidget::pane { background:#121212; border:1px solid #26262a; }
QTabBar::tab { background:#181818; color:#9ca3af; padding:6px 14px; border:1px solid #26262a; }
QTabBar::tab:selected { background:#121212; color:#7ee787; border-bottom-color:#35a854; }
QLineEdit, QComboBox, QPlainTextEdit { background:#181818; color:#f4f4f5; border:1px solid #2e2e33; padding:4px 7px; border-radius:2px; }
QPlainTextEdit#logBox { background:#0f0f12; font-family:"JetBrains Mono","DejaVu Sans Mono",monospace; font-size:11px; }
QPushButton { background:#181818; border:1px solid #33333a; padding:5px 11px; color:#e4e4e7; font-weight:600; border-radius:2px; }
QPushButton:hover:enabled { background:#222228; border-color:#52525b; }
QPushButton#primary { background:#1a3b24; border:1px solid #35a854; color:#7ee787; }
QPushButton#primary:hover:enabled { background:#235231; border-color:#7ee787; }
"""


class BundleDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("bundleDialog")
        self.setWindowTitle("Agora OS — Offline Sneakernet Bundles (.agorapkg)")
        self.resize(680, 480)
        self.setStyleSheet(STYLE)
        self._proc: QProcess | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        hdr = QLabel("OFFLINE BUNDLES // Ed25519 .agorapkg")
        hdr.setObjectName("title")
        sub = QLabel("Export, verify, and import signed snapshots over USB/LAN. Zero auto-execution; SVG & traversal rejected.")
        sub.setObjectName("muted")
        sub.setTextFormat(Qt.TextFormat.PlainText)
        root.addWidget(hdr)
        root.addWidget(sub)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_export_tab(), "Export")
        self.tabs.addTab(self._build_verify_tab(), "Verify")
        self.tabs.addTab(self._build_import_tab(), "Import")
        root.addWidget(self.tabs)

        self.log_box = QPlainTextEdit()
        self.log_box.setObjectName("logBox")
        self.log_box.setReadOnly(True)
        self.log_box.setPlaceholderText("Plain-text CLI output appears here.")
        root.addWidget(self.log_box, 1)

        bottom = QHBoxLayout()
        btn_clear = QPushButton("Clear Log")
        btn_clear.clicked.connect(self.log_box.clear)
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.close)
        bottom.addWidget(btn_clear)
        bottom.addStretch(1)
        bottom.addWidget(btn_close)
        root.addLayout(bottom)

    def _build_export_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        self.exp_kind = QComboBox()
        self.exp_kind.addItems(["blog", "card", "site", "drop-outbox"])
        self.exp_input = QLineEdit()
        self.exp_input.setPlaceholderText("Optional source folder (required for 'site')")
        btn_exp_in = QPushButton("Browse…")
        btn_exp_in.clicked.connect(lambda: self._pick_dir(self.exp_input))
        in_row = QHBoxLayout()
        in_row.addWidget(self.exp_input, 1)
        in_row.addWidget(btn_exp_in)

        self.exp_out = QLineEdit(str(Path.home() / "Downloads" / "agora-snapshot.agorapkg"))
        btn_exp_out = QPushButton("Save As…")
        btn_exp_out.clicked.connect(self._pick_save_archive)
        out_row = QHBoxLayout()
        out_row.addWidget(self.exp_out, 1)
        out_row.addWidget(btn_exp_out)

        self.exp_label = QLineEdit()
        self.exp_label.setPlaceholderText("Short description label (optional)")
        self.exp_force = QCheckBox("Overwrite output file if it exists")

        self.btn_export = QPushButton("Export Signed Bundle")
        self.btn_export.setObjectName("primary")
        self.btn_export.clicked.connect(self._run_export)

        form.addRow("Kind:", self.exp_kind)
        form.addRow("Source:", in_row)
        form.addRow("Output:", out_row)
        form.addRow("Label:", self.exp_label)
        form.addRow("", self.exp_force)
        form.addRow("", self.btn_export)
        return w

    def _build_verify_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        self.ver_file = QLineEdit()
        self.ver_file.setPlaceholderText("/path/to/bundle.agorapkg")
        btn_ver_f = QPushButton("Browse…")
        btn_ver_f.clicked.connect(lambda: self._pick_open_archive(self.ver_file))
        frow = QHBoxLayout()
        frow.addWidget(self.ver_file, 1)
        frow.addWidget(btn_ver_f)

        self.ver_pin = QLineEdit()
        self.ver_pin.setPlaceholderText("Optional 64-hex Ed25519 pubkey or contact alias")
        self.btn_verify = QPushButton("Verify Signature & Integrity")
        self.btn_verify.setObjectName("primary")
        self.btn_verify.clicked.connect(self._run_verify)

        form.addRow("Archive:", frow)
        form.addRow("Pin signer:", self.ver_pin)
        form.addRow("", self.btn_verify)
        return w

    def _build_import_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        self.imp_file = QLineEdit()
        self.imp_file.setPlaceholderText("/path/to/bundle.agorapkg")
        btn_imp_f = QPushButton("Browse…")
        btn_imp_f.clicked.connect(lambda: self._pick_open_archive(self.imp_file))
        frow = QHBoxLayout()
        frow.addWidget(self.imp_file, 1)
        frow.addWidget(btn_imp_f)

        self.imp_dest = QLineEdit()
        self.imp_dest.setPlaceholderText("Optional target folder (safe default per kind)")
        btn_imp_d = QPushButton("Browse…")
        btn_imp_d.clicked.connect(lambda: self._pick_dir(self.imp_dest))
        drow = QHBoxLayout()
        drow.addWidget(self.imp_dest, 1)
        drow.addWidget(btn_imp_d)

        self.imp_pin = QLineEdit()
        self.imp_pin.setPlaceholderText("Optional 64-hex Ed25519 pubkey or contact alias")
        self.imp_force = QCheckBox("Allow overwriting existing destination files")
        self.imp_skip_bl = QCheckBox("Air-gapped import (skip daemon blocklist check)")

        self.btn_import = QPushButton("Verify & Import Bundle")
        self.btn_import.setObjectName("primary")
        self.btn_import.clicked.connect(self._run_import)

        form.addRow("Archive:", frow)
        form.addRow("Destination:", drow)
        form.addRow("Pin signer:", self.imp_pin)
        form.addRow("", self.imp_force)
        form.addRow("", self.imp_skip_bl)
        form.addRow("", self.btn_import)
        return w

    def _pick_dir(self, target: QLineEdit) -> None:
        path = QFileDialog.getExistingDirectory(self, "Select Directory", str(Path.home()))
        if path:
            target.setText(path)

    def _pick_open_archive(self, target: QLineEdit) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select .agorapkg Bundle", str(Path.home() / "Downloads"),
            "Agora Bundles (*.agorapkg);;All Files (*)",
        )
        if path:
            target.setText(path)

    def _pick_save_archive(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Save .agorapkg Bundle", self.exp_out.text().strip() or str(Path.home() / "Downloads"),
            "Agora Bundles (*.agorapkg);;All Files (*)",
        )
        if path:
            if not path.endswith(".agorapkg"):
                path += ".agorapkg"
            self.exp_out.setText(path)

    def _set_busy(self, busy: bool) -> None:
        for b in (self.btn_export, self.btn_verify, self.btn_import):
            b.setEnabled(not busy)

    def _spawn(self, args: list[str]) -> None:
        if self._proc is not None:
            return
        self.log_box.appendPlainText(f"\n$ {BUNDLE_BIN} " + " ".join(args))
        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.setProgram(BUNDLE_BIN)
        proc.setArguments(args)
        proc.readyReadStandardOutput.connect(self._read_out)
        proc.finished.connect(self._on_done)
        self._proc = proc
        self._set_busy(True)
        proc.start()

    def _read_out(self) -> None:
        if self._proc is not None:
            txt = bytes(self._proc.readAllStandardOutput()).decode("utf-8", errors="replace")
            if txt:
                self.log_box.appendPlainText(txt.rstrip("\n"))

    def _on_done(self, code: int, _status: QProcess.ExitStatus) -> None:
        self._read_out()
        self._proc = None
        self.log_box.appendPlainText(f"[exit {code}]")
        self._set_busy(False)

    def _run_export(self) -> None:
        out = self.exp_out.text().strip()
        if not out:
            QMessageBox.warning(self, "Missing Output", "Choose an output .agorapkg file path.")
            return
        args = ["export", "--kind", self.exp_kind.currentText(), "--out", out]
        if self.exp_input.text().strip():
            args += ["--input", self.exp_input.text().strip()]
        if self.exp_label.text().strip():
            args += ["--label", self.exp_label.text().strip()]
        if self.exp_force.isChecked():
            args.append("--force")
        self._spawn(args)

    def _run_verify(self) -> None:
        arch = self.ver_file.text().strip()
        if not arch:
            QMessageBox.warning(self, "Missing Archive", "Choose a .agorapkg archive to verify.")
            return
        args = ["verify", arch]
        if self.ver_pin.text().strip():
            args += ["--expect-pubkey", self.ver_pin.text().strip()]
        self._spawn(args)

    def _run_import(self) -> None:
        arch = self.imp_file.text().strip()
        if not arch:
            QMessageBox.warning(self, "Missing Archive", "Choose a .agorapkg archive to import.")
            return
        args = ["import", arch]
        if self.imp_dest.text().strip():
            args += ["--dest", self.imp_dest.text().strip()]
        if self.imp_pin.text().strip():
            args += ["--expect-pubkey", self.imp_pin.text().strip()]
        if self.imp_force.isChecked():
            args.append("--force")
        if self.imp_skip_bl.isChecked():
            args.append("--skip-blocklist-check")
        self._spawn(args)

    def _stop(self) -> None:
        if self._proc is not None:
            self._proc.terminate()
            if not self._proc.waitForFinished(1500):
                self._proc.kill()
                self._proc.waitForFinished(1000)
            self._proc = None

    def reject(self) -> None:
        self._stop()
        super().reject()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self._stop()
        super().closeEvent(event)


def main() -> int:
    app = QApplication(sys.argv)
    dlg = BundleDialog()
    dlg.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
