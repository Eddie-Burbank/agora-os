# Agora OS — Threat Model & Security Audit Guide (`v0.03.3-prebeta`)

> **Status:** Pre-Beta (`v0.03.3-prebeta`) — **AVAILABLE NOW FOR TESTING / NOT YET INDEPENDENTLY AUDITED.**
> This document defines Agora OS's security goals, privilege and trust boundaries, enforced mitigations across all `v0.03.3` subsystems (5-layer network cage, `agora-vpn`, GPG-verified caged Tor Browser, the air-gapped Service Publisher, **10 custom zero-TCP Published Services**, Tor v3 `.onion` mirroring, encrypted identity backups, the **150-app `Agora-Store`** `bubblewrap` sandboxing stack, and the Phase 5 **Isolated Native Wine Runner**), explicit non-goals, and concrete attack surfaces where we invite security researchers and auditors to try to break the system.

## 1. Security Philosophy & Design Goals

Agora OS is built around three core threat assumptions:

1. **Ordinary desktop software leaks by default.** Rather than trusting desktop applications to stay quiet, the kernel locks the entire root namespace into a loopback-only firewall (`inet agora_root_cage`), confines all external networking to `agora-ns`, and isolates all 150 `Agora-Store` apps inside per-app `bubblewrap` (`bwrap`) sandboxes. Deliberate clearnet or Tor egress must pass through **`agora-connect`**, scoping network access strictly to the launched process.

2. **Hosted web applications will eventually be compromised.** Traditional self-hosting exposes a web app directly to the internet—so an RCE in Nginx, Node, PHP, or Python immediately gives an attacker outbound shells, lateral network scanning, and access to host secrets. Agora OS inverts this model: **hosted web apps run air-gapped in the offline host namespace** (and built-in Agora services additionally enforce `PrivateNetwork=yes`), bound exclusively to `/run/agora-services/<slug>.sock` with zero clearnet egress and zero access to node keys or daemon IPC—whether served over `iroh` QUIC or mirrored over Tor v3 `.onion`.

3. **Peer-to-peer networks must treat every remote node as hostile.** Remote peers may send malformed JSON, oversized payloads, path traversals, symlinks, spoofed handles, XSS/SVG payloads, replayed signatures, cross-origin attacks, or stream floods. Every boundary validates independently and fails closed.

### Assets We Protect

| Asset | Location | Ownership / Mode | Sensitivity | 
| ----- | ----- | ----- | ----- | 
| Node Ed25519 Private Key | `/var/lib/agora/node/secret.key` | `agora-net:agora` (`0600`) | **Critical** — Full node identity, mail & site signing key | 
| Tor v3 `.onion` Service Keys | `/var/lib/agora/onion/*` | `root` / `debian-tor` (`0700`) | **Critical** — Private Ed25519 onion service identity keys | 
| Saved WireGuard VPN Profiles | `/var/lib/agora/vpn/profiles/*` | `root:root` (`0700` dir / `0600` files) | **Critical** — VPN private keys & endpoint credentials | 
| Saved Wi-Fi Profiles & PSKs | `/var/lib/agora/wifi/networks.json` | `root:root` (`0600`) | **High** — Wireless network credentials | 
| Agora-Store Catalog (161 entries) | `/opt/agora/store/catalog.json` | `root:root` (`0644`) | **High** — Sole allowlist for privileged APT installs, systemd units & `bwrap` policies | 
| Built-In Published Service Scripts | `/opt/agora/services/agora_*.py` | `root:root` (`0755`) | **High** — Code executed by `agora-*.service` units | 
| Published Service Data Stores | `/var/lib/agora/{drop,board,blog,gallery,wiki,poll,git,bookmarks}` | `agora-net:agora` (`0770`/`0775`) | **Medium–High** — Private dead-drop inbox, SQLite DBs, local blogs/galleries/repos | 
| Private Mail Inbox/Outbox | `/var/lib/agora/mail/mail.db` | `agora-net:agora` (`0750` dir) | **High** — Signed dead-drops & customer orders | 
| Site SQLite Databases | `/var/lib/agora/sites/*.db` | `agora-net:agora` (`0750` dir) | **Medium–High** — Private `owner_or_author` orders & mod logs | 
| Published Service Registry | `/var/lib/agora/services/services.json` | `agora-net:agora` (`2770` dir / `0660` file) | **Medium** — Controls which `/run/agora-services/*.sock` apps are exposed | 
| Per-App Sandbox Profiles | `~/.agora-sandboxes/<app-id>` | `agora:agora` (`0700`) | **Medium–High** — Isolated app data (e.g., KeePassXC vaults, qBittorrent state) | 
| Persistent Wine Prefixes | `~/.agora-wine-prefixes/<name>` | `agora:agora` (`0700`) | **Medium–High** — Isolated Windows app state & registry hives | 
| Pinned Tor Signing Keyring | `/usr/share/keyrings/tor-browser-developers.gpg` | `root:root` (`0644`) | **High** — Root of trust for on-demand Tor Browser downloads | 
| Host `/home` Files | `/home/<user>` (excluding `~/Agora`) | `agora:agora` | **High** — Completely invisible to `agora-daemon` & `bwrap` sandboxes | 
| Live Physical MAC Address | Wireless hardware | Kernel | **Medium** — Mitigated via random MAC default | 

## 2. Trust Boundaries (`v0.03.3`)

```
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
  │  ┌───────────────────────────────────────────────────────────────────┐  │
  │  │ Boundary 2: agora-daemon (agora-net:agora + supp group agora-svc) │  │
  │  │ - systemd hardening (3.3 OK, empty caps, ProtectSystem=strict)    │  │
  │  │ - Read-only bind mount: /var/lib/agora/public                     │  │
  │  │ - ALPN b"agora/1": Ed25519 RPCs, files, mail, chat, [SITE] engine │  │
  │  │ - ALPN b"agora/svc/1": raw QUIC stream splice + blocklist check   │  │
  │  └─────────────┬─────────────────────────────────────┬───────────────┘  │
  └────────────────┼─────────────────────────────────────┼──────────────────┘
                   │                                     │
   /run/agora/daemon.sock (0660 agora)     /run/agora/svc-bridge.sock (0660 agora)
   & /run/agora-services/*.sock (3770 agora-svc)         │
                   │                                     │
  ┌────────────────▼─────────────────────────────────────▼──────────────────┐
  │  Boundary 3: Root Desktop Namespace (inet agora_root_cage)              │
  │  - Priority -10 default-drop INPUT/OUTPUT/FORWARD (lo accepted ONLY)    │
  │  - Offline-by-default desktop apps + bwrap Agora-Store sandboxes        │
  │                                                                         │
  │  ┌───────────────────────────────────┐  ┌─────────────────────────────┐ │
  │  │ Boundary 3A: Air-Gapped Web Apps  │  │ Boundary 4: Agora Portal    │ │
  │  │ - 10 Agora Services (PrivateNet)  │  │ - PyQt6 + QtWebEngine       │ │
  │  │ - nginx-light / Node / Python / Go│  │ - Loopback nav guard:       │ │
  │  │ - ZERO clearnet egress            │  │   host == "127.0.0.1" ONLY  │ │
  │  │ - Binds /run/agora-services/      │  │                             │ │
  │  │         <slug>.sock               │  │  ┌───────────────────────┐  │ │
  │  └───────────────────────────────────┘  │  │ MediaBridge (127.0.0.1│  │ │
  │                                         │  │ :ephem) — [SITE] cap  │  │ │
  │  ┌───────────────────────────────────┐  │  │ tokens + CSP          │  │ │
  │  │ Boundary 3B: Agora-Store (150)    │  │  ├───────────────────────┤  │ │
  │  │ - bubblewrap (bwrap) per-app $HOME│  │  │ ServiceProxyManager   │  │ │
  │  │ - No host D-Bus; isolated /tmp    │  │  │ (127.0.0.1:<port> per │  │ │
  │  │ - net_mode: none | agora-ns |     │  │  │ (ticket, slug) origin)│  │ │
  │  │             svc-bridge            │  │  └───────────┬───────────┘  │ │
  │  └───────────────────────────────────┘  │              ▼              │ │
  │                                         │  ┌───────────────────────┐  │ │
  │                                         │  │ Boundary 5: Untrusted │  │ │
  │                                         │  │ Remote HTML/CSS/JS    │  │ │
  │                                         │  └───────────────────────┘  │ │
  │                                         └─────────────────────────────┘ │
  └─────────────────────────────────────────────────────────────────────────┘

```

## 3. Enforced Mitigations by Subsystem

### 3.1 Network Isolation, Backports Hotplug & `agora-connect`

* **Root Loopback-Only Firewall (`inet agora_root_cage`):** Hooks `input`, `output`, `forward` at `priority -10` with `policy drop`, accepting only `lo`. Persists via `/etc/nftables.conf` include and `agora-root-lockdown.service` at `sysinit.target`.

* **Kernel Sysctls:** `ip_forward = 0`, `forwarding = 0`, `accept_ra = 0`, `autoconf = 0` in the root namespace.

* **Pre-DHCP Cage Ordering:** `agora-ns.nft` loads *before* any primary interface moves into `agora-ns` or runs DHCP.

* **Backports Kernel & Live Hotplug `wiphy` Sweeping:** Debian 13 `trixie-backports` kernel/firmware with `udev` (`99-agora-net-cage.rules`) + `systemd` sweeping via `agora-sweep-nics.sh`. Wi-Fi radios move atomically by `phy80211` (`iw phy <phy> set netns name agora-ns`). Missing `agora-ns` or `iw` fails closed (`DOWN` in root).

* **Controlled Clearnet Gateway (`agora-connect`):** Executes *only* the requested process inside `agora-ns`, including Firejail-wrapped `firefox-esr [--ephemeral]` (default desktop launcher diverted via `dpkg-divert`).

### 3.2 Zero-Bloat GPG-Verified Caged Tor Browser (`agora-connect tor`)

* Fetches the official Tor Project release manifest inside `agora-ns` and verifies `.tar.xz` against `.asc` in an ephemeral `0700` `GNUPGHOME` using `--no-default-keyring --keyring /usr/share/keyrings/tor-browser-developers.gpg --verify`.

* Foreground-attached execution inside `agora-ns` with automatic post-exit `ghost-me` sanitization logged to `journalctl -t agora-tor`.

* `agora-golden-wipe.sh` scrubs downloaded Tor bundles prior to image export while keeping `/usr/share/keyrings/tor-browser-developers.gpg` intact.

### 3.3 Air-Gapped Service Publisher (`agora_services.py`, `agora-publish`, `service_proxy.py`, `services_dialog.py`)

* **Air-Gapped Execution:** Hosted web apps run in the root namespace under `inet agora_root_cage` (`lo`-only) with zero clearnet egress and zero listening TCP ports inside `agora-ns`.

* **Group Isolation (`agora-svc` vs. `agora`):** `/run/agora-services` (`3770 root:agora-svc`, setgid + sticky bit) isolates hosted third-party servers (`www-data`) from `/var/lib/agora/node/secret.key`, `/var/lib/agora/mail/`, `/var/lib/agora/sites/`, and `/run/agora/daemon.sock`.

* **Strict Slug, Path & Symlink Validation:** Enforces `^[a-z0-9][a-z0-9-]{0,47}$`, rejects symlinks, verifies `S_ISSOCK`, caps `agora/svc/1` handshakes at `2048` bytes (`10s` timeout), checks `_blocked_comms_ids()`, gates `quic_disabled` services consistently (including on `self` tickets), and enforces `64` concurrent streams per connection (`300s` idle timeout).

* **Per-Service Browser Origin Isolation (`service_proxy.py`):** Ephemeral `127.0.0.1:<port>` origin per active `(ticket, slug)` session, keeping `AgoraWebPage`'s `host == "127.0.0.1"` guard intact.

### 3.4 Built-In Zero-TCP Published Services (`services/agora_*.py` — New in `v0.03.3`)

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

* **On-Demand Polkit Installation (`org.agora.wine.policy`):** Wine is not baked into the base `.ova`. Privileged install/removal runs via `pkexec /usr/local/sbin/agora-wine-ctl {install-64|install-32-only|install-both|remove}` (with `install-32` retained as a deprecated alias for `install-both`), enforcing hardcoded package allowlists, `--no-install-recommends`, and direct `ip netns exec agora-ns` execution via `/usr/sbin/ip` or `/usr/bin/ip` without nested `sudo` or changes to `inet agora_root_cage`.

* **Offline-Only `bubblewrap` Containment:** `agora-wine` refuses `uid/euid 0`, hard-codes `--unshare-net`, `--unshare-pid`, `--unshare-uts`, `--unshare-cgroup-try`, `--die-with-parent`, `--new-session`, and `--clearenv`, blanks `DBUS_SESSION_BUS_ADDRESS`, and leaves `/home/agora`, `~/Agora`, `/var/lib/agora/node/secret.key`, `/run/agora/*.sock`, `/run/agora-services/`, and `/run/agora-llm/` unmounted. Installed `wine64` / `wine32:i386` runtimes are checked via `/usr/bin/dpkg-query`.

* **Offline Prefix Defaults & Drive Isolation:** `WINEDLLOVERRIDES="mscoree,mshtml,winemenubuilder.exe="` suppresses Mono/Gecko download prompts and Linux desktop menu creation. `agora-wine-entry` strips `dosdevices/z:` on every run, staging only the requested `.exe`/`.msi` (or `--dir-ro` subfolder) at `D:\` (`/in`) and optional `--share-out` at `E:\` (`/out`). Forbidden-path rules reject system roots, `/home/agora`, `~/Agora`, and sensitive dotfiles.

* **RAM Caps, Prefix Hygiene & Opt-In Devices:** Disposable mode uses a RAM-capped `--size` `tmpfs` (default `min(2 GiB, max(512 MiB, ~40% MemAvailable))`) or `--scratch-disk` deleted on exit. Persistent prefixes (`~/.agora-wine-prefixes/<name>`) enforce `^[a-z0-9][a-z0-9_-]{0,31}$`, symlink/ownership/mode checks, `.agora-wine-arch` locking, and non-blocking `fcntl.flock` locks. `--audio` (PipeWire `pipewire-0` and PulseAudio `pulse/native`, excluding `pipewire-0-manager`) and `--gpu` (`/dev/dri`) are opt-in; `--no-x11` drops X11 and enables `--unshare-ipc`.

* **Launcher GUI Safety (`agora_wine_gui.py`, `agora-wine.desktop`):** Opening a `.exe`/`.msi` via Nemo/Cinnamon pre-populates the path without auto-executing. Subprocesses run via `QProcess` argument arrays (`shell=False`), root execution is refused, and dry-run/Wine logs render strictly as plain text (`appendPlainText`, no HTML).

## 4. Explicit Non-Goals & Known Limitations (`v0.03.3-prebeta`)

1. **Agoranet (`iroh` QUIC) Is Not an Anonymity Network:** Direct QUIC peers may see your exit IP unless using `agora-vpn` (WireGuard) or Tor v3 `.onion` mirroring (`agora-onion`) / `agora-connect tor`.

2. **Untrusted Remote Web Apps in `agora://service/`:** Raw HTTP responses stream straight into an isolated `127.0.0.1:<port>` Chromium origin without `[SITE]` CSP injection. `AgoraWebPage` blocks external `http`/`https` navigation and `inet agora_root_cage` blocks clearnet egress, but arbitrary JS still runs inside that renderer origin (subject to Chromium's sandbox).

3. **X11 Shared Display Socket Inside `bubblewrap`:** Because Debian 13 Cinnamon runs on X11 (`:0`), GUI apps launched via `agora-launch` bind `/tmp/.X11-unix/X0` (and omit `--unshare-ipc` to avoid MIT-SHM hangs). Under X11, a malicious GUI app inside `bwrap` could theoretically sniff or inject keystrokes into other X11 windows even though its filesystem and network are isolated. Full GUI isolation awaits Wayland or optional nested `Xephyr` support. The same X11 `:0` limitation applies to GUI Windows apps launched with `agora-wine` (unless `--no-x11` is passed, which also enables `--unshare-ipc`). `xserver-xephyr` is already installed on the base image for a future optional `--nested-x11` hardening pass, while a full Wayland migration is deferred to a later major release. Note that opting into `--audio` exposes the PipeWire/Pulse sockets (potentially including default microphone inputs if unmuted), and opting into `--gpu` exposes the `/dev/dri` kernel ioctl surface.

4. **Shared `agora-net` User Across Built-In Python Services:** The 10 built-in Agora services run as `agora-net` under `ProtectSystem=strict` + scoped `ReadWritePaths` so they can bind `/run/agora-services/*.sock` and read their own `/var/lib/agora/<svc>` folders. While `ProtectSystem=strict` blocks writes outside each unit's `ReadWritePaths`, read-only filesystem isolation between co-located `agora-net` services (e.g., migrating them to per-service `DynamicUser=yes` or `InaccessiblePaths=/var/lib/agora/node/secret.key`) is a planned hardening step for future releases.

5. **Socket Squatting / Co-Tenant Apps on the Same Host:** Sticky bit `3770` prevents App A from unlinking App B's live socket, but a compromised `agora-svc` process could bind a *stopped* app's missing socket path.

6. **Host-Anchored Uptime & Plaintext Local Storage:** Local SQLite DBs and hosted services require the host to be online; use LUKS full-disk encryption on bare metal.

7. **General `agora-connect` & Root-Equivalent Helpers:** `agora-connect <cmd>`, `agora-wifi`, `agora-vpn`, `agora-onion`, `agora-backup`, and `agora-store-ctl` cross privileged boundaries and remain top audit priorities.

8. **Pre-Beta VM Defaults:** The `.ova` ships with documented test credentials (`agora:agora`, root `agora`) without LUKS.

## 5. Priority Audit Targets (Help Us Break `v0.03.3`!)

1. **Built-In Published Services Audit (`services/agora_*.py` — New in `v0.03.3`):**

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

   * Verify `wineserver` cleanup on `SIGTERM`/`SIGKILL` and confirm `agora_wine_gui.py` plain-text log handling and `shlex.split` -> `QProcess` argument handling cannot inject commands or HTML.

## 6. Reporting Vulnerabilities

If you discover a security vulnerability, please **avoid posting weaponized exploits publicly before we can patch them**:

* Open a **private Security Advisory** on GitHub (or reach out directly to the maintainer via the repository profile).

* Include: affected file/component, exact reproduction steps (ideally on an isolated dual-VM `.ova` pair), expected vs. actual behavior, and impact assessment.

* Credit will gladly be given in release notes unless you prefer to stay anonymous.