#!/usr/bin/env python3
"""End-to-end verification suite for Agora OS Published Services (QUIC + Tor .onion + Portal)."""

from __future__ import annotations

import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, "/opt/agora/daemon")
sys.path.insert(0, "/opt/agora/viewer")

import agora_services as svc

TEST_SLUG = "selftest-svc"
SYM_SLUG = "selftest-sym"
ONION_RE = re.compile(r"^[a-z2-7]{56}\.onion$")
DAEMON_SOCK = "/run/agora/daemon.sock"
ONION_BIN = "/usr/local/sbin/agora-onion"

passed = 0
failed = 0


def check(name: str, condition: bool, detail: str = "") -> bool:
    global passed, failed
    if condition:
        passed += 1
        suffix = f" — {detail}" if detail else ""
        print(f"Pass [OK]   {name}{suffix}")
        return True
    failed += 1
    suffix = f" — {detail}" if detail else ""
    print(f"FAIL [ERR]  {name}{suffix}")
    return False


def run_cmd(cmd: list[str], timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)


def daemon_ipc(payload: dict) -> dict:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(5.0)
        s.connect(DAEMON_SOCK)
        s.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        data = b""
        while not data.endswith(b"\n"):
            chunk = s.recv(4096)
            if not chunk:
                break
            data += chunk
    return json.loads(data.decode("utf-8"))


class UnixHttpTestServer:
    """Minimal threaded HTTP/1.1 responder bound strictly to an AF_UNIX socket."""

    def __init__(self, sock_path: Path, token: str):
        self.sock_path = sock_path
        self.token = token
        self._stop = threading.Event()
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self.sock_path.exists() or self.sock_path.is_symlink():
            self.sock_path.unlink()
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(self.sock_path))
        os.chmod(self.sock_path, 0o666)
        srv.listen(16)
        srv.settimeout(0.3)
        self._sock = srv
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        assert self._sock is not None
        body = f"AGORA-SVC-OK:{self.token}\n".encode("utf-8")
        resp = (
            b"HTTP/1.1 200 OK\r\n"
            b"Content-Type: text/plain; charset=utf-8\r\n"
            + f"Content-Length: {len(body)}\r\n".encode("ascii")
            + b"Connection: close\r\n\r\n"
            + body
        )
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                conn.settimeout(2.0)
                buf = b""
                while b"\r\n\r\n" not in buf and len(buf) < 8192:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
                conn.sendall(resp)
            except OSError:
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        if self.sock_path.exists() or self.sock_path.is_symlink():
            try:
                self.sock_path.unlink()
            except OSError:
                pass


def main() -> int:
    print("=== Agora OS Published Services Verification Suite ===\n")

    preexisting_onions = {
        item["slug"]
        for item in svc.list_services(public_only=False)
        if item.get("enabled") and item.get("onion_enabled")
    }
    test_sock = svc.expected_socket_path(TEST_SLUG)
    sym_sock = svc.expected_socket_path(SYM_SLUG)
    nonce = secrets.token_hex(8)
    server = UnixHttpTestServer(test_sock, nonce)

    try:
        # 1. Core daemon & bridge readiness
        d_active = run_cmd(["systemctl", "is-active", "agora-daemon.service"]).stdout.strip()
        check("Daemon unit active", d_active == "active", f"agora-daemon={d_active}")

        st = daemon_ipc({"cmd": "status"})
        check(
            "Daemon IPC status & ticket",
            bool(st.get("ok") and st.get("ticket")),
            f"endpoint={str(st.get('endpoint_id', ''))[:12]}...",
        )
        check(
            "Service bridge socket live",
            svc.is_socket_live(Path(svc.SVC_BRIDGE_SOCK)),
            svc.SVC_BRIDGE_SOCK,
        )

        # 2. Input validation & symlink escape guards
        bad_slugs_rejected = True
        for bad in ("../escape", "bad_char", "bad slug", "-leading", ""):
            try:
                svc.validate_slug(bad)
                bad_slugs_rejected = False
            except ValueError:
                pass
        check("Slug validator rejects unsafe names", bad_slugs_rejected)

        traversal_blocked = False
        try:
            svc.resolve_service_socket(TEST_SLUG, "/tmp/evil.sock")
        except ValueError:
            traversal_blocked = True
        check("Socket resolver blocks out-of-dir paths", traversal_blocked)

        symlink_blocked = False
        try:
            if sym_sock.exists() or sym_sock.is_symlink():
                sym_sock.unlink()
            sym_sock.symlink_to("/tmp")
            try:
                svc.resolve_service_socket(SYM_SLUG)
            except ValueError:
                symlink_blocked = True
            check("Socket resolver blocks symlinks in /run/agora-services", symlink_blocked)
        except PermissionError as e:
            check("Socket resolver blocks symlinks in /run/agora-services", False, f"PermissionError: {e}")
        finally:
            if sym_sock.is_symlink() or sym_sock.exists():
                try:
                    sym_sock.unlink()
                except OSError:
                    pass

        # 3. Register service via CLI (offline socket initially)
        run_cmd(["agora-publish", "remove", TEST_SLUG])
        add_res = run_cmd([
            "agora-publish", "add", TEST_SLUG,
            "--title", "Self-Test Service",
            "--description", "Automated verification backend",
        ])
        check("CLI add registers service", add_res.returncode == 0, add_res.stderr.strip())

        listed = json.loads(run_cmd(["agora-publish", "list", "--json"]).stdout or "[]")
        entry = next((i for i in listed if i.get("slug") == TEST_SLUG), None)
        check(
            "Service visible in daemon services_list (default QUIC=on, .onion=off, live=off)",
            bool(
                entry
                and entry.get("enabled") is True
                and entry.get("quic_enabled") is True
                and entry.get("onion_enabled") is False
                and entry.get("live") is False
            ),
        )

        # 4. Bind live Unix-socket HTTP backend
        try:
            server.start()
            bind_ok = True
            bind_err = ""
        except Exception as e:
            bind_ok = False
            bind_err = str(e)
        check("Bind test HTTP server on /run/agora-services/<slug>.sock", bind_ok, bind_err or str(test_sock))

        listed_live = json.loads(run_cmd(["agora-publish", "list", "--json"]).stdout or "[]")
        entry_live = next((i for i in listed_live if i.get("slug") == TEST_SLUG), None)
        check("Socket liveness flips to LIVE", bool(entry_live and entry_live.get("live") is True))

        # 5. End-to-end QUIC loopback probe
        probe_ok = run_cmd(["agora-publish", "probe", TEST_SLUG, "--ticket", "self", "--path", "/health"])
        check(
            "QUIC loopback probe returns HTTP 200 + payload",
            probe_ok.returncode == 0 and "200 OK" in probe_ok.stdout and f"AGORA-SVC-OK:{nonce}" in probe_ok.stdout,
            (probe_ok.stderr.strip() or "HTTP 200 verified"),
        )

        # 6. QUIC gating (quic-off / quic-on)
        qoff = run_cmd(["agora-publish", "quic-off", TEST_SLUG])
        check("CLI quic-off succeeds", qoff.returncode == 0)
        check("is_quic_service_allowed returns False when quic-off", not svc.is_quic_service_allowed(TEST_SLUG))
        pub_hidden = all(i["slug"] != TEST_SLUG for i in svc.list_services(public_only=True))
        check("public_only services_list hides quic-off service", pub_hidden)

        probe_qoff = run_cmd(["agora-publish", "probe", TEST_SLUG, "--ticket", "self"])
        qoff_err = (probe_qoff.stderr + " " + probe_qoff.stdout).strip()
        check(
            "Inbound QUIC stream rejects quic-off service with quic_disabled",
            probe_qoff.returncode != 0 and "quic_disabled" in qoff_err,
            qoff_err,
        )

        qon = run_cmd(["agora-publish", "quic-on", TEST_SLUG])
        probe_qon = run_cmd(["agora-publish", "probe", TEST_SLUG, "--ticket", "self"])
        check(
            "CLI quic-on restores QUIC loopback probe",
            qon.returncode == 0 and probe_qon.returncode == 0 and f"AGORA-SVC-OK:{nonce}" in probe_qon.stdout,
        )

        # 7. Master enable / disable switch
        dis = run_cmd(["agora-publish", "disable", TEST_SLUG])
        probe_dis = run_cmd(["agora-publish", "probe", TEST_SLUG, "--ticket", "self"])
        dis_err = (probe_dis.stderr + " " + probe_dis.stdout).strip()
        check(
            "CLI disable blocks QUIC probe with service_not_found",
            dis.returncode == 0 and probe_dis.returncode != 0 and "service_not_found" in dis_err,
            dis_err,
        )

        en = run_cmd(["agora-publish", "enable", TEST_SLUG])
        probe_en = run_cmd(["agora-publish", "probe", TEST_SLUG, "--ticket", "self"])
        check(
            "CLI enable restores QUIC probe",
            en.returncode == 0 and probe_en.returncode == 0 and f"AGORA-SVC-OK:{nonce}" in probe_en.stdout,
        )

        # 8. Tor v3 .onion-only mirroring (quic-off + onion-on)
        run_cmd(["agora-publish", "quic-off", TEST_SLUG])
        oon = run_cmd(["agora-publish", "onion-on", TEST_SLUG], timeout=45)
        check("CLI onion-on syncs agora-onion.service", oon.returncode == 0, oon.stderr.strip())

        ost = json.loads(run_cmd(["agora-publish", "onion-status", "--json"]).stdout or "{}")
        onion_host = (ost.get("onions") or {}).get(TEST_SLUG, "")
        check(
            "agora-onion.service active with valid v3 .onion hostname",
            bool(ost.get("ok") and ost.get("active") is True and ONION_RE.match(onion_host)),
            onion_host or str(ost),
        )

        listed_on = json.loads(run_cmd(["agora-publish", "list", "--json"]).stdout or "[]")
        entry_on = next((i for i in listed_on if i.get("slug") == TEST_SLUG), None)
        check(
            "Daemon services_list surfaces .onion hostname cleanly",
            bool(entry_on and entry_on.get("onion_enabled") is True and entry_on.get("onion_address") == onion_host),
        )

        probe_onion_only = run_cmd(["agora-publish", "probe", TEST_SLUG, "--ticket", "self"])
        oo_err = (probe_onion_only.stderr + " " + probe_onion_only.stdout).strip()
        check(
            ".onion-only mode still blocks QUIC (quic_disabled)",
            probe_onion_only.returncode != 0 and "quic_disabled" in oo_err,
            oo_err,
        )

        # 9. Zero-TCP & stock Tor masking verification
        tor_mask = run_cmd(["systemctl", "is-enabled", "tor.service"]).stdout.strip()
        tor_def_mask = run_cmd(["systemctl", "is-enabled", "tor@default.service"]).stdout.strip()
        check(
            "Stock Debian tor units remain masked",
            tor_mask == "masked" and tor_def_mask == "masked",
            f"tor={tor_mask}, tor@default={tor_def_mask}",
        )

        ss_out = run_cmd(["ss", "-tulnp"]).stdout
        no_tor_tcp = (":9050" not in ss_out) and (":9051" not in ss_out) and ('"tor"' not in ss_out)
        check("Zero Tor TCP listeners in host namespace (ss -tulnp)", no_tor_tcp)

        # 10. Teardown: onion-off, remove, and keypair purge
        ooff = run_cmd(["agora-publish", "onion-off", TEST_SLUG], timeout=30)
        rm = run_cmd(["agora-publish", "remove", TEST_SLUG], timeout=30)
        purge = run_cmd(["sudo", "-n", ONION_BIN, "purge", TEST_SLUG, "--json"], timeout=30)
        purge_data = json.loads(purge.stdout) if purge.stdout.strip().startswith("{") else {}
        check(
            "CLI onion-off + remove + keypair purge succeed",
            ooff.returncode == 0 and rm.returncode == 0 and purge.returncode == 0 and purge_data.get("ok") is True,
        )

        reg_after = svc.load_registry()
        check("Test service removed from services.json", TEST_SLUG not in reg_after)

        if not preexisting_onions:
            o_unit = run_cmd(["systemctl", "is-active", "agora-onion.service"]).stdout.strip()
            o_en = run_cmd(["systemctl", "is-enabled", "agora-onion.service"]).stdout.strip()
            tor_proc = run_cmd(["pgrep", "-x", "tor"]).returncode
            check(
                "agora-onion.service auto-stops & disables when no .onion services remain",
                o_unit != "active" and o_en == "disabled" and tor_proc != 0,
                f"state={o_unit}, enabled={o_en}",
            )
        else:
            onions_after = (purge_data.get("onions") or {})
            check(
                "Test .onion removed while preserving pre-existing .onion services",
                TEST_SLUG not in onions_after,
            )

        # 11. Portal GUI integration check
        try:
            from portal.services_dialog import ServicesDialog
            from portal.main_window import AgoraPortal

            ui_ok = (
                ServicesDialog is not None
                and callable(getattr(AgoraPortal, "open_services_dialog", None))
                and callable(getattr(AgoraPortal, "_open_service_url_in_portal", None))
            )
            ui_detail = "ServicesDialog + AgoraPortal hooks verified"
        except Exception as e:
            ui_ok = False
            ui_detail = repr(e)
        check("Portal UI ServicesDialog & main_window wiring", ui_ok, ui_detail)

    finally:
        server.stop()
        if TEST_SLUG in svc.load_registry():
            run_cmd(["agora-publish", "remove", TEST_SLUG])
        run_cmd(["sudo", "-n", ONION_BIN, "purge", TEST_SLUG, "--json"])

    total = passed + failed
    print(f"\n=== Result: {passed}/{total} passed, {failed} failed ===")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
