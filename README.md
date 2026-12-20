# Agora OS

**Your computer. Your data. Your server. Your internet.**

Agora OS is a Debian-based Linux operating system designed around a simple premise: the internet should live on people's desks, not inside corporate data centers. Built on a lean Debian 13 (Trixie) base with the Cinnamon desktop, Agora OS pairs strict host-level network isolation with a native, tracker-free peer-to-peer ecosystem.

---

## The Manifesto

The modern web has been reduced to a handful of corporate landlords, surveillance capitalism, and bloated cloud infrastructure. Publishing a simple webpage, sharing music, or running a small business storefront shouldn't require monthly SaaS rent, ad-tech trackers, or handing your identity over to a third-party platform.

Agora OS is built on four principles:

1. **Freedom by Default** — Zero cookies, zero telemetry, zero trackers. You own your machine, your identity, and everything you choose to publish.
2. **Servers on Desks, Not in Data Centers** — Every Agora installation is both a client and a publisher. Drop an HTML page, a photo gallery, an album, or a storefront into your `~/Public` folder, and it is live on the network—no hosting bills, no middlemen.
3. **Built on Trust and Community** — Anonymity isn't the only way to build a free web. Agora is designed for real people, independent creators, and local businesses to connect directly over encrypted peer-to-peer streams without surveillance or algorithmic gatekeeping.
4. **Compartmentalized by Design** — Freedom shouldn't come at the cost of security. Your personal desktop stays completely off the grid; all external network activity happens inside a strict, unprivileged isolation cage.

---

## Architecture & Repository Layout

Agora OS is built modularly on top of a minimal Debian 13 + Cinnamon base:
```text
agora-os/
├── sandbox/    # Network namespace isolation (agora-ns), nftables firewall, & read-only ~/Public bind mount
├── daemon/     # Python + iroh P2P node & local Unix socket bridge
├── indexer/    # Directory manifest watcher & SQLite FTS5 federated search
├── viewer/     # Unified 3-pane Agora Portal (file tree, sandboxed HTML/CSS/JS viewer, peer chat, & local LLM)
└── scripts/    # Base OS provisioning & Debian live-build ISO automation
```
---

## Core Components
The Isolation Cage (sandbox): Moves the host's physical network interface into an isolated Linux network namespace (agora-ns) behind a default-drop nftables firewall. The Cinnamon desktop has no direct route to the internet and communicates with the network strictly over a local Unix socket.

The P2P Daemon (daemon): Runs as an unprivileged agora-net user inside the cage, exposing /var/lib/agora/public (mounted read-only) over direct, encrypted QUIC streams.

Federated Discovery (indexer): Lightweight manifest indexing with SQLite FTS5, allowing users and businesses to be discovered without a single centralized server controlling the network.

The Agora Portal (viewer): A dedicated desktop interface combining your local ~/Public directory, a sandboxed peer browser, peer-to-peer chat, and an offline local LLM assistant for system and Debian help.

Disposable Compatibility: Planned offline, containerized Wine execution for running legacy Windows applications without exposing the host system.

---

# Agora OS — Development Roadmap

A living blueprint for building **Agora OS**: an offline-first, tracker-free Debian 13 (Trixie) desktop with native encrypted P2P publishing.

---

## Phase 1: Core Foundation (Complete)

* [x] **Day 0 — Base Image:** Minimal Debian 13 (Trixie) + Cinnamon desktop environment with VirtualBox dev workflow.
* [x] **Module 1 — Isolation Boundary (`sandbox/`):**
  * Persistent `agora-ns` Linux network namespace isolating the physical NIC from the desktop.
  * Default-drop `nftables` firewall inside `agora-ns` (`agora-ns.nft`).
  * Read-only bind mount of `~/Public` to `/var/lib/agora/public` for the unprivileged `agora-net` user.
  * Boot persistence via `agora-cage.service`.
  * `agora-connect` CLI wrapper for intentional, auditable network access (e.g., `agora-connect apt update`).
* [x] **Module 2 — P2P Daemon & Bridge (`daemon/`):**
  * Persistent cryptographic node identity (`SecretKey`) and shareable `EndpointTicket` via `iroh_ffi` over encrypted QUIC streams (`agora/1` ALPN).
  * Local Unix socket bridge (`/run/agora/daemon.sock`) allowing the offline desktop to talk to the caged daemon.
  * CLI control utility (`agora_ctl.py`) and verified two-node QUIC file transfer.
* [x] **Module 3 — Federated Indexer (`indexer/`):**
  * Manifest builder scanning `~/Public` for filenames, HTML `<title>` tags, and text snippets.
  * Zero-dependency SQLite FTS5 full-text search across local and crawled remote peers (`reindex`, `crawl`, `search`).
* [x] **Module 4 — Agora Portal v0.1 (`viewer/`):**
  * Unified 3-pane PyQt6 + QtWebEngine desktop interface (local file tree & peer crawler, federated search & sandboxed HTML viewer, node identity & activity log).

---

## Phase 2: Protocol Upgrades, Media & Portal Features

Upgrading `agora/1` from small UTF-8 text payloads to full binary streaming, rich media, and direct peer communication.

* [ ] **Binary Byte-Range Streaming (`agora/1` v2):**
  * Replace JSON-wrapped text reads with raw binary chunk streaming over QUIC.
  * Support byte-range requests so peers can stream large audio/video files on the fly without downloading the entire file to disk.
* [ ] **Downloads & View-Only Controls:**
  * Dedicated **Download** action in the Portal saving streamed files cleanly to `~/Downloads`.
  * Optional per-file / per-folder `.agora-meta.json` flag (e.g., `"downloadable": false`) to hide download controls and disable right-click saving in the Portal for view-only galleries or streams *(UX-level intent signal, not DRM)*.
* [ ] **Custom `agora://` URL Scheme & Native Media Player:**
  * Register a custom `agora://<endpoint_id>/<path>` handler inside `QWebEngineView` backed by `/run/agora/daemon.sock`.
  * Enables multi-file websites (CSS, embedded `<img>`, relative links), integrated image viewing, and direct HTML5 `<video>` / `<audio>` P2P streaming inside the center pane.
* [ ] **Peer-to-Peer Chat:**
  * Lightweight encrypted messaging over `agora/1` docked in the right pane of the Agora Portal.
* [ ] **Daemon `systemd` Integration & Hardening:**
  * Package `agora_daemon.py` into `/opt/agora/` with a dedicated `agora-daemon.service` that starts automatically after `agora-cage.service`.
  * Lock down system scripts, firewall rules, and daemon files with strict `root:root` ownership and read-only permissions (protecting against accidental edits or compromised user-space apps while preserving admin control).

---

## Phase 3: Offline AI & Legacy App Compatibility

* [ ] **Offline Local LLM Helper:**
  * Integrate a lightweight local inference backend (e.g., Ollama / `llama.cpp`) running strictly offline on the host desktop.
  * Dock an interactive **System Helper** tab in the Portal's right pane for offline Debian troubleshooting, `agora-connect` usage, and HTML/publishing help.
* [ ] **Isolated Native Wine Integration:**
  * Disposable, completely offline Wine/containerized execution sandbox (e.g., Bubblewrap / Firejail + dedicated Wine prefix) for running legacy Windows `.exe` applications without network access or write access to the host home directory.

---

## Phase 4: OS Polish, Desktop Experience & Base Apps

* [ ] **Brutalist Dark-Mode Identity:**
  * Solid black wallpaper, dark-mode Cinnamon panels/menus, dark-green accent palette, and matching Qt/GTK themes across all pre-installed apps.
  * Custom GRUB/Plymouth boot splash and Agora Portal desktop launcher/autostart.
* [ ] **Curated Base Applications:**
  * Strip unnecessary telemetry/bloat from the base Debian 13 install.
  * Pre-install essential offline-friendly tools (lightweight text/code editor, media player, archive manager, terminal, basic image editor) so the OS is immediately usable out of the box.
* [ ] **Automated Bootable ISO (`scripts/`):**
  * Build reproducible hybrid live/install ISOs using Debian 13's `live-build` toolchain (`auto/` and `config/` trees with `includes.chroot` and custom package lists).

---

## Phase 5: Seed Network & v0.1 Public Beta

* [ ] **Multi-Node Seed Testbed:**
  * Spin up 3 persistent test VMs (one full Cinnamon desktop + two lightweight headless Debian CLI seed nodes) so first-time testers immediately have live content to crawl and search.
  * **Proof-of-Concept Software Node:** Host a curated mini-repository of 10–15 lightweight `.deb` tools (with `dpkg-scanpackages` metadata) or standalone AppImages on one seed node to demonstrate decentralized software distribution.
* [ ] **v0.1 Beta Release:**
  * Publish signed ISO checksums (`SHA512SUMS`), a quick-start VM testing guide, and initial seed node tickets.
  * Open community testing on Linux/privacy forums for real-world NAT traversal, firewall auditing, and usability feedback.

---

## Phase 6: Mobile Companion Client (Android)

For a decentralized network to grow into a truly universal alternative to the server-based internet, it cannot live solely on desktops. Expanding Agora to Android is the logical next step—allowing users to pull files, browse hosted pages, and stream media from their own home nodes or peers anywhere they go.

Because Agora's transport layer is built on `iroh-ffi`, the core networking technology remains identical: the exact same Rust QUIC engine, `agora/1` ALPN protocol, and `EndpointTicket` format are simply wrapped under a native **Kotlin** layer using `uniffi-rs` bindings. No protocol rewrites, no central relay servers, and no separate mobile backend.

* [ ] **Shared Core, Kotlin Layer (`iroh-ffi`):**
  * Build the native Android bindings (`aarch64` / `armv7`) from the same `iroh-ffi` Rust core used by the desktop daemon, keeping a 1:1 API surface for endpoints, tickets, and encrypted QUIC streams.
* [ ] **Client-First Mobile Architecture:**
  * Designed as a lightweight consumer client—desktop Agora OS nodes handle 24/7 hosting, while the Android app binds an endpoint on launch, shuts down cleanly when backgrounded to preserve battery, and persists the node's `SecretKey` in `EncryptedSharedPreferences`.
* [ ] **QR Code Ticket Pairing:**
  * Add QR code generation to the desktop Agora Portal and a built-in scanner to the Android app so users can pair with their home node or crawl a friend's peer in one tap.
* [ ] **Native Viewing & Byte-Range Streaming:**
  * Intercept `agora://` requests inside Android's native `WebView` to render hosted HTML sites and images directly over QUIC.
  * Pipe `agora/1` byte-range streams into Media3 / ExoPlayer for on-the-fly audio and video playback without filling up phone storage.

(Verified against the iroh-ffi Kotlin documentation—the Kotlin bindings are generated via uniffi-rs from the same Rust core as the Python bindings and mirror the same endpoint, ticket, and lifecycle patterns.)

---

## License
Licensed under the GNU General Public License v3.0 (GPLv3). Free as in freedom.

