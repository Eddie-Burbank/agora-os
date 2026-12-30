#!/usr/bin/env python3
"""Automated Track 3 verification suite — agora-audit CLI & detection checks."""

from __future__ import annotations

import json
import os
import pwd
import shutil
import stat
import subprocess
import sys
from pathlib import Path

AUDIT_BIN = Path("/usr/local/bin/agora-audit")
EXPECTED_IDS = {
    "root_cage_nft",
    "agora_ns_filter_nft",
    "root_sysctl_hardening",
    "core_units_active",
    "root_tcp_listeners",
    "agora_ns_tcp_listeners",
    "stock_tor_masked",
    "catalog_json_perms",
    "core_sockets",
    "tor_keyring",
    "daemon_security_score",
    "daemon_secret_key",
    "daemon_dropins",
    "svc_users",
    "svc_run_dirs",
    "svc_units_hardening",
    "svc_data_perms",
    "svc_registry_paths",
    "svc_secret_key_denied",
    "wine_launcher_bins",
    "wine_runtime_status",
    "wine_prefixes_z_drive",
    "iroh_version",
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


def run_cmd(cmd: list[str], timeout: int = 25) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, shell=False, check=False)


def main() -> int:
    print("=== Track 3: agora-audit Automated Verification ===\n")

    # 1. Binary ownership, mode, shebang
    st = os.lstat(AUDIT_BIN)
    first_line = AUDIT_BIN.read_text(encoding="utf-8").splitlines()[0]
    check(
        "agora-audit root:root 0755 non-symlink with python3 -I shebang",
        not stat.S_ISLNK(st.st_mode)
        and st.st_uid == 0
        and st.st_gid == 0
        and stat.S_IMODE(st.st_mode) == 0o755
        and first_line == "#!/usr/bin/python3 -I",
        f"mode={oct(stat.S_IMODE(st.st_mode))}, shebang={first_line}",
    )

    # 2. Record mtimes of critical files to prove read-only behavior
    watch_paths = [
        Path("/opt/agora/store/catalog.json"),
        Path("/var/lib/agora/node/secret.key"),
        Path("/var/lib/agora/services/services.json"),
    ]
    before_mtimes = {}
    for wp in watch_paths:
        try:
            before_mtimes[wp] = wp.stat().st_mtime_ns
        except OSError:
            pass

    # 3. Unprivileged run (as current desktop user 'agora')
    desktop_user = os.environ.get("SUDO_USER") or "agora"
    is_root_caller = (os.geteuid() == 0)
    unpriv_cmd = (
        ["/usr/sbin/runuser", "-u", desktop_user, "--", str(AUDIT_BIN), "--json"]
        if is_root_caller
        else [str(AUDIT_BIN), "--json"]
    )
    r_unpriv = run_cmd(unpriv_cmd)
    unpriv_data = json.loads(r_unpriv.stdout) if r_unpriv.stdout.strip().startswith("{") else {}
    unpriv_sum = unpriv_data.get("summary") or {}
    check(
        "Unprivileged agora-audit --json runs cleanly with SKIPs for root checks",
        r_unpriv.returncode == 0
        and unpriv_data.get("is_root") is False
        and unpriv_sum.get("fail", 1) == 0
        and unpriv_sum.get("skip", 0) >= 3,
        f"rc={r_unpriv.returncode}, summary={unpriv_sum}",
    )

    # 4. --no-color human output has zero ANSI escapes
    r_plain = run_cmd([str(AUDIT_BIN), "--no-color"])
    check(
        "Human output with --no-color contains zero ANSI escape codes",
        "\033[" not in r_plain.stdout and "RESULT:" in r_plain.stdout,
    )

    # 5. Full root audit via sudo (or direct if already root)
    root_cmd = [str(AUDIT_BIN), "--json"] if is_root_caller else ["sudo", "-n", str(AUDIT_BIN), "--json"]
    r_root = run_cmd(root_cmd)
    root_data = json.loads(r_root.stdout) if r_root.stdout.strip().startswith("{") else {}
    root_sum = root_data.get("summary") or {}
    seen_ids = {c.get("id") for c in (root_data.get("checks") or [])}
    missing_ids = sorted(EXPECTED_IDS - seen_ids)
    check(
        "Root agora-audit --json covers all expected check IDs with 0 skip & 0 fail",
        r_root.returncode == 0
        and root_data.get("is_root") is True
        and not missing_ids
        and root_sum.get("skip", 1) == 0
        and root_sum.get("fail", 1) == 0,
        f"rc={r_root.returncode}, summary={root_sum}, missing={missing_ids}",
    )
    if root_sum.get("fail", 0) > 0 or root_sum.get("warn", 0) > 0:
        for c in root_data.get("checks") or []:
            if c.get("status") in ("fail", "warn"):
                print(f"   -> {c['status'].upper()} {c['id']}: {c['detail']}")

    # 6. Verify z: -> / detection on a temporary synthetic Wine prefix (cleaned up right after)
    pw = pwd.getpwnam(desktop_user)
    proot = Path(pw.pw_dir) / ".agora-wine-prefixes"
    created_proot = False
    test_pfx = proot / "auditztest99"
    if not test_pfx.exists():
        try:
            if not proot.exists():
                proot.mkdir(mode=0o700)
                os.chown(proot, pw.pw_uid, pw.pw_gid)
                created_proot = True
            dos = test_pfx / ".wine" / "dosdevices"
            dos.mkdir(parents=True, mode=0o700)
            (dos / "z:").symlink_to("/")
            if is_root_caller:
                for p in (test_pfx, test_pfx / ".wine", dos):
                    os.chown(p, pw.pw_uid, pw.pw_gid)
            r_z = run_cmd(root_cmd)
            z_data = json.loads(r_z.stdout) if r_z.stdout.strip().startswith("{") else {}
            z_chk = next((c for c in (z_data.get("checks") or []) if c.get("id") == "wine_prefixes_z_drive"), {})
            check(
                "Detects persistent Wine prefix with dosdevices/z: -> / and exits 1",
                r_z.returncode == 1
                and z_chk.get("status") == "fail"
                and "auditztest99" in z_chk.get("detail", ""),
                f"rc={r_z.returncode}, status={z_chk.get('status')}, detail={z_chk.get('detail')}",
            )
        finally:
            if test_pfx.exists():
                shutil.rmtree(test_pfx, ignore_errors=True)
            if created_proot and proot.exists():
                try:
                    proot.rmdir()
                except OSError:
                    pass
    else:
        check("Synthetic z: test prefix absent before test", False, f"{test_pfx} already exists")

    # 7. Verify read-only (zero mtime change)
    changed = []
    for wp, old_ns in before_mtimes.items():
        try:
            if wp.stat().st_mtime_ns != old_ns:
                changed.append(str(wp))
        except OSError:
            changed.append(f"{wp}(vanished)")
    check("Read-only audit left watched files unmodified", not changed, ", ".join(changed))

    print(f"\n=== Result: {passed}/{passed + failed} passed, {failed} failed ===")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
