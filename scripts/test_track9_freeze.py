#!/usr/bin/env python3
"""Track 9 pre-golden-image freeze verification suite (Agora OS v0.04)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

passed = 0
failed = 0
warned = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global passed, failed
    if cond:
        passed += 1
        print(f"PASS [OK]  {name}" + (f" — {detail}" if detail else ""))
    else:
        failed += 1
        print(f"FAIL [ERR] {name}" + (f" — {detail}" if detail else ""))


def warn(name: str, detail: str = "") -> None:
    global warned
    warned += 1
    print(f"WARN [!]   {name}" + (f" — {detail}" if detail else ""))


def run(cmd: list[str], timeout: float = 60.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, shell=False, check=False)


def main() -> int:
    print("=== Track 9: Agora OS v0.04 Pre-ISO Freeze Gate ===\n")

    # 1. catalog.json sweep
    cat_r = run(["python3", "/tmp/audit_catalog.py", "--json"])
    cat_info = json.loads(cat_r.stdout) if cat_r.stdout.strip().startswith("{") else {}
    check(
        "catalog.json audit passes (0 errors)",
        cat_r.returncode == 0 and cat_info.get("error_count", 1) == 0,
        f"total={cat_info.get('total_entries')}, warnings={cat_info.get('warning_count')}",
    )
    if cat_info.get("warning_count"):
        for w in (cat_info.get("warnings") or [])[:5]:
            warn("catalog warning", w)

    # 2. Full root agora-audit
    aud_cmd = ["/usr/local/bin/agora-audit", "--json"] if os.geteuid() == 0 else ["sudo", "-n", "/usr/local/bin/agora-audit", "--json"]
    aud_r = run(aud_cmd)
    aud_data = json.loads(aud_r.stdout) if aud_r.stdout.strip().startswith("{") else {}
    aud_sum = aud_data.get("summary") or {}
    check(
        "agora-audit (root) passes with 0 fail & 0 skip",
        aud_r.returncode == 0 and aud_sum.get("fail", 1) == 0 and aud_sum.get("skip", 1) == 0,
        f"summary={aud_sum}",
    )

    # 3. Published Services 28/28 suite (must run as unprivileged desktop user)
    tps = Path("/media/sf_shared/scripts/test_published_services.py")
    if tps.is_file():
        tps_cmd = (
            ["/usr/sbin/runuser", "-u", os.environ.get("SUDO_USER") or "agora", "--", "python3", str(tps)]
            if os.geteuid() == 0
            else ["python3", str(tps)]
        )
        tps_r = run(tps_cmd, timeout=120.0)
        tail = (tps_r.stdout.strip().splitlines() or [""])[-1]
        check("test_published_services.py passes", tps_r.returncode == 0, tail)
    else:
        warn("test_published_services.py skipped", f"not found at {tps}")

    # 4. Representative dry-runs across catalog modes & Wine recipes
    as_user = (
        ["/usr/sbin/runuser", "-u", os.environ.get("SUDO_USER") or "agora", "--", "/usr/bin/env", "DISPLAY=:0"]
        if os.geteuid() == 0
        else ["/usr/bin/env", "DISPLAY=:0"]
    )
    svc_dry = run([*as_user, "/usr/local/bin/agora-launch", "--dry-run", "agora-paste"])
    check(
        "agora-launch --dry-run agora-paste points to Track 2 subdir socket",
        svc_dry.returncode == 0 and "/run/agora-services/paste/paste.sock" in svc_dry.stdout,
        svc_dry.stdout.strip(),
    )
    wine_dry = run([*as_user, "/usr/local/bin/agora-wine", "--dry-run", "--recipe", "gui-isolated-64", "--builtin", "notepad"])
    check(
        "agora-wine --dry-run --recipe gui-isolated-64 emits Xephyr + unshare-net + unshare-ipc",
        wine_dry.returncode == 0 and "# xephyr:" in wine_dry.stdout and "--unshare-net" in wine_dry.stdout and "--unshare-ipc" in wine_dry.stdout,
    )
    # Test one installed desktop app if available (offline & agora-ns)
    apps = json.loads(Path("/opt/agora/store/catalog.json").read_text(encoding="utf-8")).get("apps") or {}
    for target_mode in ("none", "agora-ns"):
        sample_id = next(
            (
                aid for aid, a in apps.items()
                if a.get("net_mode") == target_mode
                and isinstance(a.get("exec"), list) and a["exec"]
                and Path(a["exec"][0]).is_file()
            ),
            None,
        )
        if sample_id:
            extra_flags = ["--nested-x11"] if target_mode == "none" and apps[sample_id].get("gui", True) else []
            dr = run([*as_user, "/usr/local/bin/agora-launch", "--dry-run", *extra_flags, sample_id])
            check(f"agora-launch --dry-run {sample_id} (net_mode={target_mode})", dr.returncode == 0, dr.stderr.strip()[:120])
        else:
            warn(f"agora-launch sample ({target_mode})", "no installed catalog app in this mode to dry-run")

    # 5. Doc drift & syntax checks
    ag = Path("/opt/agora/docs/ASSISTANT_GUIDE.md").read_text(encoding="utf-8")
    tm = Path("/media/sf_shared/THREAT_MODEL.md").read_text(encoding="utf-8")
    stale_ag = [tok for tok in ("v0.03.3-prebeta", "`iroh` `1.2.0`", "opt-in DuckDuckGo search") if tok in ag]
    stale_tm = [tok for tok in ("v0.03.3-prebeta", "v0.03.3`)", "v0.03.3`!") if tok in tm]
    check(
        "Docs updated to v0.04 with stale v0.03.3/iroh-1.2.0/DDG drift removed",
        not stale_ag and not stale_tm and "SearXNG" in ag and "2.0.0" in ag and "3.10 Audit" in tm,
        f"stale_ag={stale_ag}, stale_tm={stale_tm}",
    )

    # 6. Golden-wipe shell syntax & Track 2/8 scrub markers
    gw = Path("/media/sf_shared/scripts/agora-golden-wipe.sh")
    gw_txt = gw.read_text(encoding="utf-8")
    bash_n = run(["bash", "-n", str(gw)])
    check(
        "agora-golden-wipe.sh passes bash -n and includes Track 2/8 scrubs",
        bash_n.returncode == 0
        and "/run/agora-services/*/*.sock" in gw_txt
        and "/var/lib/agora/card/snapshot.json" in gw_txt
        and "/var/lib/agora/discovery/*" in gw_txt,
        bash_n.stderr.strip(),
    )

    # 7. Sync verify of RAG index presence
    rag_r = run([*as_user, "python3", "/opt/agora/assistant/agora_docs_rag.py", "--search", "agorapkg"])
    check("Assistant FTS5 RAG index finds v0.04 content ('agorapkg')", rag_r.returncode == 0 and bool(rag_r.stdout.strip()))

    print(f"\n=== Result: {passed}/{passed + failed} passed, {failed} failed, {warned} warning(s) ===")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
