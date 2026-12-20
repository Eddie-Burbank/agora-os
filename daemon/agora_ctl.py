#!/usr/bin/env python3
import json
import socket
import sys

SOCKET_PATH = "/run/agora/daemon.sock"


def send_cmd(payload: dict):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.connect(SOCKET_PATH)
        s.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        data = b""
        while not data.endswith(b"\n"):
            chunk = s.recv(4096)
            if not chunk:
                break
            data += chunk
    return json.loads(data.decode("utf-8"))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    req = {"cmd": cmd}

    if cmd == "get" and len(sys.argv) > 2:
        req["path"] = sys.argv[2]
    elif cmd in ("peer_list", "crawl") and len(sys.argv) > 2:
        req["ticket"] = sys.argv[2]
    elif cmd == "peer_get" and len(sys.argv) > 3:
        req["ticket"] = sys.argv[2]
        req["path"] = sys.argv[3]
    elif cmd == "search" and len(sys.argv) > 2:
        req["query"] = " ".join(sys.argv[2:])

    print(json.dumps(send_cmd(req), indent=2))