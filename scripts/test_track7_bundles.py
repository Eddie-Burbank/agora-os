#!/usr/bin/env python3
"""Automated Track 7 verification — signed .agorapkg export/verify/import & tamper suite."""

from __future__ import annotations

import base64
import gzip
import hashlib
import io
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

BUNDLE_BIN = "/usr/local/bin/agora-bundle"
DAEMON_SOCK = "/run/agora/daemon.sock"
VALID_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)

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


def run_bundle(args: list[str], env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    if env_extra:
        env.update(env_extra)
    return subprocess.run([BUNDLE_BIN, *args], capture_output=True, text=True, env=env, timeout=25, check=False)


def daemon_ipc(payload: dict) -> dict:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(5.0)
        s.connect(DAEMON_SOCK)
        s.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        buf = bytearray()
        while not buf.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk:
                break
            buf.extend(chunk)
    return json.loads(buf.decode("utf-8"))


def read_archive_members(arch: Path) -> list[tuple[str, bytes]]:
    out: list[tuple[str, bytes]] = []
    with gzip.open(arch, "rb") as gz:
        with tarfile.open(fileobj=gz, mode="r|") as tf:
            for m in tf:
                fh = tf.extractfile(m)
                out.append((m.name, fh.read() if fh else b""))
    return out


def write_raw_archive(dest: Path, entries: list[tuple[str, bytes, bytes | None, str | None]]) -> None:
    """Write custom tar.gz: entries = [(name, data, tar_type_or_None, linkname_or_None)]."""
    with gzip.GzipFile(filename=str(dest), mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w|", format=tarfile.PAX_FORMAT) as tf:
            for name, data, ttype, linkname in entries:
                ti = tarfile.TarInfo(name=name)
                ti.mode = 0o644
                ti.mtime = 0
                if ttype is not None:
                    ti.type = ttype
                    ti.size = 0
                    if linkname:
                        ti.linkname = linkname
                    tf.addfile(ti)
                else:
                    ti.size = len(data)
                    tf.addfile(ti, io.BytesIO(data))


def main() -> int:
    print("=== Track 7: Signed Offline .agorapkg Bundles Verification ===\n")

    # 1. Binary ownership/mode/shebang
    bp = Path(BUNDLE_BIN)
    st = os.lstat(bp)
    shebang = bp.read_text(encoding="utf-8").splitlines()[0]
    check(
        "agora-bundle root:root 0755 with -I isolated shebang",
        not stat.S_ISLNK(st.st_mode) and st.st_uid == 0 and st.st_gid == 0 and stat.S_IMODE(st.st_mode) == 0o755 and shebang.endswith(" -I"),
        f"shebang={shebang}",
    )

    # 2. Live daemon bundle_sign checks (domain separation & pubkey match)
    st_resp = daemon_ipc({"cmd": "status"})
    node_eid = str(st_resp.get("endpoint_id") or "")
    bad_raw = daemon_ipc({
        "cmd": "bundle_sign",
        "manifest_b64": base64.b64encode(b"arbitrary non-manifest bytes").decode("ascii"),
    })
    wrong_pk = daemon_ipc({
        "cmd": "bundle_sign",
        "manifest_b64": base64.b64encode(json.dumps({
            "created_at": 1, "file_count": 1,
            "files": [{"mime": "text/plain", "path": "a.txt", "sha256": "0" * 64, "size": 0}],
            "format": "agorapkg-v1", "kind": "blog", "label": "test",
            "signer_pubkey": "a" * 64, "signer_username": "x", "total_bytes": 0, "version": 1,
        }, sort_keys=True, separators=(",", ":")).encode("utf-8")).decode("ascii"),
    })
    check(
        "Daemon bundle_sign rejects arbitrary bytes & mismatched signer_pubkey",
        bool(node_eid) and (not bad_raw.get("ok")) and (not wrong_pk.get("ok")),
    )

    tmp = Path(tempfile.mkdtemp(prefix="agora-t7-"))
    try:
        # Prepare synthetic sources for all 4 kinds
        blog_src = tmp / "src_blog"
        blog_src.mkdir()
        (blog_src / "hello.md").write_text("Title: Hello\nDate: 2026-12-30\n\nNo raw SVG allowed.\n", encoding="utf-8")

        site_src = tmp / "src_site"
        site_src.mkdir()
        (site_src / ".agora-site.json").write_text('{"name":"Test Site","collections":{}}\n', encoding="utf-8")
        (site_src / "index.html").write_text("<!doctype html><html><body><h1>Hi</h1></body></html>\n", encoding="utf-8")
        (site_src / "logo.png").write_bytes(VALID_PNG)

        drop_src = tmp / "src_drop"
        drop_src.mkdir()
        (drop_src / "notes.txt").write_text("sneakernet drop payload\n", encoding="utf-8")
        (drop_src / "image.png").write_bytes(VALID_PNG)

        # 3. Round-trip export -> verify (pinned to daemon endpoint_id) -> import for all 4 kinds
        blog_pkg = tmp / "blog.agorapkg"
        card_pkg = tmp / "card.agorapkg"
        site_pkg = tmp / "site.agorapkg"
        drop_pkg = tmp / "drop.agorapkg"

        cases = [
            ("blog", str(blog_src), blog_pkg, tmp / "imp_blog", "hello.md"),
            ("card", "", card_pkg, tmp / "imp_card", "card.json"),
            ("site", str(site_src), site_pkg, tmp / "imp_site", "logo.png"),
            ("drop-outbox", str(drop_src), drop_pkg, tmp / "imp_drop", "image.png"),
        ]
        rt_errs: list[str] = []
        for kind, inp, pkg, dst, sample_file in cases:
            e_args = ["export", "--kind", kind, "--out", str(pkg), "--label", f"Test {kind}", "--json"]
            if inp:
                e_args += ["--input", inp]
            re = run_bundle(e_args)
            if re.returncode != 0:
                rt_errs.append(f"{kind} export: {re.stdout} {re.stderr}")
                continue
            ed = json.loads(re.stdout)
            if ed.get("signer_pubkey") != node_eid:
                rt_errs.append(f"{kind} signer_pubkey mismatch")
                continue

            rv = run_bundle(["verify", str(pkg), "--expect-pubkey", node_eid, "--json"])
            if rv.returncode != 0:
                rt_errs.append(f"{kind} verify: {rv.stdout} {rv.stderr}")
                continue

            ri = run_bundle(["import", str(pkg), "--dest", str(dst), "--expect-pubkey", node_eid, "--json"])
            if ri.returncode != 0:
                rt_errs.append(f"{kind} import: {ri.stdout} {ri.stderr}")
                continue

            imported = dst / sample_file
            if not imported.is_file() or (os.lstat(imported).st_mode & 0o111) != 0:
                rt_errs.append(f"{kind} bad extracted file or +x bit set")
        check("Round-trip export -> pinned verify -> non-exec import for all 4 kinds", not rt_errs, "; ".join(rt_errs))

        # Verify card.json contains no secret/ticket fields
        card_json = json.loads((tmp / "imp_card" / "card.json").read_text(encoding="utf-8"))
        check(
            "Exported card.json strips secret/ticket/endpoint_id internals",
            all(k not in card_json for k in ("secret", "secret_key", "ticket", "endpoint_id")) and "username" in card_json,
        )

        # 4. Tamper & attack rejection suite against blog.agorapkg
        base = read_archive_members(blog_pkg)
        m_raw = base[0][1]
        s_raw = base[1][1]
        p_raw = base[2][1]
        m_obj = json.loads(m_raw.decode("utf-8"))

        attacks: dict[str, Path] = {}

        # Unsigned (missing manifest.sig)
        p = tmp / "att_unsigned.agorapkg"
        write_raw_archive(p, [("manifest.json", m_raw, None, None), ("payload/hello.md", p_raw, None, None)])
        attacks["unsigned"] = p

        # Flipped signature byte
        p = tmp / "att_badsig.agorapkg"
        bad_sig = bytes([s_raw[0] ^ 0xFF]) + s_raw[1:]
        write_raw_archive(p, [("manifest.json", m_raw, None, None), ("manifest.sig", bad_sig, None, None), ("payload/hello.md", p_raw, None, None)])
        attacks["flipped_sig"] = p

        # Tampered payload
        p = tmp / "att_payload.agorapkg"
        write_raw_archive(p, [("manifest.json", m_raw, None, None), ("manifest.sig", s_raw, None, None), ("payload/hello.md", p_raw + b"X", None, None)])
        attacks["tampered_payload"] = p

        # Non-canonical whitespace in manifest
        p = tmp / "att_ws.agorapkg"
        write_raw_archive(p, [("manifest.json", m_raw + b" ", None, None), ("manifest.sig", s_raw, None, None), ("payload/hello.md", p_raw, None, None)])
        attacks["manifest_whitespace"] = p

        # Unlisted extra file
        p = tmp / "att_extra.agorapkg"
        write_raw_archive(p, [
            ("manifest.json", m_raw, None, None),
            ("manifest.sig", s_raw, None, None),
            ("payload/hello.md", p_raw, None, None),
            ("payload/extra.md", b"sneaky", None, None),
        ])
        attacks["unlisted_extra"] = p

        # Tar-slip path traversal
        p = tmp / "att_slip.agorapkg"
        write_raw_archive(p, [
            ("manifest.json", m_raw, None, None),
            ("manifest.sig", s_raw, None, None),
            ("payload/hello.md", p_raw, None, None),
            ("payload/../../tmp/pwn.md", b"boom", None, None),
        ])
        attacks["tar_slip"] = p

        # Symlink member
        p = tmp / "att_sym.agorapkg"
        write_raw_archive(p, [
            ("manifest.json", m_raw, None, None),
            ("manifest.sig", s_raw, None, None),
            ("payload/hello.md", p_raw, None, None),
            ("payload/link.md", b"", tarfile.SYMTYPE, "/etc/passwd"),
        ])
        attacks["symlink_member"] = p

        # Hardlink member
        p = tmp / "att_lnk.agorapkg"
        write_raw_archive(p, [
            ("manifest.json", m_raw, None, None),
            ("manifest.sig", s_raw, None, None),
            ("payload/hello.md", p_raw, None, None),
            ("payload/hard.md", b"", tarfile.LNKTYPE, "payload/hello.md"),
        ])
        attacks["hardlink_member"] = p

        # Duplicate member
        p = tmp / "att_dup.agorapkg"
        write_raw_archive(p, [
            ("manifest.json", m_raw, None, None),
            ("manifest.sig", s_raw, None, None),
            ("manifest.json", m_raw, None, None),
            ("payload/hello.md", p_raw, None, None),
        ])
        attacks["duplicate_member"] = p

        # Non-gzip spoof
        p = tmp / "att_nongz.agorapkg"
        p.write_bytes(b"NOT A GZIP FILE")
        attacks["non_gzip"] = p

        # Wrong order (payload first)
        p = tmp / "att_order.agorapkg"
        write_raw_archive(p, [("payload/hello.md", p_raw, None, None), ("manifest.json", m_raw, None, None), ("manifest.sig", s_raw, None, None)])
        attacks["wrong_order"] = p

        # Build a properly signed archive containing SVG or fake PNG using a raw test key
        # to prove even VALIDLY SIGNED malicious payloads are rejected on verify/import.
        key_file = tmp / "test.key"
        key_file.write_bytes(b"\x42" * 32)
        os.chmod(key_file, 0o600)

        def _make_signed(kind: str, rel: str, payload: bytes, out_p: Path) -> None:
            sys_py = Path(BUNDLE_BIN).read_text(encoding="utf-8").splitlines()[0][2:].strip().split()[0]
            helper = (
                "import hashlib, json, gzip, io, tarfile; "
                "from pathlib import Path; "
                "seed = Path(%(k)r).read_bytes(); "
                "payload = %(pl)r; "
                "rel = %(rel)r; "
                "m = {'created_at': 1, 'file_count': 1, "
                "'files': [{'mime': 'application/octet-stream', 'path': rel, 'sha256': hashlib.sha256(payload).hexdigest(), 'size': len(payload)}], "
                "'format': 'agorapkg-v1', 'kind': %(kd)r, 'label': 'att', 'signer_pubkey': '0'*64, 'signer_username': 'u', 'total_bytes': len(payload), 'version': 1}\n"
                "try:\n"
                " from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey\n"
                " from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat\n"
                " priv = Ed25519PrivateKey.from_private_bytes(seed)\n"
                " m['signer_pubkey'] = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()\n"
                " mr = json.dumps(m, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('utf-8')\n"
                " sig = priv.sign(b'AGORA-BUNDLE-v1\\x00' + mr)\n"
                "except ImportError:\n"
                " from nacl.signing import SigningKey\n"
                " sk = SigningKey(seed)\n"
                " m['signer_pubkey'] = bytes(sk.verify_key).hex()\n"
                " mr = json.dumps(m, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('utf-8')\n"
                " sig = sk.sign(b'AGORA-BUNDLE-v1\\x00' + mr).signature\n"
                "with gzip.GzipFile(filename=%(out)r, mode='wb', mtime=0) as gz:\n"
                " with tarfile.open(fileobj=gz, mode='w|', format=tarfile.PAX_FORMAT) as tf:\n"
                "  for nm, dt in (('manifest.json', mr), ('manifest.sig', sig), ('payload/' + rel, payload)):\n"
                "   ti = tarfile.TarInfo(nm); ti.size = len(dt); ti.mode = 0o644; ti.mtime = 0; tf.addfile(ti, io.BytesIO(dt))\n"
            ) % {"k": str(key_file), "pl": payload, "rel": rel, "kd": kind, "out": str(out_p)}
            r = subprocess.run([sys_py, "-I", "-c", helper], capture_output=True, text=True, check=False)
            assert r.returncode == 0, f"helper failed: {r.stderr}"

        p_svg_ext = tmp / "att_svg_ext.agorapkg"
        _make_signed("drop-outbox", "evil.svg", b"<svg xmlns='http://www.w3.org/2000/svg'/>", p_svg_ext)
        attacks["signed_svg_ext"] = p_svg_ext

        p_svg_disg = tmp / "att_svg_html.agorapkg"
        _make_signed("drop-outbox", "disguised.html", b"<?xml version='1.0'?><svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>", p_svg_disg)
        attacks["signed_svg_disguised"] = p_svg_disg

        p_fake_png = tmp / "att_fake_png.agorapkg"
        _make_signed("drop-outbox", "fake.png", b"MZnotapng", p_fake_png)
        attacks["signed_fake_png"] = p_fake_png

        accepted = []
        for label, ap in attacks.items():
            dst = tmp / f"out_{label}"
            rv = run_bundle(["verify", str(ap)])
            ri = run_bundle(["import", str(ap), "--dest", str(dst), "--skip-blocklist-check"])
            if rv.returncode == 0 or ri.returncode == 0 or dst.exists():
                accepted.append(label)
        check("All 14 tamper/attack archives rejected (and dest untouched)", not accepted, f"accepted={accepted}")

        # Wrong --expect-pubkey rejected
        r_pin = run_bundle(["verify", str(blog_pkg), "--expect-pubkey", "f" * 64])
        check("Mismatched --expect-pubkey pin rejected", r_pin.returncode != 0)

        # 5. Export-side SVG & symlink refusal
        bad_src = tmp / "bad_export"
        bad_src.mkdir()
        (bad_src / "x.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
        r_esvg = run_bundle(["export", "--kind", "drop-outbox", "--input", str(bad_src), "--out", str(tmp / "esvg.agorapkg")])
        (bad_src / "x.svg").unlink()
        (bad_src / "sym.txt").symlink_to("/etc/hostname")
        r_esym = run_bundle(["export", "--kind", "drop-outbox", "--input", str(bad_src), "--out", str(tmp / "esym.agorapkg")])
        check("Export refuses .svg files and symlinks in source directory", r_esvg.returncode != 0 and r_esym.returncode != 0)

        # 6. Blocklist enforcement on import via mock daemon.sock
        mock_sock = tmp / "mock_daemon.sock"
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(mock_sock))
        srv.listen(4)
        stop_ev = threading.Event()
        srv.settimeout(0.2)

        def _serve() -> None:
            while not stop_ev.is_set():
                try:
                    c, _ = srv.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                try:
                    c.recv(4096)
                    resp = {"ok": True, "blocked": [{"endpoint_id": node_eid, "scope": "comms"}]}
                    c.sendall((json.dumps(resp) + "\n").encode("utf-8"))
                finally:
                    c.close()

        t = threading.Thread(target=_serve, daemon=True)
        t.start()
        try:
            rb = run_bundle(
                ["import", str(blog_pkg), "--dest", str(tmp / "imp_blocked")],
                env_extra={"AGORA_DAEMON_SOCK": str(mock_sock)},
            )
            check("Import rejects locally blocked signer (scope=comms)", rb.returncode != 0 and not (tmp / "imp_blocked").exists(), rb.stderr.strip())
        finally:
            stop_ev.set()
            srv.close()
            t.join(timeout=2.0)

        # 7. Offscreen BundleDialog & AgoraPortal wiring
        sys.path.insert(0, "/opt/agora/viewer")
        mw_src = Path("/opt/agora/viewer/portal/main_window.py").read_text(encoding="utf-8")
        from PyQt6.QtWidgets import QApplication
        from portal.bundle_dialog import BundleDialog
        from portal.main_window import AgoraPortal

        app = QApplication.instance() or QApplication([sys.argv[0]])
        dlg = BundleDialog()
        check(
            "BundleDialog builds & AgoraPortal exposes open_bundle_dialog",
            dlg.tabs.count() == 3 and callable(getattr(AgoraPortal, "open_bundle_dialog", None)) and "Offline Bundles (.agorapkg)..." in mw_src,
        )
        dlg.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n=== Result: {passed}/{passed + failed} passed, {failed} failed ===")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
