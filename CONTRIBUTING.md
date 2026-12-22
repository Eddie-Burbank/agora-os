# Contributing to Agora OS

Thank you for checking out **Agora OS**! Whether you are a security auditor trying to escape `agora-ns`, a tester running the dual-VM `.ova` cluster, a Python/Qt developer, a Linux packaging tinkerer, or a creator building cool single-file `[SITE]` apps—you are very welcome here.

> **Project Stage Notice:** Agora OS `v0.01-prebeta` is **available now for testing** as an independent, hobby-to-beta open-source project. There are no corporate sponsors or SLA guarantees—we build carefully, ship cleanly, keep things honest, and welcome constructive collaboration.

---

## 1. Quick Start: Dual-VM `.ova` Testbed

The fastest way to test, audit, or develop on Agora OS is importing two copies of the clean golden **`.ova`** into VirtualBox:

1. **Verify integrity:**
   ```bash
   sha256sum -c SHA256SUMS
   ```
2. **Import Node A & Node B:**
   - VirtualBox → *File → Import Appliance...* → select `agora-os-v0.01-prebeta.ova`.
   - Name the first **`agora-node-a`**, the second **`agora-node-b`**.
   - **Important:** On *both* imports, set **MAC Address Policy → Generate new MAC addresses for all network adapters** so DHCP assigns distinct IPs inside `agora-ns`.
3. **Log in:** Default credentials are **`agora` / `agora`** (root password is also **`agora`** for VM testing).
4. **Confirm distinct identities:** Each VM auto-generates its own Ed25519 keypair and SQLite databases on first boot. Compare the 8-character short IDs shown in each node's **Welcome** dialog (`agora@xxxxxxxx`).

---

## 2. Working Online Safely with `agora-connect`

Because Agora OS enforces a strict loopback-only firewall in the root desktop namespace (`inet agora_root_cage`), regular desktop apps and terminal commands **cannot** reach the clearnet directly. **`agora-connect`** is the integral, process-scoped gateway that lets you step outside the offline desktop into `agora-ns` only for the exact command you need:

- **VSCodium (Extensions & Updates for Contributors / Bug Hunters):**
  VSCodium is pre-installed and configured offline-first so it never phones home during normal coding. Whenever you want to **install extensions (Python, GitLens, Rust, etc.) or pull updates**, launch it through `agora-connect`:
  ```bash
  agora-connect codium
  ```
  Once your extensions are installed, close it and launch VSCodium normally from the menu to return to a completely offline editing environment.
- **Git, Packages & Network Testing:**
  ```bash
  agora-connect git clone https://github.com/<org>/<repo>.git
  agora-connect git pull
  agora-connect apt update && agora-connect apt install <package>
  agora-connect curl -I https://example.org
  ```
- **Sandboxed Clearnet Browser:**
  ```bash
  agora-connect firefox-esr              # Persistent Firejail profile (~/.agora-firefox)
  agora-connect firefox-esr --ephemeral  # Burn-after-reading disposable session
  ```
- **Remember:** As soon as the command launched via `agora-connect` exits, its clearnet access ends—the rest of your desktop stays isolated the entire time.

---

## 3. Repository Layout & Runtime Paths

When developing inside a running Agora OS VM, source files in your repo (or `/media/sf_shared/`) are deployed to `/opt/agora/` and system paths:

| Source Path | Installed Runtime Path | Purpose |
| :--- | :--- | :--- |
| `sandbox/agora-setup-cage.sh` | `/usr/local/sbin/agora-setup-cage.sh` | Sets up `agora-ns`, isolated `resolv.conf`, firewall, and primary NIC |
| `sandbox/agora-ns.nft` | `/usr/local/sbin/agora-ns.nft` | Namespace `nftables` ingress firewall |
| `sandbox/agora-connect` | `/usr/local/bin/agora-connect` | Process-scoped clearnet gateway into `agora-ns` (+ Firejail Firefox) |
| `sandbox/agora-sweep-nics.sh` | `/opt/agora/sandbox/agora-sweep-nics.sh` | Boot & hotplug NIC / Wi-Fi `wiphy` sweeper |
| `sandbox/agora-wifi.py` | `/usr/local/sbin/agora-wifi` | Privileged (`python3 -I`) caged Wi-Fi helper |
| `sandbox/agora-wifi-cli` | `/usr/local/bin/agora-wifi` | User-facing `sudo` wrapper for `agora-wifi` |
| `daemon/agora_daemon.py` | `/opt/agora/daemon/agora_daemon.py` | `iroh` QUIC daemon & Unix socket bridge |
| `indexer/agora_index.py` | `/opt/agora/indexer/agora_index.py` | SQLite FTS5 search, contacts & blocklist |
| `mail/agora_mail.py` | `/opt/agora/mail/agora_mail.py` | Ed25519 `v2` dead-drop mail store |
| `chat/agora_chat.py` | `/opt/agora/chat/agora_chat.py` | RAM-only live P2P chat manager |
| `sites/agora_sites.py` | `/opt/agora/sites/agora_sites.py` | Declarative SQLite + Ed25519 `[SITE]` backend |
| `viewer/portal/*.py` | `/opt/agora/viewer/portal/*.py` | Modular PyQt6 + QtWebEngine Portal UI |

### Reloading Changes Quickly
- **Backend (`daemon/`, `indexer/`, `mail/`, `chat/`, `sites/`):**
  ```bash
  sudo /opt/agora/venv/bin/python -m py_compile /opt/agora/sites/agora_sites.py /opt/agora/daemon/agora_daemon.py
  sudo systemctl restart agora-daemon
  sudo journalctl -u agora-daemon -n 20 --no-pager
  ```
- **Portal UI (`viewer/`):**
  ```bash
  sudo python3 -m compileall -q /opt/agora/viewer
  agora-portal --quit && sleep 1 && agora-portal --background
  ```

---

## 4. Running Automated Checks & Verification

Before opening a pull request or publishing a build, please verify your changes cleanly:

### 4.1 Syntax & Hardening Checks
```bash
# Python syntax
sudo /opt/agora/venv/bin/python -m py_compile \
  /opt/agora/daemon/agora_daemon.py \
  /opt/agora/indexer/agora_index.py \
  /opt/agora/mail/agora_mail.py \
  /opt/agora/chat/agora_chat.py \
  /opt/agora/sites/agora_sites.py
sudo python3 -m compileall -q /opt/agora/viewer

# Shell syntax
bash -n /usr/local/sbin/agora-setup-cage.sh /opt/agora/sandbox/agora-sweep-nics.sh /usr/local/bin/agora-connect

# Daemon exposure & live status
systemd-analyze security agora-daemon.service | tail -n 3
systemctl is-active agora-root-lockdown agora-cage agora-daemon
```

### 4.2 Feature Verification Suites
- **Site Data Engine:** Verified end-to-end against `/run/agora/daemon.sock` (thread creation, reply counting, atomic Webstore stock decrement, oversell rejection, `orders@` mailbox notification).
- **Portal Moderation Overview (`14/14`):** Headless offscreen Qt test exercising `SitesModTab`, `main_window.py` badge/tray sync, image sanitization, pin/lock, flagging to `moderation@`, hide/restore, policy DB overrides, site lockdown, audit log, `BlockAuthorDialog`, cascade delete, and remote pre-moderation.
- **Bare-Metal Wi-Fi (`7/7`):** Checks required binaries, sudoers wrapper, hex SSID & PBKDF2 config generation, directive-injection rejection, random MAC generation, `iw` scan parser, offscreen `WifiDialog`, and live `mac80211_hwsim` radio sweep into `agora-ns`.

### 4.3 Manual Cross-Node Smoke Checklist (Node A ↔ Node B)
- [ ] Root namespace isolation: `ping -c 1 1.1.1.1` **fails** in root; `agora-connect ping -c 1 1.1.1.1` works inside `agora-ns`.
- [ ] `agora-connect` apps: `agora-connect firefox-esr --ephemeral` and `agora-connect codium` reach the clearnet cleanly while other desktop apps stay offline.
- [ ] Petname resolution: save Node A on Node B and open `agora://visit/<alias>/...` + left-pane **Peer** folder tree.
- [ ] Media & PDFs: inline PDF rendering, video/audio scrubbing, `.agora-meta.json` view-only enforcement.
- [ ] Live Chat: host room, join via `agora://chat/` invite link, test Kick, DND, and blocklist gating.
- [ ] Forums & Stores: custom site names/slugs, EXIF-stripped photo upload & lightbox, cross-node reply/order, `orders@` & `moderation@` unread badges, and **Moderation** tab lockdown/restore.

---

## 5. Coding & Security Conventions

Because Agora OS puts security isolation and everyday usability side by side, please follow these rules in all contributions:

1. **Fail Closed, Always:** If a firewall rule, namespace, or helper check fails, keep interfaces `DOWN` and reject requests rather than falling back to permissive defaults.
2. **No Shell Injection / No Secret Leakage:** Use `subprocess.run([...], shell=False)` exclusively. Never pass passwords, PSKs, or tokens on the command line—use `stdin` or Unix sockets. Privileged Python helpers must use `#!/usr/bin/python3 -I`.
3. **Treat All Remote Input as Hostile:** Escape all remote strings in HTML/Qt views (`agora.escapeHtml(...)`, `Qt.TextFormat.PlainText`). Never construct SQL queries with string interpolation on user values. Reject raw SVG uploads.
4. **Stay Modular:** Keep `viewer/portal/` modules focused and avoid circular imports by routing cross-tab actions through PyQt signals wired in `main_window.py`.
5. **Respect the Dark Brutalist UI:** Match the existing dark/green palette (`#121212` / `#181818` backgrounds, `#35a854` primary accent, `#e06c3a` moderation warnings, `#3b82f6` unread dots, `#8b2c2c` destructive actions).
6. **Zero Telemetry:** Do not add analytics, crash reporters, update checkers, or clearnet fetches anywhere in Agora OS.

---

## 6. High-Impact Ways to Contribute Right Now

- **Security Audits:** See Section 5 of [`THREAT_MODEL.md`](THREAT_MODEL.md) for concrete targets (including `agora-connect`, `agora-wifi`, `media_bridge.py`, and `agora_sites.py`).
- **Bare-Metal Hardware Reports:** Test Wi-Fi (`agora-wifi` & **Node → Wi-Fi Networks...**) on real laptops and USB adapters and share driver/firmware notes (`lspci -nnk` / `lsusb` + `agora-wifi status --json`).
- **Custom `[SITE]` Templates:** Build self-contained dark-mode apps using `.agora-site.json` and `window.agora` (local classifieds, photo zines, music labels, club event boards, recipe archives).
- **Packaging & OS Polish:** Help automate the reproducible Debian 13 `live-build` ISO under `scripts/`, refine Cinnamon/GTK/Qt theming, or contribute icons and wallpapers.
- **Roadmap Builds:** Offline `llama.cpp` Unix-socket assistant, isolated Wine prefix sandboxing, P2P Opus voice chat, or Android `iroh-ffi` companion work.

---

## 7. Submitting Issues & Pull Requests

### Bug & Hardware Reports
Please include:
- Environment (VirtualBox `.ova` vs. bare metal, hardware model if Wi-Fi related)
- Component (`sandbox`, `agora-connect`, `daemon`, `sites`, `mail`, `chat`, `wifi`, `portal`)
- Exact steps to reproduce
- Relevant logs (redact private tickets/SSIDs if sensitive):
  ```bash
  sudo journalctl -u agora-daemon -n 40 --no-pager
  agora-wifi status --json
  ```

### Pull Requests
1. Fork the repository and create a descriptive feature branch (`fix/wifi-regdom`, `feat/site-zine-template`, etc.).
2. Keep changes focused and minimal—one feature or fix per PR makes security review much faster.
3. Run the relevant syntax/automated checks listed in Section 4 and summarize what you tested in your PR description.

---

## 8. Community Standards

Agora OS is built for freedom, privacy, and mutual respect. Be direct, technical, and constructive in code reviews and issue threads. We welcome skeptical questions and tough security critiques—they make the OS stronger.

## 9. License

By contributing to Agora OS, you agree that your contributions will be licensed under the **GNU General Public License v3.0 (GPLv3)**, matching the rest of the repository.