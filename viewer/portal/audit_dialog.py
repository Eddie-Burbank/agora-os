#!/usr/bin/python3 -I
"""Read-only Security Audit dialog for Agora Portal backed by /usr/local/bin/agora-audit."""

from __future__ import annotations

import json
import sys
from typing import Any

from PyQt6.QtCore import QProcess, Qt
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

AUDIT_BIN = "/usr/local/bin/agora-audit"
PKEXEC_BIN = "/usr/bin/pkexec"

STATUS_META: dict[str, tuple[str, str]] = {
    "pass": ("PASS", "#7ee787"),
    "warn": ("WARN", "#e06c3a"),
    "fail": ("FAIL", "#ff7b72"),
    "skip": ("SKIP", "#3b82f6"),
}

DIALOG_STYLE = """
QDialog#auditDialog {
    background-color: #0d0d0f;
    color: #e4e4e7;
    font-family: "Inter", "DejaVu Sans", sans-serif;
    font-size: 12px;
}
QLabel#auditTitle {
    color: #f4f4f5;
    font-size: 15px;
    font-weight: 700;
    letter-spacing: 0.4px;
}
QLabel#auditMeta {
    color: #9ca3af;
    font-size: 11px;
}
QFrame#summaryBar {
    background-color: #121212;
    border: 1px solid #26262a;
    border-radius: 3px;
}
QLabel#pillPass {
    background-color: #13261a;
    border: 1px solid #35a854;
    color: #7ee787;
    padding: 2px 8px;
    border-radius: 2px;
    font-weight: 700;
    font-size: 11px;
}
QLabel#pillWarn {
    background-color: #241912;
    border: 1px solid #e06c3a;
    color: #f2a079;
    padding: 2px 8px;
    border-radius: 2px;
    font-weight: 700;
    font-size: 11px;
}
QLabel#pillFail {
    background-color: #261414;
    border: 1px solid #8b2c2c;
    color: #ff7b72;
    padding: 2px 8px;
    border-radius: 2px;
    font-weight: 700;
    font-size: 11px;
}
QLabel#pillSkip {
    background-color: #121d2e;
    border: 1px solid #3b82f6;
    color: #93c5fd;
    padding: 2px 8px;
    border-radius: 2px;
    font-weight: 700;
    font-size: 11px;
}
QTableWidget {
    background-color: #121212;
    alternate-background-color: #16161a;
    color: #e4e4e7;
    border: 1px solid #26262a;
    gridline-color: #222226;
    selection-background-color: #1f2b22;
    selection-color: #f4f4f5;
}
QHeaderView::section {
    background-color: #181818;
    color: #9ca3af;
    border: none;
    border-right: 1px solid #26262a;
    border-bottom: 1px solid #26262a;
    padding: 5px 7px;
    font-weight: 600;
    font-size: 11px;
}
QPlainTextEdit#auditDetail {
    background-color: #121212;
    color: #d4d4d8;
    border: 1px solid #26262a;
    font-family: "JetBrains Mono", "DejaVu Sans Mono", monospace;
    font-size: 11px;
}
QComboBox {
    background-color: #181818;
    color: #f4f4f5;
    border: 1px solid #2e2e33;
    border-radius: 2px;
    padding: 4px 8px;
}
QComboBox QAbstractItemView {
    background-color: #181818;
    color: #f4f4f5;
    border: 1px solid #33333a;
    selection-background-color: #1a3b24;
    selection-color: #7ee787;
}
QPushButton {
    background-color: #181818;
    border: 1px solid #33333a;
    border-radius: 2px;
    padding: 5px 11px;
    color: #e4e4e7;
    font-weight: 600;
}
QPushButton:hover:enabled {
    background-color: #222228;
    border-color: #52525b;
}
QPushButton:disabled {
    color: #52525b;
    border-color: #222226;
    background-color: #121212;
}
QPushButton#primaryBtn {
    background-color: #1a3b24;
    border: 1px solid #35a854;
    color: #7ee787;
}
QPushButton#primaryBtn:hover:enabled {
    background-color: #235231;
    border-color: #7ee787;
}
"""


class AuditDialog(QDialog):
    """Compact read-only dialog displaying agora-audit --json results."""

    def __init__(self, parent=None, *, auto_run: bool = True) -> None:
        super().__init__(parent)
        self.setObjectName("auditDialog")
        self.setWindowTitle("Agora OS — Security Audit")
        self.resize(900, 580)
        self.setMinimumSize(720, 440)
        self.setStyleSheet(DIALOG_STYLE)

        self._proc: QProcess | None = None
        self._proc_admin = False
        self._out_buf = ""
        self._err_buf = ""
        self._report: dict[str, Any] = {}
        self._raw_json = ""

        self._build_ui()
        if auto_run:
            self.run_audit(admin=False)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        title = QLabel("AGORA OS // SECURITY SELF-AUDIT")
        title.setObjectName("auditTitle")
        self._meta_lbl = QLabel("Read-only check via /usr/local/bin/agora-audit --json")
        self._meta_lbl.setObjectName("auditMeta")
        self._meta_lbl.setTextFormat(Qt.TextFormat.PlainText)
        hdr.addWidget(title)
        hdr.addWidget(self._meta_lbl, 1)
        layout.addLayout(hdr)

        bar = QFrame()
        bar.setObjectName("summaryBar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(8, 6, 8, 6)
        bl.setSpacing(8)

        self._pill_pass = QLabel("0 PASS")
        self._pill_pass.setObjectName("pillPass")
        self._pill_warn = QLabel("0 WARN")
        self._pill_warn.setObjectName("pillWarn")
        self._pill_fail = QLabel("0 FAIL")
        self._pill_fail.setObjectName("pillFail")
        self._pill_skip = QLabel("0 SKIP")
        self._pill_skip.setObjectName("pillSkip")

        self._filter_combo = QComboBox()
        self._filter_combo.addItem("All checks", "all")
        self._filter_combo.addItem("Warnings & Failures", "issues")
        self._filter_combo.addItem("Skipped (Root-only)", "skip")
        self._filter_combo.addItem("Passed only", "pass")
        self._filter_combo.currentIndexChanged.connect(self._render_table)

        bl.addWidget(self._pill_pass)
        bl.addWidget(self._pill_warn)
        bl.addWidget(self._pill_fail)
        bl.addWidget(self._pill_skip)
        bl.addStretch(1)
        bl.addWidget(QLabel("Filter:"))
        bl.addWidget(self._filter_combo)
        layout.addWidget(bar)

        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(["Status", "Category", "Check", "Detail"])
        self._table.setAlternatingRowColors(True)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.verticalHeader().setVisible(False)
        hdr_view = self._table.horizontalHeader()
        hdr_view.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr_view.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr_view.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        hdr_view.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self._table.setColumnWidth(2, 290)
        self._table.itemSelectionChanged.connect(self._on_selection_changed)
        layout.addWidget(self._table, 1)

        self._detail_box = QPlainTextEdit()
        self._detail_box.setObjectName("auditDetail")
        self._detail_box.setReadOnly(True)
        self._detail_box.setMaximumHeight(96)
        self._detail_box.setPlaceholderText("Select a row to inspect full plain-text details and remediation notes.")
        layout.addWidget(self._detail_box)

        btns = QHBoxLayout()
        btns.setSpacing(6)
        self._btn_rerun = QPushButton("Re-run (Standard)")
        self._btn_rerun.clicked.connect(lambda: self.run_audit(admin=False))

        self._btn_admin = QPushButton("Full Audit (Admin)")
        self._btn_admin.setObjectName("primaryBtn")
        self._btn_admin.setToolTip("Runs /usr/bin/pkexec /usr/local/bin/agora-audit --json to inspect root-only checks.")
        self._btn_admin.clicked.connect(lambda: self.run_audit(admin=True))

        self._btn_copy = QPushButton("Copy JSON")
        self._btn_copy.setEnabled(False)
        self._btn_copy.clicked.connect(self._copy_json)

        self._btn_close = QPushButton("Close")
        self._btn_close.clicked.connect(self.close)

        btns.addWidget(self._btn_rerun)
        btns.addWidget(self._btn_admin)
        btns.addWidget(self._btn_copy)
        btns.addStretch(1)
        btns.addWidget(self._btn_close)
        layout.addLayout(btns)

    def _set_busy(self, busy: bool) -> None:
        self._btn_rerun.setEnabled(not busy)
        self._btn_admin.setEnabled(not busy)
        self._btn_copy.setEnabled((not busy) and bool(self._raw_json))

    def run_audit(self, *, admin: bool = False) -> None:
        if self._proc is not None:
            return
        self._proc_admin = admin
        self._out_buf = ""
        self._err_buf = ""
        self._set_busy(True)
        self._meta_lbl.setText(
            "Running full audit via pkexec..." if admin else "Running standard unprivileged audit..."
        )

        proc = QProcess(self)
        # Keep stderr separate so Polkit/debug messages never corrupt JSON stdout
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        if admin:
            proc.setProgram(PKEXEC_BIN)
            proc.setArguments([AUDIT_BIN, "--json"])
        else:
            proc.setProgram(AUDIT_BIN)
            proc.setArguments(["--json"])
        proc.readyReadStandardOutput.connect(self._read_stdout)
        proc.readyReadStandardError.connect(self._read_stderr)
        proc.finished.connect(self._on_finished)
        proc.errorOccurred.connect(self._on_error)
        self._proc = proc
        proc.start()

    def _read_stdout(self) -> None:
        if self._proc is not None:
            self._out_buf += bytes(self._proc.readAllStandardOutput()).decode("utf-8", errors="replace")

    def _read_stderr(self) -> None:
        if self._proc is not None:
            self._err_buf += bytes(self._proc.readAllStandardError()).decode("utf-8", errors="replace")

    def _on_finished(self, exit_code: int, _status: QProcess.ExitStatus) -> None:
        self._read_stdout()
        self._read_stderr()
        admin = self._proc_admin
        self._proc = None

        if admin and exit_code in (126, 127) and not self._out_buf.strip():
            self._meta_lbl.setText("Admin audit cancelled or not authorized.")
            self._set_busy(False)
            return

        # agora-audit exits 1 when any check fails, so parse JSON on both 0 and 1
        try:
            data = json.loads(self._out_buf)
            if not isinstance(data, dict) or not isinstance(data.get("checks"), list):
                raise ValueError("unexpected report schema")
        except Exception as exc:
            err_msg = self._err_buf.strip() or str(exc)
            self._meta_lbl.setText(f"Audit failed (exit {exit_code}).")
            self._detail_box.setPlainText(f"Error parsing agora-audit output:\n{err_msg}")
            self._set_busy(False)
            return

        self._report = data
        self._raw_json = json.dumps(data, indent=2)
        s = data.get("summary") or {}
        self._pill_pass.setText(f"{int(s.get('pass', 0))} PASS")
        self._pill_warn.setText(f"{int(s.get('warn', 0))} WARN")
        self._pill_fail.setText(f"{int(s.get('fail', 0))} FAIL")
        self._pill_skip.setText(f"{int(s.get('skip', 0))} SKIP")

        mode_txt = "root (full)" if data.get("is_root") else "unprivileged (partial)"
        ts = str(data.get("timestamp") or "")
        self._meta_lbl.setText(f"Mode: {mode_txt}  •  {ts}")
        self._render_table()
        self._set_busy(False)

    def _on_error(self, err: QProcess.ProcessError) -> None:
        if self._proc is None:
            return
        if err == QProcess.ProcessError.FailedToStart:
            prog = self._proc.program()
            self._proc = None
            self._meta_lbl.setText(f"Failed to start {prog}")
            self._detail_box.setPlainText(f"Could not execute: {prog}")
            self._set_busy(False)

    def _render_table(self) -> None:
        filt = self._filter_combo.currentData() or "all"
        checks = self._report.get("checks") or []
        rows: list[dict[str, Any]] = []
        for chk in checks:
            if not isinstance(chk, dict):
                continue
            st = str(chk.get("status") or "").lower()
            if filt == "issues" and st not in ("warn", "fail"):
                continue
            if filt == "skip" and st != "skip":
                continue
            if filt == "pass" and st != "pass":
                continue
            rows.append(chk)

        self._table.setRowCount(len(rows))
        bold_font = QFont()
        bold_font.setBold(True)

        for r_idx, chk in enumerate(rows):
            st = str(chk.get("status") or "").lower()
            badge, color_hex = STATUS_META.get(st, (st.upper() or "?", "#e4e4e7"))
            st_item = QTableWidgetItem(badge)
            st_item.setForeground(QColor(color_hex))
            st_item.setFont(bold_font)
            st_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            st_item.setData(Qt.ItemDataRole.UserRole, chk)

            cat_item = QTableWidgetItem(str(chk.get("category") or ""))
            title_item = QTableWidgetItem(str(chk.get("title") or ""))
            detail_text = str(chk.get("detail") or "")
            if chk.get("remediation") and st in ("warn", "fail", "skip"):
                detail_text = f"{detail_text}  ->  {chk['remediation']}" if detail_text else str(chk["remediation"])
            det_item = QTableWidgetItem(detail_text)

            self._table.setItem(r_idx, 0, st_item)
            self._table.setItem(r_idx, 1, cat_item)
            self._table.setItem(r_idx, 2, title_item)
            self._table.setItem(r_idx, 3, det_item)

        if rows:
            self._table.selectRow(0)
        else:
            self._detail_box.setPlainText("No checks match the selected filter.")

    def _on_selection_changed(self) -> None:
        items = self._table.selectedItems()
        if not items:
            return
        chk = self._table.item(items[0].row(), 0).data(Qt.ItemDataRole.UserRole)
        if not isinstance(chk, dict):
            return
        lines = [
            f"[{str(chk.get('status') or '').upper()}] {chk.get('title') or ''}",
            f"ID: {chk.get('id') or ''}  |  Category: {chk.get('category') or ''}",
        ]
        if chk.get("detail"):
            lines.append(f"Detail: {chk['detail']}")
        if chk.get("remediation"):
            lines.append(f"Remediation: {chk['remediation']}")
        self._detail_box.setPlainText("\n".join(lines))

    def _copy_json(self) -> None:
        if self._raw_json:
            QApplication.clipboard().setText(self._raw_json)
            self._meta_lbl.setText("Copied audit JSON to clipboard.")

    def _shutdown_proc(self) -> None:
        proc = self._proc
        if proc is None:
            return
        self._proc = None
        for sig in (proc.readyReadStandardOutput, proc.readyReadStandardError, proc.finished, proc.errorOccurred):
            try:
                sig.disconnect()
            except Exception:
                pass
        if proc.state() != QProcess.ProcessState.NotRunning:
            proc.terminate()
            if not proc.waitForFinished(1500):
                proc.kill()
                proc.waitForFinished(1000)

    def reject(self) -> None:
        self._shutdown_proc()
        super().reject()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self._shutdown_proc()
        super().closeEvent(event)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Agora Audit")
    dlg = AuditDialog()
    dlg.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
