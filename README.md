# Agora OS

**Your computer. Your data. Your server. Your internet.**

Agora OS is a Debian-based Linux operating system designed around a simple premise: the internet should live on people's desks, not inside corporate data centers. Built on a lean Debian 13 (Trixie) base with the Cinnamon desktop, Agora OS pairs strict host-level network isolation with a native, tracker-free peer-to-peer ecosystem.

---

# The Manifesto

The modern web has been reduced to a handful of corporate landlords, surveillance capitalism, and bloated cloud infrastructure. Publishing a simple webpage, sharing music, or running a small business storefront shouldn't require monthly SaaS rent, ad-tech trackers, or handing your identity over to a third-party platform.

## Agora OS is built on four principles:

1. **Freedom by Default** — Zero cookies, zero telemetry, zero trackers. You own your machine, your identity, and everything you choose to publish.
2. **Servers on Desks, Not in Data Centers** — Every Agora installation is both a client and a publisher. Drop an HTML page, a photo gallery, an album, or a storefront into your `~/Agora` folder, and it is live on the network—no hosting bills, no middlemen.
3. **Built on Trust and Community** — Anonymity isn't the only way to build a free web. Agora is designed for real people, independent creators, and local businesses to connect directly over encrypted peer-to-peer streams without surveillance or algorithmic gatekeeping.
4. **Compartmentalized by Design** — Freedom shouldn't come at the cost of security. Your personal desktop stays completely off the grid; all external network activity happens inside a strict, unprivileged isolation cage.

---

# Architecture & Repository Layout

Agora OS is built modularly on top of a minimal Debian 13 + Cinnamon base and deployed into `/opt/agora/` with runtime state isolated under `/var/lib/agora/` and `/run/agora/`:

```text
agora-os/
├── sandbox/    # Network namespace isolation (agora-ns), nftables firewall, ~/Agora bind mount & hardened Firefox bridge
├── daemon/     # Python + iroh QUIC P2P node, byte-range file server, mail relay, & Unix socket bridge
├── indexer/    # Directory manifest watcher & SQLite FTS5 federated search
├── mail/       # Ed25519-signed async P2P dead-drop mail store (SQLite inbox/outbox)
├── viewer/     # Unified 3-pane Agora Portal (files, loopback HTTP 206 media player, image viewer, & P2P Mail)
└── scripts/    # Base OS provisioning & Debian live-build ISO automation
```
---

# Core Components
1. The Isolation Cage (sandbox/)
Moves the host's physical network interface into an isolated Linux network namespace (agora-ns) behind a default-drop nftables firewall (agora-ns.nft). The Cinnamon desktop has no direct route to the internet and communicates with the P2P network strictly over a local Unix domain socket (/run/agora/daemon.sock). Your ~/Agora directory is bind-mounted read-only to /var/lib/agora/public with default POSIX ACLs (setfacl) so newly dropped files are automatically readable by the unprivileged agora-net daemon user without exposing the rest of your home directory.

2. The Hardened Clearnet Bridge (agora-connect + Firefox)
When you intentionally need to reach the legacy clearnet (e.g., agora-connect apt update or browsing a traditional website), agora-connect punches a single, temporary hole through agora-ns scoped strictly to that process.

- Single Active Connection: The network bridge exists only for the lifetime of the launched application and is terminated immediately when the window closes.

- Optional Disposable Sessions: Launch with a clean, ephemeral profile that leaves zero browsing history, cache, or state behind on exit.

- Sandboxed & Hardened by Default: Firefox runs inside a firejail sandbox with a locked-down configuration enforced via mozilla.cfg and policies.json (telemetry stripped, WebRTC/fingerprinting hardened, strict tracking protection) and uBlock Origin pre-installed out of the box.

3. The P2P Daemon (daemon/)
Runs as the unprivileged agora-net user inside agora-ns, managed by agora-daemon.service with systemd hardening (ProtectSystem=strict and explicit ReadWritePaths).

- Encrypted QUIC Transport: Powered by iroh (agora/1 ALPN) with a persistent Ed25519 SecretKey and shareable EndpointTicket.

- Byte-Range Streaming Protocol: Exposes stat, get_range, peer_stat, and peer_get_range (1 MB chunk cap) so both local and remote peers can seek to any byte offset in large audio/video files without loading whole files into RAM.

4. Federated Discovery (indexer/)
Lightweight manifest indexing backed by zero-dependency SQLite FTS5. Nodes index their own ~/Agora directory on startup and can crawl any peer's EndpointTicket on demand, enabling fast full-text search across the network without a central search engine.

5. Async P2P Mail (mail/)
Sovereign, server-less messaging built on Ed25519-signed dead-drops stored in /var/lib/agora/mail/mail.db:

- Cryptographic Verification: Every outgoing message envelope is canonically serialized and signed with the node's 32-byte Ed25519 secret.key. Recipients cryptographically verify the sender's signature before accepting any message into their inbox.

- Store-and-Forward Delivery: Outgoing mail is attempted immediately over QUIC; if the recipient node is offline, the message remains queued in the local outbox and is automatically retried every 60 seconds by a background daemon loop until delivered.

6. The Agora Portal (viewer/)
A unified, dark-mode 3-pane PyQt6 + QtWebEngine desktop hub running completely offline on the host:

- Loopback HTTP 206 Partial Content Bridge: Spins up an ephemeral, 127.0.0.1-only HTTP server that translates standard Range: bytes=start-end requests into /run/agora/daemon.sock range reads—giving you instant scrubbing and seeking with zero external network access.

- Built-In Media Player & Image Viewer: Renders native HTML5 <audio> and <video> players (.mp3, .flac, .ogg, .wav, .mp4, .webm, .mkv, etc.) and full-size image viewing (.png, .jpg, .webp, .svg, etc.) for both local and remote peer files.

- Integrated P2P Mail Client: Dedicated P2P Mail tab with an Inbox (unread counters, [VERIFIED Ed25519] badges, read-state tracking), Outbox ([SENT]/[QUEUED] status, retry counts, and error inspection), and Compose form.

---

# Agora OS — Development Roadmap
A living blueprint for building Agora OS: an offline-first, tracker-free Debian 13 (Trixie) desktop with native encrypted P2P publishing.

## Phase 1: Core Foundation (Complete)
[x] Day 0 — Base Image: Minimal Debian 13 (Trixie) + Cinnamon desktop environment with VirtualBox dev workflow.

[x] Module 1 — Isolation Boundary (sandbox/):

- Persistent agora-ns Linux network namespace isolating the physical NIC from the desktop.

- Default-drop nftables firewall inside agora-ns (agora-ns.nft).

- Read-only bind mount of ~/Agora to /var/lib/agora/public with default POSIX ACLs (setfacl) for the unprivileged agora-net user.

- Boot persistence via agora-cage.service.

- agora-connect CLI wrapper for intentional, auditable network access (e.g., agora-connect apt update).

[x] Module 2 — P2P Daemon & Bridge (daemon/):

- Persistent cryptographic node identity (SecretKey) and shareable EndpointTicket via iroh over encrypted QUIC streams (agora/1 ALPN).

- Local Unix socket bridge (/run/agora/daemon.sock) allowing the offline desktop to talk to the caged daemon.

- CLI control utility (agora_ctl.py) and verified two-node QUIC file transfer.

[x] Module 3 — Federated Indexer (indexer/):

- Manifest builder scanning ~/Agora for filenames, HTML <title> tags, and text snippets.

- Zero-dependency SQLite FTS5 full-text search across local and crawled remote peers (reindex, crawl, search).

[x] Module 4 — Agora Portal v0.1 (viewer/):

- Unified 3-pane PyQt6 + QtWebEngine desktop interface (local file list & peer crawler, federated search & sandboxed HTML viewer, node identity & activity log).

## Phase 2: Protocol Upgrades, Media, Mail & Hardening (In Progress)
Upgrading agora/1 from small UTF-8 text payloads to byte-range media streaming, async P2P communication, and hardened system services.

[x] Byte-Range Media Streaming (agora/1 + Loopback HTTP 206 Bridge):

- Added stat, get_range, peer_stat, and peer_get_range to agora_daemon.py (1 MB chunk cap) so local and remote peers can seek without loading entire files into RAM.

- Added a 127.0.0.1-only HTTP 206 Partial Content bridge inside agora_portal.py feeding native HTML5 <audio>, <video>, and <img> viewers with instant scrubbing.

[x] P2P Mail — Async Dead-Drops (mail/ & Portal Tab):

- Implemented mail/agora_mail.py with SQLite inbox/outbox storage and Ed25519 envelope signing/verification.

- Added mail_deliver over QUIC, a 60-second background outbox retry loop, and a full P2P Mail tab (Inbox, Outbox, Compose) in the Agora Portal.

[x] Hardened Clearnet Bridge (agora-connect Firefox):

- Sandboxed (firejail) Firefox launcher punching a single temporary connection through agora-ns that terminates on close, with optional disposable session mode.

- Enforced privacy/security hardening via mozilla.cfg, policies.json, and bundled uBlock Origin.

[x] Daemon systemd Integration & Hardening:

- Deployed agora_daemon.py into /opt/agora/ under agora-daemon.service with ProtectSystem=strict, scoped ReadWritePaths, and automatic startup after agora-cage.service.

[ ] Hierarchical Folder Tree in Portal (viewer/):

- Replace the flat local file list in the left pane with a collapsible directory tree (e.g., Videos/MovieOfMyLife/movie.mp4) for clean navigation of nested media libraries and sites.

[ ] Downloads, External Player & View-Only Controls:

- Dedicated Download action in the Portal saving streamed files cleanly to ~/Downloads, plus an "Open in mpv" button for codecs not built into Debian's QtWebEngine.

- Optional per-file / per-folder .agora-meta.json flag (e.g., "downloadable": false) to hide download controls in the Portal for view-only galleries or streams (UX-level intent signal, not DRM).

[ ] Custom agora:// URL Scheme:

- Register a custom agora://<endpoint_id>/<path> handler inside QWebEngineView backed by /run/agora/daemon.sock to support multi-file websites (CSS, embedded <img>, relative links).

[ ] Peer-to-Peer Live Chat:

- Lightweight encrypted real-time messaging over agora/1 docked in the Agora Portal.

## Phase 3: Offline AI & Legacy App Compatibility
[ ] Offline Local LLM Helper:

- Integrate a lightweight local inference backend (e.g., Ollama / llama.cpp) running strictly offline on the host desktop.

- Dock an interactive System Helper tab in the Portal's right pane for offline Debian troubleshooting, agora-connect usage, and HTML/publishing help.

[ ] Isolated Native Wine Integration:

- Disposable, completely offline Wine/containerized execution sandbox (e.g., Bubblewrap / Firejail + dedicated Wine prefix) for running legacy Windows .exe applications without network access or write access to the host home directory.

## Phase 4: OS Polish, Desktop Experience & Base Apps
[ ] Brutalist Dark-Mode Identity:

- Solid black wallpaper, dark-mode Cinnamon panels/menus, dark-green accent palette, and matching Qt/GTK themes across all pre-installed apps.

- Custom GRUB/Plymouth boot splash and Agora Portal desktop launcher/autostart.

[ ] Curated Base Applications:

- Strip unnecessary telemetry/bloat from the base Debian 13 install.

- Pre-install essential offline-friendly tools (lightweight text/code editor, media player, archive manager, terminal, basic image editor) so the OS is immediately usable out of the box.

[ ] Automated Bootable ISO (scripts/):

- Build reproducible hybrid live/install ISOs using Debian 13's live-build toolchain (auto/ and config/ trees with includes.chroot and custom package lists).

## Phase 5: Seed Network & v0.1 Public Beta
[ ] Multi-Node Seed Testbed:

- Spin up 3 persistent test VMs (one full Cinnamon desktop + two lightweight headless Debian CLI seed nodes) so first-time testers immediately have live content to crawl and search.

- Proof-of-Concept Software Node: Host a curated mini-repository of 10–15 lightweight .deb tools (with dpkg-scanpackages metadata) or standalone AppImages on one seed node to demonstrate decentralized software distribution.

[ ] v0.1 Beta Release:

- Publish signed ISO checksums (SHA512SUMS), a quick-start VM testing guide, and initial seed node tickets.

- Open community testing on Linux/privacy forums for real-world NAT traversal, firewall auditing, and usability feedback.

## Phase 6: Mobile Companion Client (Android)
For a decentralized network to grow into a truly universal alternative to the server-based internet, it cannot live solely on desktops. Expanding Agora to Android is the logical next step—allowing users to pull files, browse hosted pages, and stream media from their own home nodes or peers anywhere they go.

Because Agora's transport layer is built on iroh-ffi, the core networking technology remains identical: the exact same Rust QUIC engine, agora/1 ALPN protocol, and EndpointTicket format are simply wrapped under a native Kotlin layer using uniffi-rs bindings. No protocol rewrites, no central relay servers, and no separate mobile backend.

[ ] Shared Core, Kotlin Layer (iroh-ffi):

- Build the native Android bindings (aarch64 / armv7) from the same iroh-ffi Rust core used by the desktop daemon, keeping a 1:1 API surface for endpoints, tickets, and encrypted QUIC streams.

[ ] Client-First Mobile Architecture:

- Designed as a lightweight consumer client—desktop Agora OS nodes handle 24/7 hosting, while the Android app binds an endpoint on launch, shuts down cleanly when backgrounded to preserve battery, and persists the node's SecretKey in EncryptedSharedPreferences.

[ ] QR Code Ticket Pairing:

- Add QR code generation to the desktop Agora Portal and a built-in scanner to the Android app so users can pair with their home node or crawl a friend's peer in one tap.

[ ] Native Viewing & Byte-Range Streaming:

- Intercept agora:// requests inside Android's native WebView to render hosted HTML sites and images directly over QUIC.

- Pipe agora/1 byte-range streams into Media3 / ExoPlayer for on-the-fly audio and video playback without filling up phone storage.

---

# License
Licensed under the GNU General Public License v3.0 (GPLv3). Free as in freedom.
