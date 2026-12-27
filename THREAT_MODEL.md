# Agora OS — Threat Model & Security Audit Guide (`v0.03-prebeta`)

> **Status:** Pre-Beta (`v0.03-prebeta`) — **AVAILABLE NOW FOR TESTING / NOT YET INDEPENDENTLY AUDITED.**
> This document defines Agora OS's security goals, privilege and trust boundaries, enforced mitigations across all `v0.03` subsystems (5-layer network cage, `agora-vpn`, GPG-verified caged Tor Browser, and the air-gapped Service Publisher), explicit non-goals, and concrete attack surfaces where we invite security researchers and auditors to try to break the system.

---

## 1. Security Philosophy & Design Goals

Agora OS is built around three core threat assumptions:

1. **Ordinary desktop software leaks by default.** Rather than trusting desktop applications to stay quiet, the kernel locks the entire root namespace into a loopback-only firewall (`inet agora_root_cage`) and confines all external networking to `agora-ns`. Deliberate clearnet or Tor egress must pass through **`agora-connect`**, scoping network access strictly to the launched process.
2. **Hosted web applications will eventually be compromised.** Traditional self-hosting exposes a web app directly to the internet—so an RCE in Nginx, Node, PHP, or Python immediately gives an attacker outbound shells, lateral network scanning, and access to host secrets. Agora OS inverts this model: **hosted web apps run air-gapped in the offline host namespace**, bound exclusively to `/run/agora-services/<slug>.sock` under a dedicated `agora-svc` group with zero clearnet egress and zero access to node keys or daemon IPC.
3. **Peer-to-peer networks must treat every remote node as hostile.** Remote peers may send malformed JSON, oversized payloads, path traversals, symlinks, spoofed handles, XSS/SVG payloads, replayed signatures, cross-origin attacks, or stream floods. Every boundary validates independently and fails closed.

### Assets We Protect
| Asset | Location | Ownership / Mode | Sensitivity |
| :--- | :--- | :--- | :--- |
| Node Ed25519 Private Key | `/var/lib/agora/node/secret.key` | `agora-net:agora` (`0600`) | **Critical** — Full node identity, mail & site signing key |
| Saved WireGuard VPN Profiles | `/var/lib/agora/vpn/profiles/*` | `root:root` (`0700` dir / `0600` files) | **Critical** — VPN private keys & endpoint credentials |
| Saved Wi-Fi Profiles & PSKs | `/var/lib/agora/wifi/networks.json` | `root:root` (`0600`) | **High** — Wireless network credentials |
| Private Mail Inbox/Outbox | `/var/lib/agora/mail/mail.db` | `agora-net:agora` (`0750` dir) | **High** — Signed dead-drops & customer orders |
| Site SQLite Databases | `/var/lib/agora/sites/*.db` | `agora-net:agora` (`0750` dir) | **Medium–High** — Private `owner_or_author` orders & mod logs |
| Published Service Registry | `/var/lib/agora/services/services.json` | `agora-net:agora` (`2770` dir / `0660` file) | **Medium** — Controls which `/run/agora-services/*.sock` apps are exposed |
| Pinned Tor Signing Keyring | `/usr/share/keyrings/tor-browser-developers.gpg` | `root:root` (`0644`) | **High** — Root of trust for on-demand Tor Browser downloads |
| Host `/home` Files | `/home/<user>` (excluding `~/Agora`) | `agora:agora` | **High** — Completely invisible to `agora-daemon` |
| Live Physical MAC Address | Wireless hardware | Kernel | **Medium** — Mitigated via random MAC default |

---

## 2. Trust Boundaries (`v0.03`)

```text
  [ Untrusted Internet / Clearnet / Tor Network / Remote QUIC Peers ]
                      │
                      ▼  (Physical NIC / Hotplugged USB Wi-Fi wiphy inside agora-ns ONLY)
  ┌─────────────────────────────────────────────────────────────────────────┐
  │  Boundary 1: agora-ns + inet agora_filter (nftables)                    │
  │  - Default-drop INPUT/FORWARD; ZERO open TCP listening ports            │
  │  - Optional BYO WireGuard tunnel (agora-vpn) + kill switch + DNS guard  │
  │  - Isolated /etc/netns/agora-ns/resolv.conf                             │
  │  - Process-scoped egress: `agora-connect <cmd>`                         │
  │      ├─ `agora-connect firefox-esr [--ephemeral]` (Firejail + AppArmor) │
  │      └─ `agora-connect tor` (GPG-verified Tor Browser + exit auto-scrub)│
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
  │  - Offline-by-default desktop apps (VSCodium, GIMP, KeePassXC, etc.)    │
  │                                                                         │
  │  ┌───────────────────────────────────┐  ┌─────────────────────────────┐ │
  │  │ Boundary 3A: Air-Gapped Web Apps  │  │ Boundary 4: Agora Portal    │ │
  │  │ - nginx-light / Node / Python / Go│  │ - PyQt6 + QtWebEngine       │ │
  │  │ - Group `agora-svc` ONLY          │  │ - Loopback nav guard:       │ │
  │  │   (NO access to `agora` group,    │  │   host == "127.0.0.1" ONLY  │ │
  │  │    secret.key, or daemon.sock)    │  │                             │ │
  │  │ - ZERO clearnet egress            │  │  ┌───────────────────────┐  │ │
  │  │ - Binds /run/agora-services/      │  │  │ MediaBridge (127.0.0.1│  │ │
  │  │         <slug>.sock               │  │  │ :ephem) — [SITE] cap  │  │ │
  │  └───────────────────────────────────┘  │  │ tokens + CSP          │  │ │
  │                                         │  ├───────────────────────┤  │ │
  │                                         │  │ ServiceProxyManager   │  │ │
  │                                         │  │ (127.0.0.1:<port> per │  │ │
  │                                         │  │ (ticket, slug) origin)│  │ │
  │                                         │  └───────────┬───────────┘  │ │
  │                                         │              ▼              │ │
  │                                         │  ┌───────────────────────┐  │ │
  │                                         │  │ Boundary 5: Untrusted │  │ │
  │                                         │  │ Remote HTML/CSS/JS    │  │ │
  │                                         │  └───────────────────────┘  │ │
  │                                         └─────────────────────────────┘ │
  └─────────────────────────────────────────────────────────────────────────┘
```

---

## 3. Enforced Mitigations by Subsystem

### 3.1 Network Isolation, Backports Hotplug & `agora-connect`
- **Root Loopback-Only Firewall (`inet agora_root_cage`):** Hooks `input`, `output`, `forward` at `priority -10` with `policy drop`, accepting only `lo`. Persists via `/etc/nftables.conf` include and `agora-root-lockdown.service` at `sysinit.target`.
- **Kernel Sysctls:** `ip_forward = 0`, `forwarding = 0`, `accept_ra = 0`, `autoconf = 0` in the root namespace.
- **Pre-DHCP Cage Ordering:** `agora-ns.nft` loads *before* any primary interface moves into `agora-ns` or runs DHCP.
- **Backports Kernel & Live Hotplug `wiphy` Sweeping:** Upgraded in `v0.03` to Debian 13 `trixie-backports` kernel/firmware with `udev` (`99-agora-net-cage.rules`) + `systemd` sweeping via `agora-sweep-nics.sh`. Wi-Fi radios move atomically by `phy80211` (`iw phy <phy> set netns name agora-ns`) so sibling virtual interfaces cannot linger in root. Missing `agora-ns` or `iw` fails closed (`DOWN` in root).
- **Controlled Clearnet Gateway (`agora-connect`):**
  - `agora-connect <cmd>` executes *only* the requested process inside `agora-ns` while all other desktop apps remain offline.
  - **Firejail Firefox ESR (`agora-connect firefox-esr [--ephemeral]`):** Wraps Firefox in `firejail --apparmor` with either a private `~/.agora-firefox` profile or burn-after-reading `--private` tmpfs and `--no-remote`. The default unsandboxed `firefox-esr.desktop` launcher is diverted away via `dpkg-divert`.

### 3.2 Zero-Bloat GPG-Verified Caged Tor Browser (`agora-connect tor`)
- **Cryptographic Supply-Chain Verification:** `/usr/local/libexec/agora-tor-session` fetches the official Tor Project release manifest inside `agora-ns` and verifies the downloaded `.tar.xz` against its `.asc` signature using an isolated temporary `GNUPGHOME` (`0700`) and `--no-default-keyring --keyring /usr/share/keyrings/tor-browser-developers.gpg --verify`. Any signature mismatch, missing signature, or tampered mirror payload causes an immediate hard abort before extraction.
- **No Unverified System Keyring Leakage:** Passing `--no-default-keyring` with an ephemeral `--homedir` prevents trustdb pollution or accidental acceptance of arbitrary keys from the user's `~/.gnupg`.
- **Namespace & Lifecycle Containment:** Launches foreground-attached inside `agora-ns`, ensuring Tor traffic never crosses the root namespace and cannot persist invisibly after the browser closes.
- **Automatic `ghost-me` Post-Session Sanitization:** On window exit, the wrapper automatically scrubs session profile artifacts and logs the completion to `journalctl -t agora-tor`.
- **Golden-Image Hygiene:** `agora-golden-wipe.sh` terminates any running `agora-tor-session` / `torbrowser/tbb` process and wipes `~/.local/share/torbrowser`, `~/.config/torbrowser`, and `~/Tor Browser` prior to image export while leaving `/usr/share/keyrings/tor-browser-developers.gpg` intact—guaranteeing fresh installs fetch an up-to-date, newly verified release.

### 3.3 Air-Gapped Service Publisher (`agora_services.py`, `agora-publish`, `service_proxy.py`)
- **Air-Gapped Execution:** Hosted web apps run in the root namespace under `inet agora_root_cage` (`lo`-only). An RCE inside a hosted app yields **zero clearnet egress** and **zero listening TCP ports inside `agora-ns`**.
- **Group Isolation (`agora-svc` vs. `agora`):**
  - `/run/agora-services` is managed by `/etc/tmpfiles.d/agora-services.conf` with mode **`3770 root:agora-svc`** (setgid inherits `agora-svc`; sticky bit prevents cross-app socket unlinking/squatting).
  - Hosted servers (e.g., `www-data`) join `agora-svc` **only**—never `agora`—blocking read/connect access to `/var/lib/agora/node/secret.key`, `/var/lib/agora/mail/`, `/var/lib/agora/sites/`, and `/run/agora/daemon.sock`.
  - `agora-daemon` gains access exclusively via `/etc/systemd/system/agora-daemon.service.d/20-services.conf` (`SupplementaryGroups=agora-svc`, `ReadWritePaths=/run/agora-services /var/lib/agora/services`).
- **Strict Slug, Path & Symlink Validation:**
  - Service slugs must match `^[a-z0-9][a-z0-9-]{0,47}$`.
  - `resolve_service_socket()` requires `candidate.parent == Path("/run/agora-services")` and `candidate.name == f"{slug}.sock"`, explicitly rejects symlinks (`candidate.is_symlink()`), and verifies `stat.S_ISSOCK(os.lstat(path).st_mode)` before dialing.
  - Handshake lines on `agora/svc/1` are capped at `MAX_HANDSHAKE_BYTES = 2048` with a `10s` timeout.
- **Blocklist & Concurrency Enforcement:** Inbound `agora/svc/1` connections verify `remote_id` against `_blocked_comms_ids()` before opening any Unix socket, and enforce a per-connection semaphore of `64` concurrent bidirectional streams and a `300s` idle timeout.
- **Atomic Registry Writes:** `/var/lib/agora/services/services.json` is written via `tempfile.mkstemp` + `fsync` + `chmod 0660` + atomic `os.replace`, preventing partial-write corruption.
- **Per-Service Browser Origin Isolation (`service_proxy.py`):**
  - Each active `(ticket, slug)` opened in Agora Portal receives its own ephemeral `127.0.0.1:<port>` loopback origin.
  - `AgoraWebPage.acceptNavigationRequest` continues enforcing `url.host() == "127.0.0.1"` strictly.
  - Cookies, `localStorage`, and `IndexedDB` cannot bleed from Peer A's web app into Peer B's web app or local `[SITE]` origins.
  - Self-tickets automatically short-circuit inside `agora_services.py` to the local Unix socket (respecting registry `enabled` state and socket checks), avoiding `iroh` self-dial failures.

### 3.4 Daemon & Storage Containment (`agora_daemon.py`)
- Runs as `agora-net:agora` (`SupplementaryGroups=agora-svc`) with empty `CapabilityBoundingSet=` / `AmbientCapabilities=`, `NoNewPrivileges=true`, `ProtectSystem=strict`, `ProtectHome=read-only`, `PrivateTmp=true`, `RestrictNamespaces=true`, `UMask=0027`, and explicit `ReadWritePaths`.
- `~/Agora` is bind-mounted `ro,bind,nosuid,nodev,noexec` to `/var/lib/agora/public`.
- File RPCs enforce `Path.is_relative_to(PUBLIC_DIR)` against `../` traversal and symlink escapes.
- `agora/1` requests enforce `MAX_RANGE_BYTES = 1 MB`, incoming stream `read_to_end(512 * 1024)`, `15s` stream timeout, and `32` concurrent streams per connection.

### 3.5 Cryptography & Anti-Spoofing
- **Identity:** Persistent Ed25519 keypair (`secret.key`, `0600`). `endpoint_id` is the hex-encoded Ed25519 public key.
- **Mail (`v2`):** Canonical JSON serialization signed over Ed25519; `verify_envelope()` binds `sender_pubkey` to `sender_id` before SQLite insertion.
- **Live Chat:** `sender_id` is stamped directly from the authenticated `iroh` QUIC handshake (`remote_id`), never trusted from JSON payloads.
- **Site Submissions:** Every `site_submit` binds `(host_id, site_id, collection, record_id, author_id, data, created_at)` under Ed25519, verifying signature match against `remote_id`, exact `host_id`/`site_id`, `±300s` clock skew, and unique `record_id` replay protection.

### 3.6 Site Data Engine & Media Bridge (`agora_sites.py` & `media_bridge.py`)
- **Zero Raw SQL:** Remote peers interact strictly with schema-declared collections via parameterized queries and allowlisted filter keys.
- **Database Separation:** Site SQLite files live in `/var/lib/agora/sites/`, outside `/var/lib/agora/public`.
- **Capability-Scoped `window.agora` API:** Per-site 128-bit hex token locked to `(site_root, ticket_or_local)`; host-only moderation endpoints verify `_is_host_session(ticket)` and exist only on `/run/agora/daemon.sock`.
- **Content Security Policy (CSP):** `[SITE]` pages carry `default-src 'self' data: blob:; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' data: blob:; connect-src 'self'; object-src 'none'; base-uri 'self';`.
- **Image Upload Hardening:** Client-side canvas redraw (`compressImage()`) strips EXIF/GPS metadata; server-side validator enforces `data:image/(webp|jpeg|png);base64,` plus binary magic-header verification (`RIFF/WEBP`, `\xff\xd8\xff`, `\x89PNG`), blocking SVG outright.
- **Dotfile Hiding:** `.agora-site.json` and `.agora-meta.json` are excluded from asset serving and FTS5 indexing.

### 3.7 Caged Wi-Fi (`/usr/local/sbin/agora-wifi`) & BYO WireGuard VPN (`/usr/local/sbin/agora-vpn`)
- **`agora-wifi`:** `#!/usr/bin/python3 -I`, `shell=False`, narrow `%agora` sudoers rule, `stdin`-only PSKs (`--stdin-json`), PBKDF2-HMAC-SHA1 hex derivation, hex-encoded SSIDs, `0600 root:root` configs/profiles, and default MAC randomization (`02:xx:xx:xx:xx:xx`).
- **`agora-vpn`:** Runs WireGuard tunnels strictly inside `agora-ns` with imported `.conf` profiles locked under `/var/lib/agora/vpn/` (`0700 root:root`). Coordinates `/run/agora/vpn-active` and `/run/agora/dhcp-resolv.conf` with `/etc/dhcpcd.exit-hook` so routine DHCP renewals cannot revert `/etc/netns/agora-ns/resolv.conf` to ISP DNS servers, paired with `nftables` kill-switch enforcement inside `agora_filter`.

---

## 4. Explicit Non-Goals & Known Limitations (`v0.03-prebeta`)

We stay candid about what Agora OS `v0.03-prebeta` does **not** claim to solve:

1. **Agoranet (`iroh` QUIC) Is Not an Anonymity Network (Use `agora-connect tor` or `agora-vpn` When Needed):**
   - `iroh` QUIC establishes direct peer-to-peer UDP connections where possible (or falls back to `n0` relays). Peers you communicate with directly over Agoranet may see your exit IP address.
   - **Mitigations built into `v0.03`:** Use **Node → VPN...** (`agora-vpn`) with a trusted WireGuard `.conf` (from a no-logs provider or your own private VPS) to mask your residential IP from direct QUIC peers, and use **`agora-connect tor`** for multi-hop anonymous clearnet / `.onion` browsing. Note that a VPN shifts network-level trust to the VPN provider and is not multi-hop anonymity like Tor, and strict/symmetric NAT on some VPNs can cause `iroh` to lean more heavily on relays.
   - **No central developer-run VPN:** Agora OS will never funnel users through a maintainer-operated exit VPS.
2. **Untrusted Remote Web Apps in `agora://service/` Run Arbitrary Origin JS & Control Their Own Headers:**
   - Unlike `[SITE]` pages (where `media_bridge.py` injects a strict CSP), published services over `agora/svc/1` stream raw HTTP responses straight from the remote host's web server (Nginx/Node/etc.) into `QWebEngineView` on a dedicated `127.0.0.1:<port>` origin.
   - `AgoraWebPage` still blocks external `http`/`https` navigation (`host != "127.0.0.1"`) and `inet agora_root_cage` blocks all clearnet egress, so a malicious remote web app **cannot** phone home or pivot to another peer's cookies/`localStorage`. However, it *can* execute arbitrary JS inside its own Chromium renderer origin (subject to Chromium's renderer sandbox) and trigger `agora://` link clicks (which the user would see/trigger in the Portal). Do not treat visiting a hostile peer's published service as immune to Chromium 0-day renderer bugs.
3. **Socket Squatting / Co-Tenant Apps on the Same Host:**
   - Because `/run/agora-services` uses mode `3770 root:agora-svc` (sticky bit), App A cannot unlink App B's live socket. However, if App B is stopped and its socket unlinked, another compromised process running in group `agora-svc` on the *same* host could bind `/run/agora-services/<app-b>.sock` before App B restarts. Isolate sensitive multi-tenant services with distinct Unix users or dedicated nodes/VMs.
4. **Host-Anchored Uptime & Plaintext Local Storage:**
   - `[SITE]` databases, mail, and published services live on the host machine; if the host powers off, they go offline until reboot.
   - Transport is encrypted end-to-end (QUIC TLS 1.3) and payloads are Ed25519-signed, but local SQLite DBs are stored unencrypted on disk. Use full-disk encryption (LUKS) on bare-metal installs.
5. **General `agora-connect` Privilege Boundary:**
   - While `agora-connect firefox-esr` runs under `firejail` and `agora-connect tor` runs as the desktop user inside `agora-ns`, arbitrary CLI commands (`agora-connect <cmd>`) cross the `sudo ip netns exec agora-ns` trust boundary. Only invoke trusted binaries through `agora-connect`.
6. **Root-Equivalent Privileged Helpers (`agora-wifi`, `agora-vpn`):**
   - Although hardened with `python3 -I`, `shell=False`, and strict validation, any local privilege escalation bug inside `/usr/local/sbin/agora-wifi` or `/usr/local/sbin/agora-vpn` would yield root. Both remain top audit priorities.
7. **Pre-Beta VM Defaults:**
   - The `.ova` ships with documented test credentials (`agora:agora`, root `agora`) without LUKS. Change passwords immediately or reserve the `.ova` strictly for testing and research.

---

## 5. Priority Audit Targets (Help Us Break `v0.03`!)

If you are auditing Agora OS `v0.03-prebeta`, these are the highest-value targets:

1. **Service Publisher Boundary & Escape Audit (`agora_services.py`, `service_proxy.py`, `agora-publish`):**
   - Attempt to escape `/run/agora-services/` via crafted slugs, symlinks, race conditions (TOCTOU between `is_symlink()`/`is_socket_live()` and `open_unix_connection()`), or HTTP request smuggling over `agora/svc/1`.
   - From a simulated compromised `www-data` process (`agora-svc` group only), verify it is completely blocked from reading `/var/lib/agora/node/secret.key`, connecting to `/run/agora/daemon.sock` or `/run/agora/svc-bridge.sock`, or sending *any* non-loopback packet out of the root namespace.
   - Test `ServiceProxyManager` for slowloris / half-open socket exhaustion, malformed `agora://service/` URLs, or cross-origin leakage between two different `127.0.0.1:<port>` service tabs.
   - Test inbound `agora/svc/1` connection floods against the 64-stream semaphore, 2048-byte handshake cap, and `_blocked_comms_ids()` enforcement.
2. **Caged Tor Browser Audit (`/usr/local/libexec/agora-tor-session` & `agora-connect tor`):**
   - Attempt to spoof/downgrade the Tor Project release manifest or bypass the pinned keyring `gpg --verify` step (MITM, truncated `.asc`, valid signature from an unpinned key, symlink attacks in `$work_dir`).
   - Verify whether any Tor Browser helper process, DNS lookup, or packet can escape `agora-ns` or survive after the main window exits.
   - Audit the post-session `ghost-me` scrub for leftover profile artifacts, crash dumps, `/tmp` files, or clipboard/recent-file leaks.
3. **Namespace Escape, Backports Hotplug & VPN Leak Audit:**
   - Attempt to leak a single non-loopback packet from root during boot, `nftables` reload, or live USB Wi-Fi/Ethernet hotplug (`99-agora-net-cage.rules` + `agora-sweep-nics.sh`).
   - Audit `/usr/local/sbin/agora-vpn`, `agora-ns.nft` kill-switch rules, and `/etc/dhcpcd.exit-hook` for DNS or clearnet leaks during tunnel drops, WireGuard handshakes, or DHCP renewals.
4. **`/usr/local/sbin/agora-wifi` & `agora-connect` Audit:**
   - Attempt `wpa_supplicant` directive injection via crafted SSIDs/passphrases/country codes, `stdin` JSON edge cases, or credential exposure in `/proc` or logs.
   - Audit `/usr/local/bin/agora-connect` argument parsing, environment forwarding (`DISPLAY`, `XAUTHORITY`), and Firejail profile confinement.
5. **`media_bridge.py`, `agora_sites.py` & `agora_daemon.py` Audit:**
   - Attempt `_resolve_site_asset_path()` traversal to read `.agora-site.json`/`.agora-meta.json`, capability-token pivoting across sites, cross-site Ed25519 replay, atomic Webstore stock races, polyglot base64/magic-byte images, and `agora/1` JSON fuzzing.

---

## 6. Reporting Vulnerabilities

If you discover a security vulnerability, please **avoid posting weaponized exploits publicly before we can patch them**:

- Open a **private Security Advisory** on GitHub (or reach out directly to the maintainer via the repository profile).
- Include: affected file/component, exact reproduction steps (ideally on an isolated dual-VM `.ova` pair), expected vs. actual behavior, and impact assessment.
- Credit will gladly be given in release notes unless you prefer to stay anonymous.
