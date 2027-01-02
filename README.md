# Agora OS

**Your computer. Your data. Your server. Your internet.**

---

<img width="100%" alt="Screenshot_20270102_191552" src="https://github.com/user-attachments/assets/8b81cc6e-c141-4046-aa69-87d574d029b3" />

> **Agora OS `v0.05` — Major Security Release & Shift to Stable Testing**
>
> With the release of **`v0.05`**, Agora OS is taking a major step forward in security and hardening—headlined by upgrading **`iroh` to `v2.0` (bringing Post-Quantum Resistant Encryption)** alongside a wave of core security fixes across the stack.
>
> Because this is a substantial security update, we are **dialing back our rapid, every-couple-of-days release cadence**. Instead of dropping constant updates, we want to give **security auditors** breathing room to properly inspect, poke, and test our stack—and give **users** a stable, predictable build they can actually run, break-test, and live in without chasing a moving target.
>
> While `v0.05` sits in the wild for testing and auditing, our focus will shift toward **getting Agora OS into more hands**: publishing YouTube walkthroughs and feature deep-dives showing how to set up and use Agora's tools, sharing the project across Linux-first and privacy-focused forums (and open-source communities), and gathering real-world feedback to guide what comes next.
>
> If you're here to test, audit, or just kick the tires—welcome aboard. Spin up an isolated dual-VM `.ova` pair, try to break things, and let us know what you find.

---

Agora OS is a sovereign, privacy-focused, Debian-based Linux operating system designed around a simple premise: the internet should live on people's desks, not inside corporate data centers. Built on a lean Debian 13 (Trixie) base with a `trixie-backports` hardware-enablement kernel and the Cinnamon desktop, Agora OS pairs **strict multi-layer host-level network isolation** with a native, tracker-free, cryptographically authenticated peer-to-peer ecosystem—featuring a **general-purpose, air-gapped Service Publisher** with **Tor v3 `.onion` mirroring**, **11 zero-TCP Published Services** (isolated under dedicated `agora-svc-*` system users and anti-squat socket subdirectories), a **Portal GUI for Published Services**, a standalone **`bubblewrap`-sandboxed `Agora-Store` with 150 curated desktop applications**, an **offline-first local AI assistant & voice stack (`agora-llm.service`) with local Unix-socket SearXNG search**, an **offline `bubblewrap`-isolated Native Wine Runner (`agora-wine`)** with optional nested **`Xephyr`** and curated JSON compatibility recipes, **one-command `agora-audit`**, **Portal Atom/RSS feed subscriptions**, **signed offline `.agorapkg` sneakernet bundles**, and **opt-in decentralized `agora-card` discovery**.

> **Latest Release — Agora OS `v0.05` (Pre-ISO Hardening Release)**
>
> **What's New in `v0.05` (Tracks 1–9):**
> 1. **Nested `Xephyr` (`--nested-x11`) & Wayland Guard (`agora-wine`, `agora-launch`):** Optional isolated X11 display backed by `/usr/bin/Xephyr` (`:100`–`:199`, `-nolisten tcp`, `-noreset`, `-br`, `-extension MIT-SHM`, `PR_SET_PDEATHSIG`, ephemeral `0600` `FamilyWild` `MIT-MAGIC-COOKIE-1` cookie in `/run/user/<uid>/agora-xephyr-*`, `--unshare-ipc`), plus a dynamic display selector in `agora-wine-gui` and hardened `WAYLAND_DISPLAY` handling in `agora-launch` (omitting X11 sockets unless `"xwayland": true` and failing closed on malformed `DISPLAY`).
> 2. **Per-Service Isolation Off `agora-net` & Anti-Squat Sockets (Track 2):** All 10 built-in Python Published Services now run under dedicated non-login `agora-svc-<slug>` system users (excluded from group `agora`), `RestrictAddressFamilies=AF_UNIX`, `RestrictNamespaces=yes`, full `InaccessiblePaths=` isolation, persistent `2750` `/run/agora-services/<slug>/<slug>.sock` subdirectories, and `SO_PEERCRED` verification inside `agora_services.py`. `agora-card` reads a public-only `/var/lib/agora/card/snapshot.json` written atomically by `agora-daemon`, and `agora-onion.service` no longer holds write access to `/run/agora-services`.
> 3. **One-Command `agora-audit` CLI & Portal Audit Dialog (Track 3):** Read-only security self-check tool (`/usr/local/bin/agora-audit`, `--json` / `--no-color` / `--strict`) plus **Node → Security Audit...** (`portal/audit_dialog.py`, `org.agora.audit.policy`) verifying firewall cages, sysctls, TCP listeners, `catalog.json`, `agora-daemon` exposure/`secret.key`, Track 2 isolation, Wine `dosdevices/z:` hygiene, and `iroh` version.
> 4. **Post-Quantum Transport Upgrade (`iroh` `2.0.0` / Rust `1.7.0`, Track 4):** Upgraded `/opt/agora/venv` to PyPI `iroh==2.0.0` bundling Rust `iroh 1.7.0` with hybrid post-quantum `X25519MLKEM768` (`ml-kem`) TLS key exchange and `noq`.
> 5. **Curated Wine JSON Compatibility Recipes (`wine-recipes.json`, Track 5):** Root-owned text-only allowlist (`/opt/agora/sandbox/wine-recipes.json`, `0644`, 8 presets) with `--recipe <id>`, `--list-recipes [--json]`, strict schema/env validation (protecting `mscoree`, `mshtml`, `winemenubuilder(.exe)`), and a preset selector inside `agora-wine-gui`.
> 6. **Portal Atom/RSS Feed Subscriptions (`Feeds` Tab, Track 6):** Located directly beside **P2P Mail** with `#3b82f6` unread badge. Polls subscribed peer feeds strictly over `/run/agora/svc-bridge.sock` (`agora/svc/1`), parses XML via hardened stdlib `xml.parsers.expat` (DTD/XXE/CVE-2026-4224 mitigations), strips HTML to plain text, blocks `agora://ui/` links, and honors `all`/`comms` blocklists plus `Offline` and `Private Client` modes.
> 7. **Signed Offline Sneakernet Bundles (`.agorapkg`, Track 7):** Deterministic gzip-tar (`agorapkg-v1`) CLI (`/usr/local/bin/agora-bundle {export|verify|import}`) and **Node → Offline Bundles (.agorapkg)...** dialog using domain-separated Ed25519 signatures (`AGORA-BUNDLE-v1\x00` via `agora-daemon`'s `bundle_sign` RPC), strict tar/gzip/SVG/magic-byte validation, and zero auto-execution.
> 8. **Opt-In Decentralized `agora-card` Discovery (Track 8):** Strictly OFF by default and hard-locked OFF in `Private Client` mode (**Node → Node Discovery...**). Uses `agora-disc-v1` Ed25519-signed announcements (`AGORA-DISC-v1\x00`, excluding `.onion` addresses) over `agora/1` PEX gossip, optional LAN multicast (`239.255.77.88:44788`), and optional BEP-5 Mainline DHT.
> 9. **Local AI Assistant, Unix-Socket SearXNG & `catalog.json` Verification (Track 9):** Full `agora-llm.service` (Gemma 4 + Whisper + Piper/Kokoro + Schema v2 Docs FTS5 RAG), single-user Unix-socket `agora-searxng.service` (`/run/agora-searxng/searxng.sock`), and automated `catalog.json` auditing (`scripts/audit_catalog.py`).
>
> ---
>
> **`v0.04-prebeta` (Local AI Assistant, Local Unix-Socket SearXNG & Isolated Native Wine Runner):**
> 1. **Offline-First Local AI Assistant & Voice Stack (`agora-llm.service`, `/run/agora-llm/llm.sock`):** Added a lightweight, CPU-by-default, GPU-optional (`vulkan`/`cuda`) local AI assistant built on `llama.cpp` (Gemma 4 E2B-it / E4B-it / optional 12B-it), `whisper.cpp` STT over PipeWire (`pw-record`, with auto-send on stop and `[BLANK_AUDIO]` filtering), sentence-streaming **Piper TTS** and optional on-demand **Kokoro-82M (`kokoro-onnx`) TTS** (Female `af_heart` & Male `am_michael`, auto-unloading after 60s idle), full **SQLite FTS5 RAG** over `/opt/agora/docs/`, and a bottom-right anchored dark-mode PyQt6 tray UI (`agora-assistant`, autostarting `--minimized` with copyable code blocks and single-instance Unix-socket guard).
> 2. **Self-Hosted Local Single-User SearXNG Over Unix Socket (`agora-searxng.service`):** Replaced rate-limited DuckDuckGo HTML/Lite scraping (and removed `agora-ddg-fetch` / `/etc/sudoers.d/agora-ddg` completely) with a hardened local single-user SearXNG instance running inside `agora-ns` bound strictly to `/run/agora-searxng/searxng.sock` (zero TCP ports, zero Valkey/Redis bloat, zero query-time `sudo`). Wired to a **single-shot amber `Web` toggle** (default OFF, auto-resets after send) with `<web_results>` prompt-injection delimiters and copyable Sources cards.
> 3. **Phase 5 Isolated Native Wine Runner (`agora-wine`, `agora-wine-entry`, `agora-wine-ctl`, `agora_wine_gui.py`):** Shipped an offline-only `bubblewrap` (`bwrap`) Wine runner for legacy Windows `.exe`/`.msi` binaries with **on-demand Polkit installation** (`64-bit Only`, `32-bit Only`, `Both`, or `Remove Wine` — keeping the `.ova` lean), **disposable RAM-capped `tmpfs` mode** (plus `--scratch-disk` for large installers), **named persistent prefixes** (`~/.agora-wine-prefixes/<name>`), automatic `Z:` drive removal on every launch (`D:\` = `/in`, optional `E:\` = `/out`), `WINEDLLOVERRIDES="mscoree,mshtml,winemenubuilder.exe="`, opt-in `--audio`/`--gpu`/`--no-x11`, a **wide two-column `1120×620` dark PyQt6 GUI** (no scrolling required on 720p+ screens), and Nemo/Cinnamon `.desktop` right-click integration (pre-populates target without auto-executing).
> 4. **Custom Clearnet Browser Icon (`agora-firefox.svg`) & Golden-Wipe Expansion:** Added a round green-to-purple caged-globe SVG icon matching Agora-Store and Tor Browser on the Cinnamon panel, fixed `pkexec` `PATH` stripping across `agora-llm-ctl` / `agora-llm-setup-gpu` / `agora-wine-ctl`, and expanded `scripts/agora-golden-wipe.sh` to cleanly scrub LLM weights, voice models, build caches, Wine packages/prefixes, unused `i386` multiarch, and SearXNG runtime state before `.ova` export.
>
> ---
>
> **`v0.03.3-prebeta` (Store Expansion & Sovereign Web Service Stack):**
> 1. **Massive `Agora-Store` Expansion (150 Curated Sandboxed Desktop Apps + 11 Published Services = 161 Total Entries):** Expanded `store/catalog.json` from its 5-item seed to a full **150-app Debian Trixie FOSS catalog** spanning **Security**, **Creative**, **Media**, **Network**, and **Dev & Audit**—every single app pre-configured with `bubblewrap` (`bwrap`) isolation, per-app `$HOME`, `DBusActivatable=false` menu overrides, and strict network separation (`none` for offline creation/auditing/security; `agora-ns` strictly for clearnet/P2P comms and transfers).
> 2. **10 New Custom Zero-TCP Published Services (`/opt/agora/services/`):** Built a complete, stdlib-only, zero-JS sovereign web stack bound exclusively to `/run/agora-services/` under `PrivateNetwork=yes` and `ProtectSystem=strict`: **`agora-paste`**, **`agora-drop`**, **`agora-board`**, **`agora-card`**, **`agora-blog`**, **`agora-gallery`**, **`agora-wiki`**, **`agora-poll`**, **`agora-git`**, and **`agora-bookmarks`**.
> 3. **Key-Loader Self-Healing & Golden-Wipe Hardening:** Hardened `load_or_create_key()` in `agora_daemon.py` (atomic temp-file writes + automatic quarantine of 0-byte/corrupt keys), added a systemd `ExecStartPre` key-guard drop-in, and updated `agora-golden-wipe.sh` to cleanly disable and scrub all 11 Published Services before golden-image export.
>
> ---
>
> **Earlier Milestone Updates (`v0.03-prebeta` → `v0.03.2-prebeta`):**
> 1. **Air-Gapped Service Publisher (`agora/svc/1`):** Host full Nginx, Node.js, Python, Go, or database-backed web applications completely offline in the host namespace over Unix sockets, tunneled natively over end-to-end encrypted `iroh` QUIC and rendered inside Agora Portal with per-service `127.0.0.1:<port>` origin isolation.
> 2. **Zero-Bloat, GPG-Verified Caged Tor Browser (`agora-connect tor`):** On-demand official Tor Browser download verified against a pinned Tor Browser Developers GPG keyring, foreground-attached inside `agora-ns`, with automatic `ghost-me` profile sanitization on exit.
> 3. **Debian 13 `trixie-backports` Kernel & Live USB Wi-Fi Hotplug:** Upgraded kernel/firmware stack with `udev` + `systemd` radio sweeping so bare-metal laptops and hotplugged USB Wi-Fi adapters drop straight into `agora-ns` without ever leaking packets in the root namespace.
> 4. **Built-In BYO WireGuard VPN Manager (`agora-vpn` & `portal/vpn_dialog.py`):** Bring-your-own WireGuard `.conf` tunneling strictly inside `agora-ns` with kernel-level `nftables` kill-switch enforcement and DHCP DNS-leak protection.
> 5. **Standalone `Agora-Store` (`store/catalog.json` + `agora-launch` + `agora-store-ctl`):** A PureOS-style PyQt6 curated app and service store backed by a root-owned allowlist, `bubblewrap` (`bwrap`) per-app sandboxing (`~/.agora-sandboxes/<id>`), automatic `.desktop` menu overrides (`DBusActivatable=false`), Polkit-gated package management (`org.agora.store.policy`), and four explicit network modes (`none`, `agora-ns`, `svc-bridge`, `published-service`).
> 6. **One-Flag Tor v3 `.onion` Mirroring (`agora-onion` & `agora-onion.service`):** Dual-publish any `/run/agora-services/` Unix-socket application simultaneously over Agoranet `iroh` QUIC and a Tor v3 Onion Service inside `agora-ns` without opening a single TCP port on the host or touching the web app.
> 7. **Portal GUI for Service Publisher (`portal/services_dialog.py`) & Encrypted Identity Backup (`agora-backup`):** Live service monitoring, QUIC / `.onion` transport toggles, URL copying, HTTP health probing, and Polkit-authenticated identity backup & restore directly inside Agora Portal.
>
> **Screenshots:** Browse 40 live screenshots of Agora OS in the [`/SCREENSHOTS`](SCREENSHOTS/) folder in this repository.
>
> **Testing & Auditing:** Spinning up two VMs is optional for quick exploration (first boot includes a pre-loaded `~/Agora/index.html` with community test node tickets), while full P2P and security audits are best run on an isolated dual-VM `.ova` pair. *Security auditors:* please do not attack shared community nodes—import the `.ova` twice and run adversarial tests strictly between your own isolated VMs. See the latest GitHub Release for the split `.ova` image parts and `SHA256SUMS`.

---

# Table of Contents

1. [The Manifesto](#the-manifesto)
2. [Architecture & Repository Layout (`v0.05`)](#architecture--repository-layout-v005)
3. [Technical White Paper: The 5-Layer Hardened Network Cage](#technical-white-paper-the-5-layer-hardened-network-cage)
4. [`agora-connect`: The Controlled Clearnet & Tor Gateway](#agora-connect-the-controlled-clearnet--tor-gateway)
5. [Technical White Paper: Post-Quantum Transport (`iroh 2.0.0` / Rust `1.7.0`)](#technical-white-paper-post-quantum-transport-iroh-200--rust-170)
6. [Technical White Paper: The Air-Gapped Service Publisher (`agora/svc/1`) & Per-Service Isolation (Track 2)](#technical-white-paper-the-air-gapped-service-publisher-agorasvc1--per-service-isolation-track-2)
7. [Technical Breakdown: Built-In Zero-TCP Published Services (11 Services)](#technical-breakdown-built-in-zero-tcp-published-services-11-services)
8. [Technical White Paper: Zero-Bloat Caged Tor Browser (`agora-connect tor`)](#technical-white-paper-zero-bloat-caged-tor-browser-agora-connect-tor)
9. [Technical White Paper: `Agora-Store`, `bubblewrap` Sandboxing & Nested `Xephyr` (Full 150-App Catalog)](#technical-white-paper-agora-store-bubblewrap-sandboxing--nested-xephyr-full-150-app-catalog)
10. [Technical White Paper: Tor v3 `.onion` Service Mirroring (`agora-onion`)](#technical-white-paper-tor-v3-onion-service-mirroring-agora-onion)
11. [Technical White Paper: Offline-First Local AI Assistant, Voice Pipeline, Docs RAG & Local SearXNG](#technical-white-paper-offline-first-local-ai-assistant-voice-pipeline-docs-rag--local-searxng)
12. [Technical White Paper: Isolated Native Wine Runner, Nested `Xephyr` & JSON Recipes (`agora-wine`)](#technical-white-paper-isolated-native-wine-runner-nested-xephyr--json-recipes-agora-wine)
13. [Technical White Paper: `v0.05` Sovereign Tooling — Self-Audit, Atom/RSS Feeds, `.agorapkg` Bundles & Opt-In Discovery](#technical-white-paper-v005-sovereign-tooling--self-audit-atomrss-feeds-agorapkg-bundles--opt-in-discovery)
14. [Core Subsystems](#core-subsystems)
    - [The P2P Daemon (`daemon/agora_daemon.py`)](#1-the-p2p-daemon-daemonagora_daemonpy)
    - [Federated Discovery, Petnames & Blocklist (`indexer/agora_index.py`)](#2-federated-discovery-petnames--blocklist-indexeragora_indexpy)
    - [Async Ed25519 P2P Mail (`mail/agora_mail.py`)](#3-async-ed25519-p2p-mail-mailagora_mailpy)
    - [RAM-Only Live P2P Chat (`chat/agora_chat.py`)](#4-ram-only-live-p2p-chat-chatagora_chatpy)
    - [Site Data Engine (`sites/agora_sites.py`)](#5-site-data-engine-sitesagora_sitespy)
    - [Bare-Metal Caged Wi-Fi (`sandbox/agora-wifi.py` & `portal/wifi_dialog.py`)](#6-bare-metal-caged-wi-fi-sandboxagora-wifipy--portalwifi_dialogpy)
    - [Built-In BYO WireGuard VPN (`agora-vpn` & `portal/vpn_dialog.py`)](#7-built-in-byo-wireguard-vpn-agora-vpn--portalvpn_dialogpy)
    - [Portal GUI for Service Publisher (`portal/services_dialog.py`)](#8-portal-gui-for-service-publisher-portalservices_dialogpy)
    - [Encrypted Identity Backup & Restore (`agora-backup` & `portal/backup_dialog.py`)](#9-encrypted-identity-backup--restore-agora-backup--portalbackup_dialogpy)
    - [Modular Agora Portal (`viewer/agora_portal.py` & `viewer/portal/`)](#10-modular-agora-portal-vieweragora_portalpy--viewerportal)
15. [Built-In Moderation & Community Safety](#built-in-moderation--community-safety)
16. [`.ova` Testing Guide & Verification Suites](#ova-testing-guide--verification-suites)
17. [Development Roadmap](#development-roadmap)
18. [Documentation & Community](#documentation--community)
19. [License](#license)

---

# The Manifesto

The modern web has been reduced to a handful of corporate landlords, surveillance capitalism, and bloated cloud infrastructure. Publishing a webpage, hosting a community forum, sharing music, deploying a custom web application, running a private AI assistant, or using legacy desktop software shouldn't require monthly SaaS rent, ad-tech trackers, cloud inference telemetry, reverse-proxy middlemen, or handing your identity over to a third-party platform.

## Agora OS is built on four principles:

1. **Freedom by Default** — Zero cookies, zero telemetry, zero trackers. You own your machine, your Ed25519 identity, your local AI weights, and everything you choose to publish.
2. **Servers on Desks, Not in Data Centers** — Every Agora installation is both a client and a sovereign server. Drop static files or a declarative `[SITE]` into `~/Agora`, enable any of the 11 bundled zero-TCP Published Services, or bind your own Nginx/Node/Python/Go web app to `/run/agora-services/`, and it is live over post-quantum encrypted peer-to-peer QUIC (and optionally Tor v3 `.onion`)—no hosting bills, no port forwarding, no centralized cloud.
3. **Built on Trust, Community & Accountability** — Anonymity isn't the only way to build a free web, though you have caged Tor when you need it. Agoranet is built for real people, independent creators, and local communities where every host retains full moderation authority over what they serve and index—without relying on centralized censors.
4. **Compartmentalized by Design** — Freedom shouldn't come at the cost of security. Your personal desktop, local LLM daemon, installed `Agora-Store` apps, legacy Windows executables in `agora-wine`, and hosted web applications (each isolated under its own dedicated system user) stay strictly off the grid in a loopback-only root namespace or per-app `bubblewrap` sandboxes; all external network activity—including optional single-shot SearXNG searches—happens strictly inside a hardened, unprivileged isolation cage (`agora-ns`) that fails closed at every layer.

---

# Architecture & Repository Layout (`v0.05`)

Agora OS is built modularly on top of a minimal Debian 13 (Trixie) + `trixie-backports` kernel + Cinnamon desktop base, deployed into `/opt/agora/` with runtime state strictly separated under `/var/lib/agora/`, `/run/agora/`, `/run/agora-services/`, `/run/agora-llm/`, `/run/agora-searxng/`, `~/.agora-sandboxes/`, `~/.agora-wine-prefixes/`, and `~/.local/share/agora/`:

```text
agora-os/
├── sandbox/    # 5-layer network isolation, privileged wrappers, Polkit policies, systemd units & launchers:
│               #   - Root loopback cage (agora-root-cage.nft) & agora-ns firewall (agora-ns.nft)
│               #   - Pre-DHCP cage setup (agora-setup-cage.sh) & multi-NIC/wiphy hotplug sweeper (agora-sweep-nics.sh)
│               #   - Process-scoped egress gateway (agora-connect, incl. store-bwrap) + GPG-verified Tor (agora-tor-session)
│               #   - Clearnet Firefox custom caged-globe SVG icon (agora-firefox.svg) & launcher desktop entry
│               #   - Caged Wi-Fi helper (agora-wifi), BYO WireGuard VPN helper (agora-vpn), dhcpcd.exit-hook
│               #   - Service Publisher CLI (agora-publish), sysusers-agora-services.conf (agora-svc-* users),
│               #     agora-services.conf (3770 root + 10 per-service 2750 subdirs), 20-services.conf,
│               #     30-discovery.conf, and key-guard.conf
│               #   - Hardened systemd units for all 10 custom Published Services (agora-*.service)
│               #   - Tor v3 .onion mirror (agora-onion, agora-onion.service, agora-onion.sudoers)
│               #   - Encrypted identity backup (agora-backup, org.agora.backup.policy)
│               #   - Read-only security self-audit CLI (agora-audit, org.agora.audit.policy)
│               #   - Signed offline sneakernet bundle CLI (agora-bundle)
│               #   - Agora-Store runtime (agora-launch [--nested-x11, Wayland guard], agora-store,
│               #     agora-store-ctl, org.agora.store.policy, agora-store.desktop)
│               #   - Local AI runtime (agora-llm-run, agora-llm.service, agora-llm-ctl, agora-llm-setup-gpu, org.agora.llm.policy)
│               #   - Local single-user SearXNG unit inside agora-ns (agora-searxng.service)
│               #   - Isolated Native Wine runner (agora-wine [--nested-x11, --recipe], agora-wine-entry,
│               #     agora-wine-ctl, wine-recipes.json, agora-wine-gui, agora_wine_gui.py, agora-wine.svg,
│               #     agora-wine.desktop, org.agora.wine.policy)
├── assistant/  # Local AI tray client & helpers (/opt/agora/assistant/):
│               #   - agora_tray.py (PyQt6 bottom-right tray UI, streaming sentence TTS, single-shot amber Web toggle)
│               #   - agora-assistant wrapper, agora-assistant.desktop (--tray-or-toggle), agora-assistant-autostart.desktop (--minimized)
│               #   - agora-assistant.svg matching tray & menu icon
│               #   - agora_docs_rag.py (Schema v2 SQLite FTS5 RAG over /opt/agora/docs/)
│               #   - kokoro_worker.py (warm CPU Kokoro-82M onnxruntime worker, 60s idle auto-unload)
│               #   - agora_web_search.py (zero-dependency Unix-socket SearXNG JSON client)
├── docs/       # Offline reference documentation indexed by agora_docs_rag.py (/opt/agora/docs/):
│               #   - README.md, CONTRIBUTING.md, THREAT_MODEL.md, ASSISTANT_GUIDE.md
├── services/   # 10 zero-JS, stdlib-only, Unix-socket Published Services (agora_paste, agora_drop, agora_board,
│               #   agora_card [reads snapshot.json], agora_blog, agora_gallery, agora_wiki, agora_poll,
│               #   agora_git, agora_bookmarks)
├── store/      # Standalone PyQt6 Agora-Store (agora_store.py), root-owned 161-entry catalog (catalog.json), custom SVG icon
├── daemon/     # Python 3.13 + iroh 2.0.0 (Rust 1.7.0 PQ X25519MLKEM768) dual-ALPN QUIC daemon (agora_daemon.py),
│               #   SO_PEERCRED service tunneling engine (agora_services.py, ALPN agora/svc/1 + svc-bridge.sock),
│               #   opt-in decentralized discovery engine (agora_discovery.py), and CLI (agora_ctl.py)
├── indexer/    # Directory manifest watcher, SQLite FTS5 federated/scoped/live search,
│               #   petname contacts, and two-tier node blocklist ('all' vs. 'comms')
├── mail/       # Ed25519-signed async P2P dead-drop mail store (v2 envelopes, mailbox presets,
│               #   verified site/flag notices, deletion, and 60s retry loop)
├── chat/       # RAM-only host-authoritative Live P2P Chat manager (ring buffers, anti-spoofing,
│               #   sliding-window rate limits, kick, and DND/blocklist gating)
├── sites/      # Host-anchored declarative SQLite + Ed25519 backend for [SITE] apps (forums,
│               #   live webstores, atomic stock, EXIF-stripped image validation, flags, policy & audit log)
├── viewer/     # Modular 3-pane Agora Portal (agora_portal.py + portal/: browser_tab, service_proxy,
│               #   media_bridge, mail_tab, agora_feeds, feeds_tab, chat_tab, contacts_tab, sites_mod_tab,
│               #   services_dialog, audit_dialog, bundle_dialog, discovery_dialog, backup_dialog,
│               #   wifi_dialog, vpn_dialog, onboarding, profile, main_window)
├── firefox/    # Hardened Firejail Firefox policies, autoconfig, and pre-installed uBlock Origin
├── scripts/    # Base OS provisioning, Mint-Y-Dark theming, build-agora-llm.sh, install-agora-searxng.sh,
│               #   golden-image wipe (agora-golden-wipe.sh), catalog auditor (audit_catalog.py), and
│               #   verification suites (test_published_services.py, test_track{2..8}_*.py, test_v004_dual_node.py)
└── SCREENSHOTS/# 40 UI, networking, sandboxing, and P2P workflow screenshots
```

---

<img width="100%" alt="Screenshot_20270102_185855" src="https://github.com/user-attachments/assets/34b818e8-7249-42ab-afc9-80a9e3b545d2" />

# Technical White Paper: The 5-Layer Hardened Network Cage

Agora OS does not rely on application-level "offline modes" or polite firewall hints. Isolation is enforced by the Linux kernel across **five independent layers** that fail closed even if a second Ethernet adapter, PCIe Wi-Fi card, or USB dongle is hotplugged after boot.

## Layer 1 — Root Namespace Loopback-Only Cage (`agora_root_cage`)
The entire desktop—and every hosted web application—runs inside the root network namespace, where `agora-root-lockdown.service` loads `/etc/nftables.d/agora-root-cage.nft` at `sysinit.target` (before `network-pre.target` and `agora-cage.service`).

- **Priority `-10` Default-Drop Table:** `inet agora_root_cage` hooks `input`, `output`, and `forward` at `priority filter - 10` with `policy drop`. Because Linux netfilter evaluates every base chain registered at a hook, any non-loopback IPv4/IPv6 packet originating from or arriving at the root namespace is dropped unconditionally—even if another firewall table allows it.
- **Explicit Loopback Preservation:** Only `iifname "lo"` and `oifname "lo"` are accepted. This allows Unix domain sockets (`/run/agora/daemon.sock`, `/run/agora/svc-bridge.sock`, `/run/agora-services/`, `/run/agora-llm/llm.sock`, `/run/agora-searxng/searxng.sock`) and the Portal's ephemeral `127.0.0.1` loopback bridges (`MediaBridge` and `ServiceProxyManager`) to operate at full local speed while guaranteeing zero external egress.
- **Flush Protection:** `/etc/nftables.conf` includes `/etc/nftables.d/agora-root-cage.nft` so restarting `nftables.service` can never wipe the cage.
- **Kernel Sysctl Hardening (`/etc/sysctl.d/99-agora-root-hardening.conf`):** Disables IPv4/IPv6 forwarding, Router Advertisements (`accept_ra = 0`), and IPv6 stateless autoconfiguration (`autoconf = 0`) in the root namespace.

## Layer 2 — Pre-DHCP Cage Ordering & Race Elimination (`agora-cage.service`)
1. `agora-cage.service` runs with `DefaultDependencies=no`, `After=local-fs.target systemd-udevd.service agora-root-lockdown.service`, and `Before=network-pre.target network.target agora-sweep-nics.service agora-daemon.service`.
2. Root `ifupdown` entries for physical NICs are disabled, and `NetworkManager` (if present) is locked with `unmanaged-devices=*` so no raw `AF_PACKET` DHCP socket can bypass `nftables` on a root interface.
3. `/usr/local/sbin/agora-setup-cage.sh` creates `agora-ns`, brings up `lo`, pre-creates `/etc/netns/agora-ns/resolv.conf` for isolated live DNS updates, and **loads `agora-ns.nft` *before* moving the primary NIC inside and starting DHCP**.
4. **Wi-Fi-Only Boot Support:** If no wired primary NIC appears within 5 seconds, `agora-setup-cage.sh` exits `0` cleanly instead of failing boot—leaving the cage armed for `agora-sweep-nics.service` and `agora-wifi`.
5. `~/Agora` is bind-mounted read-only to `/var/lib/agora/public` (`ro,bind,nosuid,nodev,noexec`) so `agora-daemon` can serve public files without write privileges or visibility into `/home`.

## Layer 3 — Namespace Firewall & VPN Kill Switch (`agora_filter` / `agora-ns.nft`)
Inside `agora-ns`, `/usr/local/sbin/agora-ns.nft` enforces strict ingress filtering—and dynamic outbound kill-switch rules when `agora-vpn` is active:

- **Default Drop Input & Forward:** Only `lo`, `ct state established,related`, DHCPv4 renewals (`udp sport 67 udp dport 68`), and rate-limited Path MTU Discovery ICMP/ICMPv6 control messages (`destination-unreachable`, `packet-too-big`, `time-exceeded`, `parameter-problem` at `10/second`) are permitted inbound.
- **Zero Open Listening TCP Ports:** Neither `agora-daemon`, the Service Publisher, `agora-onion`, `agora-llm.service`, nor `agora-searxng.service` binds a single TCP socket inside `agora-ns` or on the host. All inbound peer connectivity flows exclusively over authenticated `iroh` QUIC UDP (or Tor Hidden Service circuits).
- **Invalid State Drop & Live Counters:** Drops `ct state invalid` on `input` and `output`, with live audit counters (`agora-ns-drop-in`, `agora-ns-drop-fwd`) inspectable via `sudo ip netns exec agora-ns nft list table inet agora_filter`.

## Layer 4 — Backports Kernel, Multi-NIC, Wi-Fi `wiphy` & Live Hotplug Sweeping (`agora-sweep-nics.sh`)
Powered by the Debian 13 **`trixie-backports`** kernel, updated wireless firmware, and backports-aligned `udev` + `systemd` hotplug plumbing:

- **Boot & Live Hotplug Sweep:** `agora-sweep-nics.service` scans `/sys/class/net/*` (skipping `lo` and `/sys/devices/virtual/*`, with a narrow carve-out for `/sys/devices/virtual/mac80211_hwsim/*` for automated wireless CI), forces extra physical NICs `DOWN`, and moves them into `agora-ns` where they remain **`DOWN`** until explicitly managed.
- **Whole-Radio Wi-Fi `wiphy` Isolation:** Detects `phy80211` hardware and moves the entire physical radio via `iw phy <phy> set netns name agora-ns` so no sibling virtual interfaces can linger in the root namespace. If `agora-ns` is missing or `iw` is unavailable, it fails closed by forcing the interface `DOWN` in root.
- **Auto-Connect Trigger:** When a wireless radio is swept into `agora-ns` and saved profiles exist, it triggers `systemctl --no-block start agora-wifi-autoconnect.service`.
- **Hotplug `udev` Rule (`/etc/udev/rules.d/99-agora-net-cage.rules`):** Immediately invokes `agora-sweep-nics.service` whenever a USB Ethernet or USB Wi-Fi dongle is hotplugged after boot—eliminating the need to reboot when attaching new wireless hardware.

## Layer 5 — Daemon systemd & Group Containment (`agora-daemon.service` + Drop-Ins)
`agora-daemon.service` runs as the unprivileged `agora-net:agora` user inside `/run/netns/agora-ns` with strict systemd sandboxing:

- **Capabilities & Syscalls:** Empty `CapabilityBoundingSet=` and `AmbientCapabilities=`, `NoNewPrivileges=true`, `SystemCallArchitectures=native`, `RestrictSUIDSGID=true`, `RestrictRealtime=true`, `LockPersonality=true`.
- **Address Families & Namespaces:** `RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK`, `RestrictNamespaces=true`.
- **Filesystem & Service Boundary Drop-Ins (`/etc/systemd/system/agora-daemon.service.d/20-services.conf` & `30-discovery.conf`):** `ProtectSystem=strict`, `ProtectHome=read-only`, `PrivateTmp=true`, `ProtectKernelTunables=true`, `ProtectKernelModules=true`, `ProtectKernelLogs=true`, `ProtectControlGroups=true`, `ProtectClock=true`, `UMask=0027`, `SupplementaryGroups=agora-svc`, and explicit `ReadWritePaths=/run/agora /run/agora-services /var/lib/agora/node /var/lib/agora/mail /var/lib/agora/sites /var/lib/agora/services /var/lib/agora/card /var/lib/agora/discovery`.
- **Key-Guard Drop-In (`/etc/systemd/system/agora-daemon.service.d/key-guard.conf`):** Ensures `/var/lib/agora/node` ownership and removes any 0-byte `secret.key` before Python starts, paired with atomic key generation in `load_or_create_key()`.
- **Exposure Score:** `systemd-analyze security agora-daemon.service` reports **`3.3 OK`** (with `secret.key` locked at `0600`).

---

<img width="100%" alt="Screenshot_20270102_185908" src="https://github.com/user-attachments/assets/dc79f6fe-5f06-4782-98ed-9a3c0fb1134a" />

# `agora-connect`: The Controlled Clearnet & Tor Gateway

Because Agora OS locks the entire desktop into an offline root namespace (`inet agora_root_cage`), **`agora-connect`** (`/usr/local/bin/agora-connect`) is the **single, deliberate gateway** for stepping out to the clearnet or Tor. Rather than dropping your host firewall or toggling a system-wide "online mode," `agora-connect` grants network access **strictly to the exact process you launch**, inside `agora-ns` (and through your active `agora-vpn` WireGuard tunnel, if enabled).

The moment that command or browser window exits, its external network access ceases—while the rest of your desktop, local AI assistant, background apps, and hosted services remain completely offline the entire time.

## How It Works Under the Hood

- **Process-Scoped Namespace Execution:** Invokes `sudo ip netns exec agora-ns` strictly for the target command, keeping the root namespace firewall (`inet agora_root_cage`) untouched.
- **Dedicated Privilege-Dropping Dispatchers:** Built-in handlers for `firefox-esr`, `tor`, `codium`, and `store-bwrap` immediately drop back to the desktop user (`runuser -u "$TARGET_USER"`), scrub `SUDO_*` environment variables, and pass only explicit display, runtime, and theme variables—so GUI applications and sandboxes never run as `root`.
- **Zero-Footprint Persistence Options:** Supports ephemeral burn-after-reading sessions for Firefox ESR (`--ephemeral`) and automatic post-exit profile sanitization (`ghost-me`) for Tor Browser.
- **VPN-Aware by Default:** Because `agora-vpn` operates inside `agora-ns`, every `agora-connect` command automatically routes through your active WireGuard tunnel and inherits the `nftables` kill switch and DHCP DNS-leak guard.

## Built-In Modes & Breakdown

| Command | Isolation Layer | What It Does |
| :--- | :--- | :--- |
| `agora-connect firefox-esr` | `agora-ns` + `firejail --apparmor` | Launches hardened Firefox ESR with a persistent private profile (`~/.agora-firefox`), dark theme, stripped telemetry, hardened WebRTC/fingerprinting, and uBlock Origin pre-installed. Pinned to the panel & menu with the custom caged-globe icon (`agora-firefox.svg`). |
| `agora-connect firefox-esr --ephemeral` | `agora-ns` + `firejail --private` | Launches a disposable, burn-after-reading Firefox ESR session backed by temporary `tmpfs`. Every cookie, history entry, and download vanishes the instant the window closes. |
| `agora-connect tor` | `agora-ns` + pinned GPG keyring | Runs `/usr/local/libexec/agora-tor-session`: downloads Tor Browser on first use, verifies `.tar.xz` + `.asc` against `/usr/share/keyrings/tor-browser-developers.gpg`, attaches foreground inside `agora-ns`, and automatically scrubs the profile on exit (`journalctl -t agora-tor`). Also in the menu as **Tor Browser (Caged)**. |
| `agora-connect codium` | `agora-ns` + `runuser` drop | Temporarily launches VSCodium online so you can install extensions or pull updates. Close it and reopen VSCodium normally from the menu to return to a completely offline editor. |
| `agora-connect store-bwrap <args...>` | `agora-ns` + `runuser` + `/usr/bin/bwrap` | Used automatically by `agora-launch` for `Agora-Store` apps configured with `net_mode: "agora-ns"` (e.g., `qbittorrent`, `liferea`). Enters `agora-ns`, drops to the desktop user, scrubs `SUDO_*`, and `exec`s `bubblewrap` exclusively. |
| `agora-connect <cmd> [args...]` | `agora-ns` | Executes any arbitrary CLI tool (`apt`, `git`, `curl`, `ssh`, `ping`, etc.) inside `agora-ns` while every other process on the host remains strictly offline. |

## Command Examples

```bash
# --- Browsers (Clearnet & Tor) ---
agora-connect firefox-esr                     # Persistent Firejail clearnet browser (~/.agora-firefox)
agora-connect firefox-esr --ephemeral         # Burn-after-reading disposable tmpfs session
agora-connect tor                             # GPG-verified caged Tor Browser + auto-scrub on close

# --- Developer & Package Management ---
agora-connect codium                          # Launch VSCodium online only to install/update extensions
agora-connect git clone https://github.com/<org>/<repo>.git
agora-connect git pull
sudo agora-connect apt update && sudo agora-connect apt install <package>
sudo agora-connect apt upgrade

# --- Quick Network Diagnostics & CLI Tools ---
agora-connect curl -I https://example.org
agora-connect ping -c 3 1.1.1.1               # Succeeds inside agora-ns (fails in root namespace!)
agora-connect ssh user@host.example
```

> **Security Tip:** While `firefox-esr`, `tor`, `codium`, and `store-bwrap` drop back to your desktop user automatically, running arbitrary commands via the generic `agora-connect <cmd>` fallback crosses the `sudo ip netns exec agora-ns` trust boundary—only pass trusted system binaries when using the generic form.

---

<img width="100%" alt="Screenshot_20270102_185922" src="https://github.com/user-attachments/assets/1f8c1ef0-9259-4750-910f-2626f031c852" />

# Technical White Paper: Post-Quantum Transport (`iroh 2.0.0` / Rust `1.7.0`)

In **`v0.05` (Track 4)**, Agora OS upgraded `/opt/agora/venv` from `iroh 1.2.0` to **PyPI `iroh==2.0.0`** bundling **Rust `iroh 1.7.0`**.

- **Hybrid Post-Quantum Key Exchange (`X25519MLKEM768`):** All peer-to-peer QUIC connections across both ALPNs (`b"agora/1"` and `b"agora/svc/1"`) now negotiate hybrid post-quantum TLS 1.3 key exchange combining classical `X25519` with NIST-standardized `ML-KEM-768` (`ml-kem`) over `noq`, defending captured P2P traffic against harvest-now, decrypt-later adversaries without breaking Ed25519 `EndpointId` identity or `EndpointTicket` workflows.
- **Automated Verification:** `scripts/test_track4_iroh.py [--peer <ticket>]` verifies the installed `iroh 2.0.0` wheel, local daemon ALPN negotiation, and dual-node QUIC interop.

---

# Technical White Paper: The Air-Gapped Service Publisher (`agora/svc/1`) & Per-Service Isolation (Track 2)

While Agora OS's `[SITE]` engine (`sites/agora_sites.py`) makes single-folder static+SQLite forums and stores effortless, real communities and developers also want to host full-stack web applications—custom marketplaces, Nginx frontends, Django/Flask/FastAPI backends, Node.js apps, Go binaries, or WebSocket tools—without punching holes in the network cage or paying cloud landlords.

The **Agora Service Publisher** is an air-gapped reverse-tunneling architecture that exposes arbitrary Unix-socket web applications directly over Agoranet with **zero clearnet access for the hosted app** and **zero open TCP ports in `agora-ns`**. In **`v0.05` (Track 2)**, this boundary was hardened further with **dedicated per-service `agora-svc-*` system users**, **anti-squat `2750` socket subdirectories**, **`SO_PEERCRED` peer-UID verification**, and **atomic public snapshot isolation** for `agora-card`.

## Architectural Data Flow (`v0.05`)

```text
  [ Host Namespace (inet agora_root_cage: lo-only, ZERO clearnet egress) ]
  ┌──────────────────────────────────────────────────────────────────────┐
  │  Built-In Agora Services (10 units)                                  │
  │  - Dedicated user: agora-svc-<slug> (supp group: agora-svc ONLY)     │
  │  - PrivateNetwork=yes, RestrictAddressFamilies=AF_UNIX,              │
  │    InaccessiblePaths= (blocks node keys, mail, sites & sibling svcs) │
  │  - Binds: /run/agora-services/<slug>/<slug>.sock (dir 2750)          │
  │                                                                      │
  │  Third-Party Web Apps (nginx-light / Node / Python / Go)             │
  │  - Runs as www-data (group `agora-svc`, NEVER group `agora`)         │
  │  - Binds: /run/agora-services/<slug>.sock (dir 3770 root:agora-svc)  │
  └───────────────────────────────▲──────────────────────────────────────┘
                                  │  Local Unix Domain Socket
                                  │  + SO_PEERCRED UID verification
  ┌───────────────────────────────▼──────────────────────────────────────┐
  │  agora-daemon (inside agora-ns, user agora-net, supp group agora-svc)│
  │  - Dual ALPNs: b"agora/1" (RPC/files/mail/chat/sites/discovery)      │
  │                b"agora/svc/1" (raw bidirectional byte-splice tunnel) │
  │  - Registry:   /var/lib/agora/services/services.json                 │
  │  - Writes public-only /var/lib/agora/card/snapshot.json (0640)       │
  └───────────────────────────────▲──────────────────────────────────────┘
                                  │  Post-Quantum Encrypted iroh 2.0 QUIC (UDP)
                                  │  X25519MLKEM768 + Ed25519 peer authentication
  ┌───────────────────────────────▼──────────────────────────────────────┐
  │  Remote Peer's agora-daemon (inside remote agora-ns)                 │
  │  - ServiceConnectionPool (120s idle TTL, per-peer dial lock)         │
  │  - Exposes host bridge: /run/agora/svc-bridge.sock (agora-net:agora) │
  └───────────────────────────────▲──────────────────────────────────────┘
                                  │  Local Unix Domain Socket
  ┌───────────────────────────────▼──────────────────────────────────────┐
  │  Remote Peer's Agora Portal (Host Namespace, offline QWebEngine)     │
  │  - ServiceProxyManager spawns isolated 127.0.0.1:<ephemeral_port>    │
  │    per active (ticket, slug) pair                                    │
  │  - Browser renders http://127.0.0.1:<port>/ via agora://service/...  │
  └──────────────────────────────────────────────────────────────────────┘
```

## Six Security & Engineering Properties

1. **Air-Gapped App Containment:** Web apps run strictly in the **host namespace** under `inet agora_root_cage` (and Agora's built-in Python services additionally enforce `PrivateNetwork=yes` and `RestrictAddressFamilies=AF_UNIX` at the systemd unit level). Even if a hosted web server suffers a critical Remote Code Execution (RCE) vulnerability, the compromised process has **no external network stack**—it cannot exfiltrate data to the clearnet, download second-stage payloads, or open reverse shells.
2. **Per-Service Isolation Off `agora-net` & Anti-Squat Subdirectories (`v0.05` Track 2):**
   - `/etc/sysusers.d/agora-services.conf` provisions 10 dedicated non-login system users (`agora-svc-paste`, `agora-svc-drop`, `agora-svc-board`, `agora-svc-card`, `agora-svc-blog`, `agora-svc-gallery`, `agora-svc-wiki`, `agora-svc-poll`, `agora-svc-git`, `agora-svc-links`). None of them belong to group `agora`, so a compromised service can never read `/var/lib/agora/node/secret.key`, `/var/lib/agora/mail/`, `/var/lib/agora/sites/`, or `/run/agora/daemon.sock`.
   - `/etc/tmpfiles.d/agora-services.conf` creates persistent `2750 agora-svc-<slug>:agora-svc` subdirectories (`/run/agora-services/<slug>/<slug>.sock`) alongside the `3770 root:agora-svc` root for third-party apps. Even while a built-in service is stopped, no sibling service can squat on its socket path.
   - `agora_services.py` verifies the listening peer's UID via **`SO_PEERCRED`** on connect, rejecting any socket not owned by the expected `owner_user`.
   - `agora-card` no longer reads `/var/lib/agora/node/profile.json` or `services.json` directly; instead, `agora_daemon.py` atomically writes a public-only `/var/lib/agora/card/snapshot.json` (`agora-net:agora-svc-card 0640` inside a `2750` directory).
3. **Raw QUIC Byte Splicing (`ALPN = b"agora/svc/1"`):** Rather than base64-encoding HTTP payloads inside JSON RPCs, `agora/svc/1` negotiates a dedicated QUIC connection, exchanges a single-line JSON handshake (`{"service":"<slug>"}\n` → `{"ok":true}\n`, max 2048 bytes, 10s timeout), validates the slug (`^[a-z0-9][a-z0-9-]{0,47}$`) and socket path (rejecting symlinks and any path outside `/run/agora-services/`), enforces the peer blocklist and `quic_enabled` state (including on `self` tickets), verifies `SO_PEERCRED`, and splices raw bytes bidirectionally in 64 KB chunks (`300s` idle timeout, preserving pipelined remainder bytes and half-closes). That provides native **HTTP/1.1, keep-alive, streaming media, file uploads, Server-Sent Events (SSE), and WebSockets** over post-quantum encrypted QUIC.
4. **Per-Service `127.0.0.1:<port>` Browser Origin Isolation (`portal/service_proxy.py`):** Mounting remote services under a shared subpath breaks hardcoded root paths (`/static/app.js`, `/api/login`) and leaks cookies/`localStorage` across peers. Instead, `ServiceProxyManager` binds an ephemeral `127.0.0.1:<port>` listener for each active `(ticket, slug)` session:
   - Preserves `AgoraWebPage.acceptNavigationRequest`'s strict `url.host() == "127.0.0.1"` guard.
   - Mounts every web app cleanly at `/` so root-relative paths work unmodified.
   - Isolates cookies, `localStorage`, and `IndexedDB` per `(peer, slug)` origin.
   - Returns a clean dark-mode `502 Bad Gateway` page when a service is offline, disabled, or unreachable.
   - Auto-short-circuits `"local"` or your own node's ticket directly to the local Unix socket (since `iroh` intentionally rejects dialing your own `EndpointId`).
5. **Dual-Transport Synergy (Tor v3 `.onion` Mirroring):** Because every published service already terminates cleanly at `/run/agora-services/`, mirroring an Agoranet service onto Tor v3 requires only toggling `onion_enabled` via `agora-publish` or Agora Portal's **Services** dialog—handled seamlessly by `agora-onion.service` (which in `v0.05` no longer requires write access to `/run/agora-services`).
6. **Compatibility & Caveats for Third-Party Web Apps:** Most self-contained web apps (Nginx static/reverse-proxy sites, Django, Flask, FastAPI, Rails, Go, PHP, Express/Node, React/Vue/Svelte SPAs, and WebSocket apps) work natively inside Agora Portal. Legacy apps that only bind to `127.0.0.1:<port>` can be bridged to `/run/agora-services/<slug>.sock` via a host-side Nginx `proxy_pass` or `systemd-socket-proxyd`. Apps must bundle JS/CSS/fonts locally (external clearnet CDNs are blocked by the host cage) and use reverse-proxy HTTP mode (transport encryption is already handled end-to-end by `iroh` QUIC TLS 1.3 or Tor v3).

---

<img width="100%" alt="Screenshot_20270102_185947" src="https://github.com/user-attachments/assets/762383d4-a3a9-4929-850a-e08b1b34b153" />

# Technical Breakdown: Built-In Zero-TCP Published Services (11 Services)

Agora OS ships **10 custom, single-file, stdlib-only Python Published Services** alongside `demo-service` (**11 total**). Every custom service is **zero-JavaScript**, renders cleanly in both **Agora Portal** (`agora://service/...`) and **Tor Browser** (`.onion`), enforces strict Content Security Policy headers (`default-src 'none'`), and runs under its own dedicated **`agora-svc-<slug>`** system user with hardened systemd units (`PrivateNetwork=yes`, `RestrictAddressFamilies=AF_UNIX`, `RestrictNamespaces=yes`, `NoNewPrivileges=yes`, `ProtectSystem=strict`, `ProtectHome=yes`, `PrivateTmp=yes`, and full `InaccessiblePaths=`) with **zero open TCP ports**.

## Complete Built-In Services Matrix (`v0.05`)

| Service ID | Slug / Socket Path | Dedicated User | Storage / Data Directory | What It Does |
| :--- | :--- | :--- | :--- | :--- |
| `demo-service` | `demo` (`/run/agora-services/demo.sock`) | `www-data` | Static Nginx root | Bundled zero-TCP reference static service. |
| `agora-paste` | `paste` (`/run/agora-services/paste/paste.sock`) | `agora-svc-paste` | **RAM-only** (ephemeral) | Minimalist Pastebin (256 KB max, 200 pastes) with TTL (`10m`/`1h`/`24h`/`7d`), safe POST-triggered burn-after-read, and `/raw/<id>` endpoint. |
| `agora-drop` | `drop` (`/run/agora-services/drop/drop.sock`) | `agora-svc-drop` | `/var/lib/agora/drop/{inbox,outbox}` (`2770`) | Anonymous file dead-drop: upload-only quarantine inbox (16 MB/file, 256 MB cap, SHA-256 receipt, optional note) + optional public downloadable outbox. |
| `agora-board` | `board` (`/run/agora-services/board/board.sock`) | `agora-svc-board` | `/var/lib/agora/board/board.db` (`2770`) | Community bulletin & barter board (`General`, `Barter / Trade`, `Services`, `Events`, `Wanted`) with threaded replies (200 threads, 50 replies/thread). |
| `agora-card` | `card` (`/run/agora-services/card/card.sock`) | `agora-svc-card` | Read-only `/var/lib/agora/card/snapshot.json` (`0640`) | Public node landing page & live directory displaying your handle, bio, and active public services from the daemon-generated snapshot. |
| `agora-blog` | `blog` (`/run/agora-services/blog/blog.sock`) | `agora-svc-blog` | `/var/lib/agora/blog/` (`2750` ro daemon) | Flat-file Markdown/text blog with `#tag` filtering and a native `/feed.xml` Atom feed (subscribable in Portal's `Feeds` tab). |
| `agora-gallery` | `gallery` (`/run/agora-services/gallery/gallery.sock`) | `agora-svc-gallery` | `/var/lib/agora/gallery/` (`2750` ro daemon) | Responsive zero-JS CSS grid gallery for `.png`, `.jpg`, `.jpeg`, `.webp`, and `.gif` (20 MB cap; `.svg` excluded by design) with Prev/Next viewer. |
| `agora-wiki` | `wiki` (`/run/agora-services/wiki/wiki.sock`) | `agora-svc-wiki` | `/var/lib/agora/wiki/wiki.db` (`2770`) | Markdown wiki supporting `[[WikiLinks]]`, up to 500 pages (64 KB/page), and immutable revision history (50 revisions/page). |
| `agora-poll` | `poll` (`/run/agora-services/poll/poll.sock`) | `agora-svc-poll` | `/var/lib/agora/poll/poll.db` (`2770`) | Anonymous consensus polls (2–10 options, 100 active polls) with live percentages rendered using pure CSS bars. |
| `agora-git` | `git` (`/run/agora-services/git/git.sock`) | `agora-svc-git` | `/var/lib/agora/git/` (`2750` ro daemon) | Ultra-lightweight `cgit`-style web viewer for browsing local Git repositories, commit logs, colorized diffs, and file trees/blobs (512 KB cap). |
| `agora-bookmarks` | `links` (`/run/agora-services/links/links.sock`) | `agora-svc-links` | `/var/lib/agora/bookmarks/bookmarks.db` (`2770`) | Curated linkroll & peer directory (500 entries) with `#tag` filtering, search, and protocol badges (`AGORA`, `.ONION`, `WEB`; blocks `javascript:`/`data:`). |

## How to Enable, Use & Publish Services

### 1. Enable a Service (GUI or CLI)
- **Via Agora-Store (Recommended):** Open **Agora-Store** from the Cinnamon panel/menu → click the **Services** tab → click **Enable Service** on any service (e.g., `Agora Paste`, `Agora Blog`, `Agora Git`) → click **Probe Health** to verify `HTTP 200`.
- **Via CLI:**
  ```bash
  pkexec /usr/local/sbin/agora-store-ctl install agora-paste
  agora-publish probe local paste
  ```

### 2. Browse Locally & Share with Peers
- Open **Agora Portal** and visit:
  - **Local Service Directory:** `agora://services/local`
  - **Direct Service URL:** `agora://service/local/<slug>` (e.g., `agora://service/local/paste`, `agora://service/local/board`, `agora://service/local/card`)
  - **Remote Peer's Service:** `agora://service/<alias-or-ticket>/<slug>`
- **Mirror onto Tor v3 `.onion`:** Open **Node → Published Services...** in Agora Portal, toggle **`.onion`** on for any service, and copy the generated `.onion` address (or run `agora-publish set <slug> --onion on && sudo agora-onion sync`).

### 3. Populating Flat-File & Drop-In Services
- **Agora Blog (`/var/lib/agora/blog/`):** Drop any `.md` or `.txt` file into `/var/lib/agora/blog/`. Optional header lines at the top of the file set metadata:
  ```markdown
  Title: Welcome to My Sovereign Node
  Date: 2026-12-28
  Tags: agora, privacy, notes

  First paragraph of your post...
  ```
  Subscribers can follow `/feed.xml` directly inside Agora Portal's **`Feeds`** tab (or any Atom reader).
- **Agora Gallery (`/var/lib/agora/gallery/`):** Copy `.png`, `.jpg`, `.jpeg`, `.webp`, or `.gif` files into `/var/lib/agora/gallery/`. Tip: run them through **Metadata Cleaner** (in Agora-Store) first to strip EXIF/GPS tags.
- **Agora Drop (`/var/lib/agora/drop/`):** Visitors upload files into `/var/lib/agora/drop/inbox/` (private quarantine; never served back to the public). Place any file you want visitors to download into `/var/lib/agora/drop/outbox/`.
- **Agora Git (`/var/lib/agora/git/`):** Clone a bare repository (`git clone --bare /path/to/repo /var/lib/agora/git/my-project.git`) or copy a working repo into `/var/lib/agora/git/`. It immediately appears at `agora://service/local/git`.
- **Agora Node Card (`card`):** Automatically served from `/var/lib/agora/card/snapshot.json` updated by `agora-daemon` whenever your handle, bio, or enabled public services change.

---

# Technical White Paper: Zero-Bloat Caged Tor Browser (`agora-connect tor`)

Agoranet prioritizes sovereignty, low-latency P2P hosting, and host compartmentalization—not multi-hop onion routing. When users **do** want multi-hop anonymity for clearnet research or `.onion` sites, Agora OS ships a dedicated, zero-bloat Tor Browser integration accessible both via **`agora-connect tor`** and the Cinnamon application menu (**Tor Browser (Caged)**).

1. **Zero-Bloat Golden Image & Live Manifest Fetching:** The Tor Browser bundle is *not* baked into the `.ova` (and is scrubbed cleanly by `agora-golden-wipe.sh`). On first launch, `/usr/local/libexec/agora-tor-session` queries the official Tor Project release manifest inside `agora-ns` and pulls the current Linux `x86_64` archive.
2. **Strict Cryptographic Verification (Pinned Keyring, No `gpgv` Dependency):** Downloads both the `.tar.xz` bundle and its detached `.asc` signature, then verifies them inside an isolated temporary `GNUPGHOME` (`0700`) using:
   ```bash
   gpg --homedir "$gpg_home" --batch --no-default-keyring \
       --keyring /usr/share/keyrings/tor-browser-developers.gpg \
       --verify "$sig_file" "$tar_file"
   ```
   *(Uses `gpg` rather than `gpgv` because Debian 13's `apt` transitioned to `sqv` and no longer installs `gpgv` by default.)* If verification fails for any reason, extraction aborts immediately.
3. **Foreground-Attached Execution Inside `agora-ns`:** Tor Browser launches strictly inside the `agora-ns` network namespace while keeping the rest of the desktop completely offline.
4. **Automatic `ghost-me` Post-Session Scrubbing:** Because the wrapper stays foreground-attached to the Tor Browser lifecycle, closing the window automatically triggers profile sanitization (wiping browsing state, caches, and session artifacts) and logs the scrub confirmation to `journalctl -t agora-tor`.

---

<img width="100%" alt="Screenshot_20270102_190011" src="https://github.com/user-attachments/assets/ad46092e-1a70-4d17-a0e2-8cf2034fe1db" />

# Technical White Paper: `Agora-Store`, `bubblewrap` Sandboxing & Nested `Xephyr` (Full 150-App Catalog)

**Agora-Store** is a standalone PyQt6 software and service manager (PureOS Store style, pinned to the Cinnamon panel and menu) offering **150 curated Debian Trixie desktop applications + 11 Published Services (161 total entries)** without Snap, Flatpak, or PackageKit bloat—while enforcing strict **`bubblewrap` (`bwrap`)** sandboxing, network isolation, and (in **`v0.05` Track 1**) optional **nested `Xephyr` (`--nested-x11`)** and **Wayland display guards** on every launch.

## 1. Four-Component Audit-Friendly Architecture
1. **Root-Owned Declarative Catalog (`/opt/agora/store/catalog.json`, `0644 root:root`):** The sole source of truth for allowlisted APT packages, executable paths, `.desktop` filenames, systemd service units, and sandbox permissions (`net_mode`, `gui`, `audio`, `gpu`, optional `nested_x11` / `xwayland`). Both `agora-launch` and `agora-store-ctl` `lstat()` the catalog and refuse to run if it is not a regular file owned by `root` or is group/world-writable. Verified in `v0.05` via `scripts/audit_catalog.py`.
2. **Narrow Privileged Helper (`/usr/local/sbin/agora-store-ctl` + `org.agora.store.policy`):**
   - Invoked via `pkexec` (`auth_admin_keep`) for mutating operations (`refresh`, `install`, `remove`, `update`, `sync-desktop`); `status [--json]` runs unprivileged.
   - **Zero untrusted package arguments:** Package names and systemd units are read exclusively from root-owned `catalog.json` (validated against strict regexes) and executed via `agora-connect /usr/bin/env DEBIAN_FRONTEND=noninteractive apt-get -o Dpkg::Use-Pty=0 ...` inside `agora-ns`.
   - **Scoped Updates:** `update [app-id]` runs `apt-get install -y --only-upgrade` strictly against currently installed allowlisted catalog packages.
   - **Mandatory Sandboxed Menu Overrides:** Copies each installed app's upstream `.desktop` file from `/usr/share/applications/` to `/usr/local/share/applications/` (which takes XDG precedence), rewrites `Exec=` and `TryExec=` to `/usr/local/bin/agora-launch <app-id>`, forces **`DBusActivatable=false`** (preventing Cinnamon/GTK from bypassing the sandbox via D-Bus activation), and tags it with `X-Agora-Store-Managed=true`.
   - **Published Service Integration:** Enabling a `published-service` entry starts/enables its allowlisted systemd unit and registers the slug in `agora_services` as the invoking desktop user (`PKEXEC_UID`/`SUDO_USER`) via `runuser`, preserving `services.json` ownership.
3. **Zero-Shell `bubblewrap` Launcher (`/usr/local/bin/agora-launch`, hardened in `v0.05` Track 1):**
   - Runs under `#!/usr/bin/python3 -I`, validates `/usr/bin/bwrap`, `/usr/bin/Xephyr`, and `/usr/local/bin/agora-connect` as root-owned non-writable executables, builds explicit Python `argv` arrays (zero shell interpolation), and calls `os.execv`. Supports `--dry-run` for instant auditing.
   - Isolates PID, UTS, cgroup, `/tmp`, `/run` (`/run/user/<uid>` created `0700` via `--perms 0700`), and per-app `$HOME` (`~/.agora-sandboxes/<app-id>`). Clears the environment (`--clearenv`), blanks `DBUS_SESSION_BUS_ADDRESS` (no host session D-Bus bind), and passes read-only host dark-theme configs (`gtk-3.0`, `gtk-4.0`, `qt5ct`, `qt6ct`).
   - **Nested `Xephyr` (`--nested-x11` or catalog `"nested_x11": true`):** Launches `/usr/bin/Xephyr` on an unused display `:100`–`:199` with `-nolisten tcp`, `-noreset`, `-br`, `-extension MIT-SHM`, `PR_SET_PDEATHSIG`, an ephemeral `0600` `FamilyWild` `MIT-MAGIC-COOKIE-1` file under `/run/user/<uid>/agora-xephyr-*`, and `--unshare-ipc`—isolating the sandboxed GUI app from host X11 `:0` windows, clipboard, and unfocused keystrokes.
   - **Wayland Guard:** When `WAYLAND_DISPLAY` is set, X11 sockets, `DISPLAY`, and `XAUTHORITY` are omitted unless a catalog entry explicitly sets `"xwayland": true`; malformed `DISPLAY` values fail closed rather than mounting `/tmp/.X11-unix`.
   - Optionally binds `/dev/dri` (`gpu: true`) and PipeWire/PulseAudio sockets (`audio: true`).
4. **Four Explicit Network Modes:**
   - **`none` (default):** Unprivileged `bwrap --unshare-net` — pure offline sandbox with zero network stack.
   - **`agora-ns`:** Invokes `sudo -n /usr/local/bin/agora-connect store-bwrap <bwrap-args...>`, which enters `agora-ns`, immediately drops privileges back to the desktop user via `runuser -u "$TARGET_USER"`, scrubs `SUDO_*` variables, and `exec`s `/usr/bin/bwrap` exclusively.
   - **`svc-bridge`:** Keeps `bwrap --unshare-net` (zero IP stack) and bind-mounts only `/run/agora/svc-bridge.sock` for Agoranet-native apps.
   - **`published-service`:** Headless zero-TCP Unix-socket service bound to `/run/agora-services/` and registered in `agora_services`.

## 2. Standalone PyQt6 UI (`/opt/agora/store/agora_store.py`)
Matches Agora Portal's `#121212` / `#35a854` dark theme with category tabs (`All`, `Installed`, `Security`, `Creative`, `Media`, `Network`, `Dev & Audit`, `Services`), live search, per-card sandbox/network badges, non-blocking `QProcess` APT log streaming, optional sandbox profile wiping on uninstall, built-in `Probe Health` checks for Published Services, a custom dark/green SVG icon (`agora-store.svg`), and Cinnamon panel pinning.

## 3. Complete `Agora-Store` Desktop Catalog (150 Curated Apps)

All **Security**, **Creative**, **Media**, and **Dev & Audit** apps run strictly offline (`net_mode: "none"` via `bwrap --unshare-net`). Only **Network** apps receive caged network access (`net_mode: "agora-ns"`).

- **Security (22 apps — `none` / offline):**
  `baobab` (Disk Usage Analyzer), `bleachbit` (BleachBit), `clamtk` (ClamTk), `gpa` (GNU Privacy Assistant), `gtkhash` (GtkHash), `keepass2` (KeePass 2), `keepassxc` (KeePassXC), `kgpg` (KGpg), `kleopatra` (Kleopatra), `kwalletmanager` (KWalletManager), `metadata-cleaner` (Metadata Cleaner), `nitrokey-app` (Nitrokey App), `otpclient` (OTPClient), `passwordsafe` (Password Safe), `qdirstat` (QDirStat), `qtpass` (QtPass), `qtqr` (QtQR), `seahorse` (Seahorse), `sirikali` (SiriKali), `sweeper` (Sweeper), `xca` (XCA), `zulucrypt-gui` (zuluCrypt)
- **Creative (25 apps — `none` / offline):**
  `ardour` (Ardour), `audacity` (Audacity), `blender` (Blender), `darktable` (darktable), `flameshot` (Flameshot), `fontforge` (FontForge), `gimp` (GIMP), `handbrake` (HandBrake), `hugin` (Hugin), `hydrogen` (Hydrogen), `inkscape` (Inkscape), `kdenlive` (Kdenlive), `krita` (Krita), `libreoffice` (LibreOffice), `lmms` (LMMS), `musescore` (MuseScore), `mypaint` (MyPaint), `obs-studio` (OBS Studio), `openshot-qt` (OpenShot), `pitivi` (Pitivi), `rawtherapee` (RawTherapee), `scribus` (Scribus), `shotcut` (Shotcut), `synfigstudio` (Synfig Studio), `zim` (Zim Desktop Wiki)
- **Media (19 apps — `none` / offline):**
  `audacious` (Audacious), `calibre` (Calibre), `celluloid` (Celluloid), `clementine` (Clementine), `easytag` (EasyTAG), `eog` (Eye of GNOME), `evince` (Evince), `foliate` (Foliate), `gthumb` (gThumb), `kid3-qt` (Kid3), `mpv` (mpv), `nomacs` (nomacs), `okular` (Okular), `quodlibet` (Quod Libet), `rhythmbox` (Rhythmbox), `smplayer` (SMPlayer), `soundconverter` (SoundConverter), `strawberry` (Strawberry), `vlc` (VLC Media Player)
- **Network (38 apps — `agora-ns` / caged):**
  `akregator` (Akregator), `amule` (aMule), `claws-mail` (Claws Mail), `deluge-gtk` (Deluge), `dino-im` (Dino), `epiphany-browser` (GNOME Web), `evolution` (Evolution), `falkon` (Falkon), `filezilla` (FileZilla), `gajim` (Gajim), `geary` (Geary), `gftp` (gFTP), `hexchat` (HexChat), `jami` (Jami), `kmail` (KMail), `konversation` (Konversation), `krdc` (KRDC), `ktorrent` (KTorrent), `liferea` (Liferea), `linphone-desktop` (Linphone), `mtr` (MTR GTK), `mumble` (Mumble), `nicotine` (Nicotine+), `onionshare` (OnionShare), `pidgin` (Pidgin), `psi-plus` (Psi+), `putty` (PuTTY), `qbittorrent` (qBittorrent), `quassel-client` (Quassel IRC), `remmina` (Remmina), `rssguard` (RSS Guard), `smuxi-frontend-gnome` (Smuxi), `sylpheed` (Sylpheed), `thunderbird` (Thunderbird), `tigervnc-viewer` (TigerVNC Viewer), `transmission-gtk` (Transmission), `trojita` (Trojita), `uget` (uGet)
- **Dev & Audit (46 apps — `none` / offline):**
  `bless` (Bless), `bluefish` (Bluefish), `cherrytree` (CherryTree), `codeblocks` (Code::Blocks), `d-feet` (D-Feet), `ddd` (GNU DDD), `devhelp` (Devhelp), `dia` (Dia), `diffuse` (Diffuse), `emacs-gtk` (GNU Emacs), `eric` (Eric Python IDE), `featherpad` (FeatherPad), `geany` (Geany), `ghex` (GHex), `ghostwriter` (ghostwriter), `git-cola` (Git Cola), `git-gui` (Git GUI), `gitg` (gitg), `gitk` (gitk), `glade` (Glade), `kate` (Kate), `kcachegrind` (KCachegrind), `kdbg` (KDbg), `kdevelop` (KDevelop), `kdiff3` (KDiff3), `kompare` (Kompare), `kwrite` (KWrite), `meld` (Meld), `mousepad` (Mousepad), `okteta` (Okteta), `pluma` (Pluma), `qgit` (QGit), `qtcreator` (Qt Creator), `scite` (SciTE), `spyder` (Spyder), `sqlitebrowser` (DB Browser for SQLite), `thonny` (Thonny), `tkdiff` (TkDiff), `umbrello` (Umbrello), `vim-gtk3` (GVim), `wireshark` (Wireshark Offline), `wxhexeditor` (wxHexEditor), `xdot` (xdot), `xxdiff` (xxdiff), `zeal` (Zeal)
- **Services (11 zero-TCP Published Services — `published-service`):**
  `demo-service`, `agora-paste`, `agora-drop`, `agora-board`, `agora-card`, `agora-blog`, `agora-gallery`, `agora-wiki`, `agora-poll`, `agora-git`, `agora-bookmarks`

---

<img width="100%" alt="Screenshot_20270102_185936" src="https://github.com/user-attachments/assets/bc1ce556-4a3b-4ac1-b7a7-0a60c83e044d" />

# Technical White Paper: Tor v3 `.onion` Service Mirroring (`agora-onion`)

Any air-gapped web application bound to `/run/agora-services/` (including all 11 built-in Published Services) can be mirrored onto the Tor network as a **Tor v3 Onion Service** with a single toggle—without touching the web app or exposing a single TCP port on the host.

1. **Zero-TCP Host Posture & Reduced Privilege (`v0.05`):** Stock `nginx.service` and `tor.service` default units remain masked/disabled on the host so clearnet listeners never start automatically. Tor v3 mirroring runs exclusively through **`agora-onion.service`** inside `agora-ns`, forwarding `HiddenServicePort 80 unix:/run/agora-services/<slug>/<slug>.sock` (or `<slug>.sock` for third-party apps) directly to the offline host app. In **`v0.05`**, `agora-onion.service` drops `/run/agora-services` from `ReadWritePaths`.
2. **Narrow Sudoers Boundary (`agora-onion.sudoers`):** Desktop users and Agora Portal invoke `/usr/local/sbin/agora-onion` strictly through an allowlisted NOPASSWD sudoers policy permitting only `sync`, `sync --json`, `status`, `status --json`, and `purge *`.
3. **Dual-Transport Publishing:** Each service in `/var/lib/agora/services/services.json` carries independent `quic_enabled` and `onion_enabled` flags. You can expose a service over Agoranet QUIC only, Tor v3 `.onion` only, or both simultaneously from the exact same Unix socket.
4. **End-to-End Verification:** The full Published Services and `.onion` mirroring stack is validated by `scripts/test_published_services.py` (**28/28 passing**), covering `quic_disabled` gating on both remote and `self` tickets, stream handler teardown, socket validation, and `.onion` state management.

---

<img width="100%" alt="Screenshot_20270102_190033" src="https://github.com/user-attachments/assets/1a5e88ca-a40e-4c5c-99d5-9f316ce835f9" />

# Technical White Paper: Offline-First Local AI Assistant, Voice Pipeline, Docs RAG & Local SearXNG

Agora OS includes a sovereign, local-first AI assistant and voice pipeline designed around the same compartmentalization rules as the rest of the operating system: **CPU-only by default** (no PyTorch or CUDA bloat baked into the `.ova`), **zero open TCP ports**, **offline-by-default inference**, **live SQLite FTS5 RAG** over local Agora documentation, **natural streaming speech** (Whisper STT + Piper/Kokoro-82M TTS), and an **opt-in, single-shot local SearXNG web search bridge** running inside `agora-ns` over a Unix domain socket.

## 1. Architectural Data Flow

```text
  [ Host Namespace (inet agora_root_cage: lo-only, ZERO clearnet egress) ]
  ┌─────────────────────────────────────────────────────────────────────────┐
  │  Agora AI Assistant Tray UI  (/opt/agora/assistant/agora_tray.py)       │
  │  - Bottom-right Qt.WindowType.Tool popup + single-instance Unix socket  │
  │  - Autostarts minimized (--minimized, delay 5s); menu: --tray-or-toggle │
  │  - Copyable code blocks | Sentence-streaming TTS (Mute/Stop interrupt)  │
  │  - Toggles: [Docs ON] [Auto-Send Mic ON] [Speak] [Web OFF -> Amber]     │
  │                                                                         │
  │   ├─► Audio I/O (PipeWire 1.4.2 + WirePlumber user session)             │
  │   │     • STT: pw-record (fallback: arecord) -> whisper-cli             │
  │   │            (/var/lib/agora/llm/whisper/ggml-*.en.bin)               │
  │   │     • TTS: Piper (en_US-lessac-medium / en_US-ryan-medium / BYO)    │
  │   │            or optional Kokoro-82M (kokoro_worker.py, 60s idle drop) │
  │   │            -> pw-play (fallback: aplay)                             │
  │   │                                                                     │
  │   ├─► Local Docs RAG (/opt/agora/assistant/agora_docs_rag.py, Schema v2)│
  │   │     • Indexes /opt/agora/docs/ (README, CONTRIBUTING, THREAT_MODEL, │
  │   │       ASSISTANT_GUIDE + any .md/.txt <= 2 MiB)                      │
  │   │     • Stores ~/.cache/agora-assistant/docs.db (atomic auto-reindex) │
  │   │                                                                     │
  │   ├─► /run/agora-llm/llm.sock  (AF_UNIX ONLY, zero TCP)                 │
  │   │     ▼                                                               │
  │   │   agora-llm.service  (user agora-llm:agora, PrivateNetwork=yes)     │
  │   │   - Launcher: /usr/local/libexec/agora-llm-run                      │
  │   │   - Backends: llama-server-cpu | optional vulkan / cuda             │
  │   │   - Weights:  /var/lib/agora/llm/models/*.gguf (scrubbed on wipe)   │
  │   │   - Blocks node keys, mail, sites, VPN, Wi-Fi & .onion keys         │
  │   │                                                                     │
  │   └─► /run/agora-searxng/searxng.sock  (ONLY when Web toggled ON)       │
  └───────────────────────────────────────▲─────────────────────────────────┘
                                          │  Local Unix Socket (HTTP/1.1 JSON)
  [ agora-ns Network Namespace ]          │  (zero sudoers, zero TCP ports)
  ┌───────────────────────────────────────▼─────────────────────────────────┐
  │  agora-searxng.service  (user agora-searxng:agora, gunicorn 1w / 4t)    │
  │  - NetworkNamespacePath=/run/netns/agora-ns + isolated resolv.conf      │
  │  - /etc/searxng/settings.yml (0600, limiter: false, formats: html,json) │
  │  - Outbound via agora-ns / active agora-vpn WireGuard tunnel            │
  │  - InaccessiblePaths: blocks ALL /var/lib/agora/* & /run/agora* sockets │
  └─────────────────────────────────────────────────────────────────────────┘
```

## 2. Offline Inference Backend, RAM Tiers & Optional GPU Offload

`agora-llm.service` is enabled on boot but gated by `ConditionPathExists=/var/lib/agora/llm/config.json`, so clean wiped `.ova` images skip starting the inference server until a user fetches or imports a model. All privileged mutations pass through **`/usr/local/sbin/agora-llm-ctl`** (`#!/usr/bin/python3 -I`, Polkit action `org.agora.llm` / `auth_admin_keep`, referencing full `/usr/local/bin/agora-connect` paths because `pkexec` strips `/usr/local/bin` from `PATH`).

### Model Catalog & RAM-Tier Auto-Selection

| System RAM Tier | Recommended LLM (`Q4_K_M.gguf`) | Context (`-c`) | Whisper STT (`ggml-*.en.bin`) | Default TTS |
| :--- | :--- | :--- | :--- | :--- |
| `< 5.6 GiB` | Gemma 4 E2B-it (`gemma-4-E2B-it-Q4_K_M.gguf`, ~3.43 GB) | `2048` | `tiny.en` (75 MiB) | Piper |
| `5.6 – 10 GiB` | Gemma 4 E2B-it (`gemma-4-E2B-it-Q4_K_M.gguf`, ~3.43 GB) | `4096` | `base.en` (142 MiB) | Piper |
| `10 – 18 GiB` | Gemma 4 E4B-it (`gemma-4-E4B-it-Q4_K_M.gguf`, ~4.98 GB / ~4.7 GiB)* | `8192` | `small.en` (466 MiB) | Piper (optional Kokoro) |
| `>= 18 GiB` | Gemma 4 E4B-it default (optional `gemma-4-12b-it-Q4_K_M.gguf`, ~7.12 GB) | `8192` | `small.en` (466 MiB) | Piper (optional Kokoro) |

*\*`gemma-4-E4B-it-Q4_K_M.gguf` carries a pinned digest in `agora-llm-ctl` (`85a896a047553e842f25297ee5b031d64ff30147d9c4af17b1e4b394cd1fab87`).*

- **Thinking Mode:** Defaults to **off** (`--reasoning off`) for snappy CPU inference; toggleable in **Models & GPU**.
- **BYO Models & Voices:** Users can import any local `.gguf` model (`import-llm`) or custom Piper `.onnx` + `.onnx.json` voice (`import-voice`). Switching TTS engine or voice never restarts `agora-llm.service`.
- **Optional Bare-Metal GPU Offload (`/usr/local/sbin/agora-llm-setup-gpu <vulkan|cuda>`):** Explicitly exports a full `PATH`, compiles a separate `llama-server-vulkan` or `llama-server-cuda` binary alongside CPU `llama-server`, and writes `/etc/systemd/system/agora-llm.service.d/gpu.conf` for `render`/`video` device-group access.

## 3. Voice Pipeline, Full-Docs FTS5 RAG & Local Single-User SearXNG

- **Whisper STT (`whisper-cli`):** Uses PipeWire (`pw-record`, fallback `arecord`), strips silence/noise artifacts (`[BLANK_AUDIO]`, `[SILENCE]`, `[INAUDIBLE]`, `[NOISE]`, `[MUSIC]`), and supports **Auto-Send** on stop.
- **Piper & Optional Kokoro-82M TTS:** Piper (`en_US-lessac-medium`, `en_US-ryan-medium`) plays via `pw-play` (fallback `aplay`). Optional Kokoro-82M (`kokoro_worker.py` in CPU-only `/opt/agora/llm/kokoro-venv`) adds Female `af_heart` & Male `am_michael`, auto-unloading after 60s idle. Sentence-streaming speech skips fenced code blocks and supports instant Mute/Stop interruption.
- **Schema v2 FTS5 Docs RAG (`assistant/agora_docs_rag.py`):** Fence-aware Markdown chunking with `H1 > H2 > H3` breadcrumbs, `bm25(docs_fts, 1.0, 2.0, 1.0)` weighting, atomic reindexing of `/opt/agora/docs/` (`.md`/`.txt` `<= 2 MiB`) into `~/.cache/agora-assistant/docs.db`, hyphen-safe phrase tokenization, and a `3200`-char context cap.
- **Local Single-User SearXNG (`agora-searxng.service` + `agora_web_search.py`):** Runs `gunicorn` (`1w / 4t`) inside `agora-ns` bound strictly to `/run/agora-searxng/searxng.sock` (zero TCP ports, zero Redis/Valkey, zero query-time `sudo`). Single-shot amber **`Web`** toggle defaults OFF and auto-resets OFF after Send; `agora_web_search.py` caps JSON at `1 MiB`, validates `http://`/`https://` schemes, wraps snippets in `<web_results>...</web_results>`, and renders copyable Sources cards (`setOpenExternalLinks(False)`).
- **Tray UX (`assistant/agora_tray.py`):** `Qt.WindowType.Tool` popup with single-instance Unix socket, autostart `--minimized`, and Muffin `showEvent()` re-anchoring.

---

# Technical White Paper: Isolated Native Wine Runner, Nested `Xephyr` & JSON Recipes (`agora-wine`)

Agora OS ships an **offline-only `bubblewrap` (`bwrap`) Wine runner** for legacy Windows `.exe`/`.msi` binaries with **on-demand Polkit installation** (zero Wine bloat baked into the base `.ova`), **disposable RAM-capped `tmpfs` or `--scratch-disk`**, **named persistent prefixes**, **optional nested `Xephyr` (`--nested-x11`, `v0.05` Track 1)**, **curated JSON compatibility recipes (`wine-recipes.json`, `v0.05` Track 5)**, and a **wide two-column `1120×620` dark PyQt6 GUI**.

## 1. Three-Tier On-Demand Runtime Management (`agora-wine-ctl` + `org.agora.wine.policy`)

| Subcommand | Packages / Architecture | Behavior |
| :--- | :--- | :--- |
| `status` | *(unprivileged JSON)* | Reports installed status & versions of `wine`, `wine64`, `wine32:i386`, `libwine`, `libwine:i386`, and foreign architectures via `/usr/bin/dpkg-query`. |
| `install-64` | `wine`, `wine64`, `libwine` (`amd64` only, `--no-install-recommends`) | Leanest option with no `i386` multiarch. Refuses if `wine32:i386` is already present. |
| `install-32-only` | Adds `i386` multiarch + `wine`, `wine32:i386`, `libwine:i386` | 32-bit-only runtime (`agora-wine` auto-selects `win32`). Refuses if `wine64` is already present. |
| `install-both` | `wine`, `wine64`, `wine32:i386` (adds `i386` multiarch) | Full 64-bit + 32-bit compatibility (`install-32` retained as deprecated alias). |
| `remove` | Purges `wine`, `wine64`, `wine32:i386`, `libwine`, `libwine:i386` | Removes installed Wine packages cleanly. |

## 2. Sandbox Isolation, Nested `Xephyr` & JSON Recipes (`v0.05`)

- **Strict Offline Containment:** `agora-wine` refuses `uid/euid 0`, hard-codes `--unshare-net --unshare-pid --unshare-uts --unshare-cgroup-try --die-with-parent --new-session --clearenv`, blanks `DBUS_SESSION_BUS_ADDRESS`, and leaves `/home/agora`, `~/Agora`, `secret.key`, `/run/agora*.sock`, `/run/agora-services/`, and `/run/agora-llm/` unmounted.
- **Zero `Z:` Host Root Exposure:** `agora-wine-entry` (`#!/usr/bin/python3 -I`) strips `dosdevices/z:` on **every run**, stages the target `.exe`/`.msi` (or parent dir with `--dir-ro`) at `D:\` (`/in`) and optional `--share-out` at `E:\` (`/out`), enforces `WINEDLLOVERRIDES="mscoree,mshtml,winemenubuilder.exe="`, and flushes `wineserver -w` (fallback `-k`) on `SIGINT`/`SIGTERM`.
- **Disposable vs. Persistent Mode:** Disposable mode backs `/home/wine` with a RAM-capped `--size` `tmpfs` (`min(2 GiB, max(512 MiB, ~40% MemAvailable))`, `--tmpfs-size 256..8192` MiB) or `--scratch-disk` deleted on exit. Persistent prefixes (`~/.agora-wine-prefixes/<name>`) enforce `^[a-z0-9][a-z0-9_-]{0,31}$`, symlink/ownership/mode checks, `.agora-wine-arch` locking, and `fcntl.flock` locks.
- **Nested `Xephyr` (`--nested-x11`, Track 1):** Launches `/usr/bin/Xephyr` (`:100`–`:199`, `-nolisten tcp`, `-noreset`, `-br`, `-extension MIT-SHM`, `PR_SET_PDEATHSIG`, ephemeral `0600` `FamilyWild` `MIT-MAGIC-COOKIE-1`, `--unshare-ipc`), selectable directly via the dynamic display selector in `agora-wine-gui` (`Shared :0`, `Nested Xephyr`, or `Headless --no-x11`).
- **Curated JSON Compatibility Recipes (`/opt/agora/sandbox/wine-recipes.json`, Track 5):** Root-owned (`0644`, `<= 256 KiB`) allowlist of **8 text-only presets** (`--recipe <id>`, `--list-recipes [--json]`, and dropdown selector in `agora-wine-gui`). Strict schema, duplicate-key, and symlink validation; allowlisted `env` keys (`WINEDLLOVERRIDES`, `PULSE_LATENCY_MSEC`, `WINE_LARGE_ADDRESS_AWARE`, `WINEDEBUG`, `LIBGL_ALWAYS_SOFTWARE`, `MESA_GL_VERSION_OVERRIDE`) cannot override or remove `mscoree`, `mshtml`, or `winemenubuilder(.exe)`.

---

<img width="100%" alt="Screenshot_20270102_190043" src="https://github.com/user-attachments/assets/3e7e0be5-0342-4e93-803b-e180965212d0" />

# Technical White Paper: `v0.05` Sovereign Tooling — Self-Audit, Atom/RSS Feeds, `.agorapkg` Bundles & Opt-In Discovery

## 1. One-Command Security Self-Audit (`agora-audit` & `portal/audit_dialog.py`, Track 3)
- **Read-Only CLI (`/usr/local/bin/agora-audit`):** Zero-write security self-check supporting `--json`, `--no-color`, and `--strict`. Verifies `inet agora_root_cage` and `inet agora_filter` firewall rules, root sysctls (`ip_forward=0`, `accept_ra=0`, `autoconf=0`), zero stray TCP listeners, `catalog.json` ownership/permissions, `agora-daemon` exposure score & `secret.key` (`0600`), Track 2 `agora-svc-*` isolation & `2750` subdirectories, Wine `dosdevices/z:` hygiene across persistent prefixes, and `iroh 2.0.0` version.
- **Portal Integration:** Accessible via **Node → Security Audit...** (`portal/audit_dialog.py`), backed by `org.agora.audit.policy` with `PKEXEC_UID` desktop lookup so privileged checks run cleanly without exposing write capabilities.

## 2. Portal Atom/RSS Feed Subscriptions (`portal/agora_feeds.py` & `portal/feeds_tab.py`, Track 6)
- **Native `Feeds` Tab:** Sits directly beside **P2P Mail** with a `#3b82f6` unread badge. Polls subscribed peer feeds (such as `agora-blog`'s `/feed.xml`) strictly over `/run/agora/svc-bridge.sock` (`agora/svc/1`)—never over the clearnet.
- **Hardened XML & Privacy Controls:** Enforces a `512 KiB` response cap, rejects `3xx` redirects, parses Atom/RSS using hardened stdlib `xml.parsers.expat` (DTDs and external entities rejected; no `ElementDeclHandler` for **CVE-2026-4224** mitigation; max depth `24`, max elements `4000`, UTF-8/ASCII only), strips all HTML to plain text, blocks `agora://ui/` links, caches state in `~/.local/share/agora/feeds.db` (`0600`), and strictly honors `all`/`comms` blocklists as well as `Offline` and `Private Client` modes.

## 3. Signed Offline Sneakernet Bundles (`.agorapkg`, Track 7)
- **Deterministic Format (`agorapkg-v1`):** `/usr/local/bin/agora-bundle {export|verify|import}` and **Node → Offline Bundles (.agorapkg)...** (`portal/bundle_dialog.py`) package node cards, sites, or files into deterministic gzip-tar archives with `manifest.json` first and raw 64-byte `manifest.sig` second.
- **Domain-Separated Ed25519 Signing & Defense-in-Depth:** `agora-daemon`'s `bundle_sign` RPC signs only canonical manifests prefixed with `AGORA-BUNDLE-v1\x00` matching the local `endpoint_id`. Verification and import enforce `32 MiB` compressed / `64 MiB` uncompressed / `500`-file caps, regular-file-only tar members (no symlinks/hardlinks/devices), exact manifest↔tar member equality, binary magic-byte validation, `.svg`/`.svgz` and disguised SVG rejection, zero `+x` permission bits, blocklist checks, and zero auto-execution. Verified sneakernet cards are stored in `~/.local/share/agora/imported-cards/` (`0750`).

## 4. Opt-In Decentralized `agora-card` Discovery (`daemon/agora_discovery.py` & `portal/discovery_dialog.py`, Track 8)
- **Strictly Opt-In & `Private Client` Locked:** Disabled by default (`config.json` in `/var/lib/agora/discovery/`, `0660`) and hard-locked OFF whenever the node is in `Private Client` mode. Managed via **Node → Node Discovery...**.
- **Cryptographic Announcements & Transports:** Nodes publish `agora-disc-v1` announcements signed with domain-separated Ed25519 (`AGORA-DISC-v1\x00`) bound to `ticket -> endpoint_id`—explicitly excluding `.onion` addresses—with TTL, clock-skew, replay, sliding-window rate-limit, and blocklist checks. Supports `agora/1` PEX gossip and optional LAN multicast (`239.255.77.88:44788`) without central servers, plus optional BEP-5 Mainline DHT (OFF by default with explicit IP-disclosure warning).

---

# Core Subsystems

### 1. The P2P Daemon (`daemon/agora_daemon.py` & `daemon/agora_services.py`)
- **Dual-ALPN Post-Quantum Transport:** `iroh` **2.0.0** (Rust `1.7.0`, hybrid `X25519MLKEM768` + `noq`) over QUIC with persistent Ed25519 `SecretKey` (self-healing atomic `load_or_create_key()`) and shareable `EndpointTicket`, serving both **`agora/1`** (JSON RPCs, files, search, mail, chat, `[SITE]` engine, `bundle_sign`, PEX discovery, service discovery) and **`agora/svc/1`** (raw bidirectional byte-spliced web service streams with `SO_PEERCRED` verification).
- **Pooled Multiplexed QUIC (`PeerConnectionPool` & `ServiceConnectionPool`):** Reuses authenticated QUIC connections per peer with per-peer dial locking, a `120s` idle TTL, and automatic stale-drop retry. Inbound `agora/1` accepts up to 32 concurrent `accept_bi()` streams per session (512 KB cap), while `agora/svc/1` accepts up to 64 concurrent raw streams per session.
- **Byte-Range Streaming & Access Control:** Exposes `stat`, `get_range`, `peer_stat`, and `peer_get_range` (1 MB chunk cap) with strict `Path.is_relative_to()` sandboxing. Enforces independent **Node Sharing** (`node_online`) and **Chat / Comms** (`chat_online` / DND) toggles plus per-node `all` and `comms` blocklists across both ALPNs.
- **Dual Unix Socket Bridges:** Exposes `/run/agora/daemon.sock` (JSON control & data IPC) and `/run/agora/svc-bridge.sock` (raw stream proxy bridge into `ServiceConnectionPool` or local `/run/agora-services/`), both locked to `agora-net:agora 0660`.

### 2. Federated Discovery, Petnames & Blocklist (`indexer/agora_index.py`)
- **SQLite FTS5 Search:** Indexes `~/Agora` on startup (skipping `.agora-meta.json` and `.agora-site.json`), crawls remote peers on demand, supports filtering by all nodes, local-only, or single peer, and provides live QUIC `peer_search`.
- **Petname Contacts & Blocklist:** Maps local aliases (`nodeb`, `orders@nodeb`, `handle@shortid`) to cryptographic `endpoint_id`s and tickets. Enforces `all` (full block + index purge) or `comms` (mail, chat, feeds, discovery, bundles, site writes/visibility, and `agora/svc/1` service access).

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
- **Forum & Webstore Primitives:** `parent_collection` / `parent_field` wiring auto-computes reply counts and enforces thread locking; `owner_or_author` scoping keeps customer orders private; `stock_collection` atomically decrements inventory inside `BEGIN IMMEDIATE`; and `notify_mailbox: "orders"` drops verified orders straight into `orders@`.
- **Runtime Policy Overrides (`site_policy`):** Hosts can toggle `open` vs. `pre_moderated`, `read`/`write` access modes, `rate_limit_sec`, `hide_blocked`, and `flag_mailbox` live inside SQLite without editing `.agora-site.json`.

### 6. Bare-Metal Caged Wi-Fi (`sandbox/agora-wifi.py` & `portal/wifi_dialog.py`)
- **Privileged Isolated Helper (`/usr/local/sbin/agora-wifi`):** Runs under `#!/usr/bin/python3 -I` with `shell=False` and a narrow `%agora` NOPASSWD sudoers rule (`/etc/sudoers.d/agora-wifi`).
- **Zero Passphrase Leaks:** PSKs travel strictly via `stdin`; WPA2 passphrases derive PBKDF2-HMAC-SHA1 hex in-memory; SSIDs are hex-encoded in `wpa_supplicant` configs. Saved networks live in `/var/lib/agora/wifi/networks.json` (`0600 root:root`).
- **MAC Randomization & Isolated DNS:** Random unicast locally-administered MAC (`02:xx:xx:xx:xx:xx`) by default, `/etc/netns/agora-ns/resolv.conf` updated in-place, and `dhcpcd -4 -m 300` so wired Ethernet remains preferred.

### 7. Built-In BYO WireGuard VPN (`agora-vpn` & `portal/vpn_dialog.py`)
- **Hardened Helper (`/usr/local/sbin/agora-vpn`):** Stores imported `.conf` profiles under `/var/lib/agora/vpn/` (`0700 root:root`), strictly inside `agora-ns` (never a developer-run VPN).
- **Kernel-Level Kill Switch & DNS Leak Guard:** Enforces WireGuard tunnel routing inside `agora-ns`, sets `/run/agora/vpn-active`, and coordinates with `/etc/dhcpcd.exit-hook` + `/run/agora/dhcp-resolv.conf` so routine DHCP renewals cannot overwrite VPN DNS.

### 8. Portal GUI for Service Publisher (`portal/services_dialog.py`)
Live service monitoring, `/run/agora-services/` liveness badges, QUIC / Tor v3 `.onion` transport toggles, one-click URL copying, and live HTTP health probing straight through `/run/agora/svc-bridge.sock`.

### 9. Encrypted Identity Backup & Restore (`agora-backup` & `portal/backup_dialog.py`)
Polkit-gated (`org.agora.backup.policy`, `auth_admin`) encrypted backup, inspection, and restoration of your Ed25519 node identity and state via `/usr/local/sbin/agora-backup` and Portal's `BackupDialog`.

### 10. Modular Agora Portal (`viewer/agora_portal.py` & `viewer/portal/`)
A dark-mode 3-pane PyQt6 + QtWebEngine desktop hub running completely offline on the host (autostarting minimized to the system tray on boot):

| Module | Responsibilities |
| :--- | :--- |
| `config.py` | Dark/green brutalist QSS theme, `#dangerButton` styles, `MAILBOX_PRESETS`, `PDF_EXTS`, menu & template card styling. |
| `ipc.py` | Non-blocking Unix socket bridge (`/run/agora/daemon.sock`) with async workers for chunked downloads & metadata checks. |
| `media_bridge.py` | Ephemeral `127.0.0.1` HTTP 206 media + **`[SITE]` server**. Mints per-site capability tokens locked strictly to `(site_root, ticket_or_local)`, enforces CSP (`connect-src 'self'`), blocks hidden dotfiles, and injects the scoped `window.agora` API. |
| `service_proxy.py` | Background `asyncio` `ServiceProxyManager` spawning isolated `127.0.0.1:<ephemeral_port>` TCP-to-`/run/agora/svc-bridge.sock` forwarders per active `(ticket, slug)` web service, with full HTTP/1.1 + WebSocket byte splicing and dark-mode `502` fallback pages. |
| `services_dialog.py` | Live Service Publisher GUI for monitoring sockets, toggling QUIC / Tor v3 `.onion` mirroring, copying URLs, and probing HTTP health. |
| `audit_dialog.py` | **Node → Security Audit...** GUI running read-only `agora-audit --json` via `org.agora.audit.policy`. |
| `agora_feeds.py` & `feeds_tab.py` | **Feeds** tab beside P2P Mail: Unix-socket Atom/RSS poller, hardened Expat XML parser, plain-text renderer, and `#3b82f6` unread badge. |
| `bundle_dialog.py` | **Node → Offline Bundles (.agorapkg)...** GUI for exporting, verifying, and importing signed sneakernet bundles. |
| `discovery_dialog.py` | **Node → Node Discovery...** GUI for opt-in `agora-card` discovery (PEX, LAN multicast, optional DHT; locked OFF in `Private Client`). |
| `backup_dialog.py` | Polkit-authenticated encrypted node identity export, inspection, and restore dialog. |
| `browser_tab.py` | Omnibox (`agora://visit`, `local`, `service`, `services`, `crawl`, `mail`, `chat`, `contact`), petname display, Published Services directory renderer, clickable directory fallback, `[SITE]` auto-detection, loopback-only HTTP navigation guard, peer profile banner, scoped/live QUIC search, and `.agora-meta.json` view-only controls. |
| `mail_tab.py` | Sortable Inbox/Outbox, editable `Box:` mailbox dropdown (`orders`, `moderation`, etc.), **Delete** with confirmation, 60s auto-refresh, and `#3b82f6` unread badge. |
| `chat_tab.py` | Hosted/Joined room sidebars, **Host Room** & **Join / Discover** dialogs, HTML-escaped transcript, member actions (**Mail / Save Contact / Block / Kick**), and unread badge. |
| `contacts_tab.py` | Petname Contacts editor, discovered peers list, and `ALL` vs. `COMMS` blocklist controls. |
| `sites_mod_tab.py` | **Portal-level Site Moderation Overview** across all local `[SITE]` folders: amber `#e06c3a` attention badge, XSS-safe plain-text Records Inspector, Flags queue, live DB Policy editor, **Lock Down Site** panic button, Audit Log viewer, and one-click **Block Author** sync. |
| `wifi_dialog.py` & `vpn_dialog.py` | Dark-mode GUI dialogs for caged Wi-Fi and BYO WireGuard `.conf` tunnels inside `agora-ns`. |
| `onboarding.py` | **WelcomeDialog** and **5 Node Templates** (`Universal Client`, `Dedicated Share Host`, `Web Store`, `Community Forum`, `Private Client`) with custom Site Name & auto-slugged folder creation. |
| `main_window.py` | `Node` menu bar, system tray icon with unread/mod badges, F11 fullscreen, left-pane **`Local` | `Peer`** collapsible folder trees, identity/template/presence panel, and cross-tab signal wiring. |

---

<img width="100%" alt="Screenshot_20270102_190001" src="https://github.com/user-attachments/assets/28425681-64d8-475b-9f02-84c8c1149fac" />

# Built-In Moderation & Community Safety

Agora OS enforces **host-sovereign moderation** across every `[SITE]`, chat room, mail drop, feed, bundle, discovery announcement, and published service:

- **Inline Site Controls:** Community Forum and Web Store templates include inline dark drawers for **Policy**, **Flag**, **Block Author** (Hide vs. Purge), **Mod Queue (Pending)**, **Flagged**, **Hidden**, and **Mod Log**.
- **Portal-Level Moderation Overview (`sites_mod_tab.py`):** Centralized tab overseeing *every* local `[SITE]` folder—including hand-written manifests—with live amber attention badges.
- **Emergency Site Lockdown:** One-click **Lock Down Site** flips every collection on a brigaded site to `owner_only` + `pre_moderated` immediately and logs the event to `mod_log`.
- **Cross-Subsystem Blocklist Enforcement:** Blocking a peer in **Contacts & Blocks** (`all` or `comms`) automatically blocks their mail, live chat, feeds, discovery announcements, bundle imports, `[SITE]` writes/visibility, *and* inbound **`agora/svc/1`** published service streams—while `Full Block` purges their indexed files from FTS5.

---

# `.ova` Testing Guide & Verification Suites

The clean, wiped golden **`.ova`** image is published on GitHub Releases as split parts with `SHA256SUMS`.

- **Default VM Credentials:** `agora` / `agora` *(root password is also `agora` for pre-beta VM testing — change both immediately with `passwd` for any real-world use)*
- **Dual-VM Setup:** Reassemble (`cat agora-os-v*.ova.part-* > agora-os.ova && sha256sum -c SHA256SUMS`), import twice (`agora-node-a` and `agora-node-b`), and set **MAC Address Policy → Generate new MAC addresses for all network adapters** on both VMs.

### Automated Verification Suites (`scripts/`)
```bash
sudo agora-audit                                      # Full read-only security self-check
python3 scripts/test_published_services.py            # 28/28 Published Services & .onion suite
sudo python3 scripts/test_track2_isolation.py         # 18/18 per-service isolation & anti-squat suite
python3 scripts/test_track4_iroh.py [--peer <ticket>] # iroh 2.0.0 (Rust 1.7.0 PQ) interop check
sudo python3 scripts/test_track5_recipes.py           # Wine JSON recipes & tamper-rejection suite
python3 scripts/test_track6_feeds.py                  # Atom/RSS XML parser, blocklist, privacy & UI suite
python3 scripts/test_track7_bundles.py                # .agorapkg export/verify/import & 14-attack suite
python3 scripts/test_track8_discovery.py              # Discovery crypto, replay, rate-limit & Private Client suite
python3 scripts/test_v004_dual_node.py --peer <ticket># Unified dual-node golden-image check
```

> **Pre-Beta Notice:** Agora OS `v0.05` is **unaudited software intended for security research, developer prototyping, and community testing**. Do not use the pre-beta test VM with default passwords for high-risk real-world activity.

---

# Development Roadmap

## Phase 1–4: Core Foundation, Network Cage, Service Publisher, `Agora-Store` (150 Apps) & 11 Published Services (`v0.01` → `v0.03.3` — Complete)
- [x] Debian 13 (Trixie) + `trixie-backports` kernel + Cinnamon desktop + 5-layer network cage (`inet agora_root_cage`, `agora-ns`, `agora-connect`, `agora-wifi`, `agora-vpn`, GPG-verified `agora-connect tor`).
- [x] Dual-ALPN P2P daemon (`agora/1` + `agora/svc/1`), FTS5 indexer, Ed25519 Mail, RAM-only Chat, `[SITE]` engine, Portal Moderation, Service Publisher, Tor v3 `.onion` mirroring, Identity Backup, 150-app `Agora-Store`, and 10 custom zero-TCP Published Services.

## Phase 5: Local AI Assistant, Local SearXNG & Isolated Native Wine (`v0.04-prebeta` — Complete)
- [x] Offline-first `agora-llm.service` (Gemma 4 + Whisper + Piper/Kokoro + Schema v2 Docs FTS5 RAG) + local single-user Unix-socket `agora-searxng.service` + Phase 5 Isolated Native Wine Runner (`agora-wine*`).

## Phase 5.5: Pre-ISO Hardening, Post-Quantum Transport & Sovereign Tooling (`v0.05` — Released)
- [x] **Track 1:** Nested `Xephyr` (`--nested-x11`) & `WAYLAND_DISPLAY` guard across `agora-wine` and `agora-launch`.
- [x] **Track 2:** Per-service `agora-svc-*` user isolation off `agora-net`, `2750` anti-squat subdirectories, `SO_PEERCRED` verification, atomic `agora-card` `snapshot.json`, and `agora-onion` write-drop.
- [x] **Track 3:** One-command read-only `agora-audit` CLI & Portal `AuditDialog` (`org.agora.audit.policy`).
- [x] **Track 4:** Post-quantum `iroh 2.0.0` (Rust `1.7.0`, `X25519MLKEM768` + `noq`) transport upgrade.
- [x] **Track 5:** Curated root-owned Wine JSON compatibility recipes (`wine-recipes.json`, 8 presets).
- [x] **Track 6:** Portal Atom/RSS `Feeds` tab with hardened Expat XML parser (CVE-2026-4224 mitigations).
- [x] **Track 7:** Signed offline `.agorapkg` sneakernet bundles (`agora-bundle` + `BundleDialog` + `bundle_sign`).
- [x] **Track 8:** Opt-in decentralized `agora-card` discovery (`agora_discovery.py` + `DiscoveryDialog`, locked OFF in `Private Client`).
- [x] **Track 9:** Automated `catalog.json` verification (`audit_catalog.py`) & unified dual-node golden-image suite.

## Next Milestones (Track 10 & Future)
- [ ] **Community Security & Functionality Audit (`v0.05` Stable Testing Window):** External auditing and real-world feedback across the full hardened stack.
- [ ] **Track 10 — Automated Bare-Metal ISO (`scripts/`):** Reproducible Debian 13 `live-build` hybrid live/install ISO with LUKS full-disk encryption.
- [ ] **Decoupled Seed Network & Mobile Companion (`iroh-ffi`):** Persistent seed nodes, `svc-bridge` native apps, P2P Opus voice chat, and Android companion client.

---

# Documentation & Community

- **[`THREAT_MODEL.md`](THREAT_MODEL.md)** — Detailed `v0.05` security architecture, trust boundaries, cryptographic guarantees, known limitations, and explicit audit targets.
- **[`CONTRIBUTING.md`](CONTRIBUTING.md)** — Dual-VM setup, `agora-connect` developer workflow, complete `v0.05` repository map, verification suites, safe coding conventions, and how to report vulnerabilities or submit patches.
- **[`docs/ASSISTANT_GUIDE.md`](docs/ASSISTANT_GUIDE.md)** — RAG-chunked reference documentation hosted at `/opt/agora/docs/` for the local Gemma 4 assistant.
- **[`/SCREENSHOTS`](SCREENSHOTS/)** — 40 screenshots showcasing Agora OS in action.

# License

Licensed under the GNU General Public License v3.0 (GPLv3). Free as in freedom.
