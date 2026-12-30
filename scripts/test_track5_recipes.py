#!/usr/bin/env python3
"""Automated Track 5 verification — agora-wine JSON recipes, tamper rejection & GUI."""

from __future__ import annotations

import json
import os
import pwd
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

WINE_BIN = "/usr/local/bin/agora-wine"
RECIPES_PATH = Path("/opt/agora/sandbox/wine-recipes.json")
GUI_PATH = Path("/opt/agora/sandbox/agora_wine_gui.py")

EXPECTED_RECIPES = {
    "cli-minimal",
    "gui-isolated-64",
    "portable-tool-64",
    "legacy-tool-32",
    "installer-large-64",
    "installer-large-32",
    "audio-media-64",
    "graphics-3d-64",
}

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


def run_as_user(user: str, cmd: list[str], timeout: float = 15.0) -> subprocess.CompletedProcess[str]:
    if os.geteuid() == 0:
        env_prefix = ["/usr/sbin/runuser", "-u", user, "--", "/usr/bin/env", "DISPLAY=:0"]
        full = env_prefix + cmd
    else:
        full = cmd
    return subprocess.run(full, capture_output=True, text=True, timeout=timeout, shell=False, check=False)


def main() -> int:
    if os.geteuid() != 0:
        print("ERROR: run with sudo python3 /tmp/test_track5_recipes.py (needed for tamper tests)", file=sys.stderr)
        return 2

    desktop_user = os.environ.get("SUDO_USER") or "agora"
    if desktop_user == "root":
        desktop_user = "agora"
    pw = pwd.getpwnam(desktop_user)

    print("=== Track 5: Curated Wine JSON Recipes Verification ===\n")

    # 1. File integrity
    st = os.lstat(RECIPES_PATH)
    check(
        "wine-recipes.json is root:root 0644 regular file (no symlink)",
        not stat.S_ISLNK(st.st_mode)
        and stat.S_ISREG(st.st_mode)
        and st.st_uid == 0
        and st.st_gid == 0
        and stat.S_IMODE(st.st_mode) == 0o644,
        f"mode={oct(stat.S_IMODE(st.st_mode))}, size={st.st_size} B",
    )

    # 2. --list-recipes & --list-recipes --json
    r_txt = run_as_user(desktop_user, [WINE_BIN, "--list-recipes"])
    r_json = run_as_user(desktop_user, [WINE_BIN, "--list-recipes", "--json"])
    parsed = json.loads(r_json.stdout) if r_json.returncode == 0 and r_json.stdout.strip().startswith("{") else {}
    recs = parsed.get("recipes") or {}
    check(
        "--list-recipes (human & JSON) returns all 8 curated recipes",
        r_txt.returncode == 0 and r_json.returncode == 0 and set(recs.keys()) == EXPECTED_RECIPES,
        f"count={len(recs)}",
    )

    # 3. --dry-run --recipe <id> checks for all 8 presets
    all_dry_ok = True
    bad_dry: list[str] = []
    for rid, spec in sorted(recs.items()):
        r = run_as_user(desktop_user, [WINE_BIN, "--dry-run", "--recipe", rid, "--builtin", "notepad"])
        out = r.stdout
        if r.returncode != 0:
            all_dry_ok = False
            bad_dry.append(f"{rid}(rc={r.returncode}:{r.stderr.strip()})")
            continue
        if f"# recipe: {rid} " not in out or "--unshare-net" not in out:
            all_dry_ok = False
            bad_dry.append(f"{rid}(missing header/unshare-net)")
        if (spec["nested_x11"] or spec["no_x11"]) and "--unshare-ipc" not in out:
            all_dry_ok = False
            bad_dry.append(f"{rid}(missing unshare-ipc)")
        if spec["nested_x11"] and "# xephyr:" not in out:
            all_dry_ok = False
            bad_dry.append(f"{rid}(missing xephyr)")
        if spec["no_x11"] and "DISPLAY" in out:
            all_dry_ok = False
            bad_dry.append(f"{rid}(leaked DISPLAY in no_x11)")
        if spec["tmpfs_size"] is not None:
            want_sz = str(int(spec["tmpfs_size"]) * 1024 * 1024)
            if f"--size {want_sz}" not in out:
                all_dry_ok = False
                bad_dry.append(f"{rid}(wrong tmpfs size)")
        if spec["scratch_disk"] and "dryrun-placeholder" not in out:
            all_dry_ok = False
            bad_dry.append(f"{rid}(missing scratch-disk)")
        for ek, ev in (spec.get("env") or {}).items():
            if ek == "WINEDLLOVERRIDES":
                want_env = f"WINEDLLOVERRIDES mscoree,mshtml,winemenubuilder.exe=;'{ev}'"
                want_env_plain = f"WINEDLLOVERRIDES 'mscoree,mshtml,winemenubuilder.exe=;{ev}'"
                if (want_env not in out) and (want_env_plain not in out) and (f"mscoree,mshtml,winemenubuilder.exe=;{ev}" not in out):
                    all_dry_ok = False
                    bad_dry.append(f"{rid}(missing safe WINEDLLOVERRIDES)")
            elif f"--setenv {ek} {ev}" not in out:
                all_dry_ok = False
                bad_dry.append(f"{rid}(missing env {ek}={ev})")
    check("All 8 recipes pass --dry-run with exact audited bwrap flags & env", all_dry_ok, "; ".join(bad_dry))

    # 4. --dir-ro target test & CLI override test
    tmp_dir = Path(tempfile.mkdtemp(prefix="agora-t5-"))
    try:
        os.chmod(tmp_dir, 0o755)
        dummy_exe = tmp_dir / "tool.exe"
        dummy_exe.write_bytes(b"MZ")
        os.chmod(dummy_exe, 0o644)

        r_port = run_as_user(desktop_user, [WINE_BIN, "--dry-run", "--recipe", "portable-tool-64", str(dummy_exe)])
        check(
            "portable-tool-64 binds parent directory read-only at /in (--dir-ro)",
            r_port.returncode == 0 and f"--ro-bind {tmp_dir} /in" in r_port.stdout,
            r_port.stderr.strip(),
        )

        r_ov = run_as_user(
            desktop_user,
            [WINE_BIN, "--dry-run", "--recipe", "cli-minimal", "--nested-x11", "--xephyr-size", "1024x768", "--builtin", "notepad"],
        )
        check(
            "CLI --nested-x11 --xephyr-size overrides cli-minimal --no-x11 cleanly",
            r_ov.returncode == 0 and "# xephyr:" in r_ov.stdout and "-screen 1024x768" in r_ov.stdout and "--unshare-ipc" in r_ov.stdout,
            r_ov.stderr.strip(),
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # 5. Unknown recipe & bad --json usage fail closed
    r_unk = run_as_user(desktop_user, [WINE_BIN, "--dry-run", "--recipe", "nope-missing", "--builtin", "cmd"])
    r_jbad = run_as_user(desktop_user, [WINE_BIN, "--json", "--builtin", "cmd"])
    check("Unknown recipe and misused --json fail closed", r_unk.returncode != 0 and r_jbad.returncode != 0)

    # 6. Real tamper-rejection tests against /opt/agora/sandbox/wine-recipes.json (atomic restore in finally)
    orig_bytes = RECIPES_PATH.read_bytes()
    orig_mode = stat.S_IMODE(st.st_mode)
    orig_data = json.loads(orig_bytes.decode("utf-8"))
    bak_tmp = RECIPES_PATH.with_name(".wine-recipes.json.t5bak")
    shutil.copy2(RECIPES_PATH, bak_tmp)

    def _restore() -> None:
        if RECIPES_PATH.is_symlink():
            RECIPES_PATH.unlink()
        if bak_tmp.exists():
            os.replace(bak_tmp, RECIPES_PATH)
        else:
            RECIPES_PATH.write_bytes(orig_bytes)
        os.chown(RECIPES_PATH, 0, 0)
        os.chmod(RECIPES_PATH, orig_mode)

    def _write_variant(raw: bytes, mode: int = 0o644) -> None:
        if RECIPES_PATH.is_symlink():
            RECIPES_PATH.unlink()
        RECIPES_PATH.write_bytes(raw)
        os.chown(RECIPES_PATH, 0, 0)
        os.chmod(RECIPES_PATH, mode)

    tamper_failures: list[str] = []
    try:
        # a) World-writable mode
        os.chmod(RECIPES_PATH, 0o666)
        if run_as_user(desktop_user, [WINE_BIN, "--list-recipes"]).returncode == 0:
            tamper_failures.append("mode 0666 accepted")

        # b) Symlink
        RECIPES_PATH.unlink()
        RECIPES_PATH.symlink_to(bak_tmp)
        if run_as_user(desktop_user, [WINE_BIN, "--list-recipes"]).returncode == 0:
            tamper_failures.append("symlink accepted")

        # c) Disallowed env key (LD_PRELOAD)
        d = json.loads(orig_bytes.decode("utf-8"))
        d["recipes"]["cli-minimal"]["env"] = {"LD_PRELOAD": "/tmp/evil.so"}
        _write_variant(json.dumps(d).encode("utf-8"))
        if run_as_user(desktop_user, [WINE_BIN, "--dry-run", "--recipe", "cli-minimal", "--builtin", "cmd"]).returncode == 0:
            tamper_failures.append("LD_PRELOAD accepted")

        # d) Override protected DLL (mscoree=n)
        d = json.loads(orig_bytes.decode("utf-8"))
        d["recipes"]["cli-minimal"]["env"] = {"WINEDLLOVERRIDES": "mscoree=n"}
        _write_variant(json.dumps(d).encode("utf-8"))
        if run_as_user(desktop_user, [WINE_BIN, "--dry-run", "--recipe", "cli-minimal", "--builtin", "cmd"]).returncode == 0:
            tamper_failures.append("mscoree=n accepted")

        # e) Conflicting no_x11 + nested_x11
        d = json.loads(orig_bytes.decode("utf-8"))
        d["recipes"]["cli-minimal"]["nested_x11"] = True
        d["recipes"]["cli-minimal"]["xephyr_size"] = "1024x768"
        _write_variant(json.dumps(d).encode("utf-8"))
        if run_as_user(desktop_user, [WINE_BIN, "--list-recipes"]).returncode == 0:
            tamper_failures.append("no_x11+nested_x11 accepted")

        # f) Duplicate JSON key
        dup_raw = b'{"version": 1, "version": 1, "recipes": {}}'
        _write_variant(dup_raw)
        if run_as_user(desktop_user, [WINE_BIN, "--list-recipes"]).returncode == 0:
            tamper_failures.append("duplicate key accepted")

        # g) Bad arch
        d = json.loads(orig_bytes.decode("utf-8"))
        d["recipes"]["cli-minimal"]["arch"] = "arm64"
        _write_variant(json.dumps(d).encode("utf-8"))
        if run_as_user(desktop_user, [WINE_BIN, "--list-recipes"]).returncode == 0:
            tamper_failures.append("arch=arm64 accepted")

        # h) Out-of-bounds tmpfs_size
        d = json.loads(orig_bytes.decode("utf-8"))
        d["recipes"]["cli-minimal"]["tmpfs_size"] = 99999
        _write_variant(json.dumps(d).encode("utf-8"))
        if run_as_user(desktop_user, [WINE_BIN, "--list-recipes"]).returncode == 0:
            tamper_failures.append("tmpfs_size=99999 accepted")
    finally:
        _restore()

    check(
        "All 8 tamper scenarios fail closed (mode/symlink/LD_PRELOAD/mscoree/conflict/dup/arch/tmpfs)",
        not tamper_failures,
        ", ".join(tamper_failures),
    )

    # Confirm clean restore
    restored_ok = (RECIPES_PATH.read_bytes() == orig_bytes) and (stat.S_IMODE(os.lstat(RECIPES_PATH).st_mode) == 0o644)
    check("wine-recipes.json restored identically (root:root 0644)", restored_ok)

    # 7. Offscreen PyQt6 GUI recipe selector smoke test (run as unprivileged desktop user)
    gui_py = "/usr/bin/python3"
    if subprocess.run(["/usr/bin/python3", "-c", "import PyQt6"], capture_output=True).returncode != 0:
        gui_py = "/opt/agora/venv/bin/python"

    gui_code = (
        "import os, sys, time; "
        "os.environ['QT_QPA_PLATFORM'] = 'offscreen'; "
        "sys.path.insert(0, '/opt/agora/sandbox'); "
        "from PyQt6.QtCore import QEventLoop, QTimer; "
        "from PyQt6.QtWidgets import QApplication; "
        "import agora_wine_gui as g; "
        "app = QApplication(['agora-wine-gui']); "
        "w = g.AgoraWineWindow(); "
        "loop = QEventLoop(); deadline = time.monotonic() + 8.0; "
        "t = QTimer(); "
        "t.timeout.connect(lambda: loop.quit() if (w._recipe_proc is None and w._status_proc is None) or time.monotonic() > deadline else None); "
        "t.start(50); loop.exec(); t.stop(); "
        "assert len(w._recipes) == 8, f'expected 8 recipes, got {len(w._recipes)}'; "
        "idx = w._recipe_combo.findData('portable-tool-64'); "
        "assert idx > 0, 'portable-tool-64 missing from combo'; "
        "w._recipe_combo.setCurrentIndex(idx); "
        "w._apply_selected_recipe(); "
        "assert w._active_recipe_id == 'portable-tool-64'; "
        "assert w._chk_dir_ro.isChecked() and w._rb_disp_nested.isChecked(); "
        "w._rb_builtin.setChecked(True); "
        "built = w._build_agora_wine_args(dry_run=True); "
        "assert built[:3] == ['--dry-run', '--recipe', 'portable-tool-64'], f'bad built={built}'; "
        "w._chk_audio.setChecked(True); "
        "assert w._active_recipe_id is None, 'manual toggle should clear active recipe'; "
        "w.close(); "
        "print('GUI_OK')"
    )
    r_gui = run_as_user(desktop_user, [gui_py, "-c", gui_code])
    check(
        "agora_wine_gui.py loads 8 recipes, applies portable-tool-64, emits --recipe & clears on manual edit",
        r_gui.returncode == 0 and "GUI_OK" in r_gui.stdout,
        (r_gui.stderr.strip() or r_gui.stdout.strip())[-200:],
    )

    print(f"\n=== Result: {passed}/{passed + failed} passed, {failed} failed ===")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
