# Contributing to Agora OS

Thank you for checking out **Agora OS**! Whether you are a security researcher trying to escape `agora-ns` or `bubblewrap`, a pentester auditing the `agora-svc` Service Publisher boundary, the 10 custom zero-TCP Published Services, `agora-onion`, or `Agora-Store`, a tester running a dual-VM `.ova` cluster, a Python/Qt developer, a Linux packaging tinkerer, or a creator building air-gapped web services and `[SITE]` apps—you are very welcome here.

> **Project Stage Notice:** Agora OS **`v0.03.3-prebeta`** is **available now for testing** as an independent open-source project with **rapid daily updates**. There are no corporate sponsors or SLA guarantees—we build carefully, document honestly, ship clean code, and welcome sharp technical feedback and pull requests. Check back regularly for the latest `.ova` builds and codebase updates.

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

## 3. Repository Layout & Runtime Paths (`v0.03.3`)

When developing inside an Agora OS VM, source files in your repo (or `/media/sf_shared/`) deploy to `/opt/agora/` and system paths:

| Source Path | Installed Runtime Path | Purpose |
| :--- | :--- | :--- |
| `sandbox/agora-setup-cage.sh` | `/usr/local/sbin/agora-setup-cage.sh` | Creates `agora-ns`, isolated `resolv.conf`, firewall, and primary NIC |
| `sandbox/agora-ns.nft` | `/usr/local/sbin/agora-ns.nft` | Namespace `nftables` ingress firewall & VPN kill-switch hooks |
| `sandbox/agora-connect` | `/usr/local/bin/agora-connect` | Process-scoped gateway into `agora-ns` (+ Firejail Firefox, Tor & `store-bwrap`) |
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
| `scripts/agora-golden-wipe.sh` | *(run before image export)* | Wipes keys, VPN/Wi-Fi creds, DBs, all 11 services' data, `.onion` keys, Store apps/sandboxes & zeroes free space |
| `scripts/test_published_services.py` | *(verification harness)* | 28-test end-to-end Published Services & `.onion` verification suite |

---

## 4. Running Automated Checks & Verification

```bash
# Python syntax (daemon venv + host Portal + Store + 10 custom Published Services + CLIs)
sudo /opt/agora/venv/bin/python -m py_compile \
  /opt/agora/daemon/agora_daemon.py \
  /opt/agora/daemon/agora_services.py \
  /opt/agora/indexer/agora_index.py \
  /opt/agora/mail/agora_mail.py \
  /opt/agora/chat/agora_chat.py \
  /opt/agora/sites/agora_sites.py
sudo python3 -m compileall -q /opt/agora/viewer /opt/agora/services
python3 -m py_compile \
  /opt/agora/store/agora_store.py \
  /usr/local/bin/agora-launch \
  /usr/local/sbin/agora-store-ctl \
  /usr/local/bin/agora-publish

# Shell syntax
bash -n \
  /usr/local/sbin/agora-setup-cage.sh \
  /opt/agora/sandbox/agora-sweep-nics.sh \
  /usr/local/bin/agora-connect \
  /usr/local/libexec/agora-tor-session

# Agora-Store status, APT catalog check & dry-run verification
agora-store-ctl status
agora-launch --dry-run keepassxc
agora-launch --dry-run qbittorrent
agora-launch --dry-run agora-paste

# Published Services end-to-end suite (28/28)
python3 scripts/test_published_services.py

# Daemon exposure, socket boundaries & zero stray TCP ports
systemd-analyze security agora-daemon.service | tail -n 3
systemctl is-active agora-root-lockdown agora-cage agora-daemon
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
2. **Respect Privilege Boundaries (`agora` vs. `agora-svc`):** Never add hosted third-party web servers to group `agora`. Built-in Python services must enforce `PrivateNetwork=yes`, `NoNewPrivileges=yes`, and `ProtectSystem=strict`.
3. **No Shell Injection / No Secret Leakage:** Use `subprocess.run([...], shell=False)` and `os.execv` exclusively. Privileged Python helpers must use `#!/usr/bin/python3 -I`.
4. **Treat All Remote Input as Hostile:** Escape all remote strings (`html.escape(...)`, `Qt.TextFormat.PlainText`), use parameterized SQL, reject symlinks in `/run/agora-services`, and reject raw SVG uploads.
5. **Stay Modular:** Keep `viewer/portal/`, `daemon/`, and `services/` modules focused, with zero external pip dependencies for Published Services.
6. **Respect the Dark Brutalist UI:** Match `#0d0d0f` / `#121212` / `#181818` backgrounds, `#35a854` / `#7ee787` accents, `#e06c3a` moderation warnings, `#3b82f6` unread dots, and `#8b2c2c` / `#ff7b72` error states.
7. **Zero Telemetry:** Never add analytics, crash reporters, silent update pings, or clearnet fetches.

---

## 7. High-Impact Ways to Contribute Right Now

- **Security Audits (`v0.03.3` Priority):** See Section 5 of [`THREAT_MODEL.md`](THREAT_MODEL.md) — especially the **10 new custom Published Services** (`agora_drop.py` multipart parsing & quota handling, `agora_git.py` subprocess argument safety, `agora_blog.py` / `agora_wiki.py` Markdown/HTML escaping, `agora_bookmarks.py` URL scheme validation), the **150-app `Agora-Store` catalog** (`.desktop` override completeness & `bwrap` isolation), `agora-store-ctl`, `agora-launch`, `agora-connect store-bwrap`, `agora-onion`, `agora-backup`, `agora_services.py`, `service_proxy.py`, `agora-tor-session`, `agora-vpn`, and `agora-wifi`.
- **Verify `.desktop` & Binary Paths in `store/catalog.json`:** Test-install apps from the 150-app catalog on Debian Trixie and report any upstream `.desktop` filename or `exec` path mismatches.
- **Self-Contained Service Templates:** Package clean, CDN-free, zero-JS dark-mode web apps targeting `/run/agora-services/<slug>.sock`.
- **Bare-Metal & USB Wi-Fi Hardware Reports:** Share `lspci -nnk` / `lsusb` + `agora-wifi status --json` results.
- **Debian 13 `live-build` Bare-Metal ISO:** Help codify the full stack into a reproducible hybrid live/install ISO under `scripts/`.

---

## 8. Submitting Issues & Pull Requests

Include your environment (VirtualBox `.ova` vs. bare metal, `uname -r`), component, exact steps to reproduce, and redacted logs (`journalctl -u agora-daemon -n 40 --no-pager`, `journalctl -u agora-<service> -n 30 --no-pager`, `journalctl -t agora-tor -n 20 --no-pager`, `agora-publish list`, `agora-store-ctl status`, `agora-wifi status --json`). Keep PRs minimal and scoped—one feature or fix per PR speeds up security review dramatically.

## 9. License

By contributing to Agora OS, you agree that your contributions will be licensed under the **GNU General Public License v3.0 (GPLv3)**, matching the rest of the repository.