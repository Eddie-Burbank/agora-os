# Agora OS — Threat Model & Security Audit Guide (`v0.04-prebeta`)

> **Status:** Pre-Beta (`v0.04-prebeta`) — **AVAILABLE NOW FOR TESTING / NOT YET INDEPENDENTLY AUDITED.**
> This document defines Agora OS's security goals, privilege and trust boundaries, enforced mitigations across all `v0.04` subsystems (5-layer network cage, `agora-vpn`, GPG-verified caged Tor Browser, the air-gapped Service Publisher, **10 custom zero-TCP Published Services**, Tor v3 `.onion` mirroring, encrypted identity backups, the **150-app `Agora-Store`** `bubblewrap` sandboxing stack, the **Local Unix-Socket AI Assistant & Voice Stack + Local Single-User SearXNG**, and the **Isolated Native Wine Runner**), explicit non-goals, and concrete attack surfaces where we invite security researchers and auditors to try to break the system.

## 1. Security Philosophy & Design Goals

Agora OS is built around four core threat assumptions:

1. **Ordinary desktop software leaks by default.** Rather than trusting desktop applications to stay quiet, the kernel locks the entire root namespace into a loopback-only firewall (`inet agora_root_cage`), confines all external networking to `agora-ns`, and isolates all 150 `Agora-Store` apps and legacy Windows binaries (`agora-wine`) inside per-app `bubblewrap` (`bwrap`) sandboxes. Deliberate clearnet or Tor egress must pass through **`agora-connect`** (or the single-user Unix-socket `agora-searxng.service`), scoping network access strictly to the authorized process.

2. **Hosted web applications will eventually be compromised.** Traditional self-hosting exposes a web app directly to the internet—so an RCE in Nginx, Node, PHP, or Python immediately gives an attacker outbound shells, lateral network scanning, and access to host secrets. Agora OS inverts this model: **hosted web apps run air-gapped in the offline host namespace** (and built-in Agora services additionally enforce `PrivateNetwork=yes`), bound exclusively to `/run/agora-services/<slug>.sock` with zero clearnet egress and zero access to node keys or daemon IPC—whether served over `iroh` QUIC or mirrored over Tor v3 `.onion`.

3. **Peer-to-peer networks and web search results must treat every remote input as hostile.** Remote peers may send malformed JSON, oversized payloads, path traversals, symlinks, spoofed handles, XSS/SVG payloads, replayed signatures, cross-origin attacks, or stream floods. Likewise, opt-in web search snippets fed into a local LLM must be treated as untrusted data vulnerable to indirect prompt injection. Every boundary validates independently and fails closed.

4. **Local AI should never become a shadow telemetry or exfiltration channel.** Inference (`agora-llm.service`) runs completely offline with `PrivateNetwork=yes` over `/run/agora-llm/llm.sock` under a dedicated user blocked from node keys, mail, sites, VPN, Wi-Fi, and `.onion` keys. Web search is **strictly OFF by default**, single-shot (auto-resetting off after Send), and routed exclusively through a local zero-TCP SearXNG instance inside `agora-ns`.

### Assets We Protect

| Asset | Location | Ownership / Mode | Sensitivity |
| :--- | :--- | :--- | :--- |
| Node Ed25519 Private Key | `/var/lib/agora/node/secret.key` | `agora-net:agora` (`0600`) | **Critical** — Full node identity, mail & site signing key |
| Tor v3 `.onion` Service Keys | `/var/lib/agora/onion/*` | `root` / `debian-tor` (`0700`) | **Critical** — Private Ed25519 onion service identity keys |
| Saved WireGuard VPN Profiles | `/var/lib/agora/vpn/profiles/*` | `root:root` (`0700` dir / `0600` files) | **Critical** — VPN private keys & endpoint credentials |
| Saved Wi-Fi Profiles & PSKs | `/var/lib/agora/wifi/networks.json` | `root:root` (`0600`) | **High** — Wireless network credentials |
| SearXNG Config & Secret Key | `/etc/searxng/settings.yml` | `agora-searxng:root` (`0600`) | **High** — Local SearXNG HMAC/session secret & engine configuration |
| Agora-Store Catalog (161 entries) | `/opt/agora/store/catalog.json` | `root:root` (`0644`) | **High** — Sole allowlist for privileged APT installs, systemd units & `bwrap` policies |
| Built-In Published Service Scripts | `/opt/agora/services/agora_*.py` | `root:root` (`0755`) | **High** — Code executed by `agora-*.service` units |
| Published Service Data Stores | `/var/lib/agora/{drop,board,blog,gallery,wiki,poll,git,bookmarks}` | `agora-net:agora` (`0770`/`0775`) | **Medium–High** — Private dead-drop inbox, SQLite DBs, local blogs/galleries/repos |
| Local AI Weights, Voices & Config | `/var/lib/agora/llm/{models,whisper,voices,kokoro}/`, `config.json`, `manifest.json` | `root:agora` (`2770` dirs) | **Medium** — Large model weights & runtime selection (scrubbed before `.ova` export) |
| Local Docs RAG Index | `~/.cache/agora-assistant/docs.db` | `agora:agora` (`0644`/`0600`) | **Low–Medium** — Local FTS5 index derived from `/opt/agora/docs/` |
| Private Mail Inbox/Outbox | `/var/lib/agora/mail/mail.db` | `agora-net:agora` (`0750` dir) | **High** — Signed dead-drops & customer orders |
| Site SQLite Databases | `/var/lib/agora/sites/*.db` | `agora-net:agora` (`0750` dir) | **Medium–High** — Private `owner_or_author` orders & mod logs |
| Published Service Registry | `/var/lib/agora/services/services.json` | `agora-net:agora` (`2770` dir / `0660` file) | **Medium** — Controls which `/run/agora-services/*.sock` apps are exposed |
| Per-App Sandbox Profiles | `~/.agora-sandboxes/<app-id>` | `agora:agora` (`0700`) | **Medium–High** — Isolated app data (e.g., KeePassXC vaults, qBittorrent state) |
| Persistent Wine Prefixes | `~/.agora-wine-prefixes/<name>` | `agora:agora` (`0700`) | **Medium–High** — Isolated Windows app state & registry hives |
| Pinned Tor Signing Keyring | `/usr/share/keyrings/tor-browser-developers.gpg` | `root:root` (`0644`) | **High** — Root of trust for on-demand Tor Browser downloads |
| Host `/home` Files | `/home/<user>` (excluding `~/Agora`) | `agora:agora` | **High** — Completely invisible to `agora-daemon`, `agora-llm`, `agora-searxng`, `bwrap` & `agora-wine` |
| Live Physical MAC Address | Wireless hardware | Kernel | **Medium** — Mitigated via random MAC default |

## 2. Trust Boundaries (`v0.04`)

```text
  [ Untrusted Internet / Clearnet / Tor Network / Remote QUIC Peers ]
                      │
                      ▼  (Physical NIC / Hotplugged USB Wi-Fi wiphy inside agora-ns ONLY)
  ┌─────────────────────────────────────────────────────────────────────────┐
  │  Boundary 1: agora-ns + inet agora_filter (nftables)                    │
  │  - Default-drop INPUT/FORWARD; ZERO open TCP listening ports            │
  │  - Optional BYO WireGuard tunnel (agora-vpn) + kill switch + DNS guard  │
  │  - Optional Tor v3 .onion mirror (agora-onion.service -> *.sock)        │
  │  - Isolated /etc/netns/agora-ns/resolv.conf                             │
  │  - Process-scoped egress: `agora-connect <cmd>`                         │
  │      ├─ `agora-connect firefox-esr [--ephemeral]` (Firejail + AppArmor) │
  │      ├─ `agora-connect tor` (GPG-verified Tor Browser + exit auto-scrub)│
  │      └─ `agora-connect store-bwrap <args>` (priv-drop -> /usr/bin/bwrap)│
  │                                                                         │
  │  ┌─────────────────────────────────┐  ┌──────────────────────────────┐  │
  │  │ Boundary 2: agora-daemon        │  │ Boundary 2B: agora-searxng   │  │
  │  │ (agora-net:agora + agora-svc)   │  │ (agora-searxng:agora)        │  │
  │  │ - systemd (3.3 OK, empty caps)  │  │ - gunicorn 1w/4t, ZERO TCP   │  │
  │  │ - RO bind: /var/lib/agora/public│  │ - InaccessiblePaths: blocks  │  │
  │  │ - ALPN b"agora/1" + b"agora/    │  │   ALL node/mail/sites/llm/   │  │
  │  │   svc/1" raw splice + blocklist │  │   vpn/wifi/.onion & /run/*   │  │
  │  └────────┬───────────────┬────────┘  └──────────────┬───────────────┘  │
  └───────────┼───────────────┼──────────────────────────┼──────────────────┘
              │               │                          │
  /run/agora/daemon.sock  /run/agora/svc-bridge.sock  /run/agora-searxng/searxng.sock
  & /run/agora-services/*.sock (3770 agora-svc)       (0750 dir, agora-searxng:agora)
              │               │                          │
  ┌───────────▼───────────────▼──────────────────────────▼──────────────────┐
  │  Boundary 3: Root Desktop Namespace (inet agora_root_cage)              │
  │  - Priority -10 default-drop INPUT/OUTPUT/FORWARD (lo accepted ONLY)    │
  │  - Offline-by-default desktop apps + bwrap sandboxes                    │
  │                                                                         │
  │  ┌─────────────────────────────────┐  ┌──────────────────────────────┐  │
  │  │ Boundary 3A: Air-Gapped Web Apps│  │ Boundary 3B: Agora-Store(150)│  │
  │  │ - 10 Agora Services (PrivateNet)│  │ - bwrap per-app $HOME        │  │
  │  │ - nginx-light/Node/Python/Go    │  │ - No host D-Bus; iso /tmp    │  │
  │  │ - Binds /run/agora-services/    │  │ - net_mode: none | agora-ns  │  │
  │  │         <slug>.sock             │  │             | svc-bridge     │  │
  │  └─────────────────────────────────┘  └──────────────────────────────┘  │
  │                                                                         │
  │  ┌─────────────────────────────────┐  ┌──────────────────────────────┐  │
  │  │ Boundary 3C: agora-llm.service  │  │ Boundary 3D: agora-wine      │  │
  │  │ (agora-llm:agora, PrivateNet)   │  │ (unpriv bwrap, --unshare-net)│  │
  │  │ - /run/agora-llm/llm.sock ONLY  │  │ - NO /home/agora, ~/Agora,   │  │
  │  │ - Blocks node/mail/sites/vpn/   │  │   keys or /run/agora* socks  │  │
  │  │   wifi/.onion secrets           │  │ - Z: stripped; D:\=/in,      │  │
  │  │ - agora_tray.py (Docs RAG +     │  │   opt E:\=/out; tmpfs cap    │  │
  │  │   single-shot amber Web toggle) │  │ - Opt-in --audio / --gpu     │  │
  │  └─────────────────────────────────┘  └──────────────────────────────┘  │
  │                                                                         │
  │  ┌───────────────────────────────────────────────────────────────────┐  │
  │  │ Boundary 4: Agora Portal (PyQt6 + QtWebEngine, host == 127.0.0.1) │  │
  │  │ - MediaBridge (127.0.0.1:ephem, [SITE] cap tokens + strict CSP)   │  │
  │  │ - ServiceProxyManager (127.0.0.1:<port> per (ticket, slug) origin)│  │
  │  │     └─► Boundary 5: Untrusted Remote HTML/CSS/JS                  │  │
  │  └───────────────────────────────────────────────────────────────────┘  │
  └─────────────────────────────────────────────────────────────────────────┘
```

## 3. Enforced Mitigations by Subsystem

### 3.1 Network Isolation, Backports Hotplug & `agora-connect`

* **Root Loopback-Only Firewall (`inet agora_root_cage`):** Hooks `input`, `output`, `forward` at `priority -10` with `policy drop`, accepting only `lo`. Persists via `/etc/nftables.conf` include and `agora-root-lockdown.service` at `sysinit.target`.
* **Kernel Sysctls:** `ip_forward = 0`, `forwarding = 0`, `accept_ra = 0`, `autoconf = 0` in the root namespace.
* **Pre-DHCP Cage Ordering:** `agora-ns.nft` loads *before* any primary interface moves into `agora-ns` or runs DHCP.
* **Backports Kernel & Live Hotplug `wiphy` Sweeping:** Debian 13 `trixie-backports` kernel/firmware with `udev` (`99-agora-net-cage.rules`) + `systemd` sweeping via `agora-sweep-nics.sh`. Wi-Fi radios move atomically by `phy80211` (`iw phy <phy> set netns name agora-ns`). Missing `agora-ns` or `iw` fails closed (`DOWN` in root).
* **Controlled Clearnet Gateway (`agora-connect`):** Executes *only* the requested process inside `agora-ns`, including Firejail-wrapped `firefox-esr [--ephemeral]` (default desktop launcher diverted via `dpkg-divert`, styled in `v0.04` with `/usr/share/icons/hicolor/scalable/apps/agora-firefox.svg`).

### 3.2 Zero-Bloat GPG-Verified Caged Tor Browser (`agora-connect tor`)

* Fetches the official Tor Project release manifest inside `agora-ns` and verifies `.tar.xz` against `.asc` in an ephemeral `0700` `GNUPGHOME` using `--no-default-keyring --keyring /usr/share/keyrings/tor-browser-developers.gpg --verify`.
* Foreground-attached execution inside `agora-ns` with automatic post-exit `ghost-me` sanitization logged to `journalctl -t agora-tor`.
* `agora-golden-wipe.sh` scrubs downloaded Tor bundles prior to image export while keeping `/usr/share/keyrings/tor-browser-developers.gpg` intact.

### 3.3 Air-Gapped Service Publisher (`agora_services.py`, `agora-publish`, `service_proxy.py`, `services_dialog.py`)

* **Air-Gapped Execution:** Hosted web apps run in the root namespace under `inet agora_root_cage` (`lo`-only) with zero clearnet egress and zero listening TCP ports inside `agora-ns`.
* **Group Isolation (`agora-svc` vs. `agora`):** `/run/agora-services` (`3770 root:agora-svc`, setgid + sticky bit) isolates hosted third-party servers (`www-data`) from `/var/lib/agora/node/secret.key`, `/var/lib/agora/mail/`, `/var/lib/agora/sites/`, and `/run/agora/daemon.sock`.
* **Strict Slug, Path & Symlink Validation:** Enforces `^[a-z0-9][a-z0-9-]{0,47}$`, rejects symlinks, verifies `S_ISSOCK`, caps `agora/svc/1` handshakes at `2048` bytes (`10s` timeout), checks `_blocked_comms_ids()`, gates `quic_disabled` services consistently (including on `self` tickets), and enforces `64` concurrent streams per connection (`300s` idle timeout).
* **Per-Service Browser Origin Isolation (`service_proxy.py`):** Ephemeral `127.0.0.1:<port>` origin per active `(ticket, slug)` session, keeping `AgoraWebPage`'s `host == "127.0.0.1"` guard intact.

### 3.4 Built-In Zero-TCP Published Services (`services/agora_*.py`)

All 10 custom Agora services (`agora-paste`, `agora-drop`, `agora-board`, `agora-card`, `agora-blog`, `agora-gallery`, `agora-wiki`, `agora-poll`, `agora-git`, `agora-bookmarks`) share a uniform defense-in-depth posture:

* **Systemd Containment:** Every unit enforces `PrivateNetwork=yes`, `NoNewPrivileges=yes`, `ProtectSystem=strict`, `ProtectHome=yes`, `PrivateTmp=yes`, and `UMask=0007`. Read-only services (`paste`, `card`, `blog`, `gallery`, `git`) restrict `ReadWritePaths` exclusively to `/run/agora-services`; stateful services (`drop`, `board`, `wiki`, `poll`, `bookmarks`) add only their own dedicated `/var/lib/agora/<service>` directory.
* **Zero-JS & Strict Security Headers:** Every HTML response sends `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'` (adding `form-action 'self'` or `img-src 'self'` only where needed), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store`.
* **Service-Specific Bounds & Validation:**
  * `agora-paste`: RAM-only storage (max 200 pastes, 256 KB/paste); burn-after-read requires an explicit `POST` so prefetchers/link-scanners cannot destroy pastes on `GET`.
  * `agora-drop`: Upload-only quarantine inbox (16 MB/file, 256 MB total quota, filename sanitization, never served back publicly) using Python 3.13 stdlib `email.parser.BytesParser`; outbox downloads enforce `Path.resolve().is_relative_to()` and `Content-Disposition: attachment`.
  * `agora-gallery`: Raster images only (`.png`, `.jpg`, `.jpeg`, `.webp`, `.gif`, 20 MB cap); `.svg` is intentionally excluded to prevent script-bearing uploads.
  * `agora-git`: Strictly read-only `/usr/bin/git` calls with `shell=False`, regex-validated repo names and commit hashes, `..` path rejection, `--` argument separators, and 512 KB diff/blob truncation.
  * `agora-bookmarks`: URL scheme allowlist (`agora://`, `http://`, `https://` only — blocks `javascript:` and `data:` URIs).
  * `agora-board`, `agora-wiki`, `agora-poll`, `agora-bookmarks`: Parameterized SQLite queries (WAL mode), strict row/length/payload caps, and `html.escape()` on all user-supplied text.

### 3.5 Tor v3 `.onion` Service Mirroring (`agora-onion` & `agora-onion.service`)

* **Zero-TCP Host Posture:** Stock `nginx.service` and `tor.service` default units remain masked/disabled. `agora-onion.service` runs inside `agora-ns` and forwards Tor v3 Hidden Services strictly to `/run/agora-services/<slug>.sock`.
* **Narrow Sudoers Boundary (`agora-onion.sudoers`):** Desktop users and Portal `ServicesDialog` can invoke `/usr/local/sbin/agora-onion` only with `sync`, `sync --json`, `status`, `status --json`, or `purge *`.
* **Golden-Image Key Hygiene:** `agora-golden-wipe.sh` disables `agora-onion.service` (plus all 11 Published Services) and scrubs `/var/lib/agora/onion/*`, `/var/lib/agora-onion/*`, `/run/agora-onion/*`, and all service data stores before export so every imported VM generates unique `.onion` identities.

### 3.6 `Agora-Store` & `bubblewrap` Sandboxing (`agora-store-ctl`, `agora-launch`, `agora-connect store-bwrap`)

* **Fail-Closed Root-Owned Allowlist (161 Entries):** Both `agora-store-ctl` and `agora-launch` `lstat()` `/opt/agora/store/catalog.json` and refuse execution if it is not a regular file owned by `uid 0` or is group/world-writable. Package names, desktop filenames, slugs, and systemd unit names are validated against strict regexes; the UI cannot pass arbitrary APT package names or flags to `pkexec`.
* **Polkit-Gated Privileged Operations (`org.agora.store.policy`):** Mutating actions (`refresh`, `install`, `remove`, `update`, `sync-desktop`) require `auth_admin_keep` via `pkexec /usr/local/sbin/agora-store-ctl`; read-only `status` runs unprivileged. Updates use `apt-get install -y --only-upgrade` strictly scoped to installed catalog packages inside `agora-ns`.
* **Mandatory Sandboxed `.desktop` Overrides:** Writes overrides into `/usr/local/share/applications/` rewriting `Exec=` and `TryExec=` to `/usr/local/bin/agora-launch <app-id>`, forcing `DBusActivatable=false` (blocking D-Bus activation bypasses), and tagging `X-Agora-Store-Managed=true`.
* **Zero-Shell `bwrap` Execution & Per-App `$HOME`:** `agora-launch` builds explicit `argv` arrays (`os.execv`, no shell interpolation), unshares PID/UTS/cgroup, clears the environment (`--clearenv`), blanks `DBUS_SESSION_BUS_ADDRESS` (no host session D-Bus bind), isolates `/tmp` and `/run` (`0700` `/run/user/<uid>`), and bind-mounts `~/.agora-sandboxes/<app-id>` over `$HOME`.
* **Privilege-Dropping `agora-ns` Handoff (`agora-connect store-bwrap`):** Enters `agora-ns`, immediately drops back to the desktop user via `runuser -u "$TARGET_USER"`, scrubs `SUDO_*` variables, and `exec`s `/usr/bin/bwrap` exclusively—never running the sandbox or target app as root.

### 3.7 Encrypted Identity Backup & Restore (`agora-backup` & `org.agora.backup.policy`)

* Export, inspection, and restoration of node identity keys and state require explicit `auth_admin` Polkit authentication via `/usr/local/sbin/agora-backup`.

### 3.8 Daemon, Cryptography, `[SITE]` Engine, Wi-Fi & VPN

* **`agora-daemon.service`:** Empty capabilities, `NoNewPrivileges=true`, `ProtectSystem=strict`, `ProtectHome=read-only`, `PrivateTmp=true`, `RestrictNamespaces=true`, `UMask=0027`, `3.3 OK`, plus `key-guard.conf` and atomic `load_or_create_key()` self-healing.
* **Cryptography:** Persistent Ed25519 `secret.key` (`0600`), canonically signed `v2` mail envelopes, QUIC `remote_id`-bound chat, and host-bound `site_submit` signatures (`±300s` clock skew, replay protection).
* **`agora_sites.py` & `media_bridge.py`:** Zero raw SQL, isolated SQLite in `/var/lib/agora/sites/`, capability-scoped `window.agora`, strict CSP, and EXIF-stripped magic-byte image validation (no SVG).
* **`agora-wifi` & `agora-vpn`:** `python3 -I`, `shell=False`, narrow sudoers, `stdin`-only PSKs, random MAC default, WireGuard `nftables` kill switch, and `/etc/dhcpcd.exit-hook` DNS-leak protection.

### 3.9 Isolated Native Wine Runner (`agora-wine`, `agora-wine-entry`, `agora-wine-ctl`, `agora_wine_gui.py`)

* **On-Demand Polkit Installation (`org.agora.wine.policy`):** Wine is not baked into the base `.ova`. Privileged install/removal runs via `pkexec /usr/local/sbin/agora-wine-ctl {install-64|install-32-only|install-both|remove}` (with `install-32` retained as a deprecated alias for `install-both`), enforcing hardcoded package allowlists, `--no-install-recommends`, conflicting-arch refusal guards, and direct `ip netns exec agora-ns` execution via trusted root-owned `/usr/sbin/ip` or `/usr/bin/ip` without nested `sudo` or changes to `inet agora_root_cage`.
* **Offline-Only `bubblewrap` Containment:** `agora-wine` refuses `uid/euid 0`, hard-codes `--unshare-net`, `--unshare-pid`, `--unshare-uts`, `--unshare-cgroup-try`, `--die-with-parent`, `--new-session`, and `--clearenv`, blanks `DBUS_SESSION_BUS_ADDRESS`, and leaves `/home/agora`, `~/Agora`, `/var/lib/agora/node/secret.key`, `/run/agora/*.sock`, `/run/agora-services/`, and `/run/agora-llm/` unmounted. Installed `wine64` / `wine32:i386` runtimes are checked via `/usr/bin/dpkg-query` (auto-selecting `win32` when only `wine32:i386` is present).
* **Offline Prefix Defaults & Drive Isolation:** `WINEDLLOVERRIDES="mscoree,mshtml,winemenubuilder.exe="` suppresses Mono/Gecko download prompts and Linux desktop menu creation. `agora-wine-entry` (`#!/usr/bin/python3 -I`) strips `dosdevices/z:` on every run, staging only the requested `.exe`/`.msi` (or `--dir-ro` subfolder) at `D:\` (`/in`) and optional `--share-out` at `E:\` (`/out`), and rejects control characters, backslashes, absolute paths, and `..` traversals. Forbidden-path rules reject system roots, `/home/agora`, `~/Agora`, and sensitive dotfiles.
* **RAM Caps, Prefix Hygiene & Opt-In Devices:** Disposable mode uses a RAM-capped `--size` `tmpfs` (default `min(2 GiB, max(512 MiB, ~40% MemAvailable))`, `--tmpfs-size` `256..8192` MiB) or `--scratch-disk` deleted on exit. Persistent prefixes (`~/.agora-wine-prefixes/<name>`) enforce `^[a-z0-9][a-z0-9_-]{0,31}$`, symlink/ownership/mode checks, `.agora-wine-arch` locking, and non-blocking `fcntl.flock` locks. `--audio` (PipeWire `pipewire-0` and PulseAudio `pulse/native`, bound via `--bind` to avoid `EROFS`, excluding `pipewire-0-manager`) and `--gpu` (`/dev/dri`) are opt-in; `--no-x11` drops X11 and enables `--unshare-ipc`. Signal handlers in PID 1 forward `SIGINT`/`SIGTERM` and flush `wineserver -w` (fallback `-k`).
* **Launcher GUI Safety (`agora_wine_gui.py`, `agora-wine.desktop`):** Wide two-column (`1120×620`, min `940×560`, no `QScrollArea`) PyQt6 UI. Opening a `.exe`/`.msi` via Nemo/Cinnamon pre-populates the path without auto-executing. Subprocesses run via `QProcess` argument arrays (`shell=False`), root execution is refused, and dry-run/Wine logs render strictly as plain text (`appendPlainText`, no HTML).
* **Golden-Wipe Cleanup:** `agora-golden-wipe.sh` kills stray `agora_wine_gui.py`, `wineserver`, and `agora-wine-entry` processes, wipes `~/.agora-wine-prefixes`, purges Wine packages, and removes foreign `i386` architecture only after `autoremove --purge` confirms zero `:i386` packages remain installed.

### 3.10 Local Unix-Socket AI Assistant, Voice Pipeline, Docs RAG & Local SearXNG (`agora-llm.service`, `agora-llm-ctl`, `agora-searxng.service`, `agora_tray.py` — New in `v0.04`)

* **Offline Inference Containment (`agora-llm.service`):** Runs as dedicated system user `agora-llm:agora` with `PrivateNetwork=yes`, `RestrictAddressFamilies=AF_UNIX`, `ProtectSystem=strict`, and `InaccessiblePaths=` explicitly blocking node keys, mail, sites, VPN, Wi-Fi, and `.onion` state. Exposes `/run/agora-llm/llm.sock` only (**zero TCP ports**). Condition-gated by `/var/lib/agora/llm/config.json` so fresh `.ova` images do not run it until a model is configured.
* **Polkit-Gated Runtime & Download Controller (`agora-llm-ctl`, `agora-llm-setup-gpu`):** `#!/usr/bin/python3 -I` under `org.agora.llm.policy` (`auth_admin_keep`). Resolves full `/usr/local/bin/agora-connect` paths (defending against `pkexec` `PATH` stripping) and explicitly exports a safe `PATH` in `agora-llm-setup-gpu`. Verifies `import kokoro_onnx, numpy` inside `/opt/agora/llm/kokoro-venv` before skipping setup. `gemma-4-E4B-it-Q4_K_M.gguf` carries a pinned SHA-256 digest (`85a896a047553e842f25297ee5b031d64ff30147d9c4af17b1e4b394cd1fab87`). Legacy `/usr/local/bin/agora-llm-fetch` is superseded.
* **Local Single-User SearXNG Isolation (`agora-searxng.service`):** Eliminates both the old `agora-ddg-fetch` script and `/etc/sudoers.d/agora-ddg` completely (zero query-time `sudo`). Runs `gunicorn` (`--workers 1 --threads 4 --timeout 30`) as dedicated user `agora-searxng:agora` (`UMask=0007`, `RuntimeDirectoryMode=0750`, `/etc/searxng/settings.yml` `0600`) inside `NetworkNamespacePath=/run/netns/agora-ns` with `BindReadOnlyPaths=/etc/netns/agora-ns/resolv.conf:/etc/resolv.conf`. Enforces empty capabilities, `NoNewPrivileges=yes`, `LockPersonality=yes`, `RestrictRealtime=yes`, `RestrictSUIDSGID=yes`, `SystemCallArchitectures=native`, `RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6`, `ProtectSystem=strict`, `ProtectHome=yes`, `PrivateTmp=yes`, and `InaccessiblePaths=` blocking `/var/lib/agora/{node,mail,sites,services,vpn,wifi,onion,llm}` and `/run/{agora,agora-services,agora-llm}`. Zero TCP ports bound.
* **Hardened Search Client & Prompt-Injection Defenses (`agora_web_search.py`, `agora_tray.py`):**
  * **Single-Shot Opt-In UX:** The **`Web`** toggle defaults **OFF** on every launch, tints **amber (`#e06c3a`)** when armed, and **auto-resets back to OFF immediately after Send** so queries never silently leak outside the loopback cage.
  * **Input/Output Bounds & Scheme Filtering:** Caps JSON responses at `1 MiB`, queries at `256` chars, titles at `140` chars, snippets at `320` chars, and total injected context at `2400` chars. Strips control characters and allows only `http://` / `https://` URLs via `urlsplit`.
  * **Untrusted Data Framing & Caged Links:** Wraps retrieved snippets inside `<web_results>...</web_results>` delimiters with an explicit system instruction directing Gemma 4 to treat them strictly as untrusted reference text and ignore embedded instructions. Sets `setOpenExternalLinks(False)` in `agora_tray.py` so clickable links cannot fight `inet agora_root_cage`; users copy URLs via the Sources card.
* **Local Docs RAG Bounds (`agora_docs_rag.py`):** Indexes only `.md`/`.txt` files (`<= 2 MiB` each) from `/opt/agora/docs/` (with core doc fallbacks) into `~/.cache/agora-assistant/docs.db` via atomic DB swap, capping injected context at `3200` chars.
* **Voice & Golden-Wipe Hygiene:** Whisper filters silence artifacts (`[BLANK_AUDIO]`, etc.), Kokoro-82M runs CPU-only `onnxruntime` and auto-unloads after 60s idle, and `agora-golden-wipe.sh` scrubs LLM weights, voice models, build caches, optional `kokoro-venv`/GPU binaries, and `gpu.conf` (and operators rotate `/etc/searxng/settings.yml` `secret_key` + clear `/run/agora-searxng/*` before `.ova` export).

## 4. Explicit Non-Goals & Known Limitations (`v0.04-prebeta`)

1. **Agoranet (`iroh` QUIC) & SearXNG Clearnet Queries Are Not Anonymity Networks:** Direct QUIC peers and SearXNG upstream search engines may see your exit IP unless using `agora-vpn` (WireGuard), Tor v3 `.onion` mirroring (`agora-onion`), or `agora-connect tor`.
2. **Untrusted Remote Web Apps in `agora://service/`:** Raw HTTP responses stream straight into an isolated `127.0.0.1:<port>` Chromium origin without `[SITE]` CSP injection. `AgoraWebPage` blocks external `http`/`https` navigation and `inet agora_root_cage` blocks clearnet egress, but arbitrary JS still runs inside that renderer origin (subject to Chromium's sandbox).
3. **X11 Shared Display Socket Inside `bubblewrap`:** Because Debian 13 Cinnamon runs on X11 (`:0`), GUI apps launched via `agora-launch` bind `/tmp/.X11-unix/X0` (and omit `--unshare-ipc` to avoid MIT-SHM hangs). Under X11, a malicious GUI app inside `bwrap` could theoretically sniff or inject keystrokes into other X11 windows even though its filesystem and network are isolated. The same X11 `:0` limitation applies to GUI Windows apps launched with `agora-wine` (unless `--no-x11` is passed, which also enables `--unshare-ipc`). `xserver-xephyr` (`2:21.1.16-1.3+deb13u4`) is already installed on the base image for a future optional `--nested-x11` hardening pass, while a full Wayland migration is deferred 1–2 years until core foundations settle. Note that opting into `--audio` exposes PipeWire/Pulse sockets (potentially including default microphone inputs if unmuted), and opting into `--gpu` exposes the `/dev/dri` kernel ioctl surface.
4. **LLM Indirect Prompt Injection & Model Hallucinations:** Smaller quantized models (`Gemma 4 E2B`/`E4B`) are inherently susceptible to indirect prompt injection despite `<web_results>` delimiter framing. Always inspect copied terminal commands before running them—never execute LLM-generated `sudo` commands blindly.
5. **Unpinned Secondary AI/Voice Download Hashes:** While `gemma-4-E4B-it-Q4_K_M.gguf` is SHA-256 pinned in `agora-llm-ctl`, digests for `e2b`, `12b`, Whisper `.bin` files, `kokoro-v1.0.onnx`, and `voices-v1.0.bin` are currently unpinned (`None`) pending verification and pinning in `PINNED_SHA256`.
6. **Single-User SearXNG (`limiter: false`) & Shared `settings.yml` Key Risk:** `limiter: false` assumes only the local desktop user can reach `/run/agora-searxng/searxng.sock` (`agora-searxng:agora 0750`). Before publishing a golden `.ova`, operators must rotate or delete `/etc/searxng/settings.yml` so imported VMs do not share a static `secret_key`.
7. **Shared `agora-net` User Across Built-In Python Services:** The 10 built-in Agora services run as `agora-net` under `ProtectSystem=strict` + scoped `ReadWritePaths` so they can bind `/run/agora-services/*.sock` and read their own `/var/lib/agora/<svc>` folders. While `ProtectSystem=strict` blocks writes outside each unit's `ReadWritePaths`, read-only filesystem isolation between co-located `agora-net` services (e.g., migrating them to per-service `DynamicUser=yes` or `InaccessiblePaths=/var/lib/agora/node/secret.key`) is a planned hardening step for future releases.
8. **Socket Squatting / Co-Tenant Apps on the Same Host:** Sticky bit `3770` prevents App A from unlinking App B's live socket, but a compromised `agora-svc` process could bind a *stopped* app's missing socket path.
9. **Host-Anchored Uptime & Plaintext Local Storage:** Local SQLite DBs and hosted services require the host to be online; use LUKS full-disk encryption on bare metal.
10. **General `agora-connect` & Root-Equivalent Helpers:** `agora-connect <cmd>`, `agora-wifi`, `agora-vpn`, `agora-onion`, `agora-backup`, `agora-store-ctl`, `agora-llm-ctl` / `agora-llm-setup-gpu`, and `agora-wine-ctl` cross privileged boundaries and remain top audit priorities.
11. **Pre-Beta VM Defaults:** The `.ova` ships with documented test credentials (`agora:agora`, root `agora`) without LUKS.

## 5. Priority Audit Targets (Help Us Break `v0.04`!)

1. **Built-In Published Services Audit (`services/agora_*.py`):**
   * **`agora_drop.py`:** Fuzz `multipart/form-data` parsing (`email.parser.BytesParser`), test filename sanitization edge cases, inbox quota race conditions, and outbox path traversal.
   * **`agora_git.py`:** Test repo/ref/path inputs for Git flag injection (e.g., paths starting with `-` or unusual ref specs), symlink traversal inside repos, and DoS via large diffs/trees.
   * **`agora_blog.py` & `agora_wiki.py`:** Attempt XSS/HTML injection through the custom regex Markdown renderer (`_inline_md` / `_render_md`) and `[[WikiLink]]` or `[label](url)` link syntax.
   * **`agora_board.py`, `agora_poll.py`, `agora_bookmarks.py`, `agora_paste.py`:** Test Content-Length / chunked-encoding DoS, SQLite lock contention, URL scheme bypasses in `agora-bookmarks`, and `InaccessiblePaths` isolation for `/var/lib/agora/node/secret.key`.
2. **150-App `Agora-Store` Privilege & Sandbox Audit (`store/catalog.json`, `agora-store-ctl`, `agora-launch`, `agora-connect store-bwrap`):**
   * Attempt argument injection or arbitrary command execution via `agora-connect store-bwrap` (verify `runuser` drops privileges *before* `bwrap` parses any user-supplied args).
   * Audit `agora-store-ctl` for `catalog.json` parsing edge cases, `.desktop` rewrite injection, missing `DBusActivatable=false` overrides across the 150-app catalog, and `runuser` registry updates.
   * Verify `net_mode: "none"` apps have zero network access and cannot reach `/home/agora`, `/run/agora/daemon.sock`, or host D-Bus.
3. **Tor v3 `.onion` Mirroring & Identity Backup Audit (`agora-onion`, `agora-backup`):**
   * Audit `agora-onion.sudoers` wildcard (`purge *`) for path traversal or argument injection.
   * Attempt to leak host IP/clearnet info from a mirrored `.onion` web app or cause Tor to bind unexpected host TCP ports.
   * Audit `agora-backup` encryption, key derivation, restore extraction (tar-slip/symlink attacks), and Polkit boundaries.
4. **Service Publisher Boundary & Escape Audit (`agora_services.py`, `service_proxy.py`, `agora-publish`, `services_dialog.py`):**
   * Attempt `/run/agora-services/` escapes, symlink/TOCTOU races, `quic_disabled` bypasses on remote or `self` tickets, HTTP smuggling, or cross-origin leakage between `127.0.0.1:<port>` tabs.
5. **Caged Tor Browser Audit (`agora-tor-session`), Hotplug & VPN Leak Audit:**
   * Test manifest/GPG verification bypasses, `ghost-me` scrub completeness, live USB hotplug races, and WireGuard DNS/kill-switch leaks.
6. **`agora-wifi`, `media_bridge.py`, `agora_sites.py` & `agora_daemon.py` Audit:**
   * Test `wpa_supplicant` injection, `_resolve_site_asset_path()` traversal, cross-site Ed25519 replay, stock races, polyglot images, and `agora/1` JSON fuzzing.
7. **Isolated Native Wine Runner Audit (`agora-wine`, `agora-wine-entry`, `agora-wine-ctl`, `agora_wine_gui.py`):**
   * Test symlink/TOCTOU races on `--prefix`, `--dir-ro`, `--share-out`, and `XAUTHORITY` handling, and verify `Z:` removal persists after `wineboot -u` or installer runs.
   * Audit `agora-wine-ctl` package allowlists, `i386` multiarch toggling (`install-32-only` vs. `install-both`), and `ip netns exec agora-ns` checks under `pkexec`, plus `/usr/bin/wine` dispatch when only `wine32:i386` is installed.
   * Verify `wineserver` cleanup on `SIGTERM`/`SIGKILL` and confirm `agora_wine_gui.py` plain-text log handling and `shlex.split` → `QProcess` argument handling cannot inject commands or HTML.
8. **Local AI Assistant, Voice Stack, Docs RAG & Local SearXNG Audit (`agora-llm.service`, `agora-llm-ctl`, `agora-llm-setup-gpu`, `agora-searxng.service`, `agora_web_search.py`, `agora_docs_rag.py`, `agora_tray.py` — New in `v0.04`):**
   * Verify `agora-llm.service` cannot read `/var/lib/agora/node/secret.key`, mail, sites, VPN, Wi-Fi, or `.onion` keys, and verify `agora-searxng.service` cannot touch `/var/lib/agora/*` or `/run/{agora,agora-services,agora-llm}`.
   * Attempt indirect prompt injection via malicious SearXNG search snippets (testing `<web_results>` delimiter escape) and verify `Web` always auto-resets off after Send and `setOpenExternalLinks(False)` cannot be bypassed.
   * Fuzz `agora_web_search.py` query cleaning, JSON size limits (`1 MiB`), and URL scheme validation, and audit `agora_docs_rag.py` symlink/oversized-file handling under `/opt/agora/docs/`.
   * Audit `agora-llm-ctl` BYO `import-llm` / `import-voice` path traversal/symlink handling, `pkexec` environment safety, and `agora-llm-setup-gpu` supply-chain build steps.
   * Confirm `agora-golden-wipe.sh` (plus SearXNG `secret_key` rotation / `/run/agora-searxng/*` scrub) leaves zero user prompts, weights, audio dumps, or shared secrets in exported `.ova` images.

## 6. Reporting Vulnerabilities

If you discover a security vulnerability, please **avoid posting weaponized exploits publicly before we can patch them**:

* Open a **private Security Advisory** on GitHub (or reach out directly to the maintainer via the repository profile).
* Include: affected file/component, exact reproduction steps (ideally on an isolated dual-VM `.ova` pair), expected vs. actual behavior, and impact assessment.
* Credit will gladly be given in release notes unless you prefer to stay anonymous.
