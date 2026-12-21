#!/usr/bin/env python3
import argparse
import json
import os
import socket
import subprocess
import sys
from pathlib import Path


def _is_vm_guest() -> bool:
    markers = ("virtualbox", "innotek", "qemu", "vmware", "kvm", "bochs", "hyper-v")
    for dmi_path in ("/sys/class/dmi/id/product_name", "/sys/class/dmi/id/sys_vendor"):
        try:
            text = Path(dmi_path).read_text(encoding="utf-8", errors="ignore").lower()
            if any(m in text for m in markers):
                return True
        except OSError:
            pass
    return False


# Trim Chromium background/cloud startup work (and skip broken VM Vulkan/GBM probes) before QtWebEngine loads
_chromium_flags = "--disable-background-networking --disable-component-update --disable-extensions --disable-sync"
if _is_vm_guest():
    _chromium_flags += " --disable-gpu --disable-vulkan"
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", _chromium_flags)


def _instance_socket_path() -> str:
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR")
    if runtime_dir and os.path.isdir(runtime_dir):
        return str(Path(runtime_dir) / "agora-portal.sock")
    return f"/tmp/agora-portal-{os.getuid()}.sock"


def _send_to_running_instance(sock_path: str, payload: dict) -> bool:
    """Fast-path wake using stdlib socket only (no PyQt6 import on reopen)."""
    if not os.path.exists(sock_path):
        return False
    raw = (json.dumps(payload) + "\n").encode("utf-8")
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            s.connect(sock_path)
            s.sendall(raw)
            try:
                s.shutdown(socket.SHUT_WR)
            except OSError:
                pass
        return True
    except OSError:
        return False


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Agora Portal")
    parser.add_argument(
        "--background",
        action="store_true",
        help="Start silently in the system tray (for desktop autostart)",
    )
    parser.add_argument(
        "--fullscreen",
        action="store_true",
        help="Open in borderless fullscreen mode",
    )
    parser.add_argument(
        "--quit",
        action="store_true",
        help="Gracefully quit a running Agora Portal instance",
    )
    parser.add_argument(
        "url",
        nargs="?",
        default="",
        help="Optional agora:// URI to open",
    )
    return parser.parse_args(argv)


def main() -> int:
    args = _parse_args(sys.argv[1:])
    sock_path = _instance_socket_path()

    # Fast-path: hand off to an already-warm resident instance (~20-50 ms)
    if args.quit:
        _send_to_running_instance(sock_path, {"cmd": "quit"})
        return 0

    if not args.background:
        if args.url:
            wake_payload = {"cmd": "open_url", "url": args.url, "fullscreen": args.fullscreen}
        else:
            wake_payload = {"cmd": "show", "fullscreen": args.fullscreen}
        if _send_to_running_instance(sock_path, wake_payload):
            return 0
    elif _send_to_running_instance(sock_path, {"cmd": "noop"}):
        # Already running in background; nothing to spawn
        return 0

    if args.background and os.environ.get("_AGORA_DETACHED") != "1":
        env = os.environ.copy()
        env["_AGORA_DETACHED"] = "1"
        subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
        return 0

    # Cold boot: load PyQt6 and start resident instance
    from PyQt6.QtNetwork import QLocalServer
    from PyQt6.QtWidgets import QApplication, QSystemTrayIcon

    from portal.config import DARK_STYLE
    from portal.main_window import AgoraPortal

    app = QApplication([sys.argv[0]])
    app.setApplicationName("Agora Portal")
    app.setStyleSheet(DARK_STYLE)

    tray_ready = QSystemTrayIcon.isSystemTrayAvailable()
    if tray_ready or args.background:
        app.setQuitOnLastWindowClosed(False)

    # Bind single-instance Unix socket (cleaning up any stale socket from a crash)
    server = QLocalServer(app)
    try:
        if os.path.exists(sock_path):
            os.unlink(sock_path)
    except OSError:
        pass
    QLocalServer.removeServer(sock_path)

    if server.listen(sock_path):
        try:
            os.chmod(sock_path, 0o600)
        except OSError:
            pass

    window = AgoraPortal(start_hidden=args.background, start_fullscreen=args.fullscreen)

    def _on_new_connection():
        while server.hasPendingConnections():
            conn = server.nextPendingConnection()
            if conn is None:
                continue
            buf = bytearray()

            def _handle_bytes(c=conn, b=buf):
                b.extend(bytes(c.readAll()))
                while b"\n" in b:
                    line, _, rest = b.partition(b"\n")
                    b[:] = rest
                    try:
                        msg = json.loads(line.decode("utf-8"))
                    except Exception:
                        continue
                    if isinstance(msg, dict):
                        window.handle_external_command(msg)

            def _on_done(c=conn, b=buf):
                if b:
                    try:
                        msg = json.loads(bytes(b).decode("utf-8").strip())
                        if isinstance(msg, dict):
                            window.handle_external_command(msg)
                    except Exception:
                        pass
                c.deleteLater()

            conn.readyRead.connect(_handle_bytes)
            conn.disconnected.connect(_on_done)

    server.newConnection.connect(_on_new_connection)

    def _cleanup_instance():
        window.cleanup_resources()
        server.close()
        try:
            if os.path.exists(sock_path):
                os.unlink(sock_path)
        except OSError:
            pass

    app.aboutToQuit.connect(_cleanup_instance)

    if not args.background:
        window.present_window(fullscreen=args.fullscreen)
        if args.url:
            window.handle_external_command({"cmd": "open_url", "url": args.url, "fullscreen": args.fullscreen})

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())