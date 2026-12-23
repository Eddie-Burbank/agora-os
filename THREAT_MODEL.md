# Agora OS — Threat Model & Security Audit Guide

> **Status:** Pre-Beta (`v0.01.2-prebeta`) — **AVAILABLE FOR TESTING / NOT YET INDEPENDENTLY AUDITED.**
> This document defines Agora OS's security goals, trust boundaries, enforced mitigations, explicit non-goals, and concrete attack surfaces where we invite security researchers and auditors to try to break the system.

---

## 1. Security Philosophy & Design Goals

Agora OS assumes two core truths:

1. **Ordinary desktop software leaks by default.** Rather than trusting every app to behave, the OS isolates the entire desktop in a loopback-only root network namespace and routes all external traffic through a strictly confined namespace (`agora-ns`). Any deliberate clearnet access must pass through **`agora-connect`**, scoping network egress strictly to the single launched process (and through `wg0` whenever `agora-vpn` is active).
2. **Peer-to-peer networks must treat every remote node as untrusted.** A remote peer may send malformed JSON, oversized payloads, spoofed handles, XSS/SVG scripts, path traversal strings, replayed signatures, or spam floods. Every boundary validates independently and fails closed.

### Assets We Protect
| Asset | Location | Sensitivity |
| :--- | :--- | :--- |
| Node Ed25519 Private Key | `/var/lib/agora/node/secret.key` (`0600`) | **Critical** — Full node identity, mail/site signing key |
| Saved WireGuard Profiles & Keys | `/var/lib/agora/vpn/profiles/*.json` (`0600`) | **High** — VPN private/preshared keys & endpoint configs |
| Saved Wi-Fi Profiles & PSKs | `/var/lib/agora/wifi/networks.json` (`0600`) | **High** — Wireless network credentials |
| Private Mail Inbox/Outbox | `/var/lib/agora/mail/mail.db` | **High** — Signed dead-drops & customer orders |
| Site SQLite Databases | `/var/lib/agora/sites/*.db` | **Medium–High** — Private `owner_or_author` orders, mod logs |
| Host `/home` Files | `/home/<user>` (excluding `~/Agora`) | **High** — Completely invisible to `agora-daemon` |
| Live Physical MAC Address | Wireless hardware | **Medium** — Mitigated via random MAC default |

---

## 2. Trust Boundaries

```text
  [ Untrusted Internet / Remote QUIC Peers ]
                      │
                      ▼  (Physical NIC / Wi-Fi wiphy / optional wg0 inside agora-ns ONLY)
  ┌───────────────────────────────────────────────────────────┐
  │  Boundary 1: agora-ns + inet agora_filter                 │
  │              + optional inet agora_vpn_killswitch         │
  │  - Default-drop INPUT/FORWARD (+ output drop under VPN)   │
  │  - Isolated /etc/netns/agora-ns/resolv.conf + VPN lock    │
  │  - Explicit egress via `agora-connect` (process-scoped)   │
  │                                                           │
  │  ┌─────────────────────────────────────────────────────┐  │
  │  │ Boundary 2: agora-daemon (unprivileged agora-net)   │  │
  │  │ - systemd hardening (3.3 OK, empty caps, strict FS) │  │
  │  │ - Read-only bind mount: /var/lib/agora/public       │  │
  │  │ - Ed25519 verification & strict schema validation   │  │
  │  └──────────────────────────┬──────────────────────────┘  │
  └─────────────────────────────┼─────────────────────────────┘
                                │  Unix Socket (/run/agora/daemon.sock, 0660)
  ┌─────────────────────────────▼─────────────────────────────┐
  │  Boundary 3: Root Desktop Namespace (inet agora_root_cage)│
  │  - Priority -10 default-drop INPUT/OUTPUT/FORWARD (lo ok) │
  │  - Offline-by-default desktop apps (VSCodium, GIMP, etc.) │
  │  - Agora Portal (PyQt6 + QtWebEngine, tray resident)      │
  │  ┌─────────────────────────────────────────────────────┐  │
  │  │ Boundary 4: Loopback MediaBridge (127.0.0.1:ephem)  │  │
  │  │ - Per-site random capability token                  │  │
  │  │ - CSP: connect-src 'self', object-src 'none'        │  │
  │  └──────────────────────────┬──────────────────────────┘  │
  │                             │                             │
  │  ┌──────────────────────────▼──────────────────────────┐  │
  │  │ Boundary 5: Untrusted Remote HTML/JS (QWebEngine)   │  │
  │  └─────────────────────────────────────────────────────┘  │
  └───────────────────────────────────────────────────────────┘
```

---

## 3. Enforced Mitigations by Subsystem

### 3.1 Network Isolation, Hotplug Containment & `agora-connect`
- **Root Loopback-Only Firewall (`inet agora_root_cage`):** Hooks `input`, `output`, and `forward` at `priority -10` with `policy drop`, allowing only `lo`. Persists via `/etc/nftables.conf` include and `agora-root-lockdown.service` at `sysinit.target`.
- **Kernel Sysctls:** `ip_forward = 0`, `forwarding = 0`, `accept_ra = 0`, `autoconf = 0` in the root namespace.
- **Pre-DHCP Cage Ordering:** `agora-ns.nft` loads *before* any primary interface moves into `agora-ns` or runs DHCP.
- **Hotplug & `wiphy` Sweeping:** `99-agora-net-cage.rules` invokes `agora-sweep-nics.sh` on non-virtual `add` events. Wi-Fi radios move by `phy80211` (`iw phy <phy> set netns name agora-ns`) so sibling virtual interfaces cannot linger in root. Missing `agora-ns` or `iw` fails closed (`DOWN` in root).
- **Controlled Clearnet Gateway (`agora-connect`):**
  - `agora-connect <cmd>` is the sole supported mechanism for running user commands outside the offline root namespace, executing them inside `agora-ns` via `ip netns exec agora-ns` while leaving all other desktop processes offline.
  - **Browser Sandboxing (`agora-connect firefox-esr`):** Wraps Firefox ESR in `firejail --apparmor` with either a dedicated `~/.agora-firefox` private home or `--ephemeral` (`--private` burn-after-reading tmpfs) and `--no-remote`. The default unsandboxed `firefox-esr.desktop` launcher is diverted away via `dpkg-divert` so desktop clicks cannot accidentally launch an unsandboxed browser.
  - **Developer / Admin Tools (`agora-connect apt`, `git`, `codium`):** Allows intentional, temporary clearnet access (e.g. `agora-connect codium` for extension downloads/updates or `agora-connect apt` for Debian updates) without weakening `agora_root_cage`.

### 3.2 Daemon & Storage Containment (`agora_daemon.py`)
- Runs as `agora-net:agora` with empty `CapabilityBoundingSet=` / `AmbientCapabilities=`, `NoNewPrivileges=true`, `ProtectSystem=strict`, `ProtectHome=read-only`, `PrivateTmp=true`, `RestrictNamespaces=true`, `UMask=0027`, and explicit `ReadWritePaths`.
- `~/Agora` is bind-mounted `ro,bind,nosuid,nodev,noexec` to `/var/lib/agora/public`.
- All file requests (`get`, `stat`, `get_range`, `peer_get`, etc.) enforce `Path.is_relative_to(PUBLIC_DIR)` to block `../` traversal and symlink escapes outside `PUBLIC_DIR`.
- Remote commands are bounded (`MAX_RANGE_BYTES = 1 MB`, incoming QUIC stream `read_to_end(512 * 1024)`, `15s` stream timeout, semaphore cap `32` concurrent streams per connection).

### 3.3 Cryptography & Anti-Spoofing
- **Identity:** Persistent Ed25519 keypair (`secret.key`, `0600`). `endpoint_id` is the hex-encoded Ed25519 public key.
- **Mail (`v2`):** Canonical JSON serialization signed over Ed25519; `verify_envelope()` binds `sender_pubkey` to `sender_id`. Invalid signatures are rejected before touching SQLite.
- **Live Chat:** `sender_id` is stamped directly from the authenticated `iroh` QUIC handshake (`remote_id`), never trusted from the JSON body. Optional `sender_ticket` is verified to match `remote_id`.
- **Site Submissions:** Every `site_submit` envelope binds `(host_id, site_id, collection, record_id, author_id, data, created_at)` under Ed25519. Remote submissions must satisfy:
  1. Valid Ed25519 signature matching `author_id` and `remote_id`.
  2. Exact `host_id` and `site_id` match (blocks cross-site/cross-node replay).
  3. Timestamp within `±300s` (`MAX_CLOCK_SKEW_SEC`).
  4. Unique `record_id` (blocks within-window replay).

### 3.4 Site Data Engine & Media Bridge (`agora_sites.py` & `media_bridge.py`)
- **Zero Raw SQL:** Remote peers can only query/submit against declarative collections in `.agora-site.json` using parameterized SQLite queries. Filter keys are allowlisted against the declared schema and `_FIELD_RE`.
- **Database Separation:** Site SQLite files live in `/var/lib/agora/sites/`, completely outside `/var/lib/agora/public`.
- **Capability-Scoped `window.agora` API:** When `browser_tab.py` loads a `[SITE]`, `media_bridge.py` mints a random 128-bit hex token bound strictly to `(site_root, ticket_or_local)`. JavaScript executing on Peer A's site cannot query, submit to, or moderate Peer B's site or your local node.
- **Host-Only Moderation Enforcement:** `moderate`, `policy`, `flags`, `mod_log`, and `block_author` routes verify `_is_host_session(ticket)` in `media_bridge.py` *and* only exist on the local Unix socket (never dispatched from `process_local_request(..., is_remote=True)`).
- **Content Security Policy (CSP):** Served HTML pages carry:
  `default-src 'self' data: blob:; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' data: blob:; connect-src 'self'; object-src 'none'; base-uri 'self';`
- **Navigation Guard:** `AgoraWebPage.acceptNavigationRequest` blocks all `http`/`https` navigations where `host != "127.0.0.1"`.
- **Image Upload Hardening:**
  - Client-side `compressImage()` redraws picked photos onto `<canvas>` (`<= 900px`, WebP/JPEG), stripping EXIF/GPS metadata prior to signing.
  - Server-side validator allows only `data:image/(webp|jpeg|png);base64,` with strict base64 validation and **binary magic-header verification** (`RIFF/WEBP`, `\xff\xd8\xff`, `\x89PNG`). SVG is blocked outright.
- **Dotfile Hiding:** `.agora-site.json` and `.agora-meta.json` are blocked from asset serving and skipped by FTS5 indexing.

### 3.5 Caged Wi-Fi Helper (`/usr/local/sbin/agora-wifi`)
- Runs under `#!/usr/bin/python3 -I` (isolated mode; ignores `PYTHONPATH` and user site-packages) with `shell=False` for every subprocess.
- Narrow sudoers entry: `%agora ALL=(root) NOPASSWD: /usr/local/sbin/agora-wifi`.
- PSKs pass exclusively over `stdin` (`--stdin-json`), never command-line flags.
- WPA2 passphrases are derived in-memory with PBKDF2-HMAC-SHA1 (4096 rounds) and SSIDs are hex-encoded in `wpa_supplicant` configs to eliminate directive injection.
- Passphrases containing `\n`, `\r`, or `\x00` are rejected; WPA3 `sae_password` rejects quotes and backslashes.
- Runtime configs in `/run/agora-wifi` and saved profiles in `/var/lib/agora/wifi/networks.json` are written with mode `0600` (`root:root`).
- MAC randomization (`02:xx:xx:xx:xx:xx`) is enabled by default before association.
- Stashes leased DNS servers to `/run/agora/dhcp-resolv.conf` and refuses to overwrite `/etc/netns/agora-ns/resolv.conf` while `/run/agora/vpn-active` is present.

### 3.6 Caged WireGuard VPN Helper (`/usr/local/sbin/agora-vpn`)
- **Privilege Boundary:** Runs under `#!/usr/bin/python3 -I` with `shell=False` and a narrow sudoers rule (`%agora ALL=(root) NOPASSWD: /usr/local/sbin/agora-vpn`). Never opens user-supplied filesystem paths as root; unprivileged callers (`portal/vpn_dialog.py` or CLI) read `.conf` files and stream payloads exclusively over `stdin` (64 KiB cap, NUL-byte rejected).
- **No `wg-quick` Shell Execution:** Parses WireGuard configs through a strict key allowlist (`[Interface]`: `PrivateKey`, `Address`, `DNS`, `MTU`; `[Peer]`: `PublicKey`, `PresharedKey`, `Endpoint`, `AllowedIPs`, `PersistentKeepalive`). Explicitly blocks `PreUp`, `PostUp`, `PreDown`, `PostDown`, `SaveConfig`, and `Table`.
- **In-Memory Key Handoff:** Base64-validates 32-byte keys, stores imported profiles in `/var/lib/agora/vpn/profiles/<name>.json` (`0600 root:root`), and feeds WireGuard keys directly to `wg setconf wg0 /dev/stdin` with zero temporary key files on disk.
- **Stackable Fail-Closed Kill Switch (`inet agora_vpn_killswitch`):**
  - Atomically loaded via `nft -f -` inside `agora-ns` at `priority filter + 10` (`policy drop`) alongside `inet agora_filter`.
  - Arms lockdown *before* tearing down or swapping profiles to eliminate leak windows during tunnel transitions.
  - While connected, permits outbound traffic only on `lo`, DHCPv4 (`68 -> 67`), WireGuard outer UDP packets carrying `meta mark 0xca6e` to the exact resolved endpoint IP and port, and inner `wg0` traffic (blocking IPv6 on `wg0` via `disable_ipv6=1` and `meta nfproto ipv4` when the profile is IPv4-only).
  - Supports explicit lockdown mode (`disconnect --keep-killswitch`) and fail-closed fallback on connect failure or missing uplink during boot auto-connect.
- **DNS Leak Lock:** Snapshots current DHCP DNS to `/run/agora/dhcp-resolv.conf`, writes `/run/agora/vpn-active` *before* updating `/etc/netns/agora-ns/resolv.conf` in-place, and coordinates with both `/etc/dhcpcd.exit-hook` and `/usr/local/sbin/agora-wifi` so DHCP renewals or radio transitions cannot overwrite tunnel DNS.

### 3.7 Moderation & Abuse Resistance
- Per-collection rate limits (`rate_limit_sec`), `max_rows`, and `max_db_mb` storage quotas (bypassed only by host owner).
- Flagging is authenticated, deduplicated (`UNIQUE(record_id, reporter_id)`), and rate-limited (`FLAG_RATE_LIMIT_SEC = 5`).
- Live policy overrides (`owner_only`, `contacts_only`, `pre_moderated`, `hide_blocked`) persist in SQLite without touching `.agora-site.json`.
- `SitesModTab` renders all remote/user data strictly as plain text and strips embedded `data:image/...` strings before display.

---

## 4. Explicit Non-Goals & Known Limitations (Pre-Beta)

We prefer to be completely upfront about what Agora OS `v0.01.2-prebeta` does **not** solve:

1. **Not an Anonymity Network (Unlike Tor/I2P):** `iroh` QUIC establishes direct peer-to-peer UDP connections where possible (or falls back to `n0` relays). Without a VPN, your IP address may be visible to peers you directly communicate with. Agora prioritizes **sovereignty, host isolation, and anti-surveillance** over multi-hop onion routing. Using the built-in BYO WireGuard manager (`agora-vpn`) or a host/router VPN reduces direct IP exposure, but still places network-level trust in the VPN exit (see Section 4.1).
2. **Host-Anchored Uptime:** Forums and Webstores live on the host node's machine. If the host goes offline, visitors cannot post new threads or place orders until the host returns.
3. **No End-to-End Payload Encryption at Rest on Host:** Mail and site databases are signed (Ed25519) and transferred over encrypted QUIC (TLS 1.3), but stored as plaintext SQLite on the host node. Full-disk encryption (LUKS) at install time is recommended.
4. **General `agora-connect` Execution Privilege:** While `agora-connect firefox-esr` drops privileges to the desktop user inside `firejail`, arbitrary CLI invocations (`agora-connect <cmd>`) execute via `sudo ip netns exec agora-ns` and therefore carry the user's sudo trust boundary. Only invoke trusted binaries through `agora-connect`, and avoid running untrusted scripts directly under `agora-connect` without dropping privileges or sandboxing.
5. **In-Memory Relay/Site Session Cap & CSP `'unsafe-inline'`:** To let single-file community templates work seamlessly offline, `media_bridge.py` allows `'unsafe-inline'` scripts inside `[SITE]` pages. A malicious `[SITE]` page served by an untrusted peer could execute JS *inside its own QWebEngine view*, though it is restricted to its own scoped capability token and cannot reach the open internet or other sites.
6. **Root-Equivalent Sudoers Helpers (`/usr/local/sbin/agora-wifi` & `/usr/local/sbin/agora-vpn`):** Both helpers are hardened with `python3 -I`, `shell=False`, and strict input/parser validation, but any local privilege escalation bug inside either script would yield root. Auditing both helpers is a top priority.
7. **Hardware/VM Defaults:** The pre-beta `.ova` ships with documented test credentials (`agora:agora`, root `agora`) and a virtualized environment without full-disk encryption. Do **not** use the pre-beta test VM for high-risk real-world activity.
8. **Unfinished Post-v0.01 Features:** Optional OpenVPN support, Wine sandboxing, offline `llama.cpp` assistant, P2P Opus voice, opt-in Web-of-Trust advisory feeds, reproducible `live-build` ISO, and the Android client are not yet implemented.

---

### 4.1 Built-In Bring-Your-Own WireGuard VPN (`agora-vpn`) & Trust Trade-Offs

- **What `agora-vpn` Protects Against:** Routes all `agora-ns` traffic (`agora-daemon` P2P QUIC and `agora-connect` clearnet sessions) through a user-supplied WireGuard tunnel with a fail-closed `nftables` kill switch (`inet agora_vpn_killswitch`) and DNS leak lock (`/run/agora/vpn-active`).
- **Residual Limitations to Keep in Mind:**
  - A VPN shifts network-level visibility to the VPN provider (or VPS host) and does not provide Tor/I2P multi-hop anonymity.
  - Strict or symmetric NAT on some VPN providers can limit direct UDP hole-punching, causing `iroh` to rely more heavily on encrypted relays.
  - If a profile specifies a **hostname** endpoint rather than a literal IP address, initial DNS resolution happens inside `agora-ns` prior to arming the tunnel table (and will fail while disconnected in lockdown mode unless an IP endpoint is used or lockdown is disarmed).
- **Why Agora OS Will Not Ship a Central Developer-Run VPN VPS:** Funneling all users through a single maintainer-rented server would recreate the centralized middleman Agora aims to avoid—concentrating IP visibility, abuse/legal liability on one account, bandwidth bottlenecks, shared datacenter IP/CAPTCHA friction, and single-IP NAT contention that degrades `iroh` hole-punching. An opt-in self-hosted `iroh` relay is the safer future alternative for connectivity, because it only carries encrypted QUIC relay traffic rather than acting as a clearnet exit.

---

## 5. Priority Audit Targets (Help Us Break It!)

If you are auditing Agora OS, these are the highest-value places to focus:

1. **Namespace Escape / Leak Testing:** Attempt to generate *any* non-loopback packet from the root namespace, race `agora-cage.service` / `NetworkManager` / `ifupdown` during boot, or hotplug a USB Ethernet/Wi-Fi adapter and catch it leaking in root before `agora-sweep-nics.sh` moves it.
2. **`/usr/local/sbin/agora-vpn` & Kill-Switch Audit:** Attempt to bypass the `.conf` parser to inject shell hooks or `nftables` rules; test IPv6 leak paths on IPv4-only tunnels; try to leak packets during profile switches, DHCP lease renewals, Wi-Fi reconnects, or `wg0` interface teardown while `inet agora_vpn_killswitch` is armed; verify no private/preshared keys leak via `/proc`, logs, or temp files.
3. **`agora-connect` & Firejail Sandbox Audit:** Audit `/usr/local/bin/agora-connect` argument parsing, environment variable forwarding (`DISPLAY`, `XAUTHORITY`, `GTK_THEME`), Firejail profile confinement for `firefox-esr`, and whether any child process or background helper launched via `agora-connect` persists unexpectedly inside `agora-ns`.
4. **`/usr/local/sbin/agora-wifi` Audit:** Try to inject `wpa_supplicant` directives via crafted SSIDs, passphrases, or country codes; test `stdin` JSON edge cases; verify no credentials leak via `/proc`, journal logs, or temp files.
5. **`media_bridge.py` Isolation:** Attempt to bypass `_resolve_site_asset_path()` to read `.agora-site.json`, `.agora-meta.json`, or files outside `site_root`; attempt to pivot a capability token from Peer A's site to Peer B or local moderation endpoints; test `agora://` link abuse.
6. **`agora_sites.py` Signature, Replay & DoS Testing:** Attempt cross-site/cross-host signature replay, clock-skew abuse, atomic stock race conditions on `orders` → `products`, polyglot or malformed base64/magic-byte images, and SQLite quota/WAL exhaustion.
7. **`agora_daemon.py` & `agora_chat.py` Fuzzing:** Fuzz peer stream JSON payloads (512 KB cap), `handle_peer_connection` concurrency limits, `remote_id` spoofing, and `mail_deliver` envelope verification.

---

## 6. Reporting Vulnerabilities

If you discover a security vulnerability, please **avoid posting weaponized exploits publicly before we can patch them**:

- Open a **private Security Advisory** on the repository (or reach out directly to the maintainer via the project channel listed in the repository profile).
- Include: affected file/component, reproduction steps (ideally on the dual-VM `.ova`), expected vs. actual behavior, and impact assessment.
- Credit will gladly be given in release notes unless you prefer to stay anonymous.
