# Contributing to Agora OS

Thank you for checking out **Agora OS**! Whether you are a security researcher trying to escape `agora-ns` or `bubblewrap` (across `Agora-Store` or `agora-wine`), a pentester auditing the `agora-svc` Service Publisher boundary, the 10 custom zero-TCP Published Services, `agora-onion`, `agora-llm.service`, `agora-searxng.service`, or `agora-wine-ctl`, a tester running a dual-VM `.ova` cluster, a Python/Qt developer, a Linux packaging tinkerer, or a creator building air-gapped web services and `[SITE]` apps—you are very welcome here.

> **Project Stage Notice:** Agora OS **`v0.04-prebeta`** is **available now for testing** as an independent open-source project with **rapid daily updates**. There are no corporate sponsors or SLA guarantees—we build carefully, document honestly, ship clean code, and welcome sharp technical feedback and pull requests. Check back regularly for the latest `.ova` builds and codebase updates.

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

## 3. Repository Layout & Runtime Paths (`v0.04`)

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
| `sandbox/agora-wifi.py` | `/usr/local/sbin/agora-wifi` | Privileged (`python3 -I`) caged Wi-Fi helper |
| `sandbox/agora-wifi-cli` | `/usr/local/bin/agora-wifi` | User-facing `sudo` wrapper for `agora-wifi` |
| `sandbox/agora-vpn` | `/usr/local/sbin/agora-vpn` | Privileged caged BYO WireGuard VPN helper (`agora-ns`) |
| `sandbox/dhcpcd.exit-hook` | `/etc/dhcpcd.exit-hook` | Isolated DNS updater & active-VPN DNS-leak guard |
| `sandbox/agora-publish` | `/usr/local/bin/agora-publish` | CLI to register, toggle, list, and HTTP-probe published Unix-socket services |
| `sandbox/agora-onion` / `.service` / `.sudoers` | `/usr/local/sbin/agora-onion`, `/etc/systemd/system/agora-onion.service`, `/etc/sudoers.d/agora-onion` | Tor v3 `.onion` mirroring for `/run/agora-services/*.sock` |
| `sandbox/agora-backup` / `org.agora.backup.policy` | `/usr/local/sbin/agora-backup`, `/usr/share/polkit-1/actions/org.agora.backup.policy` | Polkit-gated encrypted node identity backup & restore |
| `sandbox/agora-services.conf` | `/etc/tmpfiles.d/agora-services.conf` | Creates `/run/agora-services` (`3770 root:agora-svc`) on boot |
| `sandbox/20-services.conf` | `/etc/systemd/system/agora-daemon.service.d/20-services.conf` | Adds `agora-svc` supplementary group & `ReadWritePaths` to `agora-daemon` |
| `sandbox/key-guard.conf` | `/etc/systemd/system/agora-daemon.service.d/key-guard.conf` | Pre-start guard clearing 0-byte `secret.key` files before daemon boot |
| `sandbox/agora-launch` | `/usr/local/bin/agora-launch` | Zero-shell `bubblewrap` launcher for catalog apps (`--dry-run` supported) |
| `sandbox/agora-store` | `/usr/local/bin/agora-store` | Wrapper launching `/opt/agora/store/agora_store.py` |
| `sandbox/agora-store-ctl` | `/usr/local/sbin/agora-store-ctl` | Polkit-gated allowlist APT & Published Service helper |
| `sandbox/org.agora.store.policy` | `/usr/share/polkit-1/actions/org.agora.store.policy` | Polkit `auth_admin_keep` policy for `agora-store-ctl` |
| `sandbox/agora-store.desktop` | `/usr/local/share/applications/agora-store.desktop` | Cinnamon menu & panel launcher for Agora-Store |
| `sandbox/agora-llm-run` | `/usr/local/libexec/agora-llm-run` | Backend selector (`cpu`/`vulkan`/`cuda`) launching `llama-server` on Unix socket |
| `sandbox/agora-llm.service` | `/etc/systemd/system/agora-llm.service` | Hardened `PrivateNetwork=yes` unit serving `/run/agora-llm/llm.sock` |
| `sandbox/agora-llm-ctl` | `/usr/local/sbin/agora-llm-ctl` | Polkit-gated (`python3 -I`) LLM, Whisper, Piper, Kokoro, BYO & GPU controller |
| `sandbox/agora-llm-setup-gpu` | `/usr/local/sbin/agora-llm-setup-gpu` | Optional bare-metal `vulkan`/`cuda` backend builder & drop-in installer |
| `sandbox/org.agora.llm.policy` | `/usr/share/polkit-1/actions/org.agora.llm.policy` | Polkit `auth_admin_keep` policy for `agora-llm-ctl` |
| `sandbox/agora-searxng.service` | `/etc/systemd/system/agora-searxng.service` | Hardened single-user SearXNG (`gunicorn`) inside `agora-ns`, Unix socket only |
| `sandbox/agora-wine` | `/usr/local/bin/agora-wine` | Zero-shell offline `bubblewrap` launcher for Windows `.exe`/`.msi` binaries |
| `sandbox/agora-wine-entry` | `/usr/local/libexec/agora-wine-entry` | In-sandbox (`python3 -I`) prefix init, `Z:` stripper, `D:\`/`E:\` mapper & signal handler |
| `sandbox/agora-wine-ctl` | `/usr/local/sbin/agora-wine-ctl` | Polkit-gated 3-tier Wine runtime manager (`install-64`/`install-32-only`/`install-both`/`remove`) |
| `sandbox/agora-wine-gui` | `/usr/local/bin/agora-wine-gui` | Wrapper launching `/opt/agora/sandbox/agora_wine_gui.py` |
| `sandbox/agora_wine_gui.py` | `/opt/agora/sandbox/agora_wine_gui.py` | Wide two-column (`1120×620`) dark-mode PyQt6 Wine launcher GUI (no scroll) |
| `sandbox/agora-wine.svg` | `/opt/agora/sandbox/agora-wine.svg` | Custom icon for Agora Wine Sandbox |
| `sandbox/agora-wine.desktop` | `/usr/local/share/applications/agora-wine.desktop` | Nemo/Cinnamon menu & `.exe`/`.msi` right-click launcher (no auto-exec) |
| `sandbox/org.agora.wine.policy` | `/usr/share/polkit-1/actions/org.agora.wine.policy` | Polkit `auth_admin_keep` policy for `agora-wine-ctl` |
| `assistant/agora_tray.py` | `/opt/agora/assistant/agora_tray.py` | PyQt6 tray UI (bottom-right anchor, streaming TTS, single-shot amber `Web` toggle) |
| `assistant/agora_docs_rag.py` | `/opt/agora/assistant/agora_docs_rag.py` | Schema v2 SQLite FTS5 RAG indexer over `/opt/agora/docs/` |
| `assistant/kokoro_worker.py` | `/opt/agora/assistant/kokoro_worker.py` | Warm CPU Kokoro-82M `onnxruntime` worker (auto-unloads after 60s idle) |
| `assistant/agora_web_search.py` | `/opt/agora/assistant/agora_web_search.py` | Zero-dependency stdlib JSON client for `/run/agora-searxng/searxng.sock` |
| `assistant/agora-assistant` | `/usr/local/bin/agora-assistant` | Wrapper launching `agora_tray.py` (`--minimized` / `--tray-or-toggle`) |
| `assistant/agora-assistant.svg` | `/opt/agora/assistant/agora-assistant.svg` | Matching dark/green icon for tray & Cinnamon menu |
| `assistant/agora-assistant.desktop` | `/usr/local/share/applications/agora-assistant.desktop` | Cinnamon menu launcher (`--tray-or-toggle`) |
| `assistant/agora-assistant-autostart.desktop` | `/etc/xdg/autostart/agora-assistant.desktop` | Login autostart entry (`--minimized`, `X-GNOME-Autostart-Delay=5`) |
| `docs/*.md` | `/opt/agora/docs/*.md` | `README.md`, `CONTRIBUTING.md`, `THREAT_MODEL.md`, `ASSISTANT_GUIDE.md` indexed for local RAG |
| `services/agora_*.py` (10 services) | `/opt/agora/services/agora_*.py` | Zero-JS, stdlib-only Published Services (`paste`, `drop`, `board`, `card`, `blog`, `gallery`, `wiki`, `poll`, `git`, `bookmarks`) |
| `sandbox/agora-*.service` (10 units) | `/etc/systemd/system/agora-*.service` | Hardened (`PrivateNetwork=yes`, `ProtectSystem=strict`) systemd units for custom services |
| `store/catalog.json` | `/opt/agora/store/catalog.json` | Root-owned (`0644`) allowlist of **150 desktop apps + 11 Published Services** |
| `store/agora_store.py` | `/opt/agora/store/agora_store.py` | Standalone PyQt6 Agora-Store desktop UI |
| `store/agora-store.svg` | `/opt/agora/store/agora-store.svg` | Custom dark/green Agora-Store panel & menu icon |
| `daemon/agora_daemon.py` | `/opt/agora/daemon/agora_daemon.py` | Dual-ALPN (`agora/1` + `agora/svc/1`) `iroh` QUIC daemon & Unix bridges |
| `daemon/agora_services.py` | `/opt/agora/daemon/agora_services.py` | Service Publisher registry, socket validator, QUIC byte splicer & `svc-bridge.sock` |
| `daemon/agora_ctl.py` | `/opt/agora/daemon/agora_ctl.py` | Local CLI client for `/run/agora/daemon.sock` |
| `indexer/agora_index.py` | `/opt/agora/indexer/agora_index.py` | SQLite FTS5 search, contacts & blocklist |
| `mail/agora_mail.py` | `/opt/agora/mail/agora_mail.py` | Ed25519 `v2` dead-drop mail store |
| `chat/agora_chat.py` | `/opt/agora/chat/agora_chat.py` | RAM-only live P2P chat manager |
| `sites/agora_sites.py` | `/opt/agora/sites/agora_sites.py` | Declarative SQLite + Ed25519 `[SITE]` backend |
| `viewer/portal/*.py` | `/opt/agora/viewer/portal/*.py` | Modular PyQt6 + QtWebEngine Portal UI (`service_proxy.py`, `services_dialog.py`, `backup_dialog.py`, `vpn_dialog.py`, `wifi_dialog.py`, etc.) |
| `scripts/build-agora-llm.sh` | *(build helper)* | Builds `llama.cpp`, `whisper.cpp` & Piper venv (includes `pipewire-audio wireplumber`) |
| `scripts/install-agora-searxng.sh` | `/usr/local/sbin/install-agora-searxng.sh` | Builds local single-user SearXNG venv & `/etc/searxng/settings.yml` |
| `scripts/agora-golden-wipe.sh` | `/opt/agora/scripts/agora-golden-wipe.sh` | Wipes keys, VPN/Wi-Fi creds, DBs, all 11 services' data, `.onion` keys, LLM weights/caches, Store apps/sandboxes, Wine packages/prefixes/unused `i386`, & zeroes free space |
| `scripts/test_published_services.py` | *(verification harness)* | 28-test end-to-end Published Services & `.onion` verification suite |

---

## 4. Running Automated Checks & Verification

```bash
# Python syntax (daemon venv + host Portal + Services + Store + AI Assistant + SearXNG + Wine + CLIs)
sudo /opt/agora/venv/bin/python -m py_compile \
  /opt/agora/daemon/agora_daemon.py \
  /opt/agora/daemon/agora_services.py \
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
  /usr/local/sbin/agora-llm-ctl \
  /usr/local/bin/agora-wine \
  /usr/local/libexec/agora-wine-entry \
  /usr/local/sbin/agora-wine-ctl \
  /opt/agora/sandbox/agora_wine_gui.py

# Shell syntax
bash -n \
  /usr/local/sbin/agora-setup-cage.sh \
  /opt/agora/sandbox/agora-sweep-nics.sh \
  /usr/local/bin/agora-connect \
  /usr/local/libexec/agora-tor-session \
  /usr/local/sbin/agora-llm-setup-gpu \
  /usr/local/sbin/install-agora-searxng.sh \
  /opt/agora/scripts/agora-golden-wipe.sh

# Agora-Store status & dry-run verification
agora-store-ctl status
agora-launch --dry-run keepassxc
agora-launch --dry-run qbittorrent
agora-launch --dry-run agora-paste

# Local AI, Docs RAG & SearXNG checks (zero TCP ports, zero sudo)
/usr/local/sbin/agora-llm-ctl status
/usr/local/sbin/agora-llm-ctl recommend
python3 /opt/agora/assistant/agora_docs_rag.py --status
python3 /opt/agora/assistant/agora_docs_rag.py --search "agora-wine"
python3 /opt/agora/assistant/agora_docs_rag.py --search "agora-drop multipart quota"
python3 /opt/agora/assistant/agora_web_search.py "debian trixie backports"
curl -sf --unix-socket /run/agora-llm/llm.sock http://localhost/health || true
curl -sf --unix-socket /run/agora-searxng/searxng.sock \
  'http://localhost/search?q=debian+trixie+backports&format=json' | head -c 200; echo

# Isolated Native Wine checks (safe without modifying prefixes)
/usr/local/sbin/agora-wine-ctl status
agora-wine --dry-run --no-x11 --builtin cmd -- /c "echo OK"
agora-wine --no-x11 --builtin cmd -- /c "echo DONE"

# Published Services end-to-end suite (28/28)
python3 scripts/test_published_services.py

# Daemon/service exposure scores, socket boundaries & zero stray TCP ports
systemd-analyze security agora-daemon.service | tail -n 3
systemd-analyze security agora-searxng.service | tail -n 3
systemctl is-active agora-root-lockdown agora-cage agora-daemon agora-searxng
ss -tulnp
sudo ip netns exec agora-ns ss -tulnp
```

---

## 5. Requesting Sandboxed Apps for `Agora-Store`

Want a privacy-respecting Debian application added to **`Agora-Store`** (`store/catalog.json`, currently 150 desktop apps + 11 Published Services) with pre-configured `bubblewrap` isolation and `agora-ns` routing?

Open a post in **GitHub Discussions** with:
- **App name & Debian Trixie package name** (`apt-cache policy <pkg>`)
- **Required network mode:** `none` (offline), `agora-ns` (caged clearnet/VPN), `svc-bridge` (Agoranet Unix socket only), or `published-service`
- **Capabilities needed:** `audio` (PipeWire/PulseAudio), `gpu` (`/dev/dri`), or any specific folders you expect it to read/write
- **Why it fits Agora OS:** Keep suggestions lean, open-source, and free of mandatory cloud accounts or telemetry.

*(Developers can also submit a PR directly adding a tested entry to `store/catalog.json` or verifying `.desktop` filenames and binary paths across the 150-app catalog!)*

---

## 6. Coding & Security Conventions

1. **Fail Closed, Always:** Abort and keep interfaces `DOWN` rather than falling back to permissive defaults.
2. **Respect Privilege Boundaries (`agora`, `agora-svc`, `agora-llm`, `agora-searxng`):** Never add hosted third-party web servers to group `agora`. Built-in services and `agora-llm.service` must enforce `PrivateNetwork=yes`, `NoNewPrivileges=yes`, and `ProtectSystem=strict`.
3. **No Shell Injection / No `pkexec` PATH Assumptions / No Secret Leakage:** Use `subprocess.run([...], shell=False)` and `os.execv` exclusively. Privileged Python helpers must use `#!/usr/bin/python3 -I` and reference **full binary paths** (`/usr/local/bin/agora-connect`, `/usr/sbin/ip`, `/usr/bin/bwrap`, `/usr/bin/dpkg-query`) because `pkexec` strips `/usr/local/bin` from `PATH`.
4. **Treat All Remote Input & Logs as Hostile:** Escape all remote strings (`html.escape(...)`, `Qt.TextFormat.PlainText`, `appendPlainText` in log consoles), wrap untrusted web-search snippets inside `<web_results>` delimiters, use parameterized SQL, reject symlinks in `/run/agora-services` and `~/.agora-wine-prefixes`, and reject raw SVG uploads.
5. **Respect Cinnamon / X11 Quirks:** For SVG panel icons using gradients on flat horizontal strokes, set `gradientUnits="userSpaceOnUse"` so GTK/librsvg doesn't drop lines. For hide/show tray popups under Muffin, re-anchor via `setGeometry()` on non-spontaneous `showEvent()` rather than one-shot positioning.
6. **Stay Modular:** Keep `viewer/portal/`, `daemon/`, `assistant/`, and `services/` modules focused, with zero external pip dependencies for Published Services and `agora_web_search.py`.
7. **Respect the Dark Brutalist UI:** Match `#0d0d0f` / `#121212` / `#181818` backgrounds, `#35a854` / `#7ee787` accents, `#e06c3a` warnings/active-egress toggles, `#3b82f6` unread dots, and `#8b2c2c` / `#ff7b72` error states.
8. **Zero Telemetry:** Never add analytics, crash reporters, silent update pings, or unprompted clearnet fetches.

---

## 7. High-Impact Ways to Contribute Right Now

- **Security Audits (`v0.04` Priority):** See Section 5 of [`THREAT_MODEL.md`](THREAT_MODEL.md) — especially:
  - **Local AI Assistant & SearXNG:** `agora-llm-ctl` (SHA-256 pinning for remaining models/voices & `pkexec` arg handling), `agora-llm-setup-gpu`, `agora-searxng.service` (`InaccessiblePaths`, `settings.yml` rotation in `agora-golden-wipe.sh`), `agora_web_search.py` (JSON cap, scheme filter & prompt-injection framing), and `agora_docs_rag.py`.
  - **Isolated Native Wine Runner:** `agora-wine`, `agora-wine-entry` (`Z:` removal persistence, symlink/TOCTOU races on `--prefix`/`--dir-ro`/`--share-out`/`XAUTHORITY`), `agora-wine-ctl` (allowlists, `i386` toggling), and `agora_wine_gui.py` (plain-text log safety, `QProcess` argv handling).
  - **10 Custom Published Services, 150-App `Agora-Store` & Core Stack:** `agora_drop.py`, `agora_git.py`, `agora_blog.py` / `agora_wiki.py`, `agora_bookmarks.py`, `agora-store-ctl`, `agora-launch`, `agora-connect store-bwrap`, `agora-onion`, `agora-backup`, `agora_services.py`, `service_proxy.py`, `agora-tor-session`, `agora-vpn`, and `agora-wifi`.
- **Pin Remaining SHA-256 Digests in `agora-llm-ctl`:** Verify and submit upstream digests for `gemma-4-E2B-it-Q4_K_M.gguf`, `gemma-4-12b-it-Q4_K_M.gguf`, Whisper `.bin` files, `kokoro-v1.0.onnx`, and `voices-v1.0.bin`.
- **Optional `Xephyr` (`--nested-x11`) Support:** Help wire the pre-installed `xserver-xephyr` binary into `agora-wine` and `agora-launch` to isolate X11 GUI apps from `:0`.
- **Verify `.desktop` & Binary Paths in `store/catalog.json`:** Test-install apps from the 150-app catalog on Debian Trixie and report any upstream `.desktop` filename or `exec` path mismatches.
- **Self-Contained Service Templates:** Package clean, CDN-free, zero-JS dark-mode web apps targeting `/run/agora-services/<slug>.sock`.
- **Bare-Metal & USB Wi-Fi Hardware Reports:** Share `lspci -nnk` / `lsusb` + `agora-wifi status --json` results.
- **Debian 13 `live-build` Bare-Metal ISO:** Help codify the full stack into a reproducible hybrid live/install ISO under `scripts/`.

---

## 8. Submitting Issues & Pull Requests

Include your environment (VirtualBox `.ova` vs. bare metal, `uname -r`, RAM/CPU count), component, exact steps to reproduce, and redacted logs:

- `journalctl -u agora-daemon -n 40 --no-pager`
- `journalctl -u agora-<service> -n 30 --no-pager`
- `journalctl -u agora-llm -n 30 --no-pager` & `/usr/local/sbin/agora-llm-ctl status`
- `journalctl -u agora-searxng -n 30 --no-pager`
- `journalctl -t agora-tor -n 20 --no-pager`
- `/usr/local/sbin/agora-wine-ctl status` & `agora-wine --dry-run ...`
- `agora-publish list`, `agora-store-ctl status`, `agora-wifi status --json`

Keep PRs minimal and scoped—one feature or fix per PR speeds up security review dramatically.

## 9. License

By contributing to Agora OS, you agree that your contributions will be licensed under the **GNU General Public License v3.0 (GPLv3)**, matching the rest of the repository.
