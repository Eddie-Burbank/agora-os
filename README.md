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
├── daemon/     # Python + iroh QUIC P2P node, byte-range file server, profile/presence/blocklist gating, & Unix socket bridge
├── indexer/    # Directory manifest watcher, SQLite FTS5 federated/scoped search, petname contacts, & node blocklist
├── mail/       # Ed25519-signed async P2P dead-drop mail store (v2 envelopes, mailboxes, SQLite inbox/outbox)
├── viewer/     # Modular 3-pane Agora Portal (agora_portal.py + portal/ package: browser, mail, contacts, media bridge, profile)
└── scripts/    # Base OS provisioning & Debian live-build ISO automation
```

---

# Core Components

### 1. The Isolation Cage (`sandbox/`)
Moves the host's physical network interface into an isolated Linux network namespace (`agora-ns`) behind a default-drop `nftables` firewall (`agora-ns.nft`). The Cinnamon desktop has no direct route to the internet and communicates with the P2P network strictly over a local Unix domain socket (`/run/agora/daemon.sock`). Your `~/Agora` directory is bind-mounted read-only to `/var/lib/agora/public` with default POSIX ACLs (`setfacl`) so newly dropped files are automatically readable by the unprivileged `agora-net` daemon user without exposing the rest of your home directory.

### 2. The Hardened Clearnet Bridge (`agora-connect` + Firefox)
When you intentionally need to reach the legacy clearnet (e.g., `agora-connect apt update` or browsing a traditional website), `agora-connect` punches a single, temporary hole through `agora-ns` scoped strictly to that process.

- **Single Active Connection:** The network bridge exists only for the lifetime of the launched application and is terminated immediately when the window closes.
- **Optional Disposable Sessions:** Launch with a clean, ephemeral profile that leaves zero browsing history, cache, or state behind on exit.
- **Sandboxed & Hardened by Default:** Firefox runs inside a `firejail` sandbox with a locked-down configuration enforced via `mozilla.cfg` and `policies.json` (telemetry stripped, WebRTC/fingerprinting hardened, strict tracking protection) and uBlock Origin pre-installed out of the box.

### 3. The P2P Daemon (`daemon/`)
Runs as the unprivileged `agora-net` user inside `agora-ns`, managed by `agora-daemon.service` with systemd hardening (`ProtectSystem=strict` and explicit `ReadWritePaths`).

- **Encrypted QUIC Transport:** Powered by `iroh` (`agora/1` ALPN) with a persistent Ed25519 `SecretKey` and shareable `EndpointTicket`.
- **Byte-Range Streaming Protocol:** Exposes `stat`, `get_range`, `peer_stat`, and `peer_get_range` (1 MB chunk cap) with strict `Path.is_relative_to()` sandboxing so both local and remote peers can seek to any byte offset in large audio/video files without loading whole files into RAM.
- **Live Profiles, Presence & Blocklist Gating:** Stores and serves node profile cards (`username`, `bio`, capped `256x256` raster avatar), enforces independent **Node Sharing** (`node_online`) and **Chat / Comms** (`chat_online` / DND) toggles on remote QUIC requests, and drops traffic from blocked nodes (`all` or `comms`).

### 4. Federated Discovery, Contacts & Blocklist (`indexer/`)
Lightweight manifest indexing backed by zero-dependency SQLite FTS5 (`index.db`):

- **Federated, Scoped & Live Search:** Indexes `~/Agora` on startup (skipping `.agora-meta.json` and `.agora-site.json`), crawls remote peers on demand, supports filtering by all nodes, local-only, or a single peer, and exposes a rate-capped `peer_search` QUIC RPC for querying remote stores live without scraping their entire database.
- **Petname Contacts & Blocklist:** Maps human-readable local aliases (`billy`, `orders@billy`, `handle@shortid`) to cryptographic `endpoint_id`s and tickets, and enforces per-node `all` (full block + index purge) or `comms` (mail/chat only) blocks.

### 5. Async P2P Mail (`mail/`)
Sovereign, server-less messaging built on Ed25519-signed dead-drops stored in `/var/lib/agora/mail/mail.db`:

- **Cryptographic Verification & Anti-Spoofing:** Every `v2` outgoing envelope is canonically serialized and signed with the node's 32-byte Ed25519 `secret.key`, binding the sender's public key directly to their `endpoint_id` and carrying `sender_ticket`, `sender_handle`, and `mailbox` (`main`, `orders`, `support`, etc.).
- **Friendly Addressing & Store-and-Forward:** Supports `handle@shortid`, saved petnames, and `mailbox@alias` routing. Outgoing mail is attempted immediately over QUIC; if the recipient is offline or in DND, it stays queued in the local outbox and retries every 60 seconds until delivered.

### 6. The Agora Portal (`viewer/`)
A modular, dark-mode 3-pane PyQt6 + QtWebEngine desktop hub (`agora_portal.py` + `portal/` package) running completely offline on the host:

- **Node Connect Bar & `agora://` Protocol:** Top omnibox with Back/Forward/Home history resolving `agora://visit/`, `agora://local/`, `agora://crawl/`, `agora://mail/`, `agora://contact/`, saved petnames, and raw tickets.
- **Hierarchical Tree & `My Sites` Collapsing:** Displays `~/Agora` as a collapsible directory tree where folders containing `index.html` or `.agora-site.json` collapse cleanly into `[SITE]` entries (with a toggle to inspect internal files).
- **Loopback HTTP 206 Bridge, External Player & View-Only Controls:** Spins up an ephemeral `127.0.0.1`-only HTTP 206 bridge for native HTML5 `<audio>`, `<video>`, and `<img>` viewing, one-click **Celluloid / mpv** streaming, chunked downloads to `~/Downloads`, and `.agora-meta.json` `"downloadable": false` view-only controls.
- **Integrated P2P Mail & Contacts Tabs:** Sortable multi-column Inbox/Outbox with mailbox filtering, anti-spoofing sender tags (`Alias <alias@shortid>` vs. `~handle [shortid]`), autocomplete Compose, one-click Reply, and a dedicated **Contacts & Blocks** manager.

---

## Development Progress Screenshots:

<img width="100%" alt="1" src="https://github.com/user-attachments/assets/31df1f5c-3eea-45b3-a90b-064b564d9b2a" />

<img width="100%" alt="2" src="https://github.com/user-attachments/assets/a9b17a02-56f2-40f1-8fd9-121033725a8f" />

<img width="100%" alt="3" src="https://github.com/user-attachments/assets/f403f5a5-0bf8-4c63-966e-9e273448e250" />

<img width="100%" alt="4" src="https://github.com/user-attachments/assets/adc2de81-98c8-4717-a39e-95b60b308adc" />

<img width="100%" alt="5" src="https://github.com/user-attachments/assets/8d874fee-8c29-4851-a792-dabb7859ed2f" />

<img width="100%" alt="12" src="https://github.com/user-attachments/assets/5ae5a1dd-07f0-4ee5-a8f3-0bac8779aa78" />

<img width="100%" alt="6" src="https://github.com/user-attachments/assets/0ae35c38-01b4-45fc-a21f-b4f7da145b75" />

<img width="100%" alt="7" src="https://github.com/user-attachments/assets/1b8a4526-7385-4b01-ae2b-45d75e14f53c" />

<img width="100%" alt="11" src="https://github.com/user-attachments/assets/d173d6ee-7463-4876-90da-9ae797eca008" />

## Live P2P Test:

<img width="100%" alt="8" src="https://github.com/user-attachments/assets/df6c91d2-5755-438e-8d37-0eb915e1b297" />

<img width="100%" alt="9" src="https://github.com/user-attachments/assets/2952ac3b-bb3d-4671-bba5-8d700fe961a3" />

<img wwidth="100%" alt="10" src="https://github.com/user-attachments/assets/8552b7e9-014a-429a-b694-722f2e22492a" />

---

# Agora OS — Development Roadmap

A living blueprint for building Agora OS: an offline-first, tracker-free Debian 13 (Trixie) desktop with native encrypted P2P publishing.

## Phase 1: Core Foundation (Complete)
- [x] **Day 0 — Base Image:** Minimal Debian 13 (Trixie) + Cinnamon desktop environment with VirtualBox dev workflow.
- [x] **Module 1 — Isolation Boundary (`sandbox/`):** Persistent `agora-ns` namespace, default-drop `nftables` firewall, read-only `~/Agora` bind mount with default POSIX ACLs, `agora-cage.service`, and `agora-connect` CLI wrapper.
- [x] **Module 2 — P2P Daemon & Bridge (`daemon/`):** Persistent Ed25519 `SecretKey` + `EndpointTicket` over `iroh` QUIC (`agora/1`), `/run/agora/daemon.sock` Unix bridge, `agora_ctl.py`, and verified two-node QUIC transfer.
- [x] **Module 3 — Federated Indexer (`indexer/`):** Manifest builder and zero-dependency SQLite FTS5 full-text search (`reindex`, `crawl`, `search`).
- [x] **Module 4 — Agora Portal v0.1 (`viewer/`):** Unified 3-pane PyQt6 + QtWebEngine desktop interface.

## Phase 2: Protocol Upgrades, Media, Mail & Portal (In Progress)
Upgrading `agora/1` and the Portal into a complete, everyday-usable P2P browser, media hub, and communications suite.

- [x] **Byte-Range Media Streaming (`agora/1` + Loopback HTTP 206 Bridge):** `stat`, `get_range`, `peer_stat`, and `peer_get_range` (1 MB cap) feeding native HTML5 `<audio>`, `<video>`, and `<img>` viewers with instant scrubbing.
- [x] **P2P Mail — Async Dead-Drops (`mail/` & Portal Tab):** SQLite inbox/outbox, Ed25519 `v2` envelopes (`sender_ticket`, `sender_handle`, `mailbox`), friendly `handle@shortid` / `mailbox@alias` addressing, 60s retry loop, sortable Inbox/Outbox, mailbox filtering, and one-click Reply.
- [x] **Hardened Clearnet Bridge (`agora-connect` Firefox):** Sandboxed (`firejail`) single-connection Firefox launcher with optional disposable mode, `mozilla.cfg`, `policies.json`, and uBlock Origin.
- [x] **Daemon systemd Integration & Hardening:** `/opt/agora/` deployment under `agora-daemon.service` with `ProtectSystem=strict`, scoped `ReadWritePaths`, and `Path.is_relative_to()` path containment.
- [x] **Hierarchical Folder Tree & `My Sites` Collapsing (`viewer/`):** Collapsible directory tree for `~/Agora` with automatic `[SITE]` collapsing for folders containing `index.html` or `.agora-site.json`.
- [x] **Downloads, External Player & View-Only Controls:** Chunked downloads to `~/Downloads`, Celluloid/mpv streaming button, and `.agora-meta.json` (`"downloadable": false`) view-only UX controls with anchored bottom notice bar.
- [x] **Custom `agora://` URL Scheme & Node Connect Bar:** Omnibox with Back/Forward/Home history, petname resolution, `Crawl All Links on Page`, and `agora://visit`, `local`, `crawl`, `mail`, and `contact` handlers.
- [x] **Modular Portal Architecture (`viewer/portal/`):** Split `agora_portal.py` into focused, signal-wired modules (`config`, `ipc`, `media_bridge`, `profile`, `browser_tab`, `mail_tab`, `contacts_tab`, `main_window`).
- [x] **Profiles, Avatars, Independent Presence, Petnames, Blocklist & Scoped/Live Search:** Daemon-backed `profile.json` + capped `256x256` raster avatars, independent Node Sharing vs. Chat/Comms presence gating, Contacts (petnames) & Blocklist (`all` vs. `comms`) tab, peer profile banner, and scoped + live QUIC `peer_search`.
- [ ] **Node Templates & First-Boot Onboarding:** Lightweight config presets (Universal Client / Dedicated Share Host / Web Store) and a crisp Getting Started setup dialog on first launch.
- [ ] **Host-Anchored Public Chat Rooms & Live Comms:** Encrypted real-time text chat rooms over `agora/1` hosted by individual nodes (with host kick/ban/topic control), followed later by optional P2P Opus voice chat.
- [ ] **Decentralized Moderation & Web-of-Trust:** Local content flags, opt-in signed community advisory feeds (`nsfw`, `scam`, `malware`, `spam`), and personal Web-of-Trust vouches/notes tied to cryptographic keys.
- [ ] **Small-Business Storefront Backend (Signed JSON Orders):** Static HTML storefronts paired with Ed25519-signed JSON order payloads routed to the merchant's `orders@` mailbox and ingested into a private SQLite DB outside `~/Agora`—keeping payments completely non-custodial and payment-agnostic (e.g., Monero/Bitcoin URIs or manual invoice instructions).

## Phase 3: Offline AI Assistant & Legacy App Compatibility
- [ ] **Offline Local LLM & Voice Assistant (`agora-llm.service` + `agora-agent.service`):**
  - Run `llama.cpp` (`llama-server`) bound strictly to a Unix socket (`/run/agora/llm.sock`, zero TCP ports) with portable CPU + Vulkan support out of the box (auto-bypassing software `lavapipe` on GPU-less/VM hosts).
  - Default to a fast, small offline model (e.g., Gemma 4 4B with reasoning disabled for low-latency conversational replies) paired with `/opt/agora/agent/system.md` and local SQLite FTS5 RAG over Agora docs.
  - Wire `agora-agent.service` (`/run/agora/agent.sock`) for text + streaming voice (STT → LLM → sentence-buffered TTS) docked in `portal/agent_tab.py` and triggered via Cinnamon hotkey.
- [ ] **Isolated Native Wine Integration:**
  - Disposable, completely offline Wine/containerized execution sandbox (Bubblewrap / Firejail + dedicated Wine prefix) for running legacy Windows `.exe` applications without network access or write access to the host home directory.

## Phase 4: OS Polish, Desktop Experience & Base Apps
- [ ] **Brutalist Dark-Mode Identity:** Solid black wallpaper, dark-mode Cinnamon panels/menus, dark-green accent palette, matching Qt/GTK themes, custom GRUB/Plymouth boot splash, and Agora Portal autostart.
- [ ] **Curated Base Applications:** Strip unnecessary bloat from Debian 13 and pre-install essential offline-friendly tools (text/code editor, Celluloid, archive manager, terminal, basic image editor).
- [ ] **Automated Bootable ISO (`scripts/`):** Reproducible hybrid live/install ISOs using Debian 13's `live-build` toolchain (`auto/` and `config/` trees with `includes.chroot`).

## Phase 5: Seed Network & v0.1 Public Beta
- [ ] **Multi-Node Seed Testbed:** Spin up 3 persistent test VMs (one full Cinnamon desktop + two headless Debian CLI seed nodes) plus a proof-of-concept decentralized software node (`.deb` / AppImage mini-repo).
- [ ] **v0.1 Beta Release:** Publish signed ISO checksums (`SHA512SUMS`), a quick-start VM testing guide, and initial seed node tickets for community NAT traversal and firewall auditing.

## Phase 6: Mobile Companion Client (Android)
Because Agora's transport layer is built on `iroh-ffi`, the core networking engine remains identical on mobile—wrapping the same Rust QUIC engine, `agora/1` ALPN protocol, and `EndpointTicket` format under a native Kotlin layer via `uniffi-rs`.

- [ ] **Shared Core, Kotlin Layer (`iroh-ffi`):** Native Android bindings (`aarch64` / `armv7`) with 1:1 API parity.
- [ ] **Client-First Mobile Architecture:** Consumer-focused client that binds on launch, shuts down cleanly in the background, and stores `SecretKey` in `EncryptedSharedPreferences`.
- [ ] **QR Code Ticket Pairing:** QR code generation in the desktop Portal and built-in scanner on Android for one-tap pairing and crawling.
- [ ] **Native Viewing & Byte-Range Streaming:** `agora://` interception in Android WebView plus Media3 / ExoPlayer streaming over `agora/1` byte ranges.

---

# License
Licensed under the GNU General Public License v3.0 (GPLv3). Free as in freedom.
