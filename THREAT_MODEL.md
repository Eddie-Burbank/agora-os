# Agora OS — Threat Model & Security Audit Guide (`v0.05`)

> **Status:** Pre-ISO Hardening Release (`v0.05`) — **AVAILABLE NOW FOR STABLE TESTING / NOT YET INDEPENDENTLY AUDITED.**
> This document defines Agora OS's security goals, privilege and trust boundaries, enforced mitigations across all `v0.05` subsystems (5-layer network cage, post-quantum `iroh 2.0.0` transport, `agora-vpn`, GPG-verified caged Tor Browser, the air-gapped Service Publisher with **per-service `agora-svc-*` isolation & `SO_PEERCRED`**, **10 custom zero-TCP Published Services**, Tor v3 `.onion` mirroring, encrypted identity backups, the **150-app `Agora-Store`** `bubblewrap` + optional **nested `Xephyr`** sandboxing stack, the **Local Unix-Socket AI Assistant & Voice Stack + Local Single-User SearXNG**, the **Isolated Native Wine Runner + JSON Recipes**, **one-command `agora-audit`**, **Atom/RSS Feeds**, **signed `.agorapkg` sneakernet bundles**, and **opt-in decentralized `agora-card` discovery**), explicit non-goals, and concrete attack surfaces where we invite security researchers and auditors to try to break the system.

## 1. Security Philosophy & Design Goals

Agora OS is built around four core threat assumptions:

1. **Ordinary desktop software leaks by default.** Rather than trusting desktop applications to stay quiet, the kernel locks the entire root namespace into a loopback-only firewall (`inet agora_root_cage`), confines all external networking to `agora-ns`, and isolates all 150 `Agora-Store` apps and legacy Windows binaries (`agora-wine`) inside per-app `bubblewrap` (`bwrap`) sandboxes (with optional nested `Xephyr` display isolation). Deliberate clearnet or Tor egress must pass through **`agora-connect`** (or the single-user Unix-socket `agora-searxng.service`), scoping network access strictly to the authorized process.

2. **Hosted web applications will eventually be compromised.** Traditional self-hosting exposes a web app directly to the internet—so an RCE in Nginx, Node, PHP, or Python immediately gives an attacker outbound shells, lateral network scanning, and access to host secrets. Agora OS inverts this model: **hosted web apps run air-gapped in the offline host namespace**, and all 10 built-in Agora services additionally run under **dedicated non-login `agora-svc-<slug>` system users** with `PrivateNetwork=yes`, `RestrictAddressFamilies=AF_UNIX`, and `2750` anti-squat socket subdirectories—guaranteeing zero clearnet egress and zero access to node keys, daemon IPC, or sibling services, whether served over post-quantum `iroh 2.0.0` QUIC or mirrored over Tor v3 `.onion`.

3. **Peer-to-peer networks, feeds, sneakernet bundles, discovery announcements, and web search results must treat every remote input as hostile.** Remote peers may send malformed JSON/XML, oversized payloads, path traversals, symlinks, spoofed handles, XSS/SVG payloads, replayed signatures, cross-origin attacks, or stream floods. Likewise, opt-in web search snippets fed into a local LLM must be treated as untrusted data vulnerable to indirect prompt injection. Every boundary validates independently and fails closed.

4. **Local AI should never become a shadow telemetry or exfiltration channel.** Inference (`agora-llm.service`) runs completely offline with `PrivateNetwork=yes` over `/run/agora-llm/llm.sock` under a dedicated user blocked from node keys, mail, sites, VPN, Wi-Fi, and `.onion` keys. Web search is **strictly OFF by default**, single-shot (auto-resetting off after Send), and routed exclusively through a local zero-TCP SearXNG instance inside `agora-ns`.

### Assets We Protect (`v0.05`)

| Asset | Location | Ownership / Mode | Sensitivity |
| :--- | :--- | :--- | :--- |
| Node Ed25519 Private Key | `/var/lib/agora/node/secret.key` | `agora-net:agora` (`0600`) | **Critical** — Full node identity, mail, bundle, discovery & site signing key |
| Tor v3 `.onion` Service Keys | `/var/lib/agora/onion/*` | `root` / `debian-tor` (`0700`) | **Critical** — Private Ed25519 onion service identity keys |
| Saved WireGuard VPN Profiles | `/var/lib/agora/vpn/profiles/*` | `root:root` (`0700` dir / `0600` files) | **Critical** — VPN private keys & endpoint credentials |
| Saved Wi-Fi Profiles & PSKs | `/var/lib/agora/wifi/networks.json` | `root:root` (`0600`) | **High** — Wireless network credentials |
| SearXNG Config & Secret Key | `/etc/searxng/settings.yml` | `agora-searxng:root` (`0600`) | **High** — Local SearXNG HMAC/session secret & engine configuration |
| Agora-Store Catalog (161 entries) | `/opt/agora/store/catalog.json` | `root:root` (`0644`) | **High** — Sole allowlist for privileged APT installs, systemd units & `bwrap` policies |
| Wine Compatibility Recipes (8 presets) | `/opt/agora/sandbox/wine-recipes.json` | `root:root` (`0644`) | **High** — Allowlisted text-only presets & safe Wine env hints |
| Built-In Published Service Scripts | `/opt/agora/services/agora_*.py` | `root:root` (`0755`) | **High** — Code executed by `agora-*.service` units |
| Published Service Data Stores | `/var/lib/agora/{drop,board,blog,gallery,wiki,poll,git,bookmarks}` | `agora-svc-<slug>:agora` (`2770` rw) / `agora:agora-svc-<slug>` (`2750` ro) | **Medium–High** — Isolated per-service dead-drop inbox, SQLite DBs, local blogs/galleries/repos |
| Node Card Public Snapshot | `/var/lib/agora/card/snapshot.json` | `agora-net:agora-svc-card` (`0640` in `2750` dir) | **Low** — Public-only profile & enabled QUIC services snapshot |
| Discovery Config | `/var/lib/agora/discovery/config.json` | `agora-net:agora` (`0660` in `0750` dir) | **Medium** — Opt-in flag, bootstrap tickets & `Private Client` lock |
| Feed Cache & Imported Cards | `~/.local/share/agora/{feeds.db,imported-cards/}` | `agora:agora` (`0600` / `0750`) | **Low–Medium** — Plain-text feed cache & verified sneakernet cards |
| Local AI Weights, Voices & Config | `/var/lib/agora/llm/{models,whisper,voices,kokoro}/`, `config.json`, `manifest.json` | `root:agora` (`2770` dirs) | **Medium** — Large model weights & runtime selection (scrubbed before `.ova` export) |
| Local Docs RAG Index | `~/.cache/agora-assistant/docs.db` | `agora:agora` (`0644`/`0600`) | **Low–Medium** — Local FTS5 index derived from `/opt/agora/docs/` |
| Private Mail Inbox/Outbox | `/var/lib/agora/mail/mail.db` | `agora-net:agora` (`0750` dir) | **High** — Signed dead-drops & customer orders |
| Site SQLite Databases | `/var/lib/agora/sites/*.db` | `agora-net:agora` (`0750` dir) | **Medium–High** — Private `owner_or_author` orders & mod logs |
| Published Service Registry | `/var/lib/agora/services/services.json` | `agora-net:agora` (`2770` dir / `0660` file) | **Medium** — Controls which `/run/agora-services/` apps are exposed |
| Per-App Sandbox Profiles | `~/.agora-sandboxes/<app-id>` | `agora:agora` (`0700`) | **Medium–High** — Isolated app data (e.g., KeePassXC vaults, qBittorrent state) |
| Persistent Wine Prefixes | `~/.agora-wine-prefixes/<name>` | `agora:agora` (`0700`) | **Medium–High** — Isolated Windows app state & registry hives |
| Pinned Tor Signing Keyring | `/usr/share/keyrings/tor-browser-developers.gpg` | `root:root` (`0644`) | **High** — Root of trust for on-demand Tor Browser downloads |
| Host `/home` Files | `/home/<user>` (excluding `~/Agora`) | `agora:agora` | **High** — Completely invisible to `agora-daemon`, `agora-llm`, `agora-searxng`, `bwrap` & `agora-wine` |
| Live Physical MAC Address | Wireless hardware | Kernel | **Medium** — Mitigated via random MAC default |

## 2. Trust Boundaries (`v0.05`)

```text
  [ Untrusted Internet / Clearnet / Tor Network / Remote Post-Quantum QUIC Peers ]
                      │
                      ▼  (Physical NIC / Hotplugged USB Wi-Fi wiphy inside agora-ns ONLY)
  ┌─────────────────────────────────────────────────────────────────────────┐
  │  Boundary 1: agora-ns + inet agora_filter (nftables)                    │
  │  - Default-drop INPUT/FORWARD; ZERO open TCP listening ports            │
  │  - Optional BYO WireGuard tunnel (agora-vpn) + kill switch + DNS guard  │
  │  - Optional Tor v3 .onion mirror (agora-onion.service, RO /run/svc)     │
  │  - Isolated /etc/netns/agora-ns/resolv.conf                             │
  │  - Process-scoped egress: `agora-connect <cmd>`                         │
  │      ├─ `agora-connect firefox-esr [--ephemeral]` (Firejail + AppArmor) │
  │      ├─ `agora-connect tor` (GPG-verified Tor Browser + exit auto-scrub)│
  │      └─ `agora-connect store-bwrap <args>` (priv-drop -> /usr/bin/bwrap)│
  │                                                                         │
  │  ┌─────────────────────────────────┐  ┌──────────────────────────────┐  │
  │  │ Boundary 2: agora-daemon        │  │ Boundary 2B: agora-searxng   │  │
  │  │ (iroh 2.0.0 / X25519MLKEM768)   │  │ (agora-searxng:agora)        │  │
  │  │ - systemd (3.3 OK, empty caps)  │  │ - gunicorn 1w/4t, ZERO TCP   │  │
  │  │ - RO bind: /var/lib/agora/public│  │ - InaccessiblePaths: blocks  │  │
  │  │ - ALPN b"agora/1" + b"agora/    │  │   ALL node/mail/sites/llm/   │  │
  │  │   svc/1" (SO_PEERCRED) + PEX    │  │   vpn/wifi/.onion & /run/*   │  │
  │  └────────┬───────────────┬────────┘  └──────────────┬───────────────┘  │
  └───────────┼───────────────┼──────────────────────────┼──────────────────┘
              │               │                          │
  /run/agora/daemon.sock  /run/agora/svc-bridge.sock  /run/agora-searxng/searxng.sock
  & /run/agora-services/<slug>/<slug>.sock (2750)     (0750 dir, agora-searxng:agora)
              │               │                          │
  ┌───────────▼───────────────▼──────────────────────────▼──────────────────┐
  │  Boundary 3: Root Desktop Namespace (inet agora_root_cage)              │
  │  - Priority -10 default-drop INPUT/OUTPUT/FORWARD (lo accepted ONLY)    │
  │  - Offline-by-default desktop apps + bwrap sandboxes                    │
  │                                                                         │
  │  ┌─────────────────────────────────┐  ┌──────────────────────────────┐  │
  │  │ Boundary 3A: Air-Gapped Web Apps│  │ Boundary 3B: Agora-Store(150)│  │
  │  │ - 10 Agora Services (dedicated  │  │ - bwrap per-app $HOME        │  │
  │  │   agora-svc-* users, AF_UNIX,   │  │ - Optional --nested-x11      │  │
  │  │   PrivateNet, InaccessiblePaths)│  │   Xephyr + Wayland guard     │  │
  │  │ - Third-party: www-data (3770)  │  │ - net_mode: none | agora-ns  │  │
  │  └─────────────────────────────────┘  └──────────────────────────────┘  │
  │                                                                         │
  │  ┌─────────────────────────────────┐  ┌──────────────────────────────┐  │
  │  │ Boundary 3C: agora-llm.service  │  │ Boundary 3D: agora-wine      │  │
  │  │ (agora-llm:agora, PrivateNet)   │  │ (unpriv bwrap, --unshare-net)│  │
  │  │ - /run/agora-llm/llm.sock ONLY  │  │ - NO /home/agora, ~/Agora,   │  │
  │  │ - Blocks node/mail/sites/vpn/   │  │   keys or /run/agora* socks  │  │
  │  │   wifi/.onion secrets           │  │ - Z: stripped; D:\=/in,      │  │
  │  │ - agora_tray.py (Docs RAG +     │  │   opt E:\=/out; --nested-x11 │  │
  │  │   single-shot amber Web toggle) │  │ - Curated wine-recipes.json  │  │
  │  └─────────────────────────────────┘  └──────────────────────────────┘  │
  │                                                                         │
  │  ┌───────────────────────────────────────────────────────────────────┐  │
  │  │ Boundary 4: Agora Portal (PyQt6 + QtWebEngine, host == 127.0.0.1) │  │
  │  │ - MediaBridge (127.0.0.1:ephem, [SITE] cap tokens + strict CSP)   │  │
  │  │ - ServiceProxyManager (127.0.0.1:<port> per (ticket, slug) origin)│  │
  │  │ - Feeds (Expat XML), Bundles (.agorapkg), AuditDialog, Discovery  │  │
  │  │     └─► Boundary 5: Untrusted Remote HTML/CSS/JS/XML/Archives     │  │
  │  └───────────────────────────────────────────────────────────────────┘  │
  └─────────────────────────────────────────────────────────────────────────┘
```

## 3. Enforced Mitigations by Subsystem (`v0.05`)

### 3.1 Network Isolation, Backports Hotplug & `agora-connect`

* **Root Loopback-Only Firewall (`inet agora_root_cage`):** Hooks `input`, `output`, `forward` at `priority -10` with `policy drop`, accepting only `lo`. Persists via `/etc/nftables.conf` include and `agora-root-lockdown.service` at `sysinit.target`.
* **Kernel Sysctls:** `ip_forward = 0`, `forwarding = 0`, `accept_ra = 0`, `autoconf = 0` in the root namespace.
* **Pre-DHCP Cage Ordering:** `agora-ns.nft` loads *before* any primary interface moves into `agora-ns` or runs DHCP.
* **Backports Kernel & Live Hotplug `wiphy` Sweeping:** Debian 13 `trixie-backports` kernel/firmware with `udev` (`99-agora-net-cage.rules`) + `systemd` sweeping via `agora-sweep-nics.sh`. Wi-Fi radios move atomically by `phy80211` (`iw phy <phy> set netns name agora-ns`). Missing `agora-ns` or `iw` fails closed (`DOWN` in root).
* **Controlled Clearnet Gateway (`agora-connect`):** Executes *only* the requested process inside `agora-ns`, including Firejail-wrapped `firefox-esr [--ephemeral]` (default desktop launcher diverted via `dpkg-divert`, styled with `/usr/share/icons/hicolor/scalable/apps/agora-firefox.svg`).

### 3.2 Zero-Bloat GPG-Verified Caged Tor Browser (`agora-connect tor`)

* Fetches the official Tor Project release manifest inside `agora-ns` and verifies `.tar.xz` against `.asc` in an ephemeral `0700` `GNUPGHOME` using `--no-default-keyring --keyring /usr/share/keyrings/tor-browser-developers.gpg --verify`.
* Foreground-attached execution inside `agora-ns` with automatic post-exit `ghost-me` sanitization logged to `journalctl -t agora-tor`.
* `agora-golden-wipe.sh` scrubs downloaded Tor bundles prior to image export while keeping `/usr/share/keyrings/tor-browser-developers.gpg` intact.

### 3.3 Air-Gapped Service Publisher & Per-Service Isolation (`agora_services.py`, `sysusers-agora-services.conf` — Track 2)

* **Air-Gapped Execution:** Hosted web apps run in the root namespace under `inet agora_root_cage` (`lo`-only) with zero clearnet egress and zero listening TCP ports inside `agora-ns`.
* **Dedicated `agora-svc-*` Users & Anti-Squat Subdirectories (Track 2):** All 10 built-in services run under dedicated non-login `agora-svc-{paste,drop,board,card,blog,gallery,wiki,poll,git,links}` users with supplementary group `agora-svc` only (excluded from group `agora`). Persistent `2750 agora-svc-<slug>:agora-svc` subdirectories (`/run/agora-services/<slug>/<slug>.sock`) prevent sibling socket squatting even while services are stopped.
* **`SO_PEERCRED` Verification & Strict Validation:** `agora_services.py` enforces `^[a-z0-9][a-z0-9-]{0,47}$`, rejects symlinks, verifies `S_ISSOCK`, verifies the listening peer's UID via `SO_PEERCRED`, caps `agora/svc/1` handshakes at `2048` bytes (`10s` timeout), checks `_blocked_comms_ids()`, gates `quic_disabled` services consistently (including on `self` tickets), and enforces `64` concurrent streams per connection (`300s` idle timeout).
* **Public-Only `agora-card` Snapshot:** `agora-card` reads only `/var/lib/agora/card/snapshot.json` (`agora-net:agora-svc-card 0640`), written atomically by `agora-daemon`, removing all need for `agora-card` to access `/var/lib/agora/node/profile.json` or `services.json`.
* **Per-Service Browser Origin Isolation (`service_proxy.py`):** Ephemeral `127.0.0.1:<port>` origin per active `(ticket, slug)` session, keeping `AgoraWebPage`'s `host == "127.0.0.1"` guard intact.

### 3.4 Built-In Zero-TCP Published Services (`services/agora_*.py`)

All 10 custom Agora services (`agora-paste`, `agora-drop`, `agora-board`, `agora-card`, `agora-blog`, `agora-gallery`, `agora-wiki`, `agora-poll`, `agora-git`, `agora-bookmarks`) share a uniform defense-in-depth posture:

* **Systemd Containment (Hardened in `v0.05` Track 2):** Every unit runs as its dedicated `agora-svc-<slug>` user and enforces `PrivateNetwork=yes`, `RestrictAddressFamilies=AF_UNIX`, `RestrictNamespaces=yes`, empty capabilities, `NoNewPrivileges=yes`, `ProtectSystem=strict`, `ProtectHome=yes`, `PrivateTmp=yes`, `UMask=0007`, and `InaccessiblePaths=` blocking node keys, mail, sites, VPN, Wi-Fi, Tor, LLM, backups, and all sibling service directories.
* **Zero-JS & Strict Security Headers:** Every HTML response sends `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'` (adding `form-action 'self'` or `img-src 'self'` only where needed), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store`.
* **Service-Specific Bounds & Validation:**
  * `agora-paste`: RAM-only storage (max 200 pastes, 256 KB/paste); burn-after-read requires an explicit `POST`.
  * `agora-drop`: Upload-only quarantine inbox (16 MB/file, 256 MB total quota, filename sanitization, never served back publicly) using Python 3.13 stdlib `email.parser.BytesParser`; outbox downloads enforce `Path.resolve().is_relative_to()` and `Content-Disposition: attachment`.
  * `agora-gallery`: Raster images only (`.png`, `.jpg`, `.jpeg`, `.webp`, `.gif`, 20 MB cap); `.svg` excluded.
  * `agora-git`: Strictly read-only `/usr/bin/git` calls with `shell=False`, regex-validated repo names and commit hashes, `..` path rejection, `--` argument separators, and 512 KB diff/blob truncation.
  * `agora-bookmarks`: URL scheme allowlist (`agora://`, `http://`, `https://` only — blocks `javascript:` and `data:` URIs).
  * `agora-board`, `agora-wiki`, `agora-poll`, `agora-bookmarks`: Parameterized SQLite queries (WAL mode), strict row/length/payload caps, and `html.escape()`.

### 3.5 Tor v3 `.onion` Service Mirroring (`agora-onion` & `agora-onion.service`)

* **Zero-TCP Host Posture & Write Drop (`v0.05`):** Stock `nginx.service` and `tor.service` default units remain masked/disabled. `agora-onion.service` runs inside `agora-ns`, forwards Tor v3 Hidden Services strictly to `/run/agora-services/`, and in `v0.05` drops `/run/agora-services` from `ReadWritePaths`.
* **Narrow Sudoers Boundary (`agora-onion.sudoers`):** Permits only `sync`, `sync --json`, `status`, `status --json`, or `purge *`.
* **Golden-Image Key Hygiene:** `agora-golden-wipe.sh` disables `agora-onion.service` and scrubs `/var/lib/agora/onion/*`, `/var/lib/agora-onion/*`, and `/run/agora-onion/*`.

### 3.6 `Agora-Store`, `bubblewrap` Sandboxing & Nested `Xephyr` (`agora-store-ctl`, `agora-launch`, `agora-connect store-bwrap` — Track 1)

* **Fail-Closed Root-Owned Allowlist (161 Entries):** Both `agora-store-ctl` and `agora-launch` (`#!/usr/bin/python3 -I`) `lstat()` `/opt/agora/store/catalog.json` and refuse execution if it is not a regular file owned by `uid 0` or is group/world-writable. `agora-launch` also validates `/usr/bin/bwrap`, `/usr/bin/Xephyr`, and `/usr/local/bin/agora-connect` as root-owned non-writable executables.
* **Polkit-Gated Privileged Operations (`org.agora.store.policy`):** Mutating actions (`refresh`, `install`, `remove`, `update`, `sync-desktop`) require `auth_admin_keep` via `pkexec /usr/local/sbin/agora-store-ctl`; read-only `status` runs unprivileged.
* **Mandatory Sandboxed `.desktop` Overrides:** Writes overrides into `/usr/local/share/applications/` rewriting `Exec=` and `TryExec=` to `/usr/local/bin/agora-launch <app-id>`, forcing `DBusActivatable=false`, and tagging `X-Agora-Store-Managed=true`.
* **Zero-Shell `bwrap`, Nested `Xephyr` & Wayland Guard (Track 1):**
  * Unshares PID/UTS/cgroup, clears environment (`--clearenv`), blanks `DBUS_SESSION_BUS_ADDRESS`, isolates `/tmp` and `/run` (`0700` `/run/user/<uid>`), and bind-mounts `~/.agora-sandboxes/<app-id>` over `$HOME`.
  * When `WAYLAND_DISPLAY` is set, X11 sockets, `DISPLAY`, and `XAUTHORITY` are omitted unless a catalog entry explicitly sets `"xwayland": true`; malformed `DISPLAY` values fail closed.
  * Optional `--nested-x11` (or catalog `"nested_x11": true`) runs GUI apps inside `/usr/bin/Xephyr` (`:100`–`:199`, `-nolisten tcp`, `-noreset`, `-br`, `-extension MIT-SHM`, `PR_SET_PDEATHSIG`, ephemeral `0600` `FamilyWild` `MIT-MAGIC-COOKIE-1` cookie in `/run/user/<uid>/agora-xephyr-*`, `--unshare-ipc`).
* **Privilege-Dropping `agora-ns` Handoff (`agora-connect store-bwrap`):** Enters `agora-ns`, drops back to the desktop user via `runuser -u "$TARGET_USER"`, scrubs `SUDO_*`, and `exec`s `/usr/bin/bwrap` exclusively.

### 3.7 Encrypted Identity Backup & Restore (`agora-backup` & `org.agora.backup.policy`)

* Export, inspection, and restoration of node identity keys and state require explicit `auth_admin` Polkit authentication via `/usr/local/sbin/agora-backup`.

### 3.8 Daemon, Post-Quantum Cryptography, `[SITE]` Engine, Wi-Fi & VPN

* **Post-Quantum Transport (`iroh` `2.0.0` / Rust `1.7.0`, Track 4):** `/opt/agora/venv` pins PyPI `iroh==2.0.0` bundling Rust `iroh 1.7.0` with hybrid post-quantum `X25519MLKEM768` (`ml-kem`) TLS key exchange and `noq`.
* **`agora-daemon.service`:** Empty capabilities, `NoNewPrivileges=true`, `ProtectSystem=strict`, `ProtectHome=read-only`, `PrivateTmp=true`, `RestrictNamespaces=true`, `UMask=0027`, `3.3 OK`, plus `key-guard.conf` and atomic `load_or_create_key()` self-healing.
* **Cryptography:** Persistent Ed25519 `secret.key` (`0600`), canonically signed `v2` mail envelopes, QUIC `remote_id`-bound chat, and host-bound `site_submit` signatures (`±300s` clock skew, replay protection).
* **`agora_sites.py` & `media_bridge.py`:** Zero raw SQL, isolated SQLite in `/var/lib/agora/sites/`, capability-scoped `window.agora`, strict CSP, and EXIF-stripped magic-byte image validation (no SVG).
* **`agora-wifi` & `agora-vpn`:** `python3 -I`, `shell=False`, narrow sudoers, `stdin`-only PSKs, random MAC default, WireGuard `nftables` kill switch, and `/etc/dhcpcd.exit-hook` DNS-leak protection.

### 3.9 Isolated Native Wine Runner, Nested `Xephyr` & JSON Recipes (Tracks 1 & 5)

* **On-Demand Polkit Installation (`org.agora.wine.policy`):** `pkexec /usr/local/sbin/agora-wine-ctl {install-64|install-32-only|install-both|remove}` enforces hardcoded package allowlists, `--no-install-recommends`, conflicting-arch refusal guards, and direct `ip netns exec agora-ns` execution via trusted root-owned `/usr/sbin/ip` or `/usr/bin/ip`.
* **Offline-Only `bubblewrap` Containment & Drive Isolation:** Refuses `uid/euid 0`, hard-codes `--unshare-net`, `--unshare-pid`, `--unshare-uts`, `--unshare-cgroup-try`, `--die-with-parent`, `--new-session`, `--clearenv`, blanks `DBUS_SESSION_BUS_ADDRESS`, and leaves `/home/agora`, `~/Agora`, `secret.key`, and `/run/agora*` unmounted. `agora-wine-entry` strips `dosdevices/z:` on every run, stages `D:\` (`/in`) and optional `E:\` (`/out`), enforces `WINEDLLOVERRIDES="mscoree,mshtml,winemenubuilder.exe="`, and flushes `wineserver -w`/`-k` on `SIGINT`/`SIGTERM`.
* **Nested `Xephyr` (`--nested-x11`, Track 1) & Curated JSON Recipes (`wine-recipes.json`, Track 5):** Supports `--nested-x11` (same hardened Xephyr model as `agora-launch`) and root-owned `/opt/agora/sandbox/wine-recipes.json` (`0644`, `<= 256 KiB`, strict schema, duplicate-key & symlink rejection). Allowlisted `env` keys (`WINEDLLOVERRIDES`, `PULSE_LATENCY_MSEC`, `WINE_LARGE_ADDRESS_AWARE`, `WINEDEBUG`, `LIBGL_ALWAYS_SOFTWARE`, `MESA_GL_VERSION_OVERRIDE`) cannot override `mscoree`, `mshtml`, or `winemenubuilder(.exe)`.
* **Launcher GUI Safety (`agora_wine_gui.py`, `agora-wine.desktop`):** Pre-populates `.exe`/`.msi` without auto-executing, uses `QProcess` argument arrays (`shell=False`), refuses root, and renders logs strictly via `appendPlainText`.

### 3.10 Local Unix-Socket AI Assistant, Voice Pipeline, Docs RAG & Local SearXNG

* **Offline Inference Containment (`agora-llm.service`):** Runs as `agora-llm:agora` with `PrivateNetwork=yes`, `RestrictAddressFamilies=AF_UNIX`, `ProtectSystem=strict`, and `InaccessiblePaths=` blocking node/mail/sites/VPN/Wi-Fi/`.onion` secrets. Exposes `/run/agora-llm/llm.sock` only (zero TCP ports).
* **Polkit-Gated Controller (`agora-llm-ctl`, `agora-llm-setup-gpu`):** `#!/usr/bin/python3 -I` under `org.agora.llm.policy` (`auth_admin_keep`), full `/usr/local/bin/agora-connect` paths, and pinned SHA-256 for `gemma-4-E4B-it-Q4_K_M.gguf`.
* **Local Single-User SearXNG Isolation (`agora-searxng.service`):** Runs `gunicorn` (`1w/4t`) as `agora-searxng:agora` inside `agora-ns` bound strictly to `/run/agora-searxng/searxng.sock` (zero TCP ports, zero query-time `sudo`), blocking all `/var/lib/agora/*` and `/run/{agora,agora-services,agora-llm}` paths.
* **Hardened Search Client & Prompt-Injection Defenses (`agora_web_search.py`, `agora_tray.py`):** Single-shot amber `Web` toggle (default OFF, auto-resets OFF after Send), `1 MiB` JSON cap, `http://`/`https://` scheme filter, `<web_results>...</web_results>` delimiters, and `setOpenExternalLinks(False)`.

### 3.11 Self-Audit CLI, Hardened Feeds, Signed `.agorapkg` Bundles & Opt-In Discovery (Tracks 3, 6, 7 & 8)

* **Read-Only Self-Audit (`agora-audit`, `org.agora.audit.policy`, `audit_dialog.py`):** Zero-write CLI verifying cages, sysctls, TCP listeners, `catalog.json`, `agora-daemon` exposure/`secret.key`, Track 2 isolation, Wine `dosdevices/z:`, and `iroh` version, with `PKEXEC_UID` desktop lookup.
* **Hardened Atom/RSS Feeds (`agora_feeds.py`, `feeds_tab.py`):** Polls strictly over `/run/agora/svc-bridge.sock` (`agora/svc/1`), `512 KiB` cap, `3xx` redirect rejection, hardened stdlib `xml.parsers.expat` (DTDs/entities rejected; no `ElementDeclHandler` for **CVE-2026-4224** mitigation; depth `24`, elements `4000`, UTF-8/ASCII only), plain-text HTML stripping, `agora://ui/` link blocking, and `all`/`comms` blocklist + `Private Client` / offline enforcement.
* **Signed Offline Bundles (`agora-bundle`, `bundle_sign`, `bundle_dialog.py`):** `.agorapkg` (`agorapkg-v1`) stores `manifest.json` first and raw 64-byte `manifest.sig` second inside deterministic gzip-tar. `bundle_sign` signs only canonical manifests prefixed with `AGORA-BUNDLE-v1\x00` matching `endpoint_id`. Enforces `32 MiB`/`64 MiB`/`500`-file caps, regular-file-only tar members, exact manifest↔tar equality, magic-byte validation, `.svg`/`.svgz` and disguised SVG rejection, zero `+x` bits, and blocklist checks.
* **Opt-In `agora-card` Discovery (`agora_discovery.py`, `discovery_dialog.py`):** Strictly OFF by default and hard-locked OFF under `Private Client`. Uses domain-separated `agora-disc-v1` Ed25519 announcements (`AGORA-DISC-v1\x00`) bound to `ticket -> endpoint_id`, excluding `.onion` addresses, with TTL/clock-skew/replay checks, sliding-window rate limits, and blocklist filtering. `agora/1` PEX gossip and optional LAN multicast (`239.255.77.88:44788`) work without central servers; optional BEP-5 Mainline DHT is OFF by default with explicit IP disclosure.

## 4. Explicit Non-Goals & Known Limitations (`v0.05`)

1. **Agoranet (`iroh` QUIC), Discovery & SearXNG Clearnet Queries Are Not Anonymity Networks:** Direct QUIC peers and SearXNG upstream search engines may see your exit IP unless using `agora-vpn` (WireGuard), Tor v3 `.onion` mirroring (`agora-onion`), or `agora-connect tor`. Opting into `agora-card` discovery publishes your `EndpointTicket` (IP/relay metadata); optional BEP-5 Mainline DHT also sends your exit IP and UDP port to public DHT nodes.
2. **Untrusted Remote Web Apps in `agora://service/`:** Raw HTTP responses stream straight into an isolated `127.0.0.1:<port>` Chromium origin without `[SITE]` CSP injection. `AgoraWebPage` blocks external `http`/`https` navigation and `inet agora_root_cage` blocks clearnet egress, but arbitrary JS still runs inside that renderer origin (subject to Chromium's sandbox).
3. **X11 Shared Display vs. Optional Nested `Xephyr`:** Default `Shared :0` GUI launches share host X11 `:0` (and omit `--unshare-ipc` for MIT-SHM). Optional `--nested-x11` isolates host `:0` windows, clipboard, and unfocused keystrokes (focused input inside Xephyr still reaches the app). Full Wayland migration remains deferred (~2027/2028). Opting into `--audio` exposes PipeWire/Pulse sockets, and `--gpu` exposes `/dev/dri`.
4. **Custom Third-Party Services:** All 10 built-in services are isolated off `agora-net` under dedicated `agora-svc-*` users and `2750` subdirectories (Track 2). Third-party apps (e.g., `demo-service` on Nginx) still share `3770 root:agora-svc` unless configured with `owner_user` and a dedicated subdirectory.
5. **LLM Indirect Prompt Injection & Unpinned Secondary Hashes:** Quantized models (`Gemma 4 E2B`/`E4B`) remain susceptible to indirect prompt injection despite `<web_results>` delimiter framing. Always inspect copied terminal commands before running them. Secondary AI/voice download hashes remain unpinned until verified.
6. **Single-User SearXNG (`limiter: false`) & Shared `settings.yml` Key Rotation:** Rotate or delete `/etc/searxng/settings.yml` before exporting a public `.ova` so imported VMs do not share a static `secret_key`.
7. **Host-Anchored Uptime & Plaintext Local Storage:** Local SQLite DBs and hosted services require the host to be online; use LUKS full-disk encryption on bare metal (codified in Track 10 `.iso`).
8. **General `agora-connect` & Root-Equivalent Helpers:** `agora-connect <cmd>`, `agora-wifi`, `agora-vpn`, `agora-onion`, `agora-backup`, `agora-audit`, `agora-store-ctl`, `agora-llm-ctl` / `agora-llm-setup-gpu`, and `agora-wine-ctl` cross privileged boundaries and remain top audit priorities.
9. **Pre-Beta VM Defaults:** The `.ova` ships with documented test credentials (`agora:agora`, root `agora`) without LUKS.

## 5. Priority Audit Targets (Help Us Break `v0.05`!)

1. **Track 1 — Nested `Xephyr` & Wayland Guard (`agora-launch`, `agora-wine`):**
   * Attempt Xephyr display-number races (`:100`–`:199`), cookie leaks in `/run/user/<uid>/agora-xephyr-*`, `PR_SET_PDEATHSIG` orphan Xephyr processes, or `DISPLAY` / `WAYLAND_DISPLAY` bypasses.
2. **Track 2 — Per-Service `agora-svc-*` Isolation & `SO_PEERCRED` (`agora_services.py`, `agora-*.service`, `agora_card.py`):**
   * Attempt cross-service reads, socket squatting in `/run/agora-services/<slug>/`, `SO_PEERCRED` bypasses, or leaking private fields into `/var/lib/agora/card/snapshot.json`.
3. **Track 3 & 4 — `agora-audit` & Post-Quantum `iroh 2.0.0`:**
   * Audit `agora-audit` under `pkexec` (`PKEXEC_UID` handling, read-only guarantee) and verify `iroh 2.0.0` hybrid `X25519MLKEM768` handshake and ALPN fallback behavior.
4. **Track 5 — Wine JSON Recipes (`wine-recipes.json`, `agora-wine`):**
   * Attempt schema/env-override bypasses to re-enable `mscoree`, `mshtml`, or `winemenubuilder(.exe)`, or symlink/TOCTOU races on `--prefix`, `--dir-ro`, `--share-out`, and `XAUTHORITY`.
5. **Track 6 — Atom/RSS Feeds (`agora_feeds.py`, `feeds_tab.py`):**
   * Fuzz the Expat XML parser (billion-laughs, quadratic blowup, CVE-2026-4224, encoding tricks, depth/element exhaustion), test `3xx` redirect handling, `agora://ui/` link injection, and `Private Client` / blocklist bypasses.
6. **Track 7 — Signed `.agorapkg` Bundles (`agora-bundle`, `bundle_sign`):**
   * Fuzz tar/gzip parsing (zip-bombs, tar-slip, symlinks, hardlinks, duplicate members, trailing garbage), test `bundle_sign` canonicalization/prefix confusion, and attempt disguised SVG or `+x` bit smuggling.
7. **Track 8 — Opt-In `agora-card` Discovery (`agora_discovery.py`):**
   * Test `agora-disc-v1` signature replay, clock-skew edge cases, PEX/LAN multicast flooding, `.onion` leakage, and `Private Client` lock bypasses.
8. **Built-In Services, 150-App `Agora-Store`, Local AI & SearXNG:**
   * Fuzz `agora_drop.py` multipart parsing, `agora_git.py` ref/path handling, `agora_blog.py`/`agora_wiki.py` Markdown rendering, `agora-connect store-bwrap` privilege drop, `agora-onion.sudoers` `purge *`, `agora-backup` tar extraction, `agora-llm.service` / `agora-searxng.service` `InaccessiblePaths`, and `<web_results>` prompt-injection framing.

## 6. Reporting Vulnerabilities

If you discover a security vulnerability, please **avoid posting weaponized exploits publicly before we can patch them**:

* Open a **private Security Advisory** on GitHub (or reach out directly to the maintainer via the repository profile).
* Include: affected file/component, exact reproduction steps (ideally on an isolated dual-VM `.ova` pair), expected vs. actual behavior, and impact assessment.
* Credit will gladly be given in release notes unless you prefer to stay anonymous.