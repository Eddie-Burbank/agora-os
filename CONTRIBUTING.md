# Contributing to Agora OS

Thank you for checking out **Agora OS**! Whether you are a security researcher trying to escape `agora-ns` or `bubblewrap` (across `Agora-Store` or `agora-wine`), a pentester auditing the `agora-svc-*` per-service isolation boundary, the 10 custom zero-TCP Published Services, `agora-onion`, `agora-llm.service`, `agora-searxng.service`, `agora-audit`, `agora-bundle`, `agora_discovery.py`, or `agora-wine-ctl`, a tester running a dual-VM `.ova` cluster, a Python/Qt developer, or a creator building air-gapped web services and `[SITE]` apps—you are very welcome here.

> **Project Stage Notice:** Agora OS **`v0.05`** is **available now for testing** as an independent open-source project with **rapid daily updates**.

---

## 1. Quick Start: `.ova` Testbed (Single-VM or Dual-VM)

1. **Reassemble & verify integrity:**
   ```bash
   cat agora-os-v*.ova.part-* > agora-os.ova
   sha256sum -c SHA256SUMS
   ```
2. **Import Node A & Node B:**
   - VirtualBox → *File → Import Appliance...* → select the reassembled `.ova`.
   - Name the first **`agora-node-a`**, the second **`agora-node-b`**.
   - **Important:** On *both* imports, set **MAC Address Policy → Generate new MAC addresses for all network adapters**.
3. **Log in:** Default credentials are **`agora` / `agora`** (root password is also **`agora`** for VM testing).
4. **Confirm distinct identities:** Compare the 8-character short IDs shown in each node's **Welcome** dialog (`agora@xxxxxxxx`).

---

## 2. Working Online Safely with `agora-connect`

Because Agora OS enforces `inet agora_root_cage` (`lo`-only) in the root namespace, use **`agora-connect`** to scope clearnet or Tor egress to one process at a time:

```bash
agora-connect codium
agora-connect git clone https://github.com/<org>/<repo>.git
sudo agora-connect apt update && sudo agora-connect apt install <package>
agora-connect firefox-esr              # Persistent Firejail profile (~/.agora-firefox)
agora-connect firefox-esr --ephemeral  # Burn-after-reading disposable tmpfs session
agora-connect tor                      # GPG-verified caged Tor Browser + auto-scrub on exit
```

---

## 3. Repository Layout & Runtime Paths (`v0.05`)

| Source Path | Installed Runtime Path | Purpose |
| :--- | :--- | :--- |
| `sandbox/agora-setup-cage.sh` | `/usr/local/sbin/agora-setup-cage.sh` | Creates `agora-ns`, isolated `resolv.conf`, firewall, and primary NIC |
| `sandbox/agora-ns.nft` | `/usr/local/sbin/agora-ns.nft` | Namespace `nftables` ingress firewall & VPN kill-switch hooks |
| `sandbox/agora-connect` | `/usr/local/bin/agora-connect` | Process-scoped gateway into `agora-ns` (+ Firejail Firefox, Tor & `store-bwrap`) |
| `sandbox/agora-tor-session` | `/usr/local/libexec/agora-tor-session` | GPG-verified on-demand Tor Browser fetcher, launcher & exit scrubber |
| `sandbox/agora-sweep-nics.sh` | `/opt/agora/sandbox/agora-sweep-nics.sh` | Boot & `udev` hotplug NIC / Wi-Fi `wiphy` radio sweeper |
| `sandbox/agora-wifi.py` / `agora-wifi-cli` | `/usr/local/sbin/agora-wifi`, `/usr/local/bin/agora-wifi` | Privileged (`python3 -I`) caged Wi-Fi helper & wrapper |
| `sandbox/agora-vpn` | `/usr/local/sbin/agora-vpn` | Privileged caged BYO WireGuard VPN helper (`agora-ns`) |
| `sandbox/agora-publish` | `/usr/local/bin/agora-publish` | CLI to register, toggle, list, and HTTP-probe published Unix-socket services |
| `sandbox/agora-onion` / `.service` / `.sudoers` | `/usr/local/sbin/agora-onion`, `/etc/systemd/system/agora-onion.service`, `/etc/sudoers.d/agora-onion` | Tor v3 `.onion` mirroring for `/run/agora-services/` |
| `sandbox/agora-backup` / `org.agora.backup.policy` | `/usr/local/sbin/agora-backup`, `/usr/share/polkit-1/actions/org.agora.backup.policy` | Polkit-gated encrypted node identity backup & restore |
| `sandbox/sysusers-agora-services.conf` | `/etc/sysusers.d/agora-services.conf` | Dedicated `agora-svc-*` system users & `agora-svc` group |
| `sandbox/agora-services.conf` | `/etc/tmpfiles.d/agora-services.conf` | Creates `/run/agora-services` (`3770`) and 10 per-service `2750` subdirs |
| `sandbox/20-services.conf` | `/etc/systemd/system/agora-daemon.service.d/20-services.conf` | Adds `agora-svc` group & `ReadWritePaths` (`/var/lib/agora/card`, `services`) |
| `sandbox/30-discovery.conf` | `/etc/systemd/system/agora-daemon.service.d/30-discovery.conf` | Adds `/var/lib/agora/discovery` to `agora-daemon` `ReadWritePaths` |
| `sandbox/key-guard.conf` | `/etc/systemd/system/agora-daemon.service.d/key-guard.conf` | Pre-start guard clearing 0-byte `secret.key` files |
| `sandbox/agora-launch` | `/usr/local/bin/agora-launch` | Zero-shell `bubblewrap` launcher (`--dry-run`, `--nested-x11`, Wayland guard) |
| `sandbox/agora-audit` / `org.agora.audit.policy` | `/usr/local/bin/agora-audit`, `/usr/share/polkit-1/actions/org.agora.audit.policy` | Read-only security self-audit CLI & Polkit action |
| `sandbox/agora-bundle` | `/usr/local/bin/agora-bundle` | Ed25519-signed `.agorapkg` offline sneakernet bundle CLI |
| `sandbox/agora-store` / `agora-store-ctl` / `org.agora.store.policy` | `/usr/local/bin/agora-store`, `/usr/local/sbin/agora-store-ctl`, `/usr/share/polkit-1/actions/org.agora.store.policy` | Agora-Store wrapper & Polkit-gated APT/service helper |
| `sandbox/agora-llm-run` / `agora-llm.service` / `agora-llm-ctl` / `agora-llm-setup-gpu` | `/usr/local/libexec/agora-llm-run`, `/etc/systemd/system/agora-llm.service`, `/usr/local/sbin/agora-llm-*` | Offline CPU/GPU LLM & voice runtime |
| `sandbox/agora-searxng.service` | `/etc/systemd/system/agora-searxng.service` | Hardened single-user SearXNG (`gunicorn`) inside `agora-ns`, Unix socket only |
| `sandbox/agora-wine` / `agora-wine-entry` / `agora-wine-ctl` | `/usr/local/bin/agora-wine`, `/usr/local/libexec/agora-wine-entry`, `/usr/local/sbin/agora-wine-ctl` | Isolated Wine launcher (`--nested-x11`, `--recipe`), entrypoint & 3-tier runtime manager |
| `sandbox/wine-recipes.json` | `/opt/agora/sandbox/wine-recipes.json` | Root-owned (`0644`) allowlist of 8 text-only Wine presets |
| `sandbox/agora_wine_gui.py` / `agora-wine-gui` / `.desktop` / `.svg` | `/opt/agora/sandbox/agora_wine_gui.py`, `/usr/local/bin/agora-wine-gui`, `/usr/local/share/applications/agora-wine.desktop` | Two-column dark-mode PyQt6 Wine launcher GUI |
| `assistant/agora_tray.py` / `agora_docs_rag.py` / `agora_web_search.py` / `kokoro_worker.py` | `/opt/agora/assistant/*.py` | Local AI tray UI, FTS5 Docs RAG, Unix-socket SearXNG client & Kokoro worker |
| `services/agora_*.py` (10 services) | `/opt/agora/services/agora_*.py` | Zero-JS stdlib Published Services (`agora_card.py` reads `snapshot.json` only) |
| `store/catalog.json` / `agora_store.py` | `/opt/agora/store/` | Root-owned (`0644`) catalog allowlist & PyQt6 Store UI |
| `daemon/agora_daemon.py` / `agora_services.py` / `agora_discovery.py` / `agora_ctl.py` | `/opt/agora/daemon/` | Dual-ALPN `iroh 2.0.0` (Rust `1.7.0`) daemon, `SO_PEERCRED` service splicer & opt-in discovery |
| `viewer/portal/*.py` | `/opt/agora/viewer/portal/*.py` | Modular Portal UI (incl. `audit_dialog.py`, `agora_feeds.py`, `feeds_tab.py`, `bundle_dialog.py`, `discovery_dialog.py`) |
| `scripts/` | `/opt/agora/scripts/` | `agora-golden-wipe.sh`, `audit_catalog.py`, `test_published_services.py`, `test_track{2..9}_*.py`, `test_v004_dual_node.py` |

---

## 4. Coding & Security Conventions

1. **Fail Closed, Always:** Abort and keep interfaces `DOWN` rather than falling back to permissive defaults.
2. **Respect Privilege Boundaries:** Never add third-party web servers or `agora-svc-*` users to group `agora`. Built-in services and `agora-llm.service` must enforce `PrivateNetwork=yes`, `NoNewPrivileges=yes`, and `ProtectSystem=strict`.
3. **No Shell Injection / No `pkexec` PATH Assumptions:** Use `#!/usr/bin/python3 -I`, `subprocess.run([...], shell=False)`, `os.execv`, and full absolute paths inside privileged helpers.
4. **Treat All Remote Input & Logs as Hostile:** Escape untrusted text (`html.escape`, `Qt.TextFormat.PlainText`, `appendPlainText`), wrap web-search snippets in `<web_results>`, reject symlinks and raw SVG uploads, and verify binary magic bytes.
5. **Respect the Dark Brutalist UI:** `#0d0d0f` / `#121212` / `#181818`, `#35a854` / `#7ee787`, `#e06c3a` warnings, `#3b82f6` unread badges, and `#8b2c2c` / `#ff7b72` errors.
6. **Zero Telemetry:** Never add analytics, crash reporters, silent update pings, or unprompted clearnet fetches.

## 5. License

All contributions are licensed under the **GNU General Public License v3.0 (GPLv3)**.