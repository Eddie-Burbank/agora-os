# Contributing to Agora OS

Thank you for checking out **Agora OS**! Whether you are a security researcher trying to escape `agora-ns` or `bubblewrap` (across `Agora-Store` or `agora-wine`), a pentester auditing the `agora-svc-*` per-service isolation boundary, the 10 custom zero-TCP Published Services, `agora-onion`, `agora-llm.service`, `agora-searxng.service`, `agora-audit`, `agora-bundle`, `agora_discovery.py`, `agora_feeds.py`, or `agora-wine-ctl`, a tester running a dual-VM `.ova` cluster, a Python/Qt developer, a Linux packaging tinkerer, or a creator building air-gapped web services and `[SITE]` apps—you are very welcome here.

> **Project Stage Notice:** Agora OS **`v0.05`** is **available now for stable testing and security auditing** as an independent open-source project. With `v0.05` (upgrading `iroh` to `2.0.0` with post-quantum encryption and landing Tracks 1–9), we have dialed back our rapid daily release cadence to give auditors and users a stable target to break-test. There are no corporate sponsors or SLA guarantees—we build carefully, document honestly, ship clean code, and welcome sharp technical feedback and pull requests.

---

## 1. Quick Start: `.ova` Testbed (Single-VM or Dual-VM)

You can inspect Agora OS on a single VM (first boot includes a pre-loaded `~/Agora/index.html` with community test node tickets), or import two copies of the clean golden **`.ova`** into VirtualBox for full cross-node development and adversarial auditing:

1. **Reassemble & verify integrity:**
   ```bash
   cat agora-os-v*.ova.part-* > agora-os.ova
   sha256sum -c SHA256SUMS
   ```
2. **Import Node A & Node B:**
   - VirtualBox → *File → Import Appliance...* → select the reassembled `.ova`.
   - Name the first **`agora-node-a`**, the second **`agora-node-b`**.
   - **Important:** On *both* imports, set **MAC Address Policy → Generate new MAC addresses for all network adapters** so DHCP assigns distinct IPs inside `agora-ns`.
3. **Log in:** Default credentials are **`agora` / `agora`** (root password is also **`agora`** for VM testing).
4. **Confirm distinct identities:** Each VM auto-generates its own 32-byte Ed25519 keypair, SQLite databases, and clean service registry on first boot. Compare the 8-character short IDs shown in each node's **Welcome** dialog (`agora@xxxxxxxx`).

---

## 2. Working Online Safely with `agora-connect`

Because Agora OS enforces a strict loopback-only firewall in the root desktop namespace (`inet agora_root_cage`), regular desktop apps and terminal commands **cannot** reach the clearnet directly. **`agora-connect`** is the process-scoped gateway that steps into `agora-ns` only for the exact command you run:

- **VSCodium (Extensions & Updates for Contributors):**
  ```bash
  agora-connect codium
  ```
- **Git, Packages & Network Testing:**
  ```bash
  agora-connect git clone https://github.com/<org>/<repo>.git
  agora-connect git pull
  sudo agora-connect apt update && sudo agora-connect apt install <package>
  agora-connect curl -I https://example.org
  ```
- **Sandboxed Clearnet & Caged Tor Browsers:**
  ```bash
  agora-connect firefox-esr              # Persistent Firejail profile (~/.agora-firefox)
  agora-connect firefox-esr --ephemeral  # Burn-after-reading disposable tmpfs session
  agora-connect tor                      # GPG-verified caged Tor Browser + auto-scrub on exit
  ```

---

## 3. Repository Layout & Runtime Paths (`v0.05`)

When developing inside an Agora OS VM, source files in your repo (or `/media/sf_shared/`) deploy to `/opt/agora/` and system paths (remember to strip Windows CRLF line endings with `sudo sed -i 's/\r$//'` when syncing from VirtualBox `vboxsf`):

| Source Path | Installed Runtime Path | Purpose |
| :--- | :--- | :--- |
| `sandbox/agora-setup-cage.sh` | `/usr/local/sbin/agora-setup-cage.sh` | Creates `agora-ns`, isolated `resolv.conf`, firewall, and primary NIC |
| `sandbox/agora-ns.nft` | `/usr/local/sbin/agora-ns.nft` | Namespace `nftables` ingress firewall & VPN kill-switch hooks |
| `sandbox/agora-connect` | `/usr/local/bin/agora-connect` | Process-scoped gateway into `agora-ns` (+ Firejail Firefox, Tor & `store-bwrap`) |
| `sandbox/agora-firefox.svg` | `/usr/share/icons/hicolor/scalable/apps/agora-firefox.svg` | Custom round green-to-purple caged-globe icon for Clearnet Firefox |
| `sandbox/agora-tor-session` | `/usr/local/libexec/agora-tor-session` | GPG-verified on-demand Tor Browser fetcher, foreground launcher & exit scrubber |
| `sandbox/tor-browser-developers.gpg` | `/usr/share/keyrings/tor-browser-developers.gpg` | Pinned Tor Browser Developers signing keyring |
| `sandbox/agora-tor.desktop` / `.svg` | `/usr/share/applications/agora-tor.desktop` | Cinnamon menu launcher & icon for Tor Browser (Caged) |
| `sandbox/agora-sweep-nics.sh` | `/opt/agora/sandbox/agora-sweep-nics.sh` | Boot & `udev` hotplug NIC / Wi-Fi `wiphy` radio sweeper |
| `sandbox/agora-wifi.py` / `agora-wifi-cli` | `/usr/local/sbin/agora-wifi`, `/usr/local/bin/agora-wifi` | Privileged (`python3 -I`) caged Wi-Fi helper & `sudo` wrapper |
| `sandbox/agora-vpn` | `/usr/local/sbin/agora-vpn` | Privileged caged BYO WireGuard VPN helper (`agora-ns`) |
| `sandbox/dhcpcd.exit-hook` | `/etc/dhcpcd.exit-hook` | Isolated DNS updater & active-VPN DNS-leak guard |
| `sandbox/agora-publish` | `/usr/local/bin/agora-publish` | CLI to register, toggle, list, and HTTP-probe published Unix-socket services |
| `sandbox/agora-onion` / `.service` / `.sudoers` | `/usr/local/sbin/agora-onion`, `/etc/systemd/system/agora-onion.service`, `/etc/sudoers.d/agora-onion` | Tor v3 `.onion` mirroring for `/run/agora-services/` (RO in `v0.05`) |
| `sandbox/agora-backup` / `org.agora.backup.policy` | `/usr/local/sbin/agora-backup`, `/usr/share/polkit-1/actions/org.agora.backup.policy` | Polkit-gated encrypted node identity backup & restore |
| `sandbox/sysusers-agora-services.conf` | `/etc/sysusers.d/agora-services.conf` | Dedicated `agora-svc-*` system users & `agora-svc` group (Track 2) |
| `sandbox/agora-services.conf` | `/etc/tmpfiles.d/agora-services.conf` | Creates `/run/agora-services` (`3770`) and 10 per-service `2750` subdirs |
| `sandbox/20-services.conf` | `/etc/systemd/system/agora-daemon.service.d/20-services.conf` | Adds `agora-svc` supplementary group & `ReadWritePaths` (`/var/lib/agora/card`, `services`) |
| `sandbox/30-discovery.conf` | `/etc/systemd/system/agora-daemon.service.d/30-discovery.conf` | Adds `/var/lib/agora/discovery` to `agora-daemon` `ReadWritePaths` |
| `sandbox/key-guard.conf` | `/etc/systemd/system/agora-daemon.service.d/key-guard.conf` | Pre-start guard clearing 0-byte `secret.key` files before daemon boot |
| `sandbox/agora-audit` / `org.agora.audit.policy` | `/usr/local/bin/agora-audit`, `/usr/share/polkit-1/actions/org.agora.audit.policy` | Read-only security self-audit CLI & Polkit action (Track 3) |
| `sandbox/agora-bundle` | `/usr/local/bin/agora-bundle` | Ed25519-signed `.agorapkg` offline sneakernet bundle CLI (Track 7) |
| `sandbox/agora-launch` | `/usr/local/bin/agora-launch` | Zero-shell `bubblewrap` launcher (`--dry-run`, `--nested-x11`, Wayland guard) |
| `sandbox/agora-store` | `/usr/local/bin/agora-store` | Wrapper launching `/opt/agora/store/agora_store.py` |
| `sandbox/agora-store-ctl` / `org.agora.store.policy` | `/usr/local/sbin/agora-store-ctl`, `/usr/share/polkit-1/actions/org.agora.store.policy` | Polkit-gated allowlist APT & Published Service helper |
| `sandbox/agora-store.desktop` | `/usr/local/share/applications/agora-store.desktop` | Cinnamon menu & panel launcher for Agora-Store |
| `sandbox/agora-llm-run` / `agora-llm.service` | `/usr/local/libexec/agora-llm-run`, `/etc/systemd/system/agora-llm.service` | Offline `PrivateNetwork=yes` `llama-server` on `/run/agora-llm/llm.sock` |
| `sandbox/agora-llm-ctl` / `agora-llm-setup-gpu` / `org.agora.llm.policy` | `/usr/local/sbin/agora-llm-ctl`, `/usr/local/sbin/agora-llm-setup-gpu`, `/usr/share/polkit-1/actions/org.agora.llm.policy` | Polkit-gated (`python3 -I`) LLM, Whisper, Piper, Kokoro, BYO & GPU controller |
| `sandbox/agora-searxng.service` | `/etc/systemd/system/agora-searxng.service` | Hardened single-user SearXNG (`gunicorn`) inside `agora-ns`, Unix socket only |
| `sandbox/agora-wine` / `agora-wine-entry` / `agora-wine-ctl` | `/usr/local/bin/agora-wine`, `/usr/local/libexec/agora-wine-entry`, `/usr/local/sbin/agora-wine-ctl` | Offline `bwrap` Wine launcher (`--nested-x11`, `--recipe`), entrypoint & 3-tier runtime manager |
| `sandbox/wine-recipes.json` | `/opt/agora/sandbox/wine-recipes.json` | Root-owned (`0644`) allowlist of 8 text-only Wine compatibility presets (Track 5) |
| `sandbox/agora_wine_gui.py` / `agora-wine-gui` / `.desktop` / `.svg` / `org.agora.wine.policy` | `/opt/agora/sandbox/agora_wine_gui.py`, `/usr/local/bin/agora-wine-gui`, `/usr/local/share/applications/agora-wine.desktop`, `/usr/share/polkit-1/actions/org.agora.wine.policy` | Wide two-column (`1120×620`) dark-mode PyQt6 Wine launcher GUI & Polkit policy |
| `assistant/agora_tray.py` / `agora_docs_rag.py` / `kokoro_worker.py` / `agora_web_search.py` | `/opt/agora/assistant/*.py` | PyQt6 tray UI, Schema v2 FTS5 Docs RAG, Kokoro worker & Unix-socket SearXNG client |
| `assistant/agora-assistant` / `.svg` / `.desktop` / `-autostart.desktop` | `/usr/local/bin/agora-assistant`, `/opt/agora/assistant/agora-assistant.svg`, `/usr/local/share/applications/agora-assistant.desktop`, `/etc/xdg/autostart/agora-assistant.desktop` | Tray launcher, icon, menu entry & autostart |
| `docs/*.md` | `/opt/agora/docs/*.md` | `README.md`, `CONTRIBUTING.md`, `THREAT_MODEL.md`, `ASSISTANT_GUIDE.md` indexed for local RAG |
| `services/agora_*.py` (10 services) | `/opt/agora/services/agora_*.py` | Zero-JS, stdlib-only Published Services (`agora_card.py` reads `snapshot.json` only) |
| `sandbox/agora-*.service` (10 units) | `/etc/systemd/system/agora-*.service` | Hardened (`agora-svc-*`, `PrivateNetwork=yes`, `AF_UNIX`, `ProtectSystem=strict`) systemd units |
| `store/catalog.json` / `agora_store.py` / `agora-store.svg` | `/opt/agora/store/` | Root-owned (`0644`) allowlist of **150 desktop apps + 11 Published Services** & PyQt6 Store UI |
| `daemon/agora_daemon.py` / `agora_services.py` / `agora_discovery.py` / `agora_ctl.py` | `/opt/agora/daemon/` | Dual-ALPN `iroh 2.0.0` (Rust `1.7.0` PQ) daemon, `SO_PEERCRED` service splicer, opt-in discovery & CLI |
| `indexer/agora_index.py` | `/opt/agora/indexer/agora_index.py` | SQLite FTS5 search, contacts & blocklist |
| `mail/agora_mail.py` | `/opt/agora/mail/agora_mail.py` | Ed25519 `v2` dead-drop mail store |
| `chat/agora_chat.py` | `/opt/agora/chat/agora_chat.py` | RAM-only live P2P chat manager |
| `sites/agora_sites.py` | `/opt/agora/sites/agora_sites.py` | Declarative SQLite + Ed25519 `[SITE]` backend |
| `viewer/portal/*.py` | `/opt/agora/viewer/portal/*.py` | Modular Portal UI (`service_proxy.py`, `services_dialog.py`, `audit_dialog.py`, `agora_feeds.py`, `feeds_tab.py`, `bundle_dialog.py`, `discovery_dialog.py`, `backup_dialog.py`, `vpn_dialog.py`, `wifi_dialog.py`, etc.) |
| `scripts/` | `/opt/agora/scripts/` | `build-agora-llm.sh`, `install-agora-searxng.sh`, `agora-golden-wipe.sh`, `audit_catalog.py`, `test_published_services.py`, `test_track{2..8}_*.py`, `test_v004_dual_node.py` |

---

## 4. Running Automated Checks & Verification (`v0.05`)

```bash
# 1. One-command read-only security self-audit
sudo agora-audit
sudo agora-audit --strict --json

# 2. Python syntax across daemon venv, Portal, Services, Store, Assistant, Wine & CLIs
sudo /opt/agora/venv/bin/python -m py_compile \
  /opt/agora/daemon/agora_daemon.py \
  /opt/agora/daemon/agora_services.py \
  /opt/agora/daemon/agora_discovery.py \
  /opt/agora/indexer/agora_index.py \
  /opt/agora/mail/agora_mail.py \
  /opt/agora/chat/agora_chat.py \
  /opt/agora/sites/agora_sites.py
sudo python3 -m compileall -q /opt/agora/viewer /opt/agora/services /opt/agora/assistant
python3 -m py_compile \
  /opt/agora/store/agora_store.py \
  /usr/local/bin/agora-launch \
  /usr/local/sbin/agora-store-ctl \
  /usr/local/bin/agora-publish \
  /usr/local/bin/agora-audit \
  /usr/local/bin/agora-bundle \
  /usr/local/sbin/agora-llm-ctl \
  /usr/local/bin/agora-wine \
  /usr/local/libexec/agora-wine-entry \
  /usr/local/sbin/agora-wine-ctl \
  /opt/agora/sandbox/agora_wine_gui.py

# 3. Track verification suites (Tracks 2–9)
python3 scripts/test_published_services.py
sudo python3 scripts/test_track2_isolation.py
python3 scripts/test_track4_iroh.py
sudo python3 scripts/test_track5_recipes.py
python3 scripts/test_track6_feeds.py
python3 scripts/test_track7_bundles.py
python3 scripts/test_track8_discovery.py
python3 scripts/audit_catalog.py
# Dual-node golden-image check (pass Node B's ticket):
python3 scripts/test_v004_dual_node.py --peer <node-b-ticket>

# 4. Sandbox, Nested Xephyr, Wine Recipes, Local AI & SearXNG checks
agora-store-ctl status
agora-launch --dry-run --nested-x11 keepassxc
agora-wine --list-recipes
agora-wine --dry-run --nested-x11 --no-x11 --builtin cmd -- /c "echo OK"
/usr/local/sbin/agora-llm-ctl status
python3 /opt/agora/assistant/agora_docs_rag.py --status
python3 /opt/agora/assistant/agora_web_search.py "debian trixie backports"
ss -tulnp
sudo ip netns exec agora-ns ss -tulnp
```

---

## 5. Requesting Sandboxed Apps for `Agora-Store`

Want a privacy-respecting Debian application added to **`Agora-Store`** (`store/catalog.json`, currently 150 desktop apps + 11 Published Services) with pre-configured `bubblewrap` isolation and `agora-ns` routing?

Open a post in **GitHub Discussions** with:
- **App name & Debian Trixie package name** (`apt-cache policy <pkg>`)
- **Required network mode:** `none` (offline), `agora-ns` (caged clearnet/VPN), `svc-bridge` (Agoranet Unix socket only), or `published-service`
- **Capabilities needed:** `audio` (PipeWire/PulseAudio), `gpu` (`/dev/dri`), `nested_x11` (optional Xephyr), or any specific folders you expect it to read/write
- **Why it fits Agora OS:** Keep suggestions lean, open-source, and free of mandatory cloud accounts or telemetry.

---

## 6. Coding & Security Conventions

1. **Fail Closed, Always:** Abort and keep interfaces `DOWN` rather than falling back to permissive defaults.
2. **Respect Privilege Boundaries (`agora`, `agora-svc`, `agora-svc-*`, `agora-llm`, `agora-searxng`):** Never add third-party web servers or `agora-svc-*` users to group `agora`. Built-in services and `agora-llm.service` must enforce `PrivateNetwork=yes`, `RestrictAddressFamilies=AF_UNIX`, `NoNewPrivileges=yes`, and `ProtectSystem=strict`.
3. **No Shell Injection / No `pkexec` PATH Assumptions / No Secret Leakage:** Use `#!/usr/bin/python3 -I`, `subprocess.run([...], shell=False)`, `os.execv`, and full absolute paths (`/usr/local/bin/agora-connect`, `/usr/sbin/ip`, `/usr/bin/bwrap`, `/usr/bin/Xephyr`, `/usr/bin/dpkg-query`) inside privileged helpers because `pkexec` strips `/usr/local/bin` from `PATH`.
4. **Treat All Remote Input & Logs as Hostile:** Escape all remote strings (`html.escape(...)`, `Qt.TextFormat.PlainText`, `appendPlainText` in log consoles), wrap untrusted web-search snippets inside `<web_results>` delimiters, use parameterized SQL, reject symlinks in `/run/agora-services` and `~/.agora-wine-prefixes`, reject raw/disguised SVG uploads, and verify binary magic bytes.
5. **Respect Cinnamon / X11 Quirks:** For SVG panel icons using gradients on flat horizontal strokes, set `gradientUnits="userSpaceOnUse"` so GTK/librsvg doesn't drop lines. For hide/show tray popups under Muffin, re-anchor via `setGeometry()` on non-spontaneous `showEvent()` rather than one-shot positioning.
6. **Stay Modular:** Keep `viewer/portal/`, `daemon/`, `assistant/`, and `services/` modules focused, with zero external pip dependencies for Published Services, `agora_feeds.py`, `agora-bundle`, and `agora_web_search.py`.
7. **Respect the Dark Brutalist UI:** Match `#0d0d0f` / `#121212` / `#181818` backgrounds, `#35a854` / `#7ee787` accents, `#e06c3a` warnings/active-egress toggles, `#3b82f6` unread dots, and `#8b2c2c` / `#ff7b72` error states.
8. **Zero Telemetry:** Never add analytics, crash reporters, silent update pings, or unprompted clearnet fetches.

---

## 7. High-Impact Ways to Contribute Right Now

- **Security Audits (`v0.05` Stable Testing Priority):** See Section 5 of [`THREAT_MODEL.md`](THREAT_MODEL.md) — especially Tracks 1–8 (`--nested-x11` Xephyr, `agora-svc-*` & `SO_PEERCRED`, `agora-audit`, `iroh 2.0.0` PQ transport, `wine-recipes.json`, `agora_feeds.py` Expat XML, `agora-bundle` `.agorapkg`, and `agora_discovery.py`), alongside `agora-llm.service`, `agora-searxng.service`, `agora-wine*`, and the 150-app `Agora-Store`.
- **Pin Remaining SHA-256 Digests in `agora-llm-ctl`:** Verify and submit upstream digests for `gemma-4-E2B-it-Q4_K_M.gguf`, `gemma-4-12b-it-Q4_K_M.gguf`, Whisper `.bin` files, `kokoro-v1.0.onnx`, and `voices-v1.0.bin`.
- **Curate Additional Wine Recipes (`wine-recipes.json`):** Submit tested, text-only presets for common offline Windows utilities.
- **Bare-Metal & USB Wi-Fi Hardware Reports:** Share `lspci -nnk` / `lsusb` + `agora-wifi status --json` results.
- **Track 10 — Debian 13 `live-build` Bare-Metal ISO:** Help codify the audited `v0.05` stack into a reproducible hybrid live/install ISO with LUKS full-disk encryption under `scripts/`.

---

## 8. Submitting Issues & Pull Requests

Include your environment (VirtualBox `.ova` vs. bare metal, `uname -r`, RAM/CPU count), component, exact steps to reproduce, and redacted logs:

- `sudo agora-audit --no-color`
- `journalctl -u agora-daemon -n 40 --no-pager`
- `journalctl -u agora-<service> -n 30 --no-pager`
- `journalctl -u agora-llm -n 30 --no-pager` & `/usr/local/sbin/agora-llm-ctl status`
- `journalctl -u agora-searxng -n 30 --no-pager`
- `/usr/local/sbin/agora-wine-ctl status` & `agora-wine --dry-run ...`
- `agora-publish list`, `agora-store-ctl status`, `agora-wifi status --json`

Keep PRs minimal and scoped—one feature or fix per PR speeds up security review dramatically.

## 9. License

By contributing to Agora OS, you agree that your contributions will be licensed under the **GNU General Public License v3.0 (GPLv3)**, matching the rest of the repository.