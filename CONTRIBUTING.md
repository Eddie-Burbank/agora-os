# Contributing to Agora OS

Thank you for checking out **Agora OS**! Whether you are a security researcher trying to escape `agora-ns`, a pentester auditing the `agora-svc` Service Publisher boundary or `agora-tor-session`, a tester running a dual-VM `.ova` cluster, a Python/Qt developer, a Linux packaging tinkerer, or a creator building air-gapped web services and `[SITE]` apps—you are very welcome here.

> **Project Stage Notice:** Agora OS **`v0.03-prebeta`** is **available now for testing** as an independent open-source project. There are no corporate sponsors or SLA guarantees—we build carefully, document honestly, ship clean code, and welcome sharp technical feedback and pull requests.

---

## 1. Quick Start: `.ova` Testbed (Single-VM or Dual-VM)

You can inspect Agora OS on a single VM (first boot includes a pre-loaded `~/Agora/index.html` with community test node tickets), or import two copies of the clean golden **`.ova`** into VirtualBox for full cross-node development and adversarial auditing:

1. **Verify integrity:**
   ```bash
   sha256sum -c SHA256SUMS
   ```
2. **Import Node A & Node B:**
   - VirtualBox → *File → Import Appliance...* → select the `v0.03-prebeta` `.ova`.
   - Name the first **`agora-node-a`**, the second **`agora-node-b`**.
   - **Important:** On *both* imports, set **MAC Address Policy → Generate new MAC addresses for all network adapters** so DHCP assigns distinct IPs inside `agora-ns`.
3. **Log in:** Default credentials are **`agora` / `agora`** (root password is also **`agora`** for VM testing).
4. **Confirm distinct identities:** Each VM auto-generates its own Ed25519 keypair, SQLite databases, and clean service registry on first boot. Compare the 8-character short IDs shown in each node's **Welcome** dialog (`agora@xxxxxxxx`).

---

## 2. Working Online Safely with `agora-connect`

Because Agora OS enforces a strict loopback-only firewall in the root desktop namespace (`inet agora_root_cage`), regular desktop apps and terminal commands **cannot** reach the clearnet directly. **`agora-connect`** is the process-scoped gateway that steps into `agora-ns` only for the exact command you run:

- **VSCodium (Extensions & Updates for Contributors):**
  VSCodium is pre-installed offline-first so it stays silent during normal coding. Whenever you want to install extensions (Python, GitLens, Rust, etc.) or pull updates, launch it via:
  ```bash
  agora-connect codium
  ```
  Close it when finished and launch VSCodium normally from the menu to return to an offline editing environment.
- **Git, Packages & Network Testing:**
  ```bash
  agora-connect git clone [https://github.com/](https://github.com/)<org>/<repo>.git
  agora-connect git pull
  sudo agora-connect apt update && sudo agora-connect apt install <package>
  agora-connect curl -I [https://example.org](https://example.org)
  ```
- **Sandboxed Clearnet & Caged Tor Browsers:**
  ```bash
  agora-connect firefox-esr              # Persistent Firejail profile (~/.agora-firefox)
  agora-connect firefox-esr --ephemeral  # Burn-after-reading disposable tmpfs session
  agora-connect tor                      # GPG-verified caged Tor Browser + auto-scrub on exit
  ```
- **Remember:** The instant the command launched via `agora-connect` exits, its external network access ends—the rest of your desktop remains isolated the entire time.

---

## 3. Repository Layout & Runtime Paths (`v0.03`)

When developing inside an Agora OS VM, source files in your repo (or `/media/sf_shared/`) deploy to `/opt/agora/` and system paths:

| Source Path | Installed Runtime Path | Purpose |
| :--- | :--- | :--- |
| `sandbox/agora-setup-cage.sh` | `/usr/local/sbin/agora-setup-cage.sh` | Creates `agora-ns`, isolated `resolv.conf`, firewall, and primary NIC |
| `sandbox/agora-ns.nft` | `/usr/local/sbin/agora-ns.nft` | Namespace `nftables` ingress firewall & VPN kill-switch hooks |
| `sandbox/agora-connect` | `/usr/local/bin/agora-connect` | Process-scoped gateway into `agora-ns` (+ Firejail Firefox & Tor dispatch) |
| `sandbox/agora-tor-session` | `/usr/local/libexec/agora-tor-session` | GPG-verified on-demand Tor Browser fetcher, foreground launcher & exit scrubber |
| `sandbox/tor-browser-developers.gpg` | `/usr/share/keyrings/tor-browser-developers.gpg` | Pinned Tor Browser Developers signing keyring |
| `sandbox/agora-tor.desktop` / `.svg` | `/usr/share/applications/agora-tor.desktop` | Cinnamon menu launcher & icon for Tor Browser (Caged) |
| `sandbox/agora-sweep-nics.sh` | `/opt/agora/sandbox/agora-sweep-nics.sh` | Boot & `udev` hotplug NIC / Wi-Fi `wiphy` radio sweeper |
| `sandbox/agora-wifi.py` | `/usr/local/sbin/agora-wifi` | Privileged (`python3 -I`) caged Wi-Fi helper |
| `sandbox/agora-wifi-cli` | `/usr/local/bin/agora-wifi` | User-facing `sudo` wrapper for `agora-wifi` |
| `sandbox/agora-vpn` | `/usr/local/sbin/agora-vpn` | Privileged caged BYO WireGuard VPN helper (`agora-ns`) |
| `sandbox/dhcpcd.exit-hook` | `/etc/dhcpcd.exit-hook` | Isolated DNS updater & active-VPN DNS-leak guard |
| `sandbox/agora-publish` | `/usr/local/bin/agora-publish` | CLI to register, toggle, list, and HTTP-probe published Unix-socket services |
| `sandbox/agora-services.conf` | `/etc/tmpfiles.d/agora-services.conf` | Creates `/run/agora-services` (`3770 root:agora-svc`) on boot |
| `sandbox/20-services.conf` | `/etc/systemd/system/agora-daemon.service.d/20-services.conf` | Adds `agora-svc` supplementary group & `ReadWritePaths` to `agora-daemon` |
| `sandbox/agora-golden-wipe.sh` | *(run before image export)* | Wipes keys, VPN/Wi-Fi creds, DBs, services, Tor bundle & zeroes free space |
| `daemon/agora_daemon.py` | `/opt/agora/daemon/agora_daemon.py` | Dual-ALPN (`agora/1` + `agora/svc/1`) `iroh` QUIC daemon & Unix bridges |
| `daemon/agora_services.py` | `/opt/agora/daemon/agora_services.py` | Service Publisher registry, socket validator, QUIC byte splicer & `svc-bridge.sock` |
| `daemon/agora_ctl.py` | `/opt/agora/daemon/agora_ctl.py` | Local CLI client for `/run/agora/daemon.sock` |
| `indexer/agora_index.py` | `/opt/agora/indexer/agora_index.py` | SQLite FTS5 search, contacts & blocklist |
| `mail/agora_mail.py` | `/opt/agora/mail/agora_mail.py` | Ed25519 `v2` dead-drop mail store |
| `chat/agora_chat.py` | `/opt/agora/chat/agora_chat.py` | RAM-only live P2P chat manager |
| `sites/agora_sites.py` | `/opt/agora/sites/agora_sites.py` | Declarative SQLite + Ed25519 `[SITE]` backend |
| `viewer/portal/*.py` | `/opt/agora/viewer/portal/*.py` | Modular PyQt6 + QtWebEngine Portal UI (including `service_proxy.py`, `vpn_dialog.py`, `wifi_dialog.py`) |

### Reloading Changes Quickly
- **Backend (`daemon/`, `indexer/`, `mail/`, `chat/`, `sites/`):**
  ```bash
  sudo /opt/agora/venv/bin/python -m py_compile \
    /opt/agora/daemon/agora_services.py \
    /opt/agora/daemon/agora_daemon.py \
    /opt/agora/sites/agora_sites.py
  sudo systemctl daemon-reload
  sudo systemctl restart agora-daemon
  sudo journalctl -u agora-daemon -n 25 --no-pager
  ```
- **Portal UI (`viewer/`):**
  ```bash
  sudo python3 -m compileall -q /opt/agora/viewer
  /opt/agora/viewer/agora_portal.py --quit 2>/dev/null || true
  sleep 1
  nohup /opt/agora/viewer/agora_portal.py >/tmp/agora-portal.log 2>&1 &
  ```

---

## 4. Running Automated Checks & Verification

Before opening a pull request or cutting a build, verify your changes cleanly:

### 4.1 Syntax, Permissions & Hardening Checks
```bash
# Python syntax (daemon venv + host Portal + CLI)
sudo /opt/agora/venv/bin/python -m py_compile \
  /opt/agora/daemon/agora_daemon.py \
  /opt/agora/daemon/agora_services.py \
  /opt/agora/indexer/agora_index.py \
  /opt/agora/mail/agora_mail.py \
  /opt/agora/chat/agora_chat.py \
  /opt/agora/sites/agora_sites.py
sudo python3 -m compileall -q /opt/agora/viewer
python3 -m py_compile /usr/local/bin/agora-publish

# Shell syntax
bash -n \
  /usr/local/sbin/agora-setup-cage.sh \
  /opt/agora/sandbox/agora-sweep-nics.sh \
  /usr/local/bin/agora-connect \
  /usr/local/libexec/agora-tor-session

# Daemon exposure, socket boundaries & zero stray TCP ports
systemd-analyze security agora-daemon.service | tail -n 3
systemctl is-active agora-root-lockdown agora-cage agora-daemon
ls -ld /run/agora-services /var/lib/agora/services
ls -la /run/agora/
ss -tulnp
sudo ip netns exec agora-ns ss -tulnp
```

### 4.2 Feature Verification Suites
- **Service Publisher (`agora/svc/1`):** Verify `agora-publish list` reports live socket state, `agora-publish probe <slug> --ticket local` and `--ticket self` return `HTTP/1.1 200 OK`, remote `iroh` QUIC tunneling succeeds across two distinct endpoints, and `agora://services/local` + `agora://service/<host>/<slug>` render natively on isolated `127.0.0.1:<port>` origins in Agora Portal.
- **Caged Tor Browser (`agora-connect tor`):** Verify fresh GPG verification against `/usr/share/keyrings/tor-browser-developers.gpg` (no `gpgv` dependency), caged browsing inside `agora-ns`, and `journalctl -t agora-tor` confirming post-exit sanitization.
- **Site Data Engine:** Verified end-to-end against `/run/agora/daemon.sock` (thread creation, reply counting, atomic Webstore stock decrement, oversell rejection, `orders@` mailbox notification).
- **Portal Moderation Overview (`14/14`):** Headless offscreen Qt test exercising `SitesModTab`, badge/tray sync, image sanitization, pin/lock, flagging to `moderation@`, hide/restore, policy DB overrides, site lockdown, audit log, `BlockAuthorDialog`, cascade delete, and remote pre-moderation.
- **Bare-Metal Wi-Fi (`7/7`):** Checks binaries, sudoers wrapper, hex SSID & PBKDF2 generation, directive-injection rejection, random MAC generation, `iw` scan parser, offscreen `WifiDialog`, and live `mac80211_hwsim` radio sweep into `agora-ns`.

### 4.3 Manual Cross-Node Smoke Checklist (Node A ↔ Node B)
- [ ] **Root namespace isolation:** `ping -c 1 1.1.1.1` **fails** in root; `agora-connect ping -c 1 1.1.1.1` works inside `agora-ns`.
- [ ] **Zero stray TCP ports:** `sudo ip netns exec agora-ns ss -tulnp` shows **zero** listening TCP sockets (only `iroh` QUIC UDP + `dhcpcd`).
- [ ] **Service Publisher isolation:** Host an `nginx-light` app as `www-data` (group `agora-svc` ONLY) bound to `/run/agora-services/demo.sock`; verify `www-data` cannot read `/var/lib/agora/node/secret.key` or `/run/agora/daemon.sock`, while Node B opens `agora://services/<node-a>` and `agora://service/<node-a>/demo` cleanly inside Agora Portal.
- [ ] **Caged Tor Browser:** Launch via menu or `agora-connect tor`, verify GPG signature pass, browse, close, and confirm `journalctl -t agora-tor` logs profile sanitization.
- [ ] **BYO WireGuard VPN:** Connect via **Node → VPN...**, confirm DNS stays locked to VPN resolvers across DHCP renewals, and confirm kill-switch behavior on disconnect/drop.
- [ ] **USB Wi-Fi Hotplug:** Attach a USB Wi-Fi adapter and verify `udev` sweeps `phy80211` into `agora-ns` cleanly.
- [ ] **Core Agoranet Flows:** Petname resolution (`agora://visit/<alias>/...`), PDF/media streaming, Live Chat + Kick/DND/blocklist, Forums & Stores with EXIF-stripped photos, `orders@`/`moderation@` badges, and **Moderation** tab lockdown/restore.

---

## 5. Coding & Security Conventions

Because Agora OS pairs strict kernel isolation with everyday usability, follow these rules in all contributions:

1. **Fail Closed, Always:** If a firewall rule, GPG signature, namespace check, socket validation, or helper call fails, abort and keep interfaces `DOWN` rather than falling back to permissive defaults.
2. **Respect Privilege Boundaries (`agora` vs. `agora-svc`):** Never add hosted web servers (`www-data`, Node, etc.) to group `agora`. Hosted apps belong strictly in `agora-svc` with zero access to `/var/lib/agora/*` or `/run/agora/daemon.sock`.
3. **No Shell Injection / No Secret Leakage:** Use `subprocess.run([...], shell=False)` exclusively. Never pass passwords, PSKs, or tokens on the command line—use `stdin` or Unix sockets. Privileged Python helpers must use `#!/usr/bin/python3 -I`.
4. **Treat All Remote Input as Hostile:** Escape all remote strings in HTML/Qt views (`html.escape(...)`, `agora.escapeHtml(...)`, `Qt.TextFormat.PlainText`). Never construct SQL queries with string interpolation. Reject symlinks in `/run/agora-services` and reject raw SVG uploads.
5. **Stay Modular:** Keep `viewer/portal/` and `daemon/` modules focused, avoid circular imports, and keep `iroh` imports optional in shared modules (`agora_services.py`) so host-side CLIs and Portal code can import helpers cleanly without the daemon venv.
6. **Respect the Dark Brutalist UI:** Match the existing dark/green palette (`#0d0d0f` / `#121212` / `#181818` backgrounds, `#35a854` / `#7ee787` accents, `#e06c3a` moderation warnings, `#3b82f6` unread dots, `#8b2c2c` / `#ff7b72` destructive & error states).
7. **Zero Telemetry:** Never add analytics, crash reporters, silent update pings, or clearnet fetches anywhere in Agora OS.

---

## 6. High-Impact Ways to Contribute Right Now

- **Security Audits (`v0.03` Priority):** See Section 5 of [`THREAT_MODEL.md`](THREAT_MODEL.md) — especially auditing `agora_services.py`, `service_proxy.py`, `agora-tor-session`, `agora-vpn`, `agora-wifi`, and `media_bridge.py`.
- **Self-Contained Service Templates:** Package clean, CDN-free dark-mode web apps (static blogs, lightweight forums, peer marketplaces, git viewers, local tools) with sample Nginx / systemd socket configs targeting `/run/agora-services/<slug>.sock`.
- **Bare-Metal & USB Wi-Fi Hardware Reports:** Test the `trixie-backports` kernel and live USB Wi-Fi hotplugging on real laptops/adapters and share `lspci -nnk` / `lsusb` + `agora-wifi status --json` results.
- **Debian 13 `live-build` Bare-Metal ISO:** Help codify the full `v0.03` stack into a reproducible hybrid live/install ISO under `scripts/`.
- **Portal GUI for Service Publisher & `.onion` Mirroring:** Build a Portal management tab for local published services and optional Tor v3 `.onion` dual-publishing over `/run/agora-services/*.sock`.
- **Roadmap Builds:** Identity backup/restore (`agora-update`), offline `llama.cpp` Unix-socket assistant, isolated Wine prefix sandboxing, P2P Opus voice chat, or Android `iroh-ffi` companion work.

---

## 7. Submitting Issues & Pull Requests

### Bug & Hardware Reports
Please include:
- Environment (VirtualBox `.ova` vs. bare metal, kernel version `uname -r`, hardware model if Wi-Fi related)
- Component (`sandbox`, `agora-connect`, `tor`, `vpn`, `wifi`, `daemon`, `services`, `sites`, `mail`, `chat`, `portal`)
- Exact steps to reproduce
- Relevant logs (redact private tickets/SSIDs/VPN endpoints if sensitive):
  ```bash
  sudo journalctl -u agora-daemon -n 40 --no-pager
  journalctl -t agora-tor -n 20 --no-pager
  agora-publish list
  agora-wifi status --json
  ```

### Pull Requests
1. Fork the repository and create a focused branch (`fix/svc-proxy-timeout`, `feat/live-build-iso`, etc.).
2. Keep PRs minimal and scoped—one feature or fix per PR speeds up security review dramatically.
3. Run the verification commands in Section 4 and summarize your test results in the PR description.

---

## 8. Community Standards

Agora OS is built for freedom, privacy, and mutual respect. Be direct, technical, and constructive in code reviews and issue threads. Skeptical questions and tough security critiques are always welcome—they make the OS stronger.

## 9. License

By contributing to Agora OS, you agree that your contributions will be licensed under the **GNU General Public License v3.0 (GPLv3)**, matching the rest of the repository.
