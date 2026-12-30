#!/usr/bin/env python3
"""Read-only auditor for /opt/agora/store/catalog.json (Agora OS Track 9)."""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

CATALOG_PATH = Path("/opt/agora/store/catalog.json")
OVERRIDE_DIR = Path("/usr/local/share/applications")
UPSTREAM_DIR = Path("/usr/share/applications")
SYSTEMD_DIR = Path("/etc/systemd/system")

APP_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
PKG_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]{0,127}$")
DESKTOP_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+\.desktop$")
UNIT_NAME_RE = re.compile(r"^[a-z0-9@._-]+\.service$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")

BUILTIN_SLUGS = frozenset({
    "paste", "drop", "board", "card", "blog",
    "gallery", "wiki", "poll", "git", "links",
})
ALLOWED_NET_MODES = frozenset({"none", "agora-ns", "svc-bridge", "published-service"})


def _reject_dups(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"Duplicate JSON key: {k!r}")
        out[k] = v
    return out


def _batch_dpkg_installed(pkgs: set[str]) -> dict[str, bool]:
    if not pkgs:
        return {}
    res = subprocess.run(
        ["/usr/bin/dpkg-query", "-W", "-f=${Package}\t${db:Status-Status}\n", *sorted(pkgs)],
        capture_output=True, text=True, shell=False, check=False,
    )
    out: dict[str, bool] = {}
    for ln in res.stdout.splitlines():
        if "\t" in ln:
            name, st = ln.split("\t", 1)
            out[name] = (st == "installed")
            # Handle multiarch short name matches gracefully
            out[name.split(":", 1)[0]] = (st == "installed")
    return out


def _batch_apt_candidates(pkgs: set[str]) -> dict[str, str | None]:
    """Query apt-cache policy in chunks to stay fast across 150+ entries."""
    out: dict[str, str | None] = {}
    plist = sorted(pkgs)
    for i in range(0, len(plist), 40):
        chunk = plist[i : i + 40]
        res = subprocess.run(
            ["/usr/bin/apt-cache", "policy", "--", *chunk],
            capture_output=True, text=True, shell=False, check=False,
        )
        cur_pkg: str | None = None
        for ln in res.stdout.splitlines():
            if not ln.startswith(" ") and ln.endswith(":"):
                cur_pkg = ln[:-1].strip()
                out[cur_pkg] = None
            elif cur_pkg is not None:
                s = ln.strip()
                if s.startswith("Candidate:"):
                    val = s.split(":", 1)[1].strip()
                    out[cur_pkg] = None if val in ("(none)", "") else val
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit /opt/agora/store/catalog.json.")
    parser.add_argument("--json", action="store_true", help="Emit JSON report.")
    parser.add_argument("--skip-apt", action="store_true", help="Skip apt-cache policy lookup.")
    parser.add_argument("--strict", action="store_true", help="Exit 1 on warnings too.")
    args = parser.parse_args()

    errors: list[str] = []
    warnings: list[str] = []
    info: dict[str, Any] = {}

    try:
        st = os.lstat(CATALOG_PATH)
    except FileNotFoundError:
        print(f"FAIL: missing {CATALOG_PATH}", file=sys.stderr)
        return 1

    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        errors.append("catalog.json is not a regular file (symlink?)")
    if st.st_uid != 0 or st.st_gid != 0:
        errors.append(f"catalog.json owner {st.st_uid}:{st.st_gid} != 0:0")
    if st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        errors.append(f"catalog.json is group/world writable ({oct(stat.S_IMODE(st.st_mode))})")

    try:
        data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"), object_pairs_hook=_reject_dups)
    except Exception as exc:
        print(f"FAIL: invalid catalog JSON: {exc}", file=sys.stderr)
        return 1

    apps = data.get("apps") if isinstance(data, dict) else None
    if not isinstance(apps, dict):
        print("FAIL: catalog missing 'apps' mapping", file=sys.stderr)
        return 1

    desktop_count = 0
    service_count = 0
    installed_apps = 0
    net_counts: dict[str, int] = {}
    all_pkgs: set[str] = set()
    claimed_desktops: dict[str, str] = {}

    for aid, app in apps.items():
        if not APP_ID_RE.fullmatch(aid):
            errors.append(f"{aid}: invalid app ID")
            continue
        if not isinstance(app, dict):
            errors.append(f"{aid}: entry is not an object")
            continue

        nm = app.get("net_mode", "none")
        if nm not in ALLOWED_NET_MODES:
            errors.append(f"{aid}: invalid net_mode={nm!r}")
        net_counts[nm] = net_counts.get(nm, 0) + 1

        atype = app.get("type", "desktop")
        if atype == "published-service" or nm == "published-service":
            service_count += 1
            if atype != "published-service" or nm != "published-service":
                errors.append(f"{aid}: mismatched type={atype!r} vs net_mode={nm!r}")
            slug = str(app.get("service_slug") or aid)
            if not SLUG_RE.fullmatch(slug):
                errors.append(f"{aid}: invalid service_slug={slug!r}")
            want_sock = (
                f"/run/agora-services/{slug}/{slug}.sock"
                if slug in BUILTIN_SLUGS
                else f"/run/agora-services/{slug}.sock"
            )
            got_sock = str(app.get("socket_path") or "")
            if got_sock != want_sock:
                errors.append(f"{aid}: socket_path={got_sock!r}, expected {want_sock!r}")
            unit = str(app.get("systemd_unit") or "").strip()
            if unit:
                if not UNIT_NAME_RE.fullmatch(unit):
                    errors.append(f"{aid}: invalid systemd_unit={unit!r}")
                elif not ((SYSTEMD_DIR / unit).exists() or Path(f"/lib/systemd/system/{unit}").exists()):
                    warnings.append(f"{aid}: systemd_unit {unit} not found on disk")
            continue

        desktop_count += 1
        pkgs = app.get("apt_packages", [])
        if not isinstance(pkgs, list) or not pkgs:
            errors.append(f"{aid}: missing apt_packages")
        else:
            for pkg in pkgs:
                if not isinstance(pkg, str) or not PKG_NAME_RE.fullmatch(pkg):
                    errors.append(f"{aid}: invalid package name {pkg!r}")
                else:
                    all_pkgs.add(pkg)

        exec_cmd = app.get("exec")
        if not isinstance(exec_cmd, list) or not exec_cmd or not all(isinstance(x, str) and x for x in exec_cmd):
            errors.append(f"{aid}: invalid exec array")
        elif not exec_cmd[0].startswith("/"):
            warnings.append(f"{aid}: exec[0]={exec_cmd[0]!r} is not an absolute path")

        dfiles = app.get("desktop_files", [])
        if not isinstance(dfiles, list):
            errors.append(f"{aid}: desktop_files must be a list")
        else:
            for df in dfiles:
                if not isinstance(df, str) or not DESKTOP_NAME_RE.fullmatch(df):
                    errors.append(f"{aid}: invalid desktop_file {df!r}")
                elif df in claimed_desktops:
                    errors.append(f"{aid}: duplicate desktop_file {df!r} (also in {claimed_desktops[df]})")
                else:
                    claimed_desktops[df] = aid

        if nm == "agora-ns" and app.get("category", "") in ("Security", "Creative", "Media", "Dev & Audit"):
            warnings.append(f"{aid}: net_mode=agora-ns in typically offline category '{app.get('category')}'")

    dpkg_map = _batch_dpkg_installed(all_pkgs)
    apt_lists_dir = Path("/var/lib/apt/lists")
    apt_has_lists = apt_lists_dir.is_dir() and any(
        p.name.endswith(("_Packages", "_InRelease")) for p in apt_lists_dir.iterdir()
    )
    apt_map: dict[str, str | None] = {}
    if not args.skip_apt and apt_has_lists:
        apt_map = _batch_apt_candidates(all_pkgs)
    elif not args.skip_apt and not apt_has_lists:
        warnings.append("apt lists empty (/var/lib/apt/lists) — run 'sudo agora-connect apt update' to verify Trixie candidates")

    missing_in_apt: list[str] = []
    for aid, app in apps.items():
        if app.get("type", "desktop") == "published-service":
            continue
        pkgs = [p for p in (app.get("apt_packages") or []) if isinstance(p, str)]
        if apt_map:
            for pkg in pkgs:
                if apt_map.get(pkg) is None and not dpkg_map.get(pkg, False):
                    missing_in_apt.append(f"{aid}:{pkg}")

        is_inst = bool(pkgs) and all(dpkg_map.get(p, False) for p in pkgs)
        if is_inst:
            installed_apps += 1
            exec_cmd = app.get("exec") or []
            if exec_cmd and isinstance(exec_cmd[0], str) and not Path(exec_cmd[0]).is_file():
                errors.append(f"{aid}: installed but exec missing: {exec_cmd[0]}")
            for df in (app.get("desktop_files") or []):
                if not isinstance(df, str):
                    continue
                up = UPSTREAM_DIR / df
                ov = OVERRIDE_DIR / df
                if not up.is_file():
                    warnings.append(f"{aid}: installed but upstream desktop file missing: {up}")
                if not ov.is_file():
                    warnings.append(f"{aid}: installed but sandbox override missing: {ov}")
                else:
                    txt = ov.read_text(encoding="utf-8", errors="replace")
                    if "DBusActivatable=false" not in txt or "X-Agora-Store-Managed=true" not in txt:
                        errors.append(f"{aid}: override {ov} missing DBusActivatable=false or X-Agora-Store-Managed=true")

    if missing_in_apt:
        errors.append(f"Package(s) unavailable in APT cache: {', '.join(missing_in_apt)}")

    info = {
        "total_entries": len(apps),
        "desktop_apps": desktop_count,
        "published_services": service_count,
        "installed_desktop_apps": installed_apps,
        "unique_apt_packages": len(all_pkgs),
        "net_modes": net_counts,
        "apt_checked": bool(apt_map),
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
    }

    if args.json:
        print(json.dumps(info, indent=2))
    else:
        print("=== Agora-Store catalog.json Audit ===")
        print(f"Entries: {len(apps)} total ({desktop_count} desktop apps, {service_count} published services)")
        print(f"Installed desktop apps: {installed_apps}  |  Unique APT packages: {len(all_pkgs)}")
        print(f"Net modes: {net_counts}  |  APT cache checked: {bool(apt_map)}")
        if errors:
            print(f"\nERRORS ({len(errors)}):")
            for e in errors:
                print(f"  [FAIL] {e}")
        if warnings:
            print(f"\nWARNINGS ({len(warnings)}):")
            for w in warnings:
                print(f"  [WARN] {w}")
        print(f"\nRESULT: {len(errors)} error(s), {len(warnings)} warning(s)")

    if errors:
        return 1
    if args.strict and warnings:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
