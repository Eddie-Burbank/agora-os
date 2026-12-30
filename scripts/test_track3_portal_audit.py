#!/usr/bin/env python3
"""Automated Track 3 Portal Audit integration check (runs offscreen)."""

from __future__ import annotations

import os
import stat
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, "/opt/agora/viewer")

passed = 0
failed = 0


def check(name: str, cond: bool, detail: str = "") -> bool:
    global passed, failed
    if cond:
        passed += 1
        print(f"PASS [OK]  {name}" + (f" — {detail}" if detail else ""))
        return True
    failed += 1
    print(f"FAIL [ERR] {name}" + (f" — {detail}" if detail else ""))
    return False


def main() -> int:
    print("=== Track 3: Portal AuditDialog Integration Check ===\n")

    # 1. Polkit policy integrity
    pol = Path("/usr/share/polkit-1/actions/org.agora.audit.policy")
    pol_ok = False
    pol_detail = "missing"
    if pol.exists():
        st = os.lstat(pol)
        txt = pol.read_text(encoding="utf-8")
        pol_ok = (
            not stat.S_ISLNK(st.st_mode)
            and st.st_uid == 0
            and not (st.st_mode & 0o022)
            and "/usr/local/bin/agora-audit" in txt
            and "org.agora.audit.run" in txt
        )
        pol_detail = f"mode={oct(stat.S_IMODE(st.st_mode))}"
    check("org.agora.audit.policy root-owned, non-writable, pinned exec path", pol_ok, pol_detail)

    # 2. PKEXEC_UID support in agora-audit
    audit_src = Path("/usr/local/bin/agora-audit").read_text(encoding="utf-8")
    check("agora-audit handles PKEXEC_UID for desktop prefix lookup", "PKEXEC_UID" in audit_src)

    # 3. Imports & AgoraPortal hook wiring
    from portal.audit_dialog import AuditDialog
    from portal.main_window import AgoraPortal

    mw_src = Path("/opt/agora/viewer/portal/main_window.py").read_text(encoding="utf-8")
    check(
        "AgoraPortal imports AuditDialog and exposes open_audit_dialog",
        callable(getattr(AgoraPortal, "open_audit_dialog", None))
        and mw_src.count("open_audit_dialog") >= 4,  # 3 connects + 1 def
    )

    # 4. Offscreen Qt execution of AuditDialog
    from PyQt6.QtCore import QEventLoop, QTimer
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([sys.argv[0]])
    dlg = AuditDialog(auto_run=False)
    dlg.run_audit(admin=False)

    loop = QEventLoop()
    deadline = time.monotonic() + 15.0

    def _poll() -> None:
        if dlg._proc is None or time.monotonic() > deadline:
            loop.quit()

    timer = QTimer()
    timer.timeout.connect(_poll)
    timer.start(100)
    loop.exec()
    timer.stop()

    report = dlg._report or {}
    summary = report.get("summary") or {}
    total = int(summary.get("total", 0))
    check(
        "AuditDialog executes agora-audit --json and parses report",
        dlg._proc is None and total >= 20 and report.get("is_root") is False,
        f"total={total}, summary={summary}",
    )
    check(
        "Table row count matches total checks & JSON clipboard buffer populated",
        dlg._table.rowCount() == total and '"schema_version"' in dlg._raw_json,
        f"rows={dlg._table.rowCount()}",
    )

    # 5. Filter switching (SKIP filter) & detail pane population
    skip_expected = int(summary.get("skip", 0))
    skip_idx = dlg._filter_combo.findData("skip")
    dlg._filter_combo.setCurrentIndex(skip_idx)
    app.processEvents()
    skip_rows = dlg._table.rowCount()
    detail_txt = dlg._detail_box.toPlainText()
    check(
        "Filter dropdown isolates SKIP rows & populates plain-text detail pane",
        skip_rows == skip_expected and (skip_expected == 0 or "[SKIP]" in detail_txt),
        f"skip_rows={skip_rows}, expected={skip_expected}",
    )

    dlg.close()
    print(f"\n=== Result: {passed}/{passed + failed} passed, {failed} failed ===")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
