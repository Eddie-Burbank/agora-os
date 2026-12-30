#!/usr/bin/env python3
"""Automated Track 2 verification suite — per-service isolation & anti-squat checks."""

from __future__ import annotations

import grp
import json
import os
import pwd
import socket
import stat
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, "/opt/agora/daemon")
import agora_services as svc

SERVICES = {
    "paste":   ("agora-paste.service",     None),
    "drop":    ("agora-drop.service",      "drop"),
    "board":   ("agora-board.service",     "board"),
    "card":    ("agora-card.service",      "card"),
    "blog":    ("agora-blog.service",      "blog"),
    "gallery": ("agora-gallery.service",   "gallery"),
    "wiki":    ("agora-wiki.service",      "wiki"),
    "poll":    ("agora-poll.service",      "poll"),
    "git":     ("agora-git.service",       "git"),
    "links":   ("agora-bookmarks.service", "bookmarks"),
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


def run_cmd(cmd: list[str], timeout: int = 15) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)


def user_groups(username: str) -> tuple[str, set[str]]:
    pw = pwd.getpwnam(username)
    primary = grp.getgrgid(pw.pw_gid).gr_name
    supp = {g.gr_name for g in grp.getgrall() if username in g.gr_mem}
    return primary, supp


def http_get_unix(sock_path: Path, path: str = "/", timeout: float = 5.0) -> bytes:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(str(sock_path))
        req = f"GET {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n".encode("utf-8")
        s.sendall(req)
        out = bytearray()
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            out.extend(chunk)
    return bytes(out)


def main() -> int:
    if os.geteuid() != 0:
        print("ERROR: run with sudo python3 /tmp/test_track2_isolation.py", file=sys.stderr)
        return 2

    print("=== Track 2: Per-Service Isolation & Anti-Squat Verification ===\n")

    # 1. System users & group isolation
    users_ok = True
    bad_users = []
    for slug in SERVICES:
        uname = f"agora-svc-{slug}"
        try:
            pw = pwd.getpwnam(uname)
            prim, supp = user_groups(uname)
            if prim != uname or "agora" in supp or "agora-svc" not in supp or pw.pw_shell != "/usr/sbin/nologin":
                users_ok = False
                bad_users.append(f"{uname}(prim={prim},supp={sorted(supp)},shell={pw.pw_shell})")
        except KeyError:
            users_ok = False
            bad_users.append(f"{uname}(missing)")
    check("10 agora-svc-* users exist, nologin, isolated from 'agora' group", users_ok, ", ".join(bad_users))

    # 2. Root /run/agora-services & per-service anti-squat subdirs
    root_dir = Path("/run/agora-services")
    st_root = os.lstat(root_dir)
    root_ok = (
        not stat.S_ISLNK(st_root.st_mode)
        and stat.S_ISDIR(st_root.st_mode)
        and stat.S_IMODE(st_root.st_mode) == 0o3770
        and st_root.st_uid == 0
        and grp.getgrgid(st_root.st_gid).gr_name == "agora-svc"
    )
    check("/run/agora-services is 3770 root:agora-svc", root_ok, f"mode={oct(stat.S_IMODE(st_root.st_mode))}")

    subdirs_ok = True
    bad_dirs = []
    for slug in SERVICES:
        sd = root_dir / slug
        try:
            st = os.lstat(sd)
            uname = f"agora-svc-{slug}"
            ok = (
                not stat.S_ISLNK(st.st_mode)
                and stat.S_ISDIR(st.st_mode)
                and stat.S_IMODE(st.st_mode) == 0o2750
                and pwd.getpwuid(st.st_uid).pw_name == uname
                and grp.getgrgid(st.st_gid).gr_name == "agora-svc"
            )
            if not ok:
                subdirs_ok = False
                bad_dirs.append(f"{sd}(mode={oct(stat.S_IMODE(st.st_mode))})")
        except OSError as exc:
            subdirs_ok = False
            bad_dirs.append(f"{sd}({exc})")
    check("All 10 /run/agora-services/<slug> subdirs are 2750 agora-svc-<slug>:agora-svc", subdirs_ok, ", ".join(bad_dirs))

    # 3. secret.key denied to all 10 service users
    secret = Path("/var/lib/agora/node/secret.key")
    if secret.exists():
        key_denied = []
        for slug in SERVICES:
            r = run_cmd(["/usr/sbin/runuser", "-u", f"agora-svc-{slug}", "--", "/usr/bin/head", "-c", "1", str(secret)])
            if r.returncode == 0:
                key_denied.append(f"agora-svc-{slug}")
        check("secret.key unreadable by all 10 agora-svc-* users", not key_denied, ", ".join(key_denied))
    else:
        check("secret.key exists for isolation check", False, f"missing {secret}")

    # 4. Cross-service /var/lib/agora/* DAC isolation
    cross_checks = [
        ("agora-svc-paste", "/var/lib/agora/board"),
        ("agora-svc-paste", "/var/lib/agora/drop/inbox"),
        ("agora-svc-paste", "/var/lib/agora/card/snapshot.json"),
        ("agora-svc-board", "/var/lib/agora/drop/inbox"),
        ("agora-svc-board", "/var/lib/agora/wiki"),
        ("agora-svc-blog",  "/var/lib/agora/wiki"),
        ("agora-svc-blog",  "/var/lib/agora/git"),
        ("agora-svc-drop",  "/var/lib/agora/blog"),
        ("agora-svc-card",  "/var/lib/agora/services/services.json"),
    ]
    cross_leaks = []
    for uname, target in cross_checks:
        cmd = ["/usr/sbin/runuser", "-u", uname, "--", "/usr/bin/test", "-r", target]
        if run_cmd(cmd).returncode == 0:
            cross_leaks.append(f"{uname} can read {target}")
    check("Cross-service /var/lib/agora/* read isolation", not cross_leaks, "; ".join(cross_leaks))

    # 5. Socket-squatting mitigation (sibling bind & rmdir blocked)
    squat_sock = f"/run/agora-services/drop/.squat-test-{os.getpid()}.sock"
    squat_fails = []
    try:
        r_bind = run_cmd([
            "/usr/sbin/runuser", "-u", "agora-svc-paste", "--", "/usr/bin/python3", "-I", "-c",
            f"import socket; s=socket.socket(socket.AF_UNIX); s.bind({squat_sock!r}); s.close()",
        ])
        if r_bind.returncode == 0:
            squat_fails.append("sibling bind succeeded")
        r_rmdir = run_cmd(["/usr/sbin/runuser", "-u", "agora-svc-paste", "--", "/usr/bin/rmdir", "/run/agora-services/drop"])
        if r_rmdir.returncode == 0:
            squat_fails.append("sibling rmdir succeeded")
        drop_sock = Path("/run/agora-services/drop/drop.sock")
        if not drop_sock.exists():
            r_exact = run_cmd([
                "/usr/sbin/runuser", "-u", "agora-svc-paste", "--", "/usr/bin/python3", "-I", "-c",
                "import socket; s=socket.socket(socket.AF_UNIX); s.bind('/run/agora-services/drop/drop.sock'); s.close()",
            ])
            if r_exact.returncode == 0:
                squat_fails.append("exact stopped drop.sock squat succeeded")
                drop_sock.unlink(missing_ok=True)
    finally:
        Path(squat_sock).unlink(missing_ok=True)
    check("Socket-squat & subdir rmdir blocked from sibling service user", not squat_fails, ", ".join(squat_fails))

    # 6. agora_services.py path guard & SO_PEERCRED verification
    path_ok = svc.expected_socket_path("paste") == Path("/run/agora-services/paste/paste.sock")
    flat_rejected = False
    try:
        svc.resolve_service_socket("paste", "/run/agora-services/paste.sock")
    except ValueError:
        flat_rejected = True
    esc_rejected = False
    try:
        svc.resolve_service_socket("paste", "/tmp/evil.sock")
    except ValueError:
        esc_rejected = True
    check("agora_services rejects flat/escaped paths for built-in slugs", path_ok and flat_rejected and esc_rejected)

    # SO_PEERCRED unit check
    peer_ok = False
    s1, s2 = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    class _FakeWriter:
        def get_extra_info(self, name: str):
            return s1 if name == "socket" else None
    try:
        svc._verify_peer_uid(_FakeWriter(), os.getuid())
        try:
            svc._verify_peer_uid(_FakeWriter(), os.getuid() + 1)
        except PermissionError:
            peer_ok = True
    finally:
        s1.close()
        s2.close()
    check("SO_PEERCRED helper accepts matching UID and rejects mismatch", peer_ok)

    # 7. Card public-only snapshot.json checks
    snap = Path("/var/lib/agora/card/snapshot.json")
    snap_ok = False
    snap_detail = "missing"
    if snap.exists():
        st_s = os.lstat(snap)
        raw_txt = snap.read_text(encoding="utf-8")
        data = json.loads(raw_txt)
        r_card = run_cmd(["/usr/sbin/runuser", "-u", "agora-svc-card", "--", "/usr/bin/head", "-c", "1", str(snap)])
        r_paste = run_cmd(["/usr/sbin/runuser", "-u", "agora-svc-paste", "--", "/usr/bin/head", "-c", "1", str(snap)])
        no_leaks = all(k not in data for k in ("secret", "secret_key", "ticket", "endpoint_id"))
        public_only = all(
            bool(it.get("enabled", True)) and bool(it.get("quic_enabled", True))
            for it in (data.get("services") or [])
        )
        snap_ok = (
            not stat.S_ISLNK(st_s.st_mode)
            and stat.S_IMODE(st_s.st_mode) == 0o640
            and pwd.getpwuid(st_s.st_uid).pw_name == "agora-net"
            and grp.getgrgid(st_s.st_gid).gr_name == "agora-svc-card"
            and r_card.returncode == 0
            and r_paste.returncode != 0
            and no_leaks
            and public_only
        )
        snap_detail = f"mode={oct(stat.S_IMODE(st_s.st_mode))}, user={data.get('username')}, svcs={len(data.get('services') or [])}"
    check("/var/lib/agora/card/snapshot.json perms, isolation & public-only payload", snap_ok, snap_detail)

    # 8. Systemd unit hardening checks (all 10 + agora-onion)
    unit_errs = []
    for slug, (unit, data_dir) in SERVICES.items():
        r = run_cmd([
            "systemctl", "show", unit, "-p",
            "User,Group,SupplementaryGroups,PrivateNetwork,NoNewPrivileges,ProtectSystem,RestrictAddressFamilies,InaccessiblePaths",
        ])
        props = dict(ln.split("=", 1) for ln in r.stdout.splitlines() if "=" in ln)
        want_user = f"agora-svc-{slug}"
        if props.get("User") != want_user or props.get("Group") != want_user:
            unit_errs.append(f"{unit}: bad user/group")
        if "agora-svc" not in props.get("SupplementaryGroups", ""):
            unit_errs.append(f"{unit}: missing agora-svc")
        if props.get("PrivateNetwork") != "yes" or props.get("NoNewPrivileges") != "yes" or props.get("ProtectSystem") != "strict":
            unit_errs.append(f"{unit}: weak sandbox flags")
        if props.get("RestrictAddressFamilies", "").strip() != "AF_UNIX":
            unit_errs.append(f"{unit}: RestrictAddressFamilies={props.get('RestrictAddressFamilies')}")
        inacc = props.get("InaccessiblePaths", "")
        need = "/var/lib/agora" if data_dir is None else "/var/lib/agora/node"
        if need not in inacc:
            unit_errs.append(f"{unit}: missing {need} in InaccessiblePaths")
    check("All 10 service units enforce systemd isolation flags", not unit_errs, "; ".join(unit_errs))

    onion_rw = run_cmd(["systemctl", "show", "agora-onion.service", "-p", "ReadWritePaths"]).stdout
    onion_rw_val = onion_rw.split("=", 1)[1].split() if "=" in onion_rw else []
    check(
        "agora-onion.service drops /run/agora-services from ReadWritePaths",
        "/run/agora-services" not in onion_rw_val,
        " ".join(onion_rw_val),
    )

    # 9. Registry & catalog.json migration checks
    cat_path = Path("/opt/agora/store/catalog.json")
    st_cat = os.lstat(cat_path)
    cat_data = json.loads(cat_path.read_text(encoding="utf-8"))
    cat_bad = []
    for aid, app in (cat_data.get("apps") or {}).items():
        slug = app.get("service_slug")
        if app.get("type") == "published-service" and slug in SERVICES:
            want = f"/run/agora-services/{slug}/{slug}.sock"
            if app.get("socket_path") != want:
                cat_bad.append(f"{aid}:{app.get('socket_path')}")
    check(
        "catalog.json root:root 0644 with migrated built-in socket paths",
        st_cat.st_uid == 0 and not (st_cat.st_mode & 0o022) and not cat_bad,
        ", ".join(cat_bad) or f"mode={oct(stat.S_IMODE(st_cat.st_mode))}",
    )

    reg_path = Path("/var/lib/agora/services/services.json")
    if reg_path.is_file():
        reg = json.loads(reg_path.read_text(encoding="utf-8")).get("services") or {}
        reg_bad = [
            f"{s}:{reg[s].get('socket')}"
            for s in SERVICES
            if s in reg and reg[s].get("socket") != f"/run/agora-services/{s}/{s}.sock"
        ]
        check("services.json built-in entries use subdir sockets", not reg_bad, ", ".join(reg_bad))

    # 10. Live Unix-socket smoke test on paste, card, blog (restores initial unit state)
    smoke_units = [("paste", "agora-paste.service"), ("card", "agora-card.service"), ("blog", "agora-blog.service")]
    was_active = {}
    try:
        for slug, unit in smoke_units:
            was_active[unit] = (run_cmd(["systemctl", "is-active", unit]).stdout.strip() == "active")
            if not was_active[unit]:
                run_cmd(["systemctl", "start", unit])
            sock = Path(f"/run/agora-services/{slug}/{slug}.sock")
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline and not sock.exists():
                time.sleep(0.1)
            ok = False
            detail = "socket missing"
            if sock.exists():
                st_sk = os.lstat(sock)
                uid_ok = pwd.getpwuid(st_sk.st_uid).pw_name == f"agora-svc-{slug}"
                resp = http_get_unix(sock, "/")
                head = resp.split(b"\r\n", 1)[0].decode("utf-8", errors="replace")
                ok = uid_ok and (b"200 OK" in resp.split(b"\r\n\r\n", 1)[0])
                if slug == "card":
                    ok = ok and b"Agora Node Card" in resp
                detail = f"uid_ok={uid_ok}, status={head}"
            check(f"Live Unix-socket HTTP 200 & owner UID for agora-{slug}", ok, detail)
    finally:
        for _slug, unit in smoke_units:
            if unit in was_active and not was_active[unit]:
                run_cmd(["systemctl", "stop", unit])

    # 11. Zero TCP exposure & daemon snapshot log check
    ss_out = run_cmd(["ss", "-tulnp"]).stdout
    tcp_leaks = [ln for ln in ss_out.splitlines() if any(s in ln for s in ("agora_", "agora-svc-"))]
    check("Zero TCP listening ports from built-in services", not tcp_leaks, "; ".join(tcp_leaks))

    j_out = run_cmd(["journalctl", "-u", "agora-daemon.service", "-n", "40", "--no-pager"]).stdout
    check(
        "agora-daemon logs clean of snapshot.json write errors",
        "Failed to update /var/lib/agora/card/snapshot.json" not in j_out,
    )

    print(f"\n=== Result: {passed}/{passed + failed} passed, {failed} failed ===")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
