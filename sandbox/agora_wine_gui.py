#!/usr/bin/python3 -I
"""
agora_wine_gui.py — Dark brutalist PyQt6 launcher & runtime manager for agora-wine.

Wide two-column single-screen layout (no vertical scrolling required on 720p+).
Accepts an optional .exe/.msi path on the command line (pre-populates the form;
never auto-executes without explicit user confirmation).
"""

from __future__ import annotations

import json
import os
import pwd
import re
import shlex
import stat
import sys
from pathlib import Path

from PyQt6.QtCore import QProcess
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

AGORA_WINE_BIN = "/usr/local/bin/agora-wine"
WINE_CTL_BIN = "/usr/local/sbin/agora-wine-ctl"
PKEXEC_BIN = "/usr/bin/pkexec"
ICON_PATH = "/opt/agora/sandbox/agora-wine.svg"

PREFIX_ROOT_NAME = ".agora-wine-prefixes"
LOCKS_DIR_NAME = ".locks"
PREFIX_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
BUILTINS = ("winecfg", "notepad", "cmd", "regedit", "explorer", "taskmgr", "control")

STYLESHEET = """
QMainWindow, QWidget#root {
    background-color: #0d0d0f;
    color: #e4e4e7;
    font-family: "Inter", "DejaVu Sans", sans-serif;
    font-size: 12px;
}
QGroupBox {
    background-color: #121212;
    border: 1px solid #26262a;
    border-radius: 3px;
    margin-top: 8px;
    padding: 10px 8px 8px 8px;
    font-weight: 600;
    color: #f4f4f5;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 8px;
    padding: 0 4px;
    color: #7ee787;
    font-size: 11px;
    letter-spacing: 0.5px;
}
QFrame#warnBanner {
    background-color: #181310;
    border: 1px solid #e06c3a;
    border-left: 4px solid #e06c3a;
    border-radius: 2px;
}
QLabel#warnText {
    color: #f2a079;
    font-size: 11px;
}
QLabel#titleLabel {
    color: #f4f4f5;
    font-size: 16px;
    font-weight: 700;
    letter-spacing: 0.4px;
}
QLabel#subtitleLabel, QLabel#mutedLabel {
    color: #9ca3af;
    font-size: 11px;
}
QLabel#badgeOk {
    background-color: #13261a;
    border: 1px solid #35a854;
    color: #7ee787;
    padding: 2px 8px;
    border-radius: 2px;
    font-weight: 600;
    font-size: 11px;
}
QLabel#badgeWarn {
    background-color: #241912;
    border: 1px solid #e06c3a;
    color: #f2a079;
    padding: 2px 8px;
    border-radius: 2px;
    font-weight: 600;
    font-size: 11px;
}
QLabel#badgeErr {
    background-color: #261414;
    border: 1px solid #8b2c2c;
    color: #ff7b72;
    padding: 2px 8px;
    border-radius: 2px;
    font-weight: 600;
    font-size: 11px;
}
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {
    background-color: #181818;
    border: 1px solid #2e2e33;
    border-radius: 2px;
    padding: 4px 7px;
    color: #f4f4f5;
    selection-background-color: #35a854;
    selection-color: #0d0d0f;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus {
    border-color: #35a854;
}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {
    color: #6b7280;
    background-color: #121212;
}
QPlainTextEdit#console {
    font-family: "JetBrains Mono", "DejaVu Sans Mono", monospace;
    font-size: 11px;
    background-color: #0f0f12;
    color: #d4d4d8;
    border: 1px solid #26262a;
}
QPushButton {
    background-color: #181818;
    border: 1px solid #33333a;
    border-radius: 2px;
    padding: 5px 10px;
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
QPushButton#dangerBtn {
    background-color: #2b1414;
    border: 1px solid #8b2c2c;
    color: #ff7b72;
}
QPushButton#dangerBtn:hover:enabled {
    background-color: #3d1c1c;
    border-color: #ff7b72;
}
QCheckBox, QRadioButton {
    color: #e4e4e7;
    spacing: 6px;
}
QCheckBox:disabled, QRadioButton:disabled {
    color: #6b7280;
}
QComboBox QAbstractItemView {
    background-color: #181818;
    color: #f4f4f5;
    border: 1px solid #33333a;
    selection-background-color: #1a3b24;
    selection-color: #7ee787;
}
"""


def scan_prefixes(host_home: Path) -> dict[str, str]:
    """Return {prefix_name: arch_or_status} strictly read-only."""
    root = host_home / PREFIX_ROOT_NAME
    result: dict[str, str] = {}
    if not root.exists() or root.is_symlink():
        return result
    try:
        st_root = root.lstat()
        if not stat.S_ISDIR(st_root.st_mode) or st_root.st_uid != os.getuid():
            return result
        for item in sorted(root.iterdir()):
            if item.name == LOCKS_DIR_NAME or not PREFIX_NAME_RE.fullmatch(item.name):
                continue
            st = item.lstat()
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
                continue
            arch_file = item / ".agora-wine-arch"
            if arch_file.is_file() and not arch_file.is_symlink():
                val = arch_file.read_text(encoding="utf-8").strip()
                result[item.name] = val if val in ("win64", "win32") else "unknown"
            elif (item / ".wine" / "system.reg").is_file():
                result[item.name] = "unknown"
            else:
                result[item.name] = "uninitialized"
    except OSError:
        pass
    return result


class AgoraWineWindow(QMainWindow):
    def __init__(self, initial_target: str | None = None) -> None:
        super().__init__()
        self.setWindowTitle("Agora Wine — Offline Sandbox")
        if Path(ICON_PATH).is_file():
            self.setWindowIcon(QIcon(ICON_PATH))
        self.resize(1120, 620)
        self.setMinimumSize(940, 560)

        self._host_home = Path(pwd.getpwuid(os.getuid()).pw_dir)
        self._prefixes: dict[str, str] = {}
        self._runtime: dict = {"installed_mode": "none", "has_64": False, "has_32": False}
        self._proc: QProcess | None = None
        self._proc_kind: str = ""  # "runtime" | "dryrun" | "run" | "init" | "purge"
        self._status_proc: QProcess | None = None
        self._status_buf = ""

        self._build_ui()
        self.setStyleSheet(STYLESHEET)

        if initial_target:
            self._apply_initial_target(initial_target)

        self._refresh_prefixes()
        self._refresh_runtime_status()
        self._sync_ui_state()

    # ── UI Construction ───────────────────────────────────────────────────────
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(12, 10, 12, 10)
        root_layout.setSpacing(7)

        # Compact single-line header
        hdr = QHBoxLayout()
        hdr.setSpacing(12)
        title = QLabel("AGORA WINE // OFFLINE SANDBOX")
        title.setObjectName("titleLabel")
        subtitle = QLabel(
            "bubblewrap (--unshare-net)  •  isolated prefixes  •  zero access to /home/agora"
        )
        subtitle.setObjectName("subtitleLabel")
        hdr.addWidget(title)
        hdr.addWidget(subtitle, 1)
        root_layout.addLayout(hdr)

        # Compact X11 caveat banner
        banner = QFrame()
        banner.setObjectName("warnBanner")
        bl = QHBoxLayout(banner)
        bl.setContentsMargins(9, 5, 9, 5)
        self._warn_label = QLabel(
            "X11 :0 Caveat: GUI apps share the host Cinnamon X11 socket (keylogging / screen reading "
            "across X11 windows is possible — THREAT_MODEL.md §4.3). Use --no-x11 for CLI tools. "
            "Audio and GPU stay off unless opted in."
        )
        self._warn_label.setObjectName("warnText")
        self._warn_label.setWordWrap(True)
        bl.addWidget(self._warn_label)
        root_layout.addWidget(banner)

        # Full-width compact Wine Runtime strip
        rt_box = QGroupBox("WINE RUNTIME (ON-DEMAND VIA agora-ns)")
        rt_layout = QVBoxLayout(rt_box)
        rt_layout.setContentsMargins(4, 2, 4, 2)
        rt_layout.setSpacing(5)

        rt_top = QHBoxLayout()
        rt_top.setSpacing(8)
        self._rt_badge = QLabel("CHECKING…")
        self._rt_badge.setObjectName("badgeWarn")
        self._rt_detail = QLabel("Querying /usr/local/sbin/agora-wine-ctl status…")
        self._rt_detail.setObjectName("mutedLabel")
        self._rt_detail.setWordWrap(True)
        self._rt_refresh_btn = QPushButton("Refresh")
        self._rt_refresh_btn.clicked.connect(self._refresh_runtime_status)
        rt_top.addWidget(self._rt_badge)
        rt_top.addWidget(self._rt_detail, 1)
        rt_top.addWidget(self._rt_refresh_btn)
        rt_layout.addLayout(rt_top)

        rt_btns = QHBoxLayout()
        rt_btns.setSpacing(6)
        self._btn_install_64 = QPushButton("Install 64-bit Only")
        self._btn_install_64.setToolTip("Lean amd64 stack (wine + wine64 + libwine); no i386 multiarch.")
        self._btn_install_64.clicked.connect(lambda: self._start_runtime_action("install-64"))

        self._btn_install_32 = QPushButton("Install 32-bit Only")
        self._btn_install_32.setToolTip("Adds i386 multiarch and installs wine32:i386 only (no wine64).")
        self._btn_install_32.clicked.connect(lambda: self._start_runtime_action("install-32-only"))

        self._btn_install_both = QPushButton("Install Both (64 + 32-bit)")
        self._btn_install_both.setObjectName("primaryBtn")
        self._btn_install_both.setToolTip("Adds i386 multiarch and installs wine64 + wine32:i386.")
        self._btn_install_both.clicked.connect(lambda: self._start_runtime_action("install-both"))

        self._btn_remove_wine = QPushButton("Remove Wine")
        self._btn_remove_wine.setObjectName("dangerBtn")
        self._btn_remove_wine.clicked.connect(self._confirm_remove_wine)

        rt_note = QLabel(
            "Installs via Polkit (pkexec) with hardcoded allowlists & --no-install-recommends. "
            "Mono/Gecko downloads disabled offline."
        )
        rt_note.setObjectName("mutedLabel")
        rt_note.setWordWrap(True)

        rt_btns.addWidget(self._btn_install_64)
        rt_btns.addWidget(self._btn_install_32)
        rt_btns.addWidget(self._btn_install_both)
        rt_btns.addWidget(self._btn_remove_wine)
        rt_btns.addSpacing(8)
        rt_btns.addWidget(rt_note, 1)
        rt_layout.addLayout(rt_btns)
        root_layout.addWidget(rt_box)

        # Main 2-column workspace (controls left, full-height audit log right)
        cols = QHBoxLayout()
        cols.setSpacing(10)

        left_col = QVBoxLayout()
        left_col.setSpacing(7)

        # 1. Target Selection
        tgt_box = QGroupBox("TARGET EXECUTABLE")
        tgt_grid = QGridLayout(tgt_box)
        tgt_grid.setContentsMargins(4, 2, 4, 2)
        tgt_grid.setHorizontalSpacing(7)
        tgt_grid.setVerticalSpacing(5)

        self._tgt_group = QButtonGroup(self)
        self._rb_file = QRadioButton(".exe / .msi:")
        self._rb_builtin = QRadioButton("Built-in tool:")
        self._rb_file.setChecked(True)
        self._tgt_group.addButton(self._rb_file)
        self._tgt_group.addButton(self._rb_builtin)
        self._rb_file.toggled.connect(self._sync_ui_state)

        self._file_edit = QLineEdit()
        self._file_edit.setPlaceholderText("/path/to/app.exe or setup.msi")
        self._browse_file_btn = QPushButton("Browse…")
        self._browse_file_btn.clicked.connect(self._browse_target_file)

        self._chk_dir_ro = QCheckBox("Mount parent folder read-only at D:\\ (--dir-ro)")
        self._chk_dir_ro.setToolTip("Enable when an app needs companion DLLs/assets in the same folder.")

        self._builtin_combo = QComboBox()
        self._builtin_combo.addItems(BUILTINS)

        self._extra_args_edit = QLineEdit()
        self._extra_args_edit.setPlaceholderText("Optional args passed after -- (no shell)")

        tgt_grid.addWidget(self._rb_file, 0, 0)
        tgt_grid.addWidget(self._file_edit, 0, 1)
        tgt_grid.addWidget(self._browse_file_btn, 0, 2)
        tgt_grid.addWidget(self._chk_dir_ro, 1, 1, 1, 2)
        tgt_grid.addWidget(self._rb_builtin, 2, 0)
        tgt_grid.addWidget(self._builtin_combo, 2, 1, 1, 2)
        tgt_grid.addWidget(QLabel("Extra args:"), 3, 0)
        tgt_grid.addWidget(self._extra_args_edit, 3, 1, 1, 2)
        tgt_grid.setColumnStretch(1, 1)
        left_col.addWidget(tgt_box)

        # 2. Prefix & Architecture
        pfx_box = QGroupBox("PREFIX & ARCHITECTURE")
        pfx_layout = QVBoxLayout(pfx_box)
        pfx_layout.setContentsMargins(4, 2, 4, 2)
        pfx_layout.setSpacing(5)

        self._pfx_group = QButtonGroup(self)
        self._rb_disposable = QRadioButton("Disposable (wiped on exit)")
        self._rb_persistent = QRadioButton("Persistent prefix (~/.agora-wine-prefixes/<name>)")
        self._rb_disposable.setChecked(True)
        self._pfx_group.addButton(self._rb_disposable)
        self._pfx_group.addButton(self._rb_persistent)
        self._rb_disposable.toggled.connect(self._sync_ui_state)

        disp_row = QHBoxLayout()
        disp_row.setSpacing(8)
        disp_row.addSpacing(18)
        self._chk_scratch_disk = QCheckBox("Temp disk dir (--scratch-disk)")
        self._chk_scratch_disk.setToolTip("Back disposable /home/wine with a temp disk directory instead of RAM tmpfs.")
        self._chk_scratch_disk.toggled.connect(self._sync_ui_state)
        self._chk_tmpfs_cap = QCheckBox("tmpfs MiB:")
        self._chk_tmpfs_cap.setToolTip("Override default dynamic RAM tmpfs cap (min(2 GiB, ~40% MemAvailable)).")
        self._chk_tmpfs_cap.toggled.connect(self._sync_ui_state)
        self._spin_tmpfs = QSpinBox()
        self._spin_tmpfs.setRange(256, 8192)
        self._spin_tmpfs.setValue(1024)
        self._spin_tmpfs.setSingleStep(256)
        self._spin_tmpfs.setFixedWidth(74)
        disp_row.addWidget(self._chk_scratch_disk)
        disp_row.addWidget(self._chk_tmpfs_cap)
        disp_row.addWidget(self._spin_tmpfs)
        disp_row.addStretch(1)

        pers_row = QHBoxLayout()
        pers_row.setSpacing(6)
        pers_row.addSpacing(18)
        self._prefix_combo = QComboBox()
        self._prefix_combo.setEditable(True)
        self._prefix_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._prefix_combo.lineEdit().setPlaceholderText("e.g. legacy-app (a-z, 0-9, _, -)")
        self._prefix_combo.currentTextChanged.connect(self._sync_ui_state)
        self._btn_init_pfx = QPushButton("Init")
        self._btn_init_pfx.setToolTip("Initialize a new persistent prefix with the selected architecture.")
        self._btn_init_pfx.clicked.connect(self._start_init_prefix)
        self._btn_purge_pfx = QPushButton("Purge")
        self._btn_purge_pfx.setObjectName("dangerBtn")
        self._btn_purge_pfx.clicked.connect(self._confirm_purge_prefix)
        self._btn_refresh_pfx = QPushButton("List")
        self._btn_refresh_pfx.clicked.connect(self._refresh_prefixes)
        pers_row.addWidget(self._prefix_combo, 1)
        pers_row.addWidget(self._btn_init_pfx)
        pers_row.addWidget(self._btn_purge_pfx)
        pers_row.addWidget(self._btn_refresh_pfx)

        arch_row = QHBoxLayout()
        arch_row.setSpacing(8)
        arch_row.addWidget(QLabel("Prefix arch:"))
        self._arch_group = QButtonGroup(self)
        self._rb_arch64 = QRadioButton("win64")
        self._rb_arch32 = QRadioButton("win32")
        self._rb_arch64.setChecked(True)
        self._arch_group.addButton(self._rb_arch64)
        self._arch_group.addButton(self._rb_arch32)
        self._arch_hint = QLabel("")
        self._arch_hint.setObjectName("mutedLabel")
        arch_row.addWidget(self._rb_arch64)
        arch_row.addWidget(self._rb_arch32)
        arch_row.addWidget(self._arch_hint, 1)

        pfx_layout.addWidget(self._rb_disposable)
        pfx_layout.addLayout(disp_row)
        pfx_layout.addWidget(self._rb_persistent)
        pfx_layout.addLayout(pers_row)
        pfx_layout.addLayout(arch_row)
        left_col.addWidget(pfx_box)

        # 3. Sandbox Options
        opt_box = QGroupBox("SANDBOX OPTIONS (--unshare-net ALWAYS ON)")
        opt_grid = QGridLayout(opt_box)
        opt_grid.setContentsMargins(4, 2, 4, 2)
        opt_grid.setHorizontalSpacing(7)
        opt_grid.setVerticalSpacing(5)

        self._share_out_edit = QLineEdit()
        self._share_out_edit.setPlaceholderText("Optional writable exchange folder (--share-out)")
        self._browse_out_btn = QPushButton("Browse…")
        self._browse_out_btn.clicked.connect(self._browse_share_out)
        self._clear_out_btn = QPushButton("Clear")
        self._clear_out_btn.clicked.connect(self._share_out_edit.clear)

        out_row = QHBoxLayout()
        out_row.setSpacing(6)
        out_row.addWidget(self._share_out_edit, 1)
        out_row.addWidget(self._browse_out_btn)
        out_row.addWidget(self._clear_out_btn)

        self._chk_audio = QCheckBox("Audio (PipeWire / Pulse, opt-in)")
        self._chk_audio.setToolTip("--audio: binds PipeWire and PulseAudio sockets into the sandbox.")
        self._chk_gpu = QCheckBox("GPU (/dev/dri, opt-in)")
        self._chk_gpu.setToolTip("--gpu: binds /dev/dri for hardware acceleration.")
        self._chk_no_x11 = QCheckBox("No X11 (--no-x11, --unshare-ipc)")
        self._chk_no_x11.setToolTip("Disables host X11 socket and isolates IPC namespace (for CLI tools).")
        self._chk_no_x11.toggled.connect(self._sync_ui_state)
        self._chk_debug = QCheckBox("Debug logs (err+all,fixme+all)")
        self._chk_debug.setToolTip("--debug: sets WINEDEBUG=err+all,fixme+all inside the sandbox.")

        opt_grid.addWidget(QLabel("Output (E:\\):"), 0, 0)
        opt_grid.addLayout(out_row, 0, 1, 1, 2)
        opt_grid.addWidget(self._chk_audio, 1, 0, 1, 2)
        opt_grid.addWidget(self._chk_gpu, 1, 2)
        opt_grid.addWidget(self._chk_no_x11, 2, 0, 1, 2)
        opt_grid.addWidget(self._chk_debug, 2, 2)
        opt_grid.setColumnStretch(1, 1)
        left_col.addWidget(opt_box)

        # Action buttons pinned under the controls column
        act_row = QHBoxLayout()
        act_row.setSpacing(6)
        self._btn_dryrun = QPushButton("Dry-Run Preview")
        self._btn_dryrun.clicked.connect(self._start_dry_run)

        self._btn_launch = QPushButton("Launch Offline Sandbox")
        self._btn_launch.setObjectName("primaryBtn")
        self._btn_launch.clicked.connect(self._start_launch)

        self._btn_stop = QPushButton("Stop")
        self._btn_stop.setObjectName("dangerBtn")
        self._btn_stop.clicked.connect(self._stop_running_proc)

        act_row.addWidget(self._btn_dryrun)
        act_row.addWidget(self._btn_launch, 1)
        act_row.addWidget(self._btn_stop)
        left_col.addLayout(act_row)
        left_col.addStretch(1)

        # Right column: full-height audit log console
        log_box = QGroupBox("DRY-RUN COMMAND & PROCESS LOG")
        log_layout = QVBoxLayout(log_box)
        log_layout.setContentsMargins(4, 2, 4, 2)
        log_layout.setSpacing(5)

        log_bar = QHBoxLayout()
        log_hint = QLabel("Plain-text audit output (never rendered as HTML).")
        log_hint.setObjectName("mutedLabel")
        self._btn_copy_log = QPushButton("Copy Log")
        self._btn_copy_log.clicked.connect(
            lambda: QApplication.clipboard().setText(self._console.toPlainText())
        )
        self._btn_clear_log = QPushButton("Clear Log")
        log_bar.addWidget(log_hint, 1)
        log_bar.addWidget(self._btn_copy_log)
        log_bar.addWidget(self._btn_clear_log)

        self._console = QPlainTextEdit()
        self._console.setObjectName("console")
        self._console.setReadOnly(True)
        self._btn_clear_log.clicked.connect(self._console.clear)

        log_layout.addLayout(log_bar)
        log_layout.addWidget(self._console, 1)

        cols.addLayout(left_col, 56)
        cols.addWidget(log_box, 44)
        root_layout.addLayout(cols, 1)

        self.setCentralWidget(root)

    # ── Helpers ───────────────────────────────────────────────────────────────
    def _log(self, msg: str) -> None:
        self._console.appendPlainText(msg.rstrip("\n"))

    def _apply_initial_target(self, raw: str) -> None:
        p = Path(raw).expanduser()
        if p.exists() and p.is_file():
            self._rb_file.setChecked(True)
            self._file_edit.setText(str(p.resolve()))
        else:
            self._log(f"[notice] ignored missing or non-file argument: {raw}")

    def _browse_target_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Windows Executable",
            str(self._host_home / "Downloads"),
            "Windows Executables (*.exe *.msi *.EXE *.MSI);;All Files (*)",
        )
        if path:
            self._rb_file.setChecked(True)
            self._file_edit.setText(path)

    def _browse_share_out(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self,
            "Select Writable Output Exchange Folder (E:\\)",
            str(self._host_home),
        )
        if path:
            self._share_out_edit.setText(path)

    def _refresh_prefixes(self) -> None:
        current = self._prefix_combo.currentText().strip()
        self._prefixes = scan_prefixes(self._host_home)
        self._prefix_combo.blockSignals(True)
        self._prefix_combo.clear()
        for name in sorted(self._prefixes):
            self._prefix_combo.addItem(name)
        self._prefix_combo.setCurrentText(current)
        self._prefix_combo.blockSignals(False)
        self._sync_ui_state()

    def _refresh_runtime_status(self) -> None:
        if self._status_proc is not None:
            return
        if not Path(WINE_CTL_BIN).is_file():
            self._runtime = {"installed_mode": "none", "has_64": False, "has_32": False}
            self._update_runtime_ui("agora-wine-ctl missing at /usr/local/sbin/agora-wine-ctl")
            return
        self._status_buf = ""
        proc = QProcess(self)
        proc.setProgram(WINE_CTL_BIN)
        proc.setArguments(["status"])
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.readyReadStandardOutput.connect(self._on_status_output)
        proc.finished.connect(self._on_status_finished)
        proc.errorOccurred.connect(self._on_status_error)
        self._status_proc = proc
        self._rt_refresh_btn.setEnabled(False)
        proc.start()

    def _on_status_output(self) -> None:
        if self._status_proc is not None:
            self._status_buf += bytes(self._status_proc.readAllStandardOutput()).decode("utf-8", errors="replace")

    def _on_status_finished(self, exit_code: int, _status: QProcess.ExitStatus) -> None:
        self._on_status_output()
        self._status_proc = None
        self._rt_refresh_btn.setEnabled(True)
        if exit_code != 0:
            self._update_runtime_ui(f"status check failed (exit {exit_code}): {self._status_buf.strip()}")
            return
        try:
            data = json.loads(self._status_buf)
        except Exception as exc:
            self._update_runtime_ui(f"invalid status JSON: {exc}")
            return
        self._runtime = data
        self._update_runtime_ui()

    def _on_status_error(self, _err: QProcess.ProcessError) -> None:
        self._status_proc = None
        self._rt_refresh_btn.setEnabled(True)
        self._update_runtime_ui("failed to invoke /usr/local/sbin/agora-wine-ctl status")

    def _update_runtime_ui(self, err_msg: str | None = None) -> None:
        if err_msg:
            self._rt_badge.setText("ERROR")
            self._rt_badge.setObjectName("badgeErr")
            self._rt_detail.setText(err_msg)
        else:
            mode = self._runtime.get("installed_mode", "none")
            pkgs = self._runtime.get("packages") or {}
            archs = self._runtime.get("foreign_architectures") or []
            i386_txt = "i386 enabled" if "i386" in archs else "i386 disabled"
            v64 = (pkgs.get("wine64") or {}).get("version", "")
            v32 = (pkgs.get("wine32:i386") or {}).get("version", "")
            if mode == "both":
                self._rt_badge.setText("BOTH (64 + 32)")
                self._rt_badge.setObjectName("badgeOk")
                self._rt_detail.setText(f"wine64 {v64} + wine32:i386 {v32} ({i386_txt})")
            elif mode == "64":
                self._rt_badge.setText("64-BIT ONLY")
                self._rt_badge.setObjectName("badgeOk")
                self._rt_detail.setText(f"wine64 {v64} ({i386_txt}; legacy 32-bit installers need Both or 32-bit)")
            elif mode == "32":
                self._rt_badge.setText("32-BIT ONLY")
                self._rt_badge.setObjectName("badgeWarn")
                self._rt_detail.setText(f"wine32:i386 {v32} ({i386_txt}; 64-bit apps need Both or 64-bit)")
            else:
                self._rt_badge.setText("NOT INSTALLED")
                self._rt_badge.setObjectName("badgeErr")
                self._rt_detail.setText(f"Choose 64-bit only, 32-bit only, or Both below ({i386_txt}).")

        # Force Qt to re-apply style after objectName change
        self._rt_badge.style().unpolish(self._rt_badge)
        self._rt_badge.style().polish(self._rt_badge)
        self._sync_ui_state()

    def _sync_ui_state(self) -> None:
        busy = self._proc is not None
        has_64 = bool(self._runtime.get("has_64", False))
        has_32 = bool(self._runtime.get("has_32", False))
        any_wine = has_64 or has_32

        # Runtime buttons
        self._btn_install_64.setText("64-bit Installed" if (has_64 and not has_32) else "Install 64-bit Only")
        self._btn_install_32.setText("32-bit Installed" if (has_32 and not has_64) else "Install 32-bit Only")
        if has_64 and has_32:
            self._btn_install_both.setText("Both Installed")
        elif has_64 and not has_32:
            self._btn_install_both.setText("Add 32-bit (Both)")
        elif has_32 and not has_64:
            self._btn_install_both.setText("Add 64-bit (Both)")
        else:
            self._btn_install_both.setText("Install Both (64 + 32-bit)")

        self._btn_install_64.setEnabled((not busy) and (not has_64) and (not has_32))
        self._btn_install_32.setEnabled((not busy) and (not has_32) and (not has_64))
        self._btn_install_both.setEnabled((not busy) and not (has_64 and has_32))
        self._btn_remove_wine.setEnabled((not busy) and any_wine)

        if has_64 and not has_32:
            self._btn_install_32.setToolTip("wine64 is already installed — click 'Add 32-bit (Both)' or Remove Wine first.")
        else:
            self._btn_install_32.setToolTip("Adds i386 multiarch and installs wine32:i386 only (no wine64).")

        if has_32 and not has_64:
            self._btn_install_64.setToolTip("wine32:i386 is already installed — click 'Add 64-bit (Both)' or Remove Wine first.")
        else:
            self._btn_install_64.setToolTip("Lean amd64 stack (wine + wine64 + libwine); no i386 multiarch.")

        # Target controls
        use_file = self._rb_file.isChecked()
        self._file_edit.setEnabled((not busy) and use_file)
        self._browse_file_btn.setEnabled((not busy) and use_file)
        self._chk_dir_ro.setEnabled((not busy) and use_file)
        self._builtin_combo.setEnabled((not busy) and (not use_file))
        self._extra_args_edit.setEnabled(not busy)

        # Prefix controls
        persistent = self._rb_persistent.isChecked()
        self._chk_scratch_disk.setEnabled((not busy) and (not persistent))
        self._chk_tmpfs_cap.setEnabled((not busy) and (not persistent) and (not self._chk_scratch_disk.isChecked()))
        self._spin_tmpfs.setEnabled(
            (not busy)
            and (not persistent)
            and (not self._chk_scratch_disk.isChecked())
            and self._chk_tmpfs_cap.isChecked()
        )

        self._prefix_combo.setEnabled((not busy) and persistent)
        self._btn_refresh_pfx.setEnabled(not busy)
        pfx_name = self._prefix_combo.currentText().strip()
        pfx_valid = bool(PREFIX_NAME_RE.fullmatch(pfx_name))
        pfx_exists = pfx_name in self._prefixes
        self._btn_init_pfx.setEnabled((not busy) and persistent and pfx_valid and any_wine and not pfx_exists)
        self._btn_purge_pfx.setEnabled((not busy) and persistent and pfx_exists)

        # Architecture selector locking
        recorded = self._prefixes.get(pfx_name) if (persistent and pfx_exists) else None
        if recorded in ("win64", "win32"):
            self._rb_arch64.setChecked(recorded == "win64")
            self._rb_arch32.setChecked(recorded == "win32")
            self._rb_arch64.setEnabled(False)
            self._rb_arch32.setEnabled(False)
            self._arch_hint.setText(f"(locked to '{pfx_name}')")
        else:
            if any_wine:
                self._rb_arch64.setEnabled((not busy) and has_64)
                self._rb_arch32.setEnabled((not busy) and has_32)
                if has_32 and not has_64:
                    self._rb_arch32.setChecked(True)
                    self._arch_hint.setText("(only 32-bit installed)")
                elif has_64 and not has_32:
                    self._rb_arch64.setChecked(True)
                    self._arch_hint.setText("(only 64-bit installed)")
                else:
                    self._arch_hint.setText("(both runtimes ready)")
            else:
                self._rb_arch64.setEnabled(not busy)
                self._rb_arch32.setEnabled(not busy)
                self._arch_hint.setText("(preview until Wine installed)")

        # Options & actions
        self._share_out_edit.setEnabled(not busy)
        self._browse_out_btn.setEnabled(not busy)
        self._clear_out_btn.setEnabled(not busy)
        self._chk_audio.setEnabled(not busy)
        self._chk_gpu.setEnabled(not busy)
        self._chk_no_x11.setEnabled(not busy)
        self._chk_debug.setEnabled(not busy)

        self._btn_dryrun.setEnabled(not busy)
        self._btn_launch.setEnabled((not busy) and any_wine)
        self._btn_stop.setEnabled(busy and self._proc_kind in ("run", "init", "runtime"))

        if self._chk_no_x11.isChecked():
            self._warn_label.setText(
                "CLI Mode (--no-x11): Host X11 socket is unmounted and --unshare-ipc is active. "
                "Audio and GPU stay off unless opted in."
            )
        else:
            self._warn_label.setText(
                "X11 :0 Caveat: GUI apps share the host Cinnamon X11 socket (keylogging / screen reading "
                "across X11 windows is possible — THREAT_MODEL.md §4.3). Use --no-x11 for CLI tools. "
                "Audio and GPU stay off unless opted in."
            )

    def _build_agora_wine_args(self, dry_run: bool) -> list[str] | None:
        args: list[str] = []
        if dry_run:
            args.append("--dry-run")

        if self._rb_persistent.isChecked():
            name = self._prefix_combo.currentText().strip()
            if not PREFIX_NAME_RE.fullmatch(name):
                QMessageBox.warning(
                    self,
                    "Invalid Prefix Name",
                    "Prefix name must match ^[a-z0-9][a-z0-9_-]{0,31}$.",
                )
                return None
            args += ["--prefix", name]
            recorded = self._prefixes.get(name)
            if recorded not in ("win64", "win32"):
                args += ["--arch", "win32" if self._rb_arch32.isChecked() else "win64"]
        else:
            args += ["--arch", "win32" if self._rb_arch32.isChecked() else "win64"]
            if self._chk_scratch_disk.isChecked():
                args.append("--scratch-disk")
            elif self._chk_tmpfs_cap.isChecked():
                args += ["--tmpfs-size", str(self._spin_tmpfs.value())]

        share_out = self._share_out_edit.text().strip()
        if share_out:
            args += ["--share-out", share_out]
        if self._chk_audio.isChecked():
            args.append("--audio")
        if self._chk_gpu.isChecked():
            args.append("--gpu")
        if self._chk_no_x11.isChecked():
            args.append("--no-x11")
        if self._chk_debug.isChecked():
            args.append("--debug")

        if self._rb_builtin.isChecked():
            args += ["--builtin", self._builtin_combo.currentText()]
        else:
            target = self._file_edit.text().strip()
            if not target:
                QMessageBox.warning(self, "Missing Target", "Select a Windows .exe or .msi file first.")
                return None
            if self._chk_dir_ro.isChecked():
                args.append("--dir-ro")
            args.append(target)

        raw_extra = self._extra_args_edit.text().strip()
        if raw_extra:
            try:
                extra = shlex.split(raw_extra)
            except ValueError as exc:
                QMessageBox.warning(self, "Invalid Extra Args", f"Could not parse extra arguments:\n{exc}")
                return None
            if extra:
                args += ["--", *extra]

        return args

    # ── Process Execution ─────────────────────────────────────────────────────
    def _spawn(self, program: str, arguments: list[str], kind: str, label: str) -> None:
        if self._proc is not None:
            return
        self._proc_kind = kind
        self._log(f"\n$ {label}")
        proc = QProcess(self)
        proc.setProgram(program)
        proc.setArguments(arguments)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.readyReadStandardOutput.connect(self._read_proc_output)
        proc.finished.connect(self._on_proc_finished)
        proc.errorOccurred.connect(self._on_proc_error)
        self._proc = proc
        self._sync_ui_state()
        proc.start()

    def _read_proc_output(self) -> None:
        if self._proc is not None:
            text = bytes(self._proc.readAllStandardOutput()).decode("utf-8", errors="replace")
            if text:
                self._console.appendPlainText(text.rstrip("\n"))

    def _on_proc_finished(self, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        self._read_proc_output()
        kind = self._proc_kind
        self._proc = None
        self._proc_kind = ""
        status_lbl = "OK" if (exit_code == 0 and exit_status == QProcess.ExitStatus.NormalExit) else f"exit {exit_code}"
        self._log(f"[done: {kind} -> {status_lbl}]")
        if kind == "runtime":
            self._refresh_runtime_status()
        elif kind in ("init", "purge", "run"):
            self._refresh_prefixes()
        self._sync_ui_state()

    def _on_proc_error(self, err: QProcess.ProcessError) -> None:
        if self._proc is None:
            return
        if err == QProcess.ProcessError.FailedToStart:
            self._log(f"[error] failed to start process: {self._proc.program()}")
            self._proc = None
            self._proc_kind = ""
            self._sync_ui_state()

    def _stop_running_proc(self) -> None:
        if self._proc is not None:
            self._log("[signal] sending SIGTERM to active process…")
            self._proc.terminate()

    def _start_runtime_action(self, action: str) -> None:
        self._spawn(
            PKEXEC_BIN,
            [WINE_CTL_BIN, action],
            kind="runtime",
            label=shlex.join([PKEXEC_BIN, WINE_CTL_BIN, action]),
        )

    def _confirm_remove_wine(self) -> None:
        reply = QMessageBox.question(
            self,
            "Remove Wine Runtime",
            "Purge all installed Wine packages (wine, wine64, wine32:i386, libwine)?\n\n"
            "Your persistent prefixes under ~/.agora-wine-prefixes/ will be kept.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._start_runtime_action("remove")

    def _start_dry_run(self) -> None:
        args = self._build_agora_wine_args(dry_run=True)
        if args is None:
            return
        self._spawn(
            AGORA_WINE_BIN,
            args,
            kind="dryrun",
            label=shlex.join([AGORA_WINE_BIN, *args]),
        )

    def _start_launch(self) -> None:
        args = self._build_agora_wine_args(dry_run=False)
        if args is None:
            return
        self._spawn(
            AGORA_WINE_BIN,
            args,
            kind="run",
            label=shlex.join([AGORA_WINE_BIN, *args]),
        )

    def _start_init_prefix(self) -> None:
        name = self._prefix_combo.currentText().strip()
        if not PREFIX_NAME_RE.fullmatch(name):
            QMessageBox.warning(self, "Invalid Prefix Name", "Prefix name must match ^[a-z0-9][a-z0-9_-]{0,31}$.")
            return
        arch = "win32" if self._rb_arch32.isChecked() else "win64"
        args = ["--init-prefix", name, "--arch", arch]
        if self._chk_no_x11.isChecked():
            args.append("--no-x11")
        self._spawn(AGORA_WINE_BIN, args, kind="init", label=shlex.join([AGORA_WINE_BIN, *args]))

    def _confirm_purge_prefix(self) -> None:
        name = self._prefix_combo.currentText().strip()
        if name not in self._prefixes:
            return
        reply = QMessageBox.question(
            self,
            "Purge Persistent Prefix",
            f"Permanently delete ~/.agora-wine-prefixes/{name} and all data inside it?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            args = ["--purge", name]
            self._spawn(AGORA_WINE_BIN, args, kind="purge", label=shlex.join([AGORA_WINE_BIN, *args]))

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self._proc is not None:
            reply = QMessageBox.question(
                self,
                "Process Running",
                "A Wine or runtime install process is still running. Terminate it and close?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self._proc.terminate()
            if not self._proc.waitForFinished(3000):
                self._proc.kill()
                self._proc.waitForFinished(1000)
        event.accept()


def main() -> None:
    if os.geteuid() == 0 or os.getuid() == 0:
        print("agora-wine-gui: refusing to run as root", file=sys.stderr)
        sys.exit(1)
    app = QApplication(sys.argv)
    app.setApplicationName("Agora Wine")
    initial = sys.argv[1] if len(sys.argv) > 1 else None
    win = AgoraWineWindow(initial_target=initial)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()