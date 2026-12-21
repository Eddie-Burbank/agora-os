# Agora OS

**Your computer. Your data. Your server. Your internet.**

Agora OS is a Debian-based Linux operating system designed around a simple premise: the internet should live on people's desks, not inside corporate data centers. Built on a lean Debian 13 (Trixie) base with the Cinnamon desktop, Agora OS pairs **strict multi-layer host-level network isolation** with a native, tracker-free, cryptographically authenticated peer-to-peer ecosystem.

> **Current Status:** Two-node dual-VM cluster (`agora` & `agora-node-b`) fully online, hardened, and verified—complete with root-namespace loopback lockdown, automatic multi-NIC sweeping, pooled `iroh` 1.2.0 QUIC transport, byte-range video/audio/PDF streaming, Ed25519 dead-drop mail, node templates, and live RAM-only P2P chat rooms.

---

# The Manifesto

The modern web has been reduced to a handful of corporate landlords, surveillance capitalism, and bloated cloud infrastructure. Publishing a simple webpage, sharing music, or running a small business storefront shouldn't require monthly SaaS rent, ad-tech trackers, or handing your identity over to a third-party platform.

## Agora OS is built on four principles:

1. **Freedom by Default** — Zero cookies, zero telemetry, zero trackers. You own your machine, your identity, and everything you choose to publish.
2. **Servers on Desks, Not in Data Centers** — Every Agora installation is both a client and a publisher. Drop an HTML page, a PDF, a photo gallery, an album, or a storefront into your `~/Agora` folder, and it is live on the network—no hosting bills, no middlemen.
3. **Built on Trust and Community** — Anonymity isn't the only way to build a free web. Agora is designed for real people, independent creators, and local businesses to connect directly over encrypted peer-to-peer streams without surveillance or algorithmic gatekeeping.
4. **Compartmentalized by Design** — Freedom shouldn't come at the cost of security. Your personal desktop stays completely off the grid; all external network activity happens inside a strict, unprivileged isolation cage that fails closed on every layer.

---

# Architecture & Repository Layout

Agora OS is built modularly on top of a minimal Debian 13 + Cinnamon base and deployed into `/opt/agora/` with runtime state isolated under `/var/lib/agora/` and `/run/agora/`:

```text
agora-os/
├── sandbox/    # Multi-layer network isolation: root loopback cage, agora-ns, multi-NIC/wiphy sweeper, nftables, udev & sysctl
├── daemon/     # Python 3.13 + iroh 1.2.0 QUIC daemon, PeerConnectionPool, systemd hardening, byte-range server & Unix bridge
├── indexer/    # Directory manifest watcher, SQLite FTS5 federated/scoped/live search, petname contacts & node blocklist
├── mail/       # Ed25519-signed async P2P dead-drop mail store (v2 envelopes, mailbox presets, delete, 60s retry loop)
├── chat/       # RAM-only host-authoritative Live P2P Chat manager (ring buffers, anti-spoofing, rate limits, kick/DND gating)
├── viewer/     # Modular 3-pane Agora Portal (agora_portal.py + portal/: browser, PDF/media bridge, mail, chat, contacts, onboarding)
└── scripts/    # Base OS provisioning & Debian 13 live-build ISO automation (upcoming v0.01 beta)
```

---

# Project Development Progress Screenshots

<img width="100%" alt="1" src="https://github.com/user-attachments/assets/90b9a250-07b6-4713-ad89-b320ab65cda7" />
<img width="100%" alt="2" src="https://github.com/user-attachments/assets/75ee33b5-b633-42ac-ae9b-51fbba64d16e" />
<img width="100%" alt="3" src="https://github.com/user-attachments/assets/9c2877ef-c298-4c18-8165-6f9bf225df1b" />
<img width="100%" alt="4" src="https://github.com/user-attachments/assets/c224544b-6315-4740-ab09-fa29b608d1b8" />
<img width="100%" alt="5" src="https://github.com/user-attachments/assets/e9c31e49-67e8-4bd2-9872-461bdc0cde40" />
<img width="100%" alt="6" src="https://github.com/user-attachments/assets/cea8560b-4012-4d7f-a453-5a15e764efae" />
<img wwidth="100%" alt="7" src="https://github.com/user-attachments/assets/4acf29e2-1f4f-4418-96f1-3541dfa61273" />
<img width="100%" alt="8" src="https://github.com/user-attachments/assets/95cbf33b-3a92-42d3-a7a8-22b2afb6f873" />
<img width="100%" alt="9" src="https://github.com/user-attachments/assets/9f1e1fdd-4e3e-4246-922a-ac573f692986" />
<img width="100%" alt="10" src="https://github.com/user-attachments/assets/637bff10-03e3-4cb7-a8e0-26a1b634417a" />
<img width="100%" alt="11" src="https://github.com/user-attachments/assets/edffe5b1-17c3-481a-ad98-693f99973c02" />
<img width="100%" alt="12" src="https://github.com/user-attachments/assets/67ba86f0-bfed-4526-baa1-f4665ae4c6f7" />

---

# Technical Deep Dive: The Hardened Network Stack

Agora OS does not rely on application-level "offline modes" or polite firewall hints. Isolation is enforced by the Linux kernel across **five independent layers** that fail closed even if a second Ethernet port, Wi-Fi card, or USB tether is hotplugged after boot.

## Layer 1 — Root Namespace Loopback-Only Cage (`agora_root_cage`)
The desktop runs in the root network namespace, where `agora-root-lockdown.service` loads `/etc/nftables.d/agora-root-cage.nft` at `sysinit.target` (before `network-pre.target` and `agora-cage.service`).

- **Priority `-10` Default-Drop Table:** `inet agora_root_cage` hooks `input`, `output`, and `forward` at `priority filter - 10` with `policy drop`. Because netfilter evaluates every base chain at a given hook, any non-loopback IPv4/IPv6 packet in the root namespace is dropped even if another firewall table allows it.
- **Explicit Loopback Preservation:** Only `iifname "lo"` and `oifname "lo"` are accepted—keeping Unix domain sockets (`/run/agora/daemon.sock`) and the Portal's ephemeral `127.0.0.1` HTTP 206 `MediaBridge` working seamlessly.
- **Flush Protection:** `/etc/nftables.conf` includes `/etc/nftables.d/agora-root-cage.nft` at the bottom so restarting `nftables.service` can never accidentally wipe the cage.
- **Kernel Sysctl Hardening (`/etc/sysctl.d/99-agora-root-hardening.conf`):** Disables IPv4/IPv6 forwarding, Router Advertisements (`accept_ra = 0`), and IPv6 stateless autoconfiguration (`autoconf = 0`) in the root namespace.

## Layer 2 — Pre-DHCP Cage Ordering & Race Elimination (`agora-cage.service`)
Earlier iterations waited for `network-online.target`, allowing host DHCP clients to briefly bring hardware up in root before moving it. The hardened stack closes that boot race completely:

1. `agora-cage.service` runs with `DefaultDependencies=no`, `After=local-fs.target systemd-udevd.service agora-root-lockdown.service`, and `Before=network-pre.target network.target agora-sweep-nics.service agora-daemon.service`.
2. Root `ifupdown` entries for physical NICs are commented out in `/etc/network/interfaces`, and `NetworkManager` (if present) is locked down with `/etc/NetworkManager/conf.d/99-agora-unmanaged.conf` (`unmanaged-devices=*`) so no raw `AF_PACKET` DHCP socket can touch a root interface.
3. `/usr/local/sbin/agora-setup-cage.sh` creates `agora-ns`, brings up `lo`, and **loads `agora-ns.nft` *before* moving the primary NIC inside and starting `dhcpcd -4`**.
4. `~/Agora` is bind-mounted read-only to `/var/lib/agora/public` (`ro,bind,nosuid,nodev,noexec`) so the unprivileged daemon can serve shared files without write access or visibility into the rest of `/home`.

## Layer 3 — Namespace Firewall (`agora_filter` / `agora-ns.nft`)
Inside `agora-ns`, `/usr/local/sbin/agora-ns.nft` enforces strict ingress control while allowing QUIC relay/NAT traversal:

- **Default Drop Input & Forward:** Only `lo`, `ct state established,related`, DHCPv4 renewals (`udp sport 67 udp dport 68`), and rate-limited Path MTU Discovery ICMP/ICMPv6 control messages (`destination-unreachable`, `packet-too-big`, `time-exceeded`, `parameter-problem` at `10/second`) are permitted inbound.
- **Invalid State Drop & Counters:** Drops `ct state invalid` on both `input` and `output`, with live drop counters (`agora-ns-drop-in`, `agora-ns-drop-fwd`) for real-time auditing via `sudo ip netns exec agora-ns nft list table inet agora_filter`.

## Layer 4 — Multi-NIC, Wi-Fi `wiphy` & Hotplug Sweeping (`agora-sweep-nics.sh`)
To prevent secondary adapters (second Ethernet NIC, onboard Wi-Fi, USB tethers) from leaking out of the root namespace:

- **Boot Sweep:** `agora-sweep-nics.service` scans `/sys/class/net/*` (skipping `lo` and `/sys/devices/virtual/*`), forces every extra physical NIC `DOWN`, and moves it into `agora-ns` where it stays **`DOWN`**.
- **Wi-Fi `wiphy` Isolation:** Detects `phy80211` radios and moves the entire physical radio using `iw phy <phy> set netns name agora-ns` so no sibling virtual interfaces remain in root. If `agora-ns` is missing or `iw` is not installed yet, it fails closed by keeping the interface `DOWN` in root.
- **Hotplug `udev` Rule (`/etc/udev/rules.d/99-agora-net-cage.rules`):** Automatically triggers `systemctl --no-block start agora-sweep-nics.service` whenever a non-virtual network device is added after boot.

## Layer 5 — Daemon systemd Hardening (`agora-daemon.service` + Drop-Ins)
`agora-daemon.service` runs as the unprivileged `agora-net:agora` user directly inside `/run/netns/agora-ns` with strict containment (`/etc/systemd/system/agora-daemon.service.d/hardening.conf`):

- **Capabilities & Syscalls:** `CapabilityBoundingSet=` (empty), `AmbientCapabilities=` (empty), `NoNewPrivileges=true`, `SystemCallArchitectures=native`, `RestrictSUIDSGID=true`, `RestrictRealtime=true`, `LockPersonality=true`.
- **Address Families & Namespaces:** `RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK` (keeping `AF_NETLINK` for `iroh`'s route watcher), `RestrictNamespaces=true`.
- **Filesystem & Exposure:** `ProtectSystem=strict`, `ProtectHome=read-only`, `PrivateTmp=true`, `ProtectKernelTunables=true`, `ProtectKernelModules=true`, `ProtectKernelLogs=true`, `ProtectControlGroups=true`, `ProtectClock=true`, `UMask=0027`, and explicit `ReadWritePaths=/run/agora /var/lib/agora/node /var/lib/agora/mail`.
- **Result:** `systemd-analyze security agora-daemon.service` reports an overall exposure level of **`3.3 OK`** (with `secret.key` locked at `0600` and `/var/lib/agora/*` databases at `0640`/`0750`).

---

# Core Subsystems

### 1. The P2P Daemon (`daemon/agora_daemon.py`)
- **Transport:** `iroh` **1.2.0** (`agora/1` ALPN) over QUIC with persistent Ed25519 `SecretKey` and shareable `EndpointTicket`.
- **Pooled Multiplexed QUIC (`PeerConnectionPool`):** Reuses authenticated QUIC connections per peer with per-peer dial locking, a `120s` idle TTL, and a single automatic retry on stale drops. Server-side `handle_peer_connection()` accepts multiple concurrent `accept_bi()` streams (semaphore-capped at 32) on one session—eliminating overlapping-handshake contention during PDF/media streaming and chat polling.
- **Handshake Telemetry:** Deduplicates transient external QUIC handshake warnings (such as `n0` `:7842` relay discovery probes) into clean single-line logs with resolved `from=` / `local=` addresses instead of noisy stack traces.
- **Byte-Range Streaming & Security:** Exposes `stat`, `get_range`, `peer_stat`, and `peer_get_range` (1 MB chunk cap) with strict `Path.is_relative_to()` sandboxing. Enforces independent **Node Sharing** (`node_online`) and **Chat / Comms** (`chat_online` / DND) toggles plus per-node `all` and `comms` blocklists.

### 2. Federated Discovery, Contacts & Blocklist (`indexer/agora_index.py`)
- **SQLite FTS5 Search:** Indexes `~/Agora` on startup (skipping `.agora-meta.json` and `.agora-site.json`), crawls remote peers on demand, supports filtering by all nodes, local-only, or single peer, and provides rate-capped live QUIC `peer_search`.
- **Petname Contacts & Blocklist:** Maps local aliases (`TestNode`, `orders@TestNode`, `handle@shortid`) to cryptographic `endpoint_id`s and tickets. Enforces `all` (full block + index purge) or `comms` (mail + chat only).

### 3. Async P2P Mail (`mail/agora_mail.py`)
- **Ed25519 `v2` Dead-Drops:** Canonically signed envelopes binding sender public key to `endpoint_id`, carrying `sender_ticket`, `sender_handle`, and `mailbox` (`main`, `orders`, `support`, `bookings`, `inquiries`, `general`, or custom names).
- **Store-and-Forward & Deletion:** Offline/DND messages stay queued in SQLite and auto-retry every 60 seconds. `mail_delete` removes Inbox messages or Outbox entries (deleting a `QUEUED` row cleanly cancels future retries).

### 4. RAM-Only Live P2P Chat (`chat/agora_chat.py`)
- **Ephemeral by Design:** Zero disk persistence—every room uses a `deque(maxlen=200)` ring buffer that vanishes instantly on room close or daemon restart.
- **Host-Authoritative & Anti-Spoofing:** Any node can host public or invite-only private rooms (`#general`, `#lounge`, etc.). `sender_id` is stamped directly from the authenticated `iroh` QUIC handshake (`remote_id`), and any supplied `sender_ticket` is verified to match that ID.
- **Moderation & Resilience:** Enforces `chat_online` (DND), `all`/`comms` blocklists, per-sender sliding-window rate limits (`10` msgs / `5s`), stale member pruning (`90s` TTL), host **Kick**, monotonic background polling (`1.5s` active, `5s` backoff), and automatic sequence-reset recovery if a host restarts.

### 5. Modular Agora Portal (`viewer/agora_portal.py` & `viewer/portal/`)
A dark-mode 3-pane PyQt6 + QtWebEngine desktop hub running completely offline on the host:

| Module | Responsibilities |
| :--- | :--- |
| `config.py` | Dark/green brutalist QSS theme, `#dangerButton` styles, `MAILBOX_PRESETS`, `PDF_EXTS`, `MENU` & template card styling. |
| `ipc.py` | Non-blocking Unix socket bridge (`/run/agora/daemon.sock`) with async workers for chunked downloads & metadata checks. |
| `media_bridge.py` | Ephemeral `127.0.0.1` HTTP 206 bridge supporting HTML5 audio/video/image streaming, **inline PDF rendering** (including `Range: bytes=-N` suffix reads), and Celluloid/mpv launch. |
| `browser_tab.py` | Omnibox (`agora://visit`, `local`, `crawl`, `mail`, `chat`, `contact`), petname display, clickable directory fallback when root `index.html` is missing, peer profile banner with **Browse Files**, scoped/live QUIC search, and `.agora-meta.json` view-only enforcement (`#toolbar=0&navpanes=0` on PDFs). |
| `mail_tab.py` | Sortable Inbox/Outbox, editable `Box:` mailbox dropdown, **Delete** buttons with confirmation, 60s auto-refresh preserving selection, and `#3b82f6` blue unread tab badge. |
| `chat_tab.py` | Hosted/Joined room sidebars, **Host Room** & **Join / Discover** dialogs (auto-unpacking `agora://chat/` invite links), HTML-escaped transcript, member actions (**Mail / Save Contact / Block / Kick**), and blue unread tab badge. |
| `contacts_tab.py` | Petname Contacts editor, discovered peers list, and `ALL` vs. `COMMS` blocklist controls. |
| `onboarding.py` | **WelcomeDialog** (First Steps + Quick Guide + startup toggle) and **Node Templates** (`Universal Client`, `Dedicated Share Host`, `Web Store` with `[SITE] my-store` + `orders@`/`support@` links, and `Private Client`). |
| `main_window.py` | `Node` menu bar, left-pane **`Local` | `Peer`** collapsible folder trees with `[SITE]` collapsing, identity/template/presence panel, and cross-tab signal wiring. |

### 6. The Hardened Clearnet Bridge (`agora-connect` + Firefox)
When you intentionally need to reach the legacy clearnet, `agora-connect` punches a single, temporary, process-scoped hole through `agora-ns`. Firefox runs inside a `firejail` sandbox with `mozilla.cfg`, `policies.json` (telemetry stripped, WebRTC/fingerprinting hardened), optional disposable profiles, and uBlock Origin pre-installed.

---

# Agora OS — Development Roadmap

## Phase 1: Core Foundation (Complete)
- [x] **Day 0 — Base Image:** Minimal Debian 13 (Trixie) + Cinnamon desktop environment with VirtualBox dev workflow.
- [x] **Module 1 — Isolation Boundary (`sandbox/`):** Persistent `agora-ns` namespace, `agora-ns.nft`, read-only `~/Agora` bind mount, `agora-cage.service`, and `agora-connect` CLI wrapper.
- [x] **Module 2 — P2P Daemon & Bridge (`daemon/`):** Persistent Ed25519 `SecretKey` + `EndpointTicket` over `iroh` QUIC (`agora/1`), `/run/agora/daemon.sock`, `agora_ctl.py`, and verified two-node QUIC transfer.
- [x] **Module 3 — Federated Indexer (`indexer/`):** Manifest builder and zero-dependency SQLite FTS5 full-text search (`reindex`, `crawl`, `search`).
- [x] **Module 4 — Agora Portal v0.1 (`viewer/`):** Unified 3-pane PyQt6 + QtWebEngine desktop interface.

## Phase 2: Protocol Upgrades, Media, Mail, Chat & Hardening (Complete — Core)
- [x] **Byte-Range Media & Inline PDF Streaming:** `stat`, `get_range`, `peer_stat`, `peer_get_range` feeding the loopback HTTP 206 bridge with `Range: bytes=-N` suffix reads for inline PDF viewing and Celluloid/mpv streaming.
- [x] **Async P2P Mail (`mail/` & `mail_tab.py`):** SQLite inbox/outbox, Ed25519 `v2` envelopes, editable `Box:` mailbox dropdown, **Delete** (Inbox + Outbox retry cancellation), 60s auto-refresh, and blue unread tab dot.
- [x] **Hardened Clearnet Bridge (`agora-connect` Firefox):** Single-connection `firejail`-sandboxed Firefox launcher with disposable mode, `mozilla.cfg`, `policies.json`, and uBlock Origin.
- [x] **Modular Portal Architecture & QoL Drop:** Split into `viewer/portal/`, added **`Local` | `Peer`** collapsible folder trees, `[SITE]` collapsing, petname Connect bar resolution, missing `index.html` directory fallback, `.agora-meta.json` view-only controls (including PDF toolbar hiding), and live peer profile banners.
- [x] **Node Templates & First-Boot Onboarding:** `WelcomeDialog` (First Steps + Quick Guide + startup toggle) and 4 real templates (`Universal Client`, `Dedicated Share Host`, `Web Store`, `Private Client`).
- [x] **Hardened Multi-Layer Network Stack (Batch 3 + Option 1):** Root-namespace loopback-only `inet agora_root_cage`, `agora-root-lockdown.service`, `sysctl` hardening, pre-DHCP `agora-cage.service` ordering, `ifupdown`/`NetworkManager` raw-socket guards, `agora-sweep-nics.sh` (multi-NIC + Wi-Fi `wiphy` + hotplug `udev`), PMTUD + drop counters in `agora-ns.nft`, `UMask=0027`, and `agora-daemon.service` systemd hardening (`3.3 OK`).
- [x] **Pooled Multiplexed QUIC (`PeerConnectionPool`):** Connection reuse with dial locking, multi-stream `accept_bi()`, `iroh` 1.2.0 async address telemetry, and deduplicated handshake logs.
- [x] **RAM-Only Live P2P Chat Rooms (`chat/` & `chat_tab.py`):** Public/private hosted rooms, discovery + `agora://chat/` invite links, anti-spoofing QUIC `remote_id` binding, rate limits, host **Kick**, DND/blocklist gating, HTML escaping, monotonic background polling, and blue unread tab dot.
- [ ] **Decentralized Moderation & Web-of-Trust:** Local content flags, opt-in signed community advisory feeds (`nsfw`, `scam`, `malware`, `spam`), and personal Web-of-Trust vouches/notes tied to cryptographic keys.
- [ ] **Small-Business Storefront Backend (Signed JSON Orders):** Extend the `Web Store` template with Ed25519-signed JSON order payloads routed to the merchant's `orders@` mailbox and ingested into a private SQLite DB outside `~/Agora`—keeping payments completely non-custodial and payment-agnostic.
- [ ] **Bare-Metal Wi-Fi Support Inside `agora-ns`:** Pre-install `iw` and `wpasupplicant` on the base image to move and manage `phy80211` radios natively inside `agora-ns`.
- [ ] **P2P Opus Voice Chat (Optional Future Extension):** Encrypted live voice rooms layered on top of `agora/1`.

## Phase 3: Offline AI Assistant & Legacy App Compatibility
- [ ] **Offline Local LLM & Voice Assistant (`agora-llm.service` + `agora-agent.service`):**
  - Run `llama.cpp` (`llama-server`) bound strictly to a Unix socket (`/run/agora/llm.sock`, zero TCP ports) with portable CPU + Vulkan support (auto-bypassing software `lavapipe` on GPU-less/VM hosts).
  - Default to a fast, small offline model paired with `/opt/agora/agent/system.md` and local SQLite FTS5 RAG over Agora docs.
  - Wire `agora-agent.service` (`/run/agora/agent.sock`) for text + streaming voice (STT → LLM → sentence-buffered TTS) docked in `portal/agent_tab.py` and triggered via Cinnamon hotkey.
- [ ] **Isolated Native Wine Integration:**
  - Disposable, completely offline Wine/containerized execution sandbox (Bubblewrap / Firejail + dedicated Wine prefix) for running legacy Windows `.exe` applications without network access or write access to the host home directory.

## Phase 4: OS Polish, Desktop Experience & v0.01 Beta ISO
- [ ] **Brutalist Dark-Mode Identity:** Solid black wallpaper, dark-mode Cinnamon panels/menus, dark-green accent palette, matching Qt/GTK themes, custom GRUB/Plymouth boot splash, and Agora Portal autostart.
- [ ] **Curated Base Applications:** Strip unnecessary bloat from Debian 13 and pre-install essential offline-friendly tools (editor, Celluloid, archive manager, terminal, image editor, `iw`, `wpasupplicant`).
- [ ] **Automated Bootable ISO (`scripts/`):** Reproducible hybrid live/install **v0.01 beta** ISO using Debian 13's `live-build` toolchain (`auto/` and `config/` trees with `includes.chroot`, bundling all systemd units, drop-ins, `nftables` cages, `udev` rules, and `/opt/agora/`).

## Phase 5: Seed Network & Public Beta
- [ ] **Multi-Node Seed Testbed:** Spin up 3 persistent test VMs (one full Cinnamon desktop + two headless Debian CLI seed nodes) plus a proof-of-concept decentralized software node (`.deb` / AppImage mini-repo).
- [ ] **v0.01 Beta Release:** Publish signed ISO checksums (`SHA512SUMS`), a quick-start VM testing guide, clone-scrub automation, and initial seed node tickets for community NAT traversal and firewall auditing.

## Phase 6: Mobile Companion Client (Android)
Because Agora's transport layer is built on `iroh-ffi`, the core networking engine remains identical on mobile—wrapping the same Rust QUIC engine, `agora/1` ALPN protocol, and `EndpointTicket` format under a native Kotlin layer via `uniffi-rs`.

- [ ] **Shared Core, Kotlin Layer (`iroh-ffi`):** Native Android bindings (`aarch64` / `armv7`) with 1:1 API parity.
- [ ] **Client-First Mobile Architecture:** Consumer-focused client that binds on launch, shuts down cleanly in the background, and stores `SecretKey` in `EncryptedSharedPreferences`.
- [ ] **QR Code Ticket Pairing:** QR code generation in the desktop Portal and built-in scanner on Android for one-tap pairing and crawling.
- [ ] **Native Viewing & Byte-Range Streaming:** `agora://` interception in Android WebView plus Media3 / ExoPlayer streaming over `agora/1` byte ranges.

---

# License
Licensed under the GNU General Public License v3.0 (GPLv3). Free as in freedom.
