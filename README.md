# Agora OS

**Your computer. Your data. Your server. Your internet.**

Agora OS is a sovereign, privacy-focused, Debian-based Linux operating system designed around a simple premise: the internet should live on people's desks, not inside corporate data centers. Built on a lean Debian 13 (Trixie) base with the Cinnamon desktop, Agora OS pairs **strict multi-layer host-level network isolation** with a native, tracker-free, cryptographically authenticated peer-to-peer ecosystem—packaged so everyday users never have to touch raw Linux networking plumbing.

> **Latest Release (`v0.01.2-prebeta`) — AVAILABLE NOW FOR TESTING:** **`v0.01.2-prebeta` is the preferred image for testing** (superseding `v0.01.1-prebeta`). This release adds the native bring-your-own **WireGuard VPN manager (`agora-vpn`)** with a fail-closed `nftables` kill switch and DNS leak guard inside `agora-ns`, switches Agora Portal to silent tray-only autostart (`--background`), and compacts the full image down to a **2.4 GB 2-part `.ova`**. **Spinning up two test VMs is no longer required** to kick the tires—first boot ships with a pre-loaded `~/Agora/index.html` start page linking two always-on community test nodes (a **Support node** hosting a forum and live chat room, and a **Media node** for P2P streaming tests). *Security auditors:* please do not attack the shared test nodes—import the `.ova` twice and run adversarial tests strictly between your own isolated VM pair.
>
> **Verification Status:** Core stack verified across automated suites (**14/14** Site Moderation Overview tests, **7/7** Bare-Metal Wi-Fi & `mac80211_hwsim` radio-sweep tests, plus full Forum/Store/Image/Order and WireGuard kill-switch/lockdown/P2P-streaming smoke tests). Community testing, security auditing, and contributor feedback are open—see the latest GitHub Release for the 2-part `.ova` download and `SHA256SUMS`.

---

# Table of Contents

1. [The Manifesto](#the-manifesto)
2. [Architecture & Repository Layout](#architecture--repository-layout)
3. [Technical Deep Dive: The 5-Layer Hardened Network Cage](#technical-deep-dive-the-5-layer-hardened-network-cage)
4. [Core Subsystems](#core-subsystems)
   - [P2P Daemon (`daemon/agora_daemon.py`)](#1-the-p2p-daemon-daemonagora_daemonpy)
   - [Federated Discovery, Petnames & Blocklist (`indexer/agora_index.py`)](#2-federated-discovery-petnames--blocklist-indexeragora_indexpy)
   - [Async Ed25519 P2P Mail (`mail/agora_mail.py`)](#3-async-ed25519-p2p-mail-mailagora_mailpy)
   - [RAM-Only Live P2P Chat (`chat/agora_chat.py`)](#4-ram-only-live-p2p-chat-chatagora_chatpy)
   - [Site Data Engine (`sites/agora_sites.py`)](#5-site-data-engine-sitesagora_sitespy)
   - [Bare-Metal Caged Wi-Fi (`sandbox/agora-wifi.py` & `portal/wifi_dialog.py`)](#6-bare-metal-caged-wi-fi-sandboxagora-wifipy--portalwifi_dialogpy)
   - [Native Caged WireGuard VPN (`sandbox/agora-vpn.py` & `portal/vpn_dialog.py`)](#7-native-caged-wireguard-vpn-sandboxagora-vpnpy--portalvpn_dialogpy)
   - [Modular Agora Portal (`viewer/agora_portal.py` & `viewer/portal/`)](#8-modular-agora-portal-vieweragora_portalpy--viewerportal)
   - [`agora-connect`: The Controlled Clearnet Gateway](#9-agora-connect-the-controlled-clearnet-gateway)
5. [Built-In Moderation & Community Safety](#built-in-moderation--community-safety)
6. [Pre-Beta `.ova` Testing Guide (VirtualBox)](#pre-beta-ova-testing-guide-virtualbox)
7. [Development Roadmap](#development-roadmap)
8. [Documentation & Community](#documentation--community)
9. [License](#license)

---

# The Manifesto

The modern web has been reduced to a handful of corporate landlords, surveillance capitalism, and bloated cloud infrastructure. Publishing a webpage, hosting a community forum, sharing music, or running a small business storefront shouldn't require monthly SaaS rent, ad-tech trackers, or handing your identity over to a third-party platform.

## Agora OS is built on four principles:

1. **Freedom by Default** — Zero cookies, zero telemetry, zero trackers. You own your machine, your Ed25519 identity, and everything you choose to publish.
2. **Servers on Desks, Not in Data Centers** — Every Agora installation is both a client and a publisher. Drop an HTML page, a PDF, a photo gallery, an album, a community forum, or a live storefront into your `~/Agora` folder, and it is live on the network—no hosting bills, no middlemen.
3. **Built on Trust, Community & Accountability** — Anonymity isn't the only way to build a free web. Agora is built for real people, independent creators, and local businesses. Every host retains full moderation authority over what they serve and what they index—keeping communities clean and warding off bad actors without relying on centralized censors.
4. **Compartmentalized by Design** — Freedom shouldn't come at the cost of security. Your personal desktop stays completely off the grid; all external network activity happens inside a strict, unprivileged isolation cage that fails closed at every layer.

---

# Architecture & Repository Layout

Agora OS is built modularly on top of a minimal Debian 13 (Trixie) + Cinnamon base and deployed into `/opt/agora/` with runtime state strictly separated under `/var/lib/agora/` and `/run/agora/`:

```text
agora-os/
├── sandbox/    # 5-layer network isolation: root loopback cage, agora-ns, multi-NIC/wiphy sweeper,
│               #   nftables, udev hotplug, sysctl, agora-connect, caged agora-wifi & agora-vpn managers
├── daemon/     # Python 3.13 + iroh 1.2.0 QUIC daemon, PeerConnectionPool, systemd hardening,
│               #   byte-range streaming, IPC Unix socket bridge, and site/chat/mail dispatch
├── indexer/    # Directory manifest watcher, SQLite FTS5 federated/scoped/live search,
│               #   petname contacts, and two-tier node blocklist ('all' vs. 'comms')
├── mail/       # Ed25519-signed async P2P dead-drop mail store (v2 envelopes, mailbox presets,
│               #   verified site/flag notices, deletion, and 60s retry loop)
├── chat/       # RAM-only host-authoritative Live P2P Chat manager (ring buffers, anti-spoofing,
│               #   sliding-window rate limits, kick, and DND/blocklist gating)
├── sites/      # Host-anchored declarative SQLite + Ed25519 backend for [SITE] apps (forums,
│               #   live webstores, atomic stock, EXIF-stripped image validation, flags, policy & audit log)
├── viewer/     # Modular 3-pane Agora Portal (agora_portal.py + portal/: browser, loopback [SITE] &
│               #   HTTP 206 media bridge, mail, chat, contacts, moderation console, Wi-Fi & VPN GUIs, onboarding)
├── firefox/    # Hardened Firejail Firefox policies, autoconfig, and pre-installed uBlock Origin
└── scripts/    # Base OS provisioning, Mint-Y-Dark theming, tray cleanup, golden-wipe & future live-build ISO
```

---

# Technical Deep Dive: The 5-Layer Hardened Network Cage

Agora OS does not rely on application-level "offline modes" or polite firewall hints. Isolation is enforced by the Linux kernel across **five independent layers** that fail closed even if a second Ethernet port, Wi-Fi card, or USB tether is hotplugged after boot.

## Layer 1 — Root Namespace Loopback-Only Cage (`agora_root_cage`)
The desktop runs in the root network namespace, where `agora-root-lockdown.service` loads `/etc/nftables.d/agora-root-cage.nft` at `sysinit.target` (before `network-pre.target` and `agora-cage.service`).

- **Priority `-10` Default-Drop Table:** `inet agora_root_cage` hooks `input`, `output`, and `forward` at `priority filter - 10` with `policy drop`. Because netfilter evaluates every base chain at a given hook, any non-loopback IPv4/IPv6 packet in the root namespace is dropped even if another firewall table allows it.
- **Explicit Loopback Preservation:** Only `iifname "lo"` and `oifname "lo"` are accepted—keeping Unix domain sockets (`/run/agora/daemon.sock`) and the Portal's ephemeral `127.0.0.1` HTTP 206 & `[SITE]` `MediaBridge` working seamlessly.
- **Flush Protection:** `/etc/nftables.conf` includes `/etc/nftables.d/agora-root-cage.nft` so restarting `nftables.service` can never accidentally wipe the cage.
- **Kernel Sysctl Hardening (`/etc/sysctl.d/99-agora-root-hardening.conf`):** Disables IPv4/IPv6 forwarding, Router Advertisements (`accept_ra = 0`), and IPv6 stateless autoconfiguration (`autoconf = 0`) in the root namespace.

## Layer 2 — Pre-DHCP Cage Ordering & Race Elimination (`agora-cage.service`)
1. `agora-cage.service` runs with `DefaultDependencies=no`, `After=local-fs.target systemd-udevd.service agora-root-lockdown.service`, and `Before=network-pre.target network.target agora-sweep-nics.service agora-daemon.service`.
2. Root `ifupdown` entries for physical NICs are disabled, and `NetworkManager` (if present) is configured with `unmanaged-devices=*` so no raw `AF_PACKET` DHCP socket can touch a root interface.
3. `/usr/local/sbin/agora-setup-cage.sh` creates `agora-ns`, brings up `lo`, pre-creates `/etc/netns/agora-ns/resolv.conf` for isolated live DNS updates, and **loads `agora-ns.nft` *before* moving the primary NIC inside and starting DHCP**.
4. **Wi-Fi-Only Boot Support:** If no wired primary NIC is present after 5 seconds, `agora-setup-cage.sh` exits `0` cleanly instead of failing boot—leaving the cage armed for `agora-sweep-nics.service` and `agora-wifi`.
5. `~/Agora` is bind-mounted read-only to `/var/lib/agora/public` (`ro,bind,nosuid,nodev,noexec`) so the unprivileged daemon can serve shared files without write access or visibility into the rest of `/home`.

## Layer 3 — Namespace Firewall (`agora_filter` & `agora_vpn_killswitch`)
Inside `agora-ns`, `/usr/local/sbin/agora-ns.nft` enforces strict ingress control while allowing QUIC relay/NAT traversal:

- **Default Drop Input & Forward:** Only `lo`, `ct state established,related`, DHCPv4 renewals (`udp sport 67 udp dport 68`), and rate-limited Path MTU Discovery ICMP/ICMPv6 control messages (`destination-unreachable`, `packet-too-big`, `time-exceeded`, `parameter-problem` at `10/second`) are permitted inbound.
- **Invalid State Drop & Counters:** Drops `ct state invalid` on both `input` and `output`, with live drop counters (`agora-ns-drop-in`, `agora-ns-drop-fwd`) for real-time auditing via `sudo ip netns exec agora-ns nft list table inet agora_filter`.
- **Stackable VPN Kill Switch (`inet agora_vpn_killswitch`):** When `agora-vpn` connects or enters lockdown, it atomically loads a sibling `nftables` table at `priority filter + 10` (`policy drop`) without rewriting `agora_filter`, restricting all non-loopback egress strictly to DHCPv4, `fwmark 0xca6e` WireGuard UDP packets to the endpoint IP:port, and inner `wg0` traffic.

## Layer 4 — Multi-NIC, Wi-Fi `wiphy` & Hotplug Sweeping (`agora-sweep-nics.sh`)
- **Boot & Hotplug Sweep:** `agora-sweep-nics.service` scans `/sys/class/net/*` (skipping `lo` and `/sys/devices/virtual/*`, with a narrow carve-out for `/sys/devices/virtual/mac80211_hwsim/*` for automated wireless testing), forces extra physical NICs `DOWN`, and moves them into `agora-ns` where they stay **`DOWN`** until explicitly managed.
- **Wi-Fi `wiphy` Isolation:** Detects `phy80211` radios and moves the entire physical radio using `iw phy <phy> set netns name agora-ns` so no sibling virtual interfaces remain in root. If `agora-ns` is missing or `iw` is unavailable, it fails closed by keeping the interface `DOWN` in root.
- **Auto-Connect Trigger:** When a wireless radio is swept into `agora-ns` and saved profiles exist, it triggers `systemctl --no-block start agora-wifi-autoconnect.service`.
- **Hotplug `udev` Rule (`/etc/udev/rules.d/99-agora-net-cage.rules`):** Triggers `agora-sweep-nics.service` whenever a non-virtual network device is plugged in after boot.

## Layer 5 — Daemon systemd Hardening (`agora-daemon.service` + Drop-Ins)
`agora-daemon.service` runs as the unprivileged `agora-net:agora` user inside `/run/netns/agora-ns` with strict containment:

- **Capabilities & Syscalls:** Empty `CapabilityBoundingSet=` and `AmbientCapabilities=`, `NoNewPrivileges=true`, `SystemCallArchitectures=native`, `RestrictSUIDSGID=true`, `RestrictRealtime=true`, `LockPersonality=true`.
- **Address Families & Namespaces:** `RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK`, `RestrictNamespaces=true`.
- **Filesystem & Exposure:** `ProtectSystem=strict`, `ProtectHome=read-only`, `PrivateTmp=true`, `ProtectKernelTunables=true`, `ProtectKernelModules=true`, `ProtectKernelLogs=true`, `ProtectControlGroups=true`, `ProtectClock=true`, `UMask=0027`, and explicit `ReadWritePaths=/run/agora /var/lib/agora/node /var/lib/agora/mail /var/lib/agora/sites`.
- **Exposure Score:** `systemd-analyze security agora-daemon.service` reports **`3.3 OK`** (with `secret.key` locked at `0600`).

---

# Core Subsystems

### 1. The P2P Daemon (`daemon/agora_daemon.py`)
- **Transport:** `iroh` **1.2.0** (`agora/1` ALPN) over QUIC with persistent Ed25519 `SecretKey` and shareable `EndpointTicket`.
- **Pooled Multiplexed QUIC (`PeerConnectionPool`):** Reuses authenticated QUIC connections per peer with per-peer dial locking, a `120s` idle TTL, and automatic stale-drop retry. Server-side `handle_peer_connection()` accepts up to 32 concurrent `accept_bi()` streams per session with a **512 KB** incoming stream read cap to support signed photo uploads and rich site queries.
- **Byte-Range Streaming & Access Control:** Exposes `stat`, `get_range`, `peer_stat`, and `peer_get_range` (1 MB chunk cap) with strict `Path.is_relative_to()` sandboxing. Enforces independent **Node Sharing** (`node_online`) and **Chat / Comms** (`chat_online` / DND) toggles plus per-node `all` and `comms` blocklists.
- **Unified IPC Dispatch:** Routes local Unix socket commands and authenticated remote QUIC commands across files, FTS5 search, mail, chat, and the **Site Data Engine** (`sites_list`, `site_info`, `site_query`, `site_submit`, `site_delete`, `site_flag`, `site_moderate`, `site_policy`, `site_flags`, `site_mod_log`, `site_block_author`, plus `peer_site_*` counterparts).

### 2. Federated Discovery, Petnames & Blocklist (`indexer/agora_index.py`)
- **SQLite FTS5 Search:** Indexes `~/Agora` on startup (skipping `.agora-meta.json` and `.agora-site.json`), crawls remote peers on demand, supports filtering by all nodes, local-only, or single peer, and provides live QUIC `peer_search`.
- **Petname Contacts & Blocklist:** Maps local aliases (`nodeb`, `orders@nodeb`, `handle@shortid`) to cryptographic `endpoint_id`s and tickets. Enforces `all` (full block + index purge) or `comms` (mail, chat & site writes/visibility).

### 3. Async Ed25519 P2P Mail (`mail/agora_mail.py`)
- **Ed25519 `v2` Dead-Drops:** Canonically signed envelopes binding sender public key to `endpoint_id`, carrying `sender_ticket`, `sender_handle`, and `mailbox` (`main`, `orders`, `support`, `bookings`, `inquiries`, `general`, `moderation`, or custom tags).
- **Verified Site Notices (`store_verified_notice`):** Automatically drops verified Webstore order notifications into `orders@` and visitor content flags into `moderation@`—lighting up the Portal's unread badge and system tray icon immediately.
- **Store-and-Forward & Deletion:** Offline/DND messages stay queued in SQLite and auto-retry every 60 seconds. `mail_delete` removes Inbox messages or cancels queued Outbox retries.

### 4. RAM-Only Live P2P Chat (`chat/agora_chat.py`)
- **Ephemeral by Design:** Zero disk persistence—every room uses a `deque(maxlen=200)` ring buffer that vanishes on room close or daemon restart.
- **Host-Authoritative & Anti-Spoofing:** Public or invite-only private rooms (`#general`, `#lounge`, etc.) with `sender_id` stamped directly from the authenticated `iroh` QUIC handshake (`remote_id`).
- **Moderation & Resilience:** Enforces `chat_online` (DND), `all`/`comms` blocklists, sliding-window rate limits (`10` msgs / `5s`), stale member pruning (`90s` TTL), host **Kick**, monotonic background polling, and sequence-reset recovery on host restart.

### 5. Site Data Engine (`sites/agora_sites.py`)
Turns any static `[SITE]` folder in `~/Agora` into a self-hosted, database-backed P2P web application simply by declaring collections in `.agora-site.json`—with zero raw SQL exposed to remote peers:

- **Isolated SQLite per Site:** Databases live in `/var/lib/agora/sites/<slug>_<hash>.db` (WAL mode, busy timeout `5000ms`), completely outside the read-only public share so raw `.db` files can never be fetched.
- **Declarative Schema & Validation:** Strict type-checking for `string`, `int`, `float`, `bool`, and **`image`** fields (enforcing `required`, `max_len`, `min`/`max`, `choices`, defaults, row caps, DB storage quotas, and per-peer cooldown rate limits).
- **Host-Bound Ed25519 Submissions:** Every write is signed with the author's `secret.key` and bound to `(host_id, site_id, collection)` with a 5-minute clock-skew window and duplicate `record_id` replay protection.
- **EXIF-Stripped, Script-Safe Image Uploads:** Browser-side `window.agora.compressImage(file)` redraws picked images onto an offscreen canvas (`<= 900px`, WebP/JPEG auto-stepped under ~145 KB), **stripping GPS/EXIF metadata before leaving the device**. Server-side validation enforces `data:image/(webp|jpeg|png);base64,` plus **binary magic-header verification** (`RIFF/WEBP`, `\xff\xd8\xff`, `\x89PNG`), blocking SVG and script-bearing payloads outright.
- **Forum Primitives:** `parent_collection` / `parent_field` wiring auto-computes reply counts, enforces host **thread locking** at the protocol layer, and cascades deletes.
- **Webstore Primitives:** `owner_or_author` read scoping keeps customer orders private, `stock_collection` atomically checks and decrements inventory inside a `BEGIN IMMEDIATE` transaction (preventing oversells), and `notify_mailbox: "orders"` drops a verified copy straight into the merchant's `orders@` inbox.
- **Runtime Policy Overrides (`site_policy`):** Hosts can toggle `open` vs. `pre_moderated`, `read`/`write` access modes, `rate_limit_sec`, `hide_blocked`, and `flag_mailbox` live inside SQLite without modifying `.agora-site.json` on disk.

### 6. Bare-Metal Caged Wi-Fi (`sandbox/agora-wifi.py` & `portal/wifi_dialog.py`)
Brings full wireless usability to bare-metal laptops and USB dongles without ever exposing a radio to the root desktop namespace:

- **Privileged Isolated Helper (`/usr/local/sbin/agora-wifi`):** Runs under `#!/usr/bin/python3 -I` with `shell=False` and a narrow `%agora` NOPASSWD sudoers rule (`/etc/sudoers.d/agora-wifi`).
- **Zero Passphrase Leaks:** PSKs travel strictly via `stdin` (never CLI arguments or `ps aux`); WPA2 passphrases are converted in-memory to PBKDF2-HMAC-SHA1 hex; SSIDs are hex-encoded in `wpa_supplicant` configs to eliminate directive injection. Saved networks are stored in `/var/lib/agora/wifi/networks.json` (`0600 root:root`).
- **MAC Randomization by Default:** Generates a unicast locally-administered random MAC (`02:xx:xx:xx:xx:xx`) before bringing the radio up, falling back gracefully on restrictive drivers.
- **Isolated In-Place DNS & VPN Lock Guard:** Writes `/etc/netns/agora-ns/resolv.conf` in-place so existing bind-mounted DNS handles inside `agora-ns` update live without touching the host's `/etc/resolv.conf`, while stashing DHCP nameservers to `/run/agora/dhcp-resolv.conf` and respecting `/run/agora/vpn-active` whenever `agora-vpn` holds the DNS lock. Uses `dhcpcd -4 -m 300` so wired Ethernet stays preferred if both are connected.
- **Everyday GUI (`portal/wifi_dialog.py`):** Accessible via **Node → Wi-Fi Networks...** and the system tray right-click menu. Features async network scanning, signal/band/security columns, WPA2/WPA3/Open & hidden SSID support, `rfkill` **Enable Radio** button, **Rescan Radios** for hotplugged USB adapters, optional ISO country regdom, and a **Saved Networks** tab with per-network Auto-Connect / Random MAC / Forget toggles.

### 7. Native Caged WireGuard VPN (`sandbox/agora-vpn.py` & `portal/vpn_dialog.py`)
Brings native, bring-your-own WireGuard tunnels strictly inside `agora-ns` with zero central infrastructure and no `wg-quick` shell hooks:

- **Bring Your Own `.conf`:** Import standard WireGuard `.conf` profiles from any trusted no-logs provider (e.g., Mullvad, IVPN, Proton) or your own self-hosted WireGuard VPS—never a developer-run central exit server.
- **Strict Parser & Zero Shell Hooks:** Runs under `#!/usr/bin/python3 -I` with `shell=False` and a narrow `%agora` NOPASSWD sudoers rule (`/etc/sudoers.d/agora-vpn`). Never invokes `wg-quick`; rejects `PreUp`, `PostUp`, `PreDown`, `PostDown`, `SaveConfig`, and `Table` directives outright, validates keys/CIDRs/endpoints strictly, accepts `.conf` payloads only via `stdin`, stores profiles under `/var/lib/agora/vpn/profiles/` (`0600 root:root`), and pipes runtime keys straight to `wg setconf wg0 /dev/stdin` with no temp key files.
- **Fail-Closed `nftables` Kill Switch:** Atomically loads `table inet agora_vpn_killswitch` (`priority filter + 10`, `policy drop`) inside `agora-ns`, permitting only loopback, DHCPv4 renewals, `fwmark 0xca6e` UDP packets to the active endpoint IP:port, and inner `wg0` traffic. Supports **Disconnect (Keep Kill Switch)** lockdown mode (`agora-vpn disconnect --keep-killswitch`) to keep clearnet blocked until explicitly disarmed.
- **DNS Leak Protection:** Writes tunnel DNS in-place to `/etc/netns/agora-ns/resolv.conf` behind a `/run/agora/vpn-active` lock so `/etc/dhcpcd.exit-hook` and `agora-wifi` cannot clobber tunnel DNS during DHCP renewals or Wi-Fi changes; cleanly restores deduplicated clearnet DHCP DNS on full disconnect.
- **Boot Auto-Connect (`agora-vpn-autoconnect.service`):** Runs after `agora-cage.service` and `agora-wifi-autoconnect.service`, bringing up the designated profile automatically (or arming fail-closed lockdown if no uplink route is ready while kill switch is enabled).
- **Portal GUI & Live Telemetry (`portal/vpn_dialog.py`):** Accessible from **Node → VPN Tunnel...**, the right-hand **VPN TUNNEL** sidebar indicator, and the system tray menu. Displays live handshake age, RX/TX byte counters, endpoint/tunnel IPs, `.conf` file/paste import, kill-switch/lockdown controls, and boot auto-connect toggles.

### 8. Modular Agora Portal (`viewer/agora_portal.py` & `viewer/portal/`)
A dark-mode 3-pane PyQt6 + QtWebEngine desktop hub running completely offline on the host, launching silently into the Cinnamon system tray on login (`--background`) for instant wake via its single-instance Unix socket:

| Module | Responsibilities |
| :--- | :--- |
| `config.py` | Dark/green brutalist QSS theme, `#dangerButton` styles, `MAILBOX_PRESETS`, `PDF_EXTS`, menu & template card styling. |
| `ipc.py` | Non-blocking Unix socket bridge (`/run/agora/daemon.sock`) with async workers for chunked downloads & metadata checks. |
| `media_bridge.py` | Ephemeral `127.0.0.1` HTTP 206 media + **`[SITE]` server**. Mints per-site capability tokens locked strictly to `(site_root, ticket_or_local)`, enforces CSP (`connect-src 'self'`), blocks hidden dotfiles, and injects the scoped `window.agora` API (`me`, `info`, `query`, `submit`, `delete`, `flag`, `compressImage`, plus host-gated `moderate`, `policy`, `flags`, `modLog`, `blockAuthor`). |
| `browser_tab.py` | Omnibox (`agora://visit`, `local`, `crawl`, `mail`, `chat`, `contact`), petname display, clickable directory fallback, auto-detection of `[SITE]` folders onto the loopback bridge, loopback-only HTTP navigation guard, peer profile banner with **Browse Files**, scoped/live QUIC search, and `.agora-meta.json` view-only controls (including `#toolbar=0&navpanes=0` on PDFs). |
| `mail_tab.py` | Sortable Inbox/Outbox, editable `Box:` mailbox dropdown (`orders`, `moderation`, etc.), **Delete** with confirmation, 60s auto-refresh, and `#3b82f6` unread badge. |
| `chat_tab.py` | Hosted/Joined room sidebars, **Host Room** & **Join / Discover** dialogs, HTML-escaped transcript, member actions (**Mail / Save Contact / Block / Kick**), and unread badge. |
| `contacts_tab.py` | Petname Contacts editor, discovered peers list, and `ALL` vs. `COMMS` blocklist controls. |
| `sites_mod_tab.py` | **Portal-level Site Moderation Overview** across all local `[SITE]` folders: amber `#e06c3a` attention badge + 60s silent polling, XSS-safe plain-text Records Inspector (base64 images replaced with `[embedded image: ~XX KB]`), Flags queue, live DB Policy editor, **Lock Down Site** panic button, Audit Log viewer, and one-click **Block Author** sync into Contacts & Blocks. |
| `wifi_dialog.py` | Dark-mode GUI dialog for scanning, joining, and managing Wi-Fi networks strictly inside `agora-ns`. |
| `vpn_dialog.py` | Dark-mode GUI dialog for importing `.conf` profiles, toggling the fail-closed `nftables` kill switch/lockdown, monitoring live WireGuard handshake & RX/TX stats, and managing boot auto-connect inside `agora-ns`. |
| `onboarding.py` | **WelcomeDialog** and **5 Node Templates** (`Universal Client`, `Dedicated Share Host`, `Web Store`, `Community Forum`, `Private Client`) with **custom Site Name & auto-slugged folder creation** so a single node can host multiple independent stores and forums side by side. |
| `main_window.py` | `Node` menu bar, system tray icon with unread/mod badges & live VPN state, F11 fullscreen, left-pane **`Local` | `Peer`** collapsible folder trees with `[SITE]` collapsing, identity/template/presence/VPN sidebar panel, and cross-tab signal wiring. |

### 9. `agora-connect`: The Controlled Clearnet Gateway
Because Agora OS locks the entire desktop into an offline root namespace (`inet agora_root_cage`), **`agora-connect`** is the integral, intentional gateway that lets users, contributors, and auditors reach the outside clearnet on demand—without ever dropping host isolation (and automatically routing through `wg0` whenever `agora-vpn` is connected):

- **Process-Scoped Egress:** Running `agora-connect <command> [args...]` executes *only that specific process* inside `agora-ns`. The rest of your desktop remains completely off the grid, and the moment the command exits, that clearnet connection is gone.
- **Sandboxed Clearnet Browser:** `agora-connect firefox-esr` (pinned directly on the Cinnamon panel and menu as **Firefox (Sandboxed Clearnet)**; the unsandboxed launcher is diverted away) launches Firefox ESR inside both `agora-ns` **and** a `firejail` AppArmor sandbox with dark system theme, telemetry stripped, WebRTC/fingerprinting hardened, and uBlock Origin pre-installed. Pass `--ephemeral` for a burn-after-reading disposable session.
- **Package Management & CLI Tools:** Update Debian packages, pull git repos, or inspect network behavior strictly through the cage:
  ```bash
  agora-connect apt update && agora-connect apt upgrade
  agora-connect git clone [https://github.com/](https://github.com/)<org>/<repo>.git
  agora-connect curl -I [https://example.org](https://example.org)
  ```
- **Online VSCodium for Contributors & Bug Hunters:** VSCodium is pre-installed and configured offline-first (`update.mode: "none"`, `telemetry.telemetryLevel: "off"`). Whenever you want to **install extensions, pull language servers, or check updates**, simply launch it through the gateway:
  ```bash
  agora-connect codium
  ```
  When you're done installing extensions, close it and open VSCodium normally from the menu to code completely offline again.

---

# Built-In Moderation & Community Safety

Decentralized networks have the potential to turn into unmoderated "dark or grey nets" if operators aren't given practical tools to defend their own nodes. Agora OS enforces **host-sovereign moderation** on every `[SITE]` and across every node connection:

- **Inline Site Controls:** Both the **Community Forum** and **Web Store** templates include clean inline dark drawers (no ugly browser popups) for **Policy**, **Flag**, **Block Author** (Hide vs. Purge), **Mod Queue (Pending)**, **Flagged**, **Hidden**, and **Mod Log**.
- **Portal-Level Moderation Overview (`sites_mod_tab.py`):** One centralized tab overseeing *every* local `[SITE]` folder on your machine—including custom or hand-written manifests—with live amber tab/tray attention badges.
- **Emergency Site Lockdown:** One-click **Lock Down Site** flips every collection on a brigaded forum or store to `owner_only` + `pre_moderated` immediately and logs the event to `mod_log`.
- **Blocks Synergy:** Blocking a peer in **Contacts & Blocks** (`all` or `comms`) automatically hides their *existing* threads and replies from visitors (and excludes them from reply counts), while `Full Block` purges their indexed files from FTS5.

---

# Pre-Beta `.ova` Testing Guide (VirtualBox)

The clean, wiped **`v0.01.2-prebeta`** golden **`.ova`** image (**2.4 GB**, 2-part split) is **available now** for community security audits and functionality testing.

- **Default VM Credentials:** `agora` / `agora` *(root password is also `agora` for pre-beta VM testing — change both immediately with `passwd` for any real-world use)*
- **Single-VM Quickstart:** Import once, boot, click the green **A** icon in the Cinnamon system tray to open **Agora Portal**, and click straight into the pre-loaded **Support** and **Media** community test nodes on your start page.
- **Why `.ova` instead of sharing a raw `.vdi`?** VirtualBox rejects attaching the same `.vdi` file to two VMs due to duplicate disk UUIDs. Importing an `.ova` lets you spin up two completely independent virtual machines in minutes for full local P2P and adversarial testing.

### How to Spin Up Two Test Nodes in VirtualBox
1. **Reassemble & verify the checksum:** Concatenate `agora-os-v0.01.2-prebeta.ova.part*` into `agora-os-v0.01.2-prebeta.ova` and verify against `SHA256SUMS`.
2. **Import Node A:** *File → Import Appliance...* → select `agora-os-v0.01.2-prebeta.ova`, name it **`agora-node-a`**, and set **MAC Address Policy → Generate new MAC addresses for all network adapters**.
3. **Import Node B:** Repeat the import, name it **`agora-node-b`**, and again **Generate new MAC addresses for all network adapters**.
4. **Boot Both VMs:** Each node generates its own fresh Ed25519 `secret.key`, `index.db`, `mail.db`, and isolated site databases on first boot, then starts **Agora Portal** silently in the system tray (click the tray icon to open the window and **Welcome** guide).
5. **Pair & Test:**
   - Copy **Node A**'s ticket from the right-hand **Node Identity** panel and add it as a petname contact (e.g. `nodea`) on **Node B**.
   - Create a custom-named **Community Forum** and **Web Store** on Node A via **Node → Node Templates...**, upload a local image, browse them from Node B over QUIC, post signed threads/replies with photos, submit a **Flag**, place a **Web Store Order**, and watch **Moderation** and **`orders@` / `moderation@`** badges light up on Node A.
   - Test **Node → VPN Tunnel...** (or `agora-vpn`) with a WireGuard `.conf`: confirm `PostUp` shell hooks are rejected, connect, verify `iroh` P2P traffic flows over `wg0`, and test **Disconnect (Keep Kill Switch)** to verify clearnet egress drops at `inet agora_vpn_killswitch`.
   - Test `agora-connect` from a terminal (`ping -c 1 1.1.1.1` fails in root; `agora-connect ping -c 1 1.1.1.1`, `agora-connect firefox-esr --ephemeral`, and `agora-connect codium` work cleanly inside `agora-ns`).
   - *(Optional RF test)* Pass through a USB Wi-Fi adapter in VirtualBox USB settings and test **Node → Wi-Fi Networks... → Rescan Radios**.

### Privacy & VPN Guidance

Agora OS `v0.01.2-prebeta` ships with native bring-your-own WireGuard support (`agora-vpn`) directly inside `agora-ns`—or you can continue running a VPN on your host OS or router.

- **What it helps with:** Routes both `agora-daemon` (`iroh` QUIC) and `agora-connect` through your chosen WireGuard exit while enforcing a fail-closed `nftables` kill switch and DNS leak lock inside `agora-ns`.
- **What it does not do:** A VPN shifts trust to your VPN provider (or self-hosted VPS) and is **not** multi-hop anonymity like Tor or I2P. Strict or symmetric NAT on some VPN providers can also limit direct UDP hole-punching and cause `iroh` to lean more heavily on relays.
- **No central Agora-operated VPN:** Agora OS will **not** route user traffic through a developer-run central VPS. That would create a single point of trust, observation, bandwidth failure, and abuse liability—contradicting Agora's decentralized design.

> **Pre-Beta Notice:** Agora OS `v0.01.2-prebeta` is **unaudited software intended for security research and testing**. Features such as **Wine Windows compatibility**, **offline local LLM assistant (`agora-llm.service`)**, **P2P Opus voice chat**, and **Android companion client** are actively in development for post-v0.01 releases.

---

# Development Roadmap

## Phase 1: Core Foundation (Complete)
- [x] **Day 0 — Base Image:** Minimal Debian 13 (Trixie) + Cinnamon desktop environment with VirtualBox dev workflow.
- [x] **Module 1 — Isolation Boundary (`sandbox/`):** Persistent `agora-ns`, `agora-ns.nft`, read-only `~/Agora` bind mount, `agora-cage.service`, and `agora-connect`.
- [x] **Module 2 — P2P Daemon & Bridge (`daemon/`):** Persistent Ed25519 `SecretKey` + `EndpointTicket` over `iroh` QUIC (`agora/1`), `/run/agora/daemon.sock`, and verified two-node transfer.
- [x] **Module 3 — Federated Indexer (`indexer/`):** Manifest builder and zero-dependency SQLite FTS5 full-text search.
- [x] **Module 4 — Agora Portal (`viewer/`):** Unified 3-pane PyQt6 + QtWebEngine desktop interface.

## Phase 2: Protocol, Media, Comms, Site Engine, Moderation, Wi-Fi & VPN (Complete)
- [x] **Byte-Range Media & Inline PDF Streaming:** HTTP 206 bridge with `Range: bytes=-N` suffix reads and Celluloid/mpv playback.
- [x] **Async P2P Mail (`mail/` & `mail_tab.py`):** Ed25519 `v2` envelopes, editable `Box:` mailbox presets, retry cancellation, verified site notices, and unread badges.
- [x] **Hardened Clearnet Gateway (`agora-connect` + Firefox):** Process-scoped `agora-ns` wrapper, `firejail`-sandboxed Firefox with disposable mode, dark system theme & uBlock Origin, and unsandboxed launcher diverted away.
- [x] **Hardened 5-Layer Network Cage:** Root loopback-only `inet agora_root_cage`, `sysctl` hardening, pre-DHCP ordering, multi-NIC/Wi-Fi `wiphy` sweeper, `udev` hotplug, and `systemd` hardening (`3.3 OK`).
- [x] **Pooled Multiplexed QUIC (`PeerConnectionPool`):** Dial locking, multi-stream `accept_bi()`, 512 KB stream cap, and deduplicated handshake telemetry.
- [x] **RAM-Only Live P2P Chat Rooms (`chat/` & `chat_tab.py`):** Public/private rooms, `agora://chat/` invites, anti-spoofing QUIC `remote_id` binding, rate limits, kick, and DND/blocklist gating.
- [x] **Site Data Engine (`sites/agora_sites.py`):** Isolated SQLite per `[SITE]`, declarative `.agora-site.json` schemas, host-bound Ed25519 submissions, custom site names & slugs, EXIF-stripped canvas image uploads with magic-byte validation, atomic Webstore stock decrements, and `orders@` mail drops.
- [x] **Scoped Loopback `[SITE]` Bridge (`media_bridge.py`):** Capability-token isolation per `(site_root, ticket)` with strict CSP and `window.agora` JS API.
- [x] **Site Moderation & Portal Overview (`sites_mod_tab.py`):** Inline Forum/Store mod drawers, flagging to `moderation@`, DB-backed live policy overrides, emergency site lockdown, audit logs, and **14/14** automated UI + backend tests passing.
- [x] **Bare-Metal Caged Wi-Fi (`agora-wifi` & `wifi_dialog.py`):** `iw`/`wpa_supplicant`/`dhcpcd`/`rfkill` strictly inside `agora-ns`, isolated live DNS, hex SSID encoding, random MAC default, GUI dialog, and **7/7** automated tests (including live `mac80211_hwsim` radio sweep).
- [x] **Bring-Your-Own Caged WireGuard VPN (`agora-vpn` & `vpn_dialog.py`):** `python3 -I` helper (`shell=False`, zero `wg-quick` hooks, `wg setconf wg0 /dev/stdin`), stackable fail-closed `nftables` kill switch (`inet agora_vpn_killswitch`, `fwmark 0xca6e`), `/run/agora/vpn-active` DNS leak guard across `dhcpcd.exit-hook` and `agora-wifi`, boot auto-connect unit, and Portal sidebar/tray/dialog controls.

## Phase 3: OS Polish & Pre-Beta `.ova` Releases (Released — Auditing Open)
- [x] **Brutalist Dark-Mode Identity & Base Suite:** Solid black wallpaper, Mint-Y-Dark theme + green Mint-Y icons, dark Firefox/Qt/GTK defaults, `gnome-terminal`, GIMP, VSCodium (offline-first, online via `agora-connect codium`), LibreOffice, Celluloid, KeePassXC, `mat2`, Flameshot, and auditor CLI tools.
- [x] **User Migration (`agora:agora`):** Migrated cleanly to UID `1000` (`agora` / `agora-desktop` + `agora` IPC group), removed legacy dev account, and updated `/etc/skel` + Cinnamon panel defaults.
- [x] **Silent Resident Tray Autostart & 2.4 GB Golden `.ova`:** Portal boots quietly into the system tray (`--background`); full golden wipe of keys, VPN/Wi-Fi profiles, SQLite DBs, `machine-id`, swap, and free space; published `agora-os-v0.01.2-prebeta.ova` + `SHA256SUMS`.
- [ ] **Community Security & Functionality Audit:** Gathering external feedback on firewall isolation, `agora-connect`, `agora_sites.py`, `media_bridge.py`, `agora-wifi`, and `agora-vpn`.

## Phase 4: Offline AI Assistant & Legacy App Compatibility (Planned)
- [ ] **Offline Local LLM & Voice Assistant (`agora-llm.service` + `agora-agent.service`):** `llama.cpp` bound strictly to `/run/agora/llm.sock` (zero TCP ports) with portable CPU + Vulkan support, SQLite FTS5 RAG over local Agora docs, and optional STT/TTS voice control docked in `portal/agent_tab.py`.
- [ ] **Isolated Native Wine Integration:** Disposable, offline Wine sandbox (Bubblewrap / Firejail + isolated prefix) for running legacy Windows `.exe` applications with zero network access and no host home write access.

## Phase 5: Reproducible ISO, Seed Network & Extended VPN Protocols (Planned)
- [ ] **Automated Bootable ISO (`scripts/`):** Reproducible hybrid live/install **v0.01 beta** ISO using Debian 13 `live-build`.
- [ ] **Optional OpenVPN Support for `agora-vpn`:** Extend the existing WireGuard `agora-vpn` backend with `.ovpn` + stdin-only credentials if needed by bare-metal users.
- [ ] **Multi-Node Seed Testbed & Optional Relay:** Persistent desktop + headless CLI seed nodes, a proof-of-concept decentralized software repository (`.deb` / AppImage node), and documentation for opt-in self-hosted `iroh` relays (assisting encrypted QUIC hole-punching/fallback without handling clearnet web browsing).
- [ ] **Web-of-Trust Advisory Feeds:** Opt-in signed community advisory lists (`nsfw`, `scam`, `malware`, `spam`) layered on top of local moderation.

## Phase 6: Mobile Companion & Voice Extensions (Future)
- [ ] **P2P Opus Voice Chat:** Encrypted live voice rooms layered on top of `agora/1`.
- [ ] **Android Companion Client (`iroh-ffi`):** Native Kotlin client sharing the exact Rust QUIC engine, `agora/1` ALPN, `EndpointTicket` format, QR code pairing, and Media3/ExoPlayer byte-range streaming.

---

# Documentation & Community

- **[`THREAT_MODEL.md`](THREAT_MODEL.md)** — Detailed security architecture, trust boundaries, cryptographic guarantees, `agora-connect` & `agora-vpn` egress models, known limitations, and explicit audit targets.
- **[`CONTRIBUTING.md`](CONTRIBUTING.md)** — Dual-VM setup, `agora-connect` developer workflow (including `agora-connect codium`), testing suites, safe coding conventions, and how to report vulnerabilities or submit patches.

---

# License

Licensed under the GNU General Public License v3.0 (GPLv3). Free as in freedom.
