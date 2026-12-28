# Agora OS

**Your computer. Your data. Your server. Your internet.**

Agora OS is a sovereign, privacy-focused, Debian-based Linux operating system designed around a simple premise: the internet should live on people's desks, not inside corporate data centers. Built on a lean Debian 13 (Trixie) base with a `trixie-backports` hardware-enablement kernel and the Cinnamon desktop, Agora OS pairs **strict multi-layer host-level network isolation** with a native, tracker-free, cryptographically authenticated peer-to-peer ecosystem—and now a **general-purpose, air-gapped Service Publisher** with **Tor v3 `.onion` mirroring**, **11 zero-TCP Published Services**, a **Portal GUI for Published Services**, and a standalone **`bubblewrap`-sandboxed `Agora-Store` featuring 150 curated desktop applications**.

> **Rapid Development & Daily Updates — Check Back Regularly!**
>
> Agora OS is currently in active, rapid pre-beta development with new features, services, and hardening improvements being pushed **daily**. Users, testers, and security auditors are encouraged to **check back regularly** for the latest release so you can test new capabilities, verify fixes, and take the latest sovereign tools for a spin.

> **Latest Release — Agora OS `v0.03.3-prebeta` (Appended Updates)**
>
> **`v0.03.3-prebeta` (Latest — Store Expansion & Sovereign Web Service Stack):**
> 1. **Massive `Agora-Store` Expansion (150 Curated Sandboxed Desktop Apps + 11 Published Services = 161 Total Entries):** Expanded `store/catalog.json` from its 5-item seed to a full **150-app Debian Trixie FOSS catalog** spanning **Security**, **Creative**, **Media**, **Network**, and **Dev & Audit**—every single app pre-configured with `bubblewrap` (`bwrap`) isolation, per-app `$HOME`, `DBusActivatable=false` menu overrides, and strict network separation (`none` for offline creation/auditing/security; `agora-ns` strictly for clearnet/P2P comms and transfers).
> 2. **10 New Custom Zero-TCP Published Services (`/opt/agora/services/`):** Built a complete, stdlib-only, zero-JS sovereign web stack bound exclusively to `/run/agora-services/*.sock` under `PrivateNetwork=yes` and `ProtectSystem=strict`: **`agora-paste`** (RAM-only Pastebin with burn-after-read), **`agora-drop`** (anonymous file dead-drop + public outbox), **`agora-board`** (SQLite bulletin & barter board), **`agora-card`** (live public node card & directory), **`agora-blog`** (flat-file Markdown blog + Atom `/feed.xml`), **`agora-gallery`** (CSS grid image gallery), **`agora-wiki`** (Markdown wiki with `[[WikiLinks]]` & revision history), **`agora-poll`** (anonymous consensus polls with pure-CSS result bars), **`agora-git`** (read-only `cgit`-style repo/commit/diff viewer), and **`agora-bookmarks`** (curated `agora://` / `.onion` / web linkroll).
> 3. **Key-Loader Self-Healing & Golden-Wipe Hardening:** Hardened `load_or_create_key()` in `agora_daemon.py` (atomic temp-file writes + automatic quarantine of 0-byte/corrupt keys), added a systemd `ExecStartPre` key-guard drop-in, and updated `agora-golden-wipe.sh` to cleanly disable and scrub all 11 Published Services before golden-image export.
>
> ---
>
> **Recent Milestone Updates (`v0.03-prebeta` → `v0.03.2-prebeta`):**
> 1. **Air-Gapped Service Publisher (`agora/svc/1`):** Host full Nginx, Node.js, Python, Go, or database-backed web applications completely offline in the host namespace over Unix sockets (`/run/agora-services/<slug>.sock`), tunneled natively over end-to-end encrypted `iroh` QUIC and rendered inside Agora Portal with per-service `127.0.0.1:<port>` origin isolation.
> 2. **Zero-Bloat, GPG-Verified Caged Tor Browser (`agora-connect tor`):** On-demand official Tor Browser download verified against a pinned Tor Browser Developers GPG keyring, foreground-attached inside `agora-ns`, with automatic `ghost-me` profile sanitization on exit.
> 3. **Debian 13 `trixie-backports` Kernel & Live USB Wi-Fi Hotplug:** Upgraded kernel/firmware stack with `udev` + `systemd` radio sweeping so bare-metal laptops and hotplugged USB Wi-Fi adapters drop straight into `agora-ns` without ever leaking packets in the root namespace.
> 4. **Built-In BYO WireGuard VPN Manager (`agora-vpn` & `portal/vpn_dialog.py`):** Bring-your-own WireGuard `.conf` tunneling strictly inside `agora-ns` with kernel-level `nftables` kill-switch enforcement and DHCP DNS-leak protection.
> 5. **Standalone `Agora-Store` (`store/catalog.json` + `agora-launch` + `agora-store-ctl`):** A PureOS-style PyQt6 curated app and service store backed by a root-owned allowlist, `bubblewrap` (`bwrap`) per-app sandboxing (`~/.agora-sandboxes/<id>`), automatic `.desktop` menu overrides (`DBusActivatable=false`), Polkit-gated package management (`org.agora.store.policy`), and four explicit network modes (`none`, `agora-ns`, `svc-bridge`, `published-service`).
> 6. **One-Flag Tor v3 `.onion` Mirroring (`agora-onion` & `agora-onion.service`):** Dual-publish any `/run/agora-services/<slug>.sock` application simultaneously over Agoranet `iroh` QUIC and a Tor v3 Onion Service inside `agora-ns` without opening a single TCP port on the host or touching the web app.
> 7. **Portal GUI for Service Publisher (`portal/services_dialog.py`):** Live service monitoring, QUIC / `.onion` transport toggles, `.onion` & `agora://service/...` URL copying, and one-click HTTP health probing directly inside Agora Portal over `/run/agora/svc-bridge.sock` (plus encrypted Identity Backup & Restore via `agora-backup` & `portal/backup_dialog.py`).
>
> **Screenshots:** Browse 40 live screenshots of Agora OS in the [`/SCREENSHOTS`](SCREENSHOTS/) folder in this repository.
>
> **Testing & Auditing:** Spinning up two VMs is optional for quick exploration (first boot includes a pre-loaded `~/Agora/index.html` with community test node tickets), while full P2P and security audits are best run on an isolated dual-VM `.ova` pair. *Security auditors:* please do not attack shared community nodes—import the `.ova` twice and run adversarial tests strictly between your own isolated VMs. See the latest GitHub Release for the split `.ova` image parts and `SHA256SUMS`.

---

# Table of Contents

1. [The Manifesto](#the-manifesto)
2. [Architecture & Repository Layout](#architecture--repository-layout)
3. [Technical White Paper: The 5-Layer Hardened Network Cage](#technical-white-paper-the-5-layer-hardened-network-cage)
4. [Technical White Paper: The Air-Gapped Service Publisher (`agora/svc/1`)](#technical-white-paper-the-air-gapped-service-publisher-agorasvc1)
5. [Technical Breakdown: Built-In Zero-TCP Published Services (11 Services)](#technical-breakdown-built-in-zero-tcp-published-services-11-services)
6. [Technical White Paper: Zero-Bloat Caged Tor Browser (`agora-connect tor`)](#technical-white-paper-zero-bloat-caged-tor-browser-agora-connect-tor)
7. [Technical White Paper: `Agora-Store` & `bubblewrap` Application Sandboxing (Full 150-App Catalog)](#technical-white-paper-agora-store--bubblewrap-application-sandboxing-full-150-app-catalog)
8. [Technical White Paper: Tor v3 `.onion` Service Mirroring (`agora-onion`)](#technical-white-paper-tor-v3-onion-service-mirroring-agora-onion)
9. [Core Subsystems](#core-subsystems)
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
   - [`agora-connect`: The Controlled Clearnet & Tor Gateway](#11-agora-connect-the-controlled-clearnet--tor-gateway)
10. [Built-In Moderation & Community Safety](#built-in-moderation--community-safety)
11. [`.ova` Testing Guide (Single-Node & Dual-VM VirtualBox)](#ova-testing-guide-single-node--dual-vm-virtualbox)
12. [Development Roadmap](#development-roadmap)
13. [Documentation & Community](#documentation--community)
14. [License](#license)

---

# The Manifesto

The modern web has been reduced to a handful of corporate landlords, surveillance capitalism, and bloated cloud infrastructure. Publishing a webpage, hosting a community forum, sharing music, deploying a custom web application, or running a small business storefront shouldn't require monthly SaaS rent, ad-tech trackers, reverse-proxy middlemen, or handing your identity over to a third-party platform.

## Agora OS is built on four principles:

1. **Freedom by Default** — Zero cookies, zero telemetry, zero trackers. You own your machine, your Ed25519 identity, and everything you choose to publish.
2. **Servers on Desks, Not in Data Centers** — Every Agora installation is both a client and a sovereign server. Drop static files or a declarative `[SITE]` into `~/Agora`, enable any of the 11 bundled zero-TCP Published Services, or bind your own Nginx/Node/Python/Go web app to `/run/agora-services/<slug>.sock`, and it is live over encrypted peer-to-peer QUIC (and optionally Tor v3 `.onion`)—no hosting bills, no port forwarding, no centralized cloud.
3. **Built on Trust, Community & Accountability** — Anonymity isn't the only way to build a free web, though you have caged Tor when you need it. Agoranet is built for real people, independent creators, and local communities where every host retains full moderation authority over what they serve and index—without relying on centralized censors.
4. **Compartmentalized by Design** — Freedom shouldn't come at the cost of security. Your personal desktop, installed `Agora-Store` apps, and hosted web applications stay strictly off the grid in a loopback-only root namespace or per-app `bubblewrap` sandboxes; all external network activity happens inside a hardened, unprivileged isolation cage (`agora-ns`) that fails closed at every layer.

---

# Architecture & Repository Layout

Agora OS is built modularly on top of a minimal Debian 13 (Trixie) + `trixie-backports` kernel + Cinnamon desktop base, deployed into `/opt/agora/` with runtime state strictly separated under `/var/lib/agora/`, `/run/agora/`, `/run/agora-services/`, and `~/.agora-sandboxes/`:

```text
agora-os/
├── sandbox/    # 5-layer network isolation, privileged wrappers, Polkit policies, systemd units & launchers:
│               #   - Root loopback cage (agora-root-cage.nft) & agora-ns firewall (agora-ns.nft)
│               #   - Pre-DHCP cage setup (agora-setup-cage.sh) & multi-NIC/wiphy hotplug sweeper (agora-sweep-nics.sh)
│               #   - Process-scoped egress gateway (agora-connect, incl. store-bwrap) + GPG-verified Tor (agora-tor-session)
│               #   - Caged Wi-Fi helper (agora-wifi), BYO WireGuard VPN helper (agora-vpn), dhcpcd.exit-hook
│               #   - Service Publisher CLI (agora-publish), tmpfiles.d/agora-services.conf, 20-services.conf drop-in
│               #   - Hardened systemd units for all 10 custom Published Services (agora-*.service)
│               #   - Tor v3 .onion mirror (agora-onion, agora-onion.service, agora-onion.sudoers)
│               #   - Encrypted identity backup (agora-backup, org.agora.backup.policy)
│               #   - Agora-Store runtime (agora-launch, agora-store, agora-store-ctl, org.agora.store.policy, agora-store.desktop)
├── services/   # 10 zero-JS, stdlib-only, Unix-socket Published Services (agora_paste, agora_drop, agora_board,
│               #   agora_card, agora_blog, agora_gallery, agora_wiki, agora_poll, agora_git, agora_bookmarks)
├── store/      # Standalone PyQt6 Agora-Store (agora_store.py), root-owned 161-entry catalog (catalog.json), custom SVG icon
├── daemon/     # Python 3.13 + iroh 1.2.0 dual-ALPN QUIC daemon (agora_daemon.py), raw QUIC service
│               #   tunneling engine (agora_services.py, ALPN agora/svc/1 + svc-bridge.sock), and CLI (agora_ctl.py)
├── indexer/    # Directory manifest watcher, SQLite FTS5 federated/scoped/live search,
│               #   petname contacts, and two-tier node blocklist ('all' vs. 'comms')
├── mail/       # Ed25519-signed async P2P dead-drop mail store (v2 envelopes, mailbox presets,
│               #   verified site/flag notices, deletion, and 60s retry loop)
├── chat/       # RAM-only host-authoritative Live P2P Chat manager (ring buffers, anti-spoofing,
│               #   sliding-window rate limits, kick, and DND/blocklist gating)
├── sites/      # Host-anchored declarative SQLite + Ed25519 backend for [SITE] apps (forums,
│               #   live webstores, atomic stock, EXIF-stripped image validation, flags, policy & audit log)
├── viewer/     # Modular 3-pane Agora Portal (agora_portal.py + portal/: browser_tab, service_proxy,
│               #   media_bridge, mail_tab, chat_tab, contacts_tab, sites_mod_tab, services_dialog,
│               #   backup_dialog, wifi_dialog, vpn_dialog, onboarding, profile, main_window)
├── firefox/    # Hardened Firejail Firefox policies, autoconfig, and pre-installed uBlock Origin
├── scripts/    # Base OS provisioning, Mint-Y-Dark theming, golden-image wipe (agora-golden-wipe.sh),
│               #   and end-to-end verification suites (test_published_services.py)
└── SCREENSHOTS/# 40 UI, networking, sandboxing, and P2P workflow screenshots
```

---

# Technical White Paper: The 5-Layer Hardened Network Cage

Agora OS does not rely on application-level "offline modes" or polite firewall hints. Isolation is enforced by the Linux kernel across **five independent layers** that fail closed even if a second Ethernet adapter, PCIe Wi-Fi card, or USB dongle is hotplugged after boot.

## Layer 1 — Root Namespace Loopback-Only Cage (`agora_root_cage`)
The entire desktop—and every hosted web application—runs inside the root network namespace, where `agora-root-lockdown.service` loads `/etc/nftables.d/agora-root-cage.nft` at `sysinit.target` (before `network-pre.target` and `agora-cage.service`).

- **Priority `-10` Default-Drop Table:** `inet agora_root_cage` hooks `input`, `output`, and `forward` at `priority filter - 10` with `policy drop`. Because Linux netfilter evaluates every base chain registered at a hook, any non-loopback IPv4/IPv6 packet originating from or arriving at the root namespace is dropped unconditionally—even if another firewall table allows it.
- **Explicit Loopback Preservation:** Only `iifname "lo"` and `oifname "lo"` are accepted. This allows Unix domain sockets (`/run/agora/daemon.sock`, `/run/agora/svc-bridge.sock`, `/run/agora-services/*.sock`) and the Portal's ephemeral `127.0.0.1` loopback bridges (`MediaBridge` and `ServiceProxyManager`) to operate at full local speed while guaranteeing zero external egress.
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
- **Zero Open Listening TCP Ports:** Neither `agora-daemon`, the Service Publisher, nor `agora-onion` binds a single TCP socket inside `agora-ns`. All inbound peer connectivity flows exclusively over authenticated `iroh` QUIC UDP (or Tor Hidden Service circuits).
- **Invalid State Drop & Live Counters:** Drops `ct state invalid` on `input` and `output`, with live audit counters (`agora-ns-drop-in`, `agora-ns-drop-fwd`) inspectable via `sudo ip netns exec agora-ns nft list table inet agora_filter`.

## Layer 4 — Backports Kernel, Multi-NIC, Wi-Fi `wiphy` & Live Hotplug Sweeping (`agora-sweep-nics.sh`)
Upgraded in **`v0.03`** with the Debian 13 **`trixie-backports`** kernel, updated wireless firmware, and backports-aligned `udev` + `systemd` hotplug plumbing:

- **Boot & Live Hotplug Sweep:** `agora-sweep-nics.service` scans `/sys/class/net/*` (skipping `lo` and `/sys/devices/virtual/*`, with a narrow carve-out for `/sys/devices/virtual/mac80211_hwsim/*` for automated wireless CI), forces extra physical NICs `DOWN`, and moves them into `agora-ns` where they remain **`DOWN`** until explicitly managed.
- **Whole-Radio Wi-Fi `wiphy` Isolation:** Detects `phy80211` hardware and moves the entire physical radio via `iw phy <phy> set netns name agora-ns` so no sibling virtual interfaces can linger in the root namespace. If `agora-ns` is missing or `iw` is unavailable, it fails closed by forcing the interface `DOWN` in root.
- **Auto-Connect Trigger:** When a wireless radio is swept into `agora-ns` and saved profiles exist, it triggers `systemctl --no-block start agora-wifi-autoconnect.service`.
- **Hotplug `udev` Rule (`/etc/udev/rules.d/99-agora-net-cage.rules`):** Immediately invokes `agora-sweep-nics.service` whenever a USB Ethernet or USB Wi-Fi dongle is hotplugged after boot—eliminating the need to reboot when attaching new wireless hardware.

## Layer 5 — Daemon systemd & Group Containment (`agora-daemon.service` + Drop-Ins)
`agora-daemon.service` runs as the unprivileged `agora-net:agora` user inside `/run/netns/agora-ns` with strict systemd sandboxing:

- **Capabilities & Syscalls:** Empty `CapabilityBoundingSet=` and `AmbientCapabilities=`, `NoNewPrivileges=true`, `SystemCallArchitectures=native`, `RestrictSUIDSGID=true`, `RestrictRealtime=true`, `LockPersonality=true`.
- **Address Families & Namespaces:** `RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK`, `RestrictNamespaces=true`.
- **Filesystem & Service Boundary Drop-In (`/etc/systemd/system/agora-daemon.service.d/20-services.conf`):** `ProtectSystem=strict`, `ProtectHome=read-only`, `PrivateTmp=true`, `ProtectKernelTunables=true`, `ProtectKernelModules=true`, `ProtectKernelLogs=true`, `ProtectControlGroups=true`, `ProtectClock=true`, `UMask=0027`, `SupplementaryGroups=agora-svc`, and explicit `ReadWritePaths=/run/agora /run/agora-services /var/lib/agora/node /var/lib/agora/mail /var/lib/agora/sites /var/lib/agora/services`.
- **Key-Guard Drop-In (`/etc/systemd/system/agora-daemon.service.d/key-guard.conf`):** Ensures `/var/lib/agora/node` ownership and removes any 0-byte `secret.key` before Python starts, paired with atomic key generation in `load_or_create_key()`.
- **Exposure Score:** `systemd-analyze security agora-daemon.service` reports **`3.3 OK`** (with `secret.key` locked at `0600`).

---

# Technical White Paper: The Air-Gapped Service Publisher (`agora/svc/1`)

While Agora OS's `[SITE]` engine (`sites/agora_sites.py`) makes single-folder static+SQLite forums and stores effortless, real communities and developers also want to host full-stack web applications—custom marketplaces, Nginx frontends, Django/Flask/FastAPI backends, Node.js apps, Go binaries, or WebSocket tools—without punching holes in the network cage or paying cloud landlords.

**`v0.03`** introduced the **Agora Service Publisher**, an air-gapped reverse-tunneling architecture that exposes arbitrary Unix-socket web applications directly over Agoranet with **zero clearnet access for the hosted app** and **zero open TCP ports in `agora-ns`**.

## Architectural Data Flow

```text
  [ Host Namespace (inet agora_root_cage: lo-only, ZERO clearnet egress) ]
  ┌──────────────────────────────────────────────────────────────────────┐
  │  Hosted Web App (Agora Services / nginx-light / Node / Python / Go)  │
  │  Runs with PrivateNetwork=yes or as www-data (group `agora-svc`)     │
  │  Binds strictly to:  /run/agora-services/<slug>.sock  (0660)         │
  └───────────────────────────────▲──────────────────────────────────────┘
                                  │  Local Unix Domain Socket
                                  │  (Directory: /run/agora-services, 3770 root:agora-svc)
  ┌───────────────────────────────▼──────────────────────────────────────┐
  │  agora-daemon (inside agora-ns, user agora-net, supp group agora-svc)│
  │  - Dual ALPNs: b"agora/1" (RPC/files/mail/chat/sites)                │
  │                b"agora/svc/1" (raw bidirectional byte-splice tunnel) │
  │  - Registry:   /var/lib/agora/services/services.json                 │
  └───────────────────────────────▲──────────────────────────────────────┘
                                  │  End-to-End Encrypted iroh QUIC (UDP)
                                  │  NAT traversal + Ed25519 peer authentication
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

## Five Security & Engineering Properties

1. **Air-Gapped App Containment:** Web apps run strictly in the **host namespace** under `inet agora_root_cage` (and Agora's built-in Python services additionally enforce `PrivateNetwork=yes` at the systemd unit level). Even if a hosted web server suffers a critical Remote Code Execution (RCE) vulnerability, the compromised process has **no external network stack**—it cannot exfiltrate data to the clearnet, download second-stage payloads, or open reverse shells.
2. **Least-Privilege `agora-svc` Privilege Separation:** Sensitive daemon assets (`/var/lib/agora/node/secret.key`, `/var/lib/agora/mail/`, `/var/lib/agora/sites/`, `/run/agora/daemon.sock`) are accessible to group `agora`. Hosted third-party web servers (such as `www-data`) are **never** added to `agora`; they join only the dedicated `agora-svc` group. `/run/agora-services` is created on boot via `/etc/tmpfiles.d/agora-services.conf` with mode **`3770 root:agora-svc`** (setgid so new sockets inherit `agora-svc`; sticky bit so one hosted app cannot unlink another app's socket).
3. **Raw QUIC Byte Splicing (`ALPN = b"agora/svc/1"`):** Rather than base64-encoding HTTP payloads inside JSON RPCs, `agora/svc/1` negotiates a dedicated QUIC connection, exchanges a single-line JSON handshake (`{"service":"<slug>"}\n` → `{"ok":true}\n`, max 2048 bytes, 10s timeout), validates the slug (`^[a-z0-9][a-z0-9-]{0,47}$`) and socket path (rejecting symlinks and any path outside `/run/agora-services/<slug>.sock`), enforces the peer blocklist and `quic_enabled` state (including on `self` tickets), and splices raw bytes bidirectionally in 64 KB chunks (`300s` idle timeout, preserving pipelined remainder bytes and half-closes). That provides native **HTTP/1.1, keep-alive, streaming media, file uploads, Server-Sent Events (SSE), and WebSockets** over encrypted QUIC.
4. **Per-Service `127.0.0.1:<port>` Browser Origin Isolation (`portal/service_proxy.py`):** Mounting remote services under a shared subpath (e.g., `/svc/<peer>/<slug>/`) breaks hardcoded root paths (`/static/app.js`, `/api/login`) and leaks cookies/`localStorage` across peers. Instead, `ServiceProxyManager` binds an ephemeral `127.0.0.1:<port>` listener for each active `(ticket, slug)` session:
   - Preserves `AgoraWebPage.acceptNavigationRequest`'s strict `url.host() == "127.0.0.1"` guard.
   - Mounts every web app cleanly at `/` so root-relative paths work unmodified.
   - Isolates cookies, `localStorage`, and `IndexedDB` per `(peer, slug)` origin.
   - Returns a clean dark-mode `502 Bad Gateway` page when a service is offline, disabled, or unreachable.
   - Auto-short-circuits `"local"` or your own node's ticket directly to the local Unix socket (since `iroh` intentionally rejects dialing your own `EndpointId`).
5. **Dual-Transport Synergy (Tor v3 `.onion` Mirroring):** Because every published service already terminates cleanly at `/run/agora-services/<slug>.sock`, mirroring an Agoranet service onto Tor v3 requires only toggling `onion_enabled` via `agora-publish` or Agora Portal's **Services** dialog—handled seamlessly by `agora-onion.service` without touching the web app.

## Compatibility & Caveats for Third-Party Web Apps
Most self-contained web apps (Nginx static/reverse-proxy sites, Django, Flask, FastAPI, Rails, Go, PHP, Express/Node, React/Vue/Svelte SPAs, and WebSocket apps) work natively inside Agora Portal. Legacy apps that only bind to `127.0.0.1:<port>` can be bridged to `/run/agora-services/<slug>.sock` via a host-side Nginx `proxy_pass` or `systemd-socket-proxyd`. Two real-world web-app caveats apply by design:
- **No external clearnet CDNs:** Apps must bundle their own JS/CSS/fonts locally—assets fetched from external clearnet CDNs (Google Fonts, Cloudflare, S3) are blocked by the host cage.
- **Reverse-proxy HTTP mode:** Apps that force `http://` → `https://` redirects should enable their standard "behind reverse proxy" setting (identical to hosting behind Nginx or Tor Onion Services), since transport encryption is already handled end-to-end by `iroh` QUIC TLS 1.3 or Tor v3.

---

# Technical Breakdown: Built-In Zero-TCP Published Services (11 Services)

New in **`v0.03.3-prebeta`**, Agora OS ships **10 custom, single-file, stdlib-only Python Published Services** alongside `demo-service` (**11 total**). Every custom service is **zero-JavaScript**, renders cleanly in both **Agora Portal** (`agora://service/...`) and **Tor Browser** (`.onion`), enforces strict Content Security Policy headers (`default-src 'none'`), and runs under hardened systemd units (`PrivateNetwork=yes`, `NoNewPrivileges=yes`, `ProtectSystem=strict`, `ProtectHome=yes`, `PrivateTmp=yes`) with **zero open TCP ports**.

## Complete Built-In Services Matrix

| Service ID | Slug / Socket | Systemd Unit | Storage / Data Directory | What It Does |
| :--- | :--- | :--- | :--- | :--- |
| `demo-service` | `demo` (`demo.sock`) | `nginx.service` | Static Nginx root | Bundled zero-TCP reference static service. |
| `agora-paste` | `paste` (`paste.sock`) | `agora-paste.service` | **RAM-only** (ephemeral) | Minimalist Pastebin (256 KB max, 200 pastes) with TTL (`10m`/`1h`/`24h`/`7d`), safe POST-triggered burn-after-read, and `/raw/<id>` endpoint. |
| `agora-drop` | `drop` (`drop.sock`) | `agora-drop.service` | `/var/lib/agora/drop/{inbox,outbox}` | Anonymous file dead-drop: upload-only quarantine inbox (16 MB/file, 256 MB cap, SHA-256 receipt, optional note) + optional public downloadable outbox. |
| `agora-board` | `board` (`board.sock`) | `agora-board.service` | `/var/lib/agora/board/board.db` | Community bulletin & barter board (`General`, `Barter / Trade`, `Services`, `Events`, `Wanted`) with threaded replies (200 threads, 50 replies/thread). |
| `agora-card` | `card` (`card.sock`) | `agora-card.service` | Read-only (`/var/lib/agora/node/profile.json`) | Public node landing page & live directory displaying your handle, bio, active public services, and `.onion` mirrors (only when enabled). |
| `agora-blog` | `blog` (`blog.sock`) | `agora-blog.service` | `/var/lib/agora/blog/` (read-only daemon) | Flat-file Markdown/text blog with `#tag` filtering and a native `/feed.xml` Atom feed. |
| `agora-gallery` | `gallery` (`gallery.sock`) | `agora-gallery.service` | `/var/lib/agora/gallery/` (read-only daemon) | Responsive zero-JS CSS grid gallery for `.png`, `.jpg`, `.jpeg`, `.webp`, and `.gif` (20 MB cap; `.svg` excluded by design) with Prev/Next viewer. |
| `agora-wiki` | `wiki` (`wiki.sock`) | `agora-wiki.service` | `/var/lib/agora/wiki/wiki.db` | Markdown wiki supporting `[[WikiLinks]]`, up to 500 pages (64 KB/page), and immutable revision history (50 revisions/page). |
| `agora-poll` | `poll` (`poll.sock`) | `agora-poll.service` | `/var/lib/agora/poll/poll.db` | Anonymous consensus polls (2–10 options, 100 active polls) with live percentages rendered using pure CSS bars. |
| `agora-git` | `git` (`git.sock`) | `agora-git.service` | `/var/lib/agora/git/` (read-only daemon) | Ultra-lightweight `cgit`-style web viewer for browsing local Git repositories, commit logs, colorized diffs, and file trees/blobs (512 KB cap). |
| `agora-bookmarks` | `links` (`links.sock`) | `agora-bookmarks.service` | `/var/lib/agora/bookmarks/bookmarks.db` | Curated linkroll & peer directory (500 entries) with `#tag` filtering, search, and protocol badges (`AGORA`, `.ONION`, `WEB`; blocks `javascript:`/`data:`). |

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
Because the `agora` desktop user is in group `agora` (which has group access to `/var/lib/agora/*`), you can publish content directly from the terminal or file manager:

- **Agora Blog (`/var/lib/agora/blog/`):** Drop any `.md` or `.txt` file into `/var/lib/agora/blog/`. Optional header lines at the top of the file set metadata:
  ```markdown
  Title: Welcome to My Sovereign Node
  Date: 2026-12-28
  Tags: agora, privacy, notes

  First paragraph of your post...
  ```
  Subscribers can point any RSS/Atom reader (like **Liferea** or **RSS Guard** from Agora-Store) at `/feed.xml`.
- **Agora Gallery (`/var/lib/agora/gallery/`):** Copy `.png`, `.jpg`, `.jpeg`, `.webp`, or `.gif` files into `/var/lib/agora/gallery/`. Tip: run them through **Metadata Cleaner** (in Agora-Store) first to strip EXIF/GPS tags.
- **Agora Drop (`/var/lib/agora/drop/`):**
  - Visitors upload files into `/var/lib/agora/drop/inbox/` (private quarantine; never served back to the public).
  - Place any file you want visitors to download into `/var/lib/agora/drop/outbox/`.
- **Agora Git (`/var/lib/agora/git/`):** Clone a bare repository (`git clone --bare /path/to/repo /var/lib/agora/git/my-project.git`) or copy a working repo into `/var/lib/agora/git/`. It immediately appears at `agora://service/local/git`.
- **Agora Node Card (`card`):** Automatically reads your handle and bio from **Node → Profile** (`/var/lib/agora/node/profile.json`) and lists all enabled public services.

---

# Technical White Paper: Zero-Bloat Caged Tor Browser (`agora-connect tor`)

Agoranet prioritizes sovereignty, low-latency P2P hosting, and host compartmentalization—not multi-hop onion routing. When users **do** want multi-hop anonymity for clearnet research or `.onion` sites, **`v0.03`** ships a dedicated, zero-bloat Tor Browser integration accessible both via **`agora-connect tor`** and the Cinnamon application menu (**Tor Browser (Caged)**).

1. **Zero-Bloat Golden Image & Live Manifest Fetching:** The Tor Browser bundle is *not* baked into the `.ova` (and is scrubbed cleanly by `agora-golden-wipe.sh`). On first launch, `/usr/local/libexec/agora-tor-session` queries the official Tor Project release manifest inside `agora-ns` and pulls the current Linux `x86_64` archive (verified on Tor Browser `16.0.4`).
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

# Technical White Paper: `Agora-Store` & `bubblewrap` Application Sandboxing (Full 150-App Catalog)

Introduced in **`v0.03.2-prebeta`** and expanded in **`v0.03.3-prebeta`** to **150 curated desktop applications + 11 Published Services (161 total entries)**, **Agora-Store** is a standalone PyQt6 software and service manager (PureOS Store style, pinned to the Cinnamon panel and menu) that installs Debian Trixie applications without Snap, Flatpak, or PackageKit bloat—while enforcing strict **`bubblewrap` (`bwrap`)** sandboxing and network isolation on every launch.

## 1. Four-Component Audit-Friendly Architecture
1. **Root-Owned Declarative Catalog (`/opt/agora/store/catalog.json`, `0644 root:root`):** The sole source of truth for allowlisted APT packages, executable paths, `.desktop` filenames, systemd service units, and sandbox permissions (`net_mode`, `gui`, `audio`, `gpu`). Both `agora-launch` and `agora-store-ctl` `lstat()` the catalog and refuse to run if it is not a regular file owned by `root` or is group/world-writable.
2. **Narrow Privileged Helper (`/usr/local/sbin/agora-store-ctl` + `org.agora.store.policy`):**
   - Invoked via `pkexec` (`auth_admin_keep`) for mutating operations (`refresh`, `install`, `remove`, `update`, `sync-desktop`); `status [--json]` runs unprivileged.
   - **Zero untrusted package arguments:** Package names and systemd units are read exclusively from root-owned `catalog.json` (validated against strict regexes) and executed via `agora-connect /usr/bin/env DEBIAN_FRONTEND=noninteractive apt-get -o Dpkg::Use-Pty=0 ...` inside `agora-ns`.
   - **Scoped Updates:** `update [app-id]` runs `apt-get install -y --only-upgrade` strictly against currently installed allowlisted catalog packages.
   - **Mandatory Sandboxed Menu Overrides:** Copies each installed app's upstream `.desktop` file from `/usr/share/applications/` to `/usr/local/share/applications/` (which takes XDG precedence), rewrites `Exec=` and `TryExec=` to `/usr/local/bin/agora-launch <app-id>`, forces **`DBusActivatable=false`** (preventing Cinnamon/GTK from bypassing the sandbox via D-Bus activation), and tags it with `X-Agora-Store-Managed=true`.
   - **Published Service Integration:** Enabling a `published-service` entry starts/enables its allowlisted systemd unit and registers the slug in `agora_services` as the invoking desktop user (`PKEXEC_UID`/`SUDO_USER`) via `runuser`, preserving `services.json` ownership.
3. **Zero-Shell `bubblewrap` Launcher (`/usr/local/bin/agora-launch`):**
   - Builds explicit Python `argv` arrays (zero shell interpolation) and calls `os.execv`. Supports `--dry-run` for instant auditing of the exact `bwrap` command.
   - Isolates PID, UTS, cgroup, `/tmp`, `/run` (`/run/user/<uid>` created `0700` via `--perms 0700`), and per-app `$HOME` (`~/.agora-sandboxes/<app-id>`). Clears the environment (`--clearenv`), blanks `DBUS_SESSION_BUS_ADDRESS` (no host session D-Bus bind), and passes read-only host dark-theme configs (`gtk-3.0`, `gtk-4.0`, `qt5ct`, `qt6ct`).
   - Optionally binds `/dev/dri` (`gpu: true`) and PipeWire/PulseAudio sockets (`audio: true`).
4. **Four Explicit Network Modes:**
   - **`none` (default):** Unprivileged `bwrap --unshare-net` — pure offline sandbox with zero network stack.
   - **`agora-ns`:** Invokes `sudo -n /usr/local/bin/agora-connect store-bwrap <bwrap-args...>`, which enters `agora-ns`, immediately drops privileges back to the desktop user via `runuser -u "$TARGET_USER"`, scrubs `SUDO_*` variables, and `exec`s `/usr/bin/bwrap` exclusively.
   - **`svc-bridge`:** Keeps `bwrap --unshare-net` (zero IP stack) and bind-mounts only `/run/agora/svc-bridge.sock` for Agoranet-native apps.
   - **`published-service`:** Headless zero-TCP Unix-socket service bound to `/run/agora-services/<slug>.sock` and registered in `agora_services`.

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

# Technical White Paper: Tor v3 `.onion` Service Mirroring (`agora-onion`)

Introduced in **`v0.03.2-prebeta`**, any air-gapped web application bound to `/run/agora-services/<slug>.sock` (including all 11 built-in Published Services) can be mirrored onto the Tor network as a **Tor v3 Onion Service** with a single toggle—without touching the web app or exposing a single TCP port on the host.

1. **Zero-TCP Host Posture Maintained:** Stock `nginx.service` and `tor.service` default units remain masked/disabled on the host so clearnet listeners never start automatically. Tor v3 mirroring runs exclusively through **`agora-onion.service`** inside `agora-ns`, forwarding `HiddenServicePort 80 unix:/run/agora-services/<slug>.sock` directly to the offline host app.
2. **Narrow Sudoers Boundary (`agora-onion.sudoers`):** Desktop users and Agora Portal invoke `/usr/local/sbin/agora-onion` strictly through an allowlisted NOPASSWD sudoers policy permitting only `sync`, `sync --json`, `status`, `status --json`, and `purge *`.
3. **Dual-Transport Publishing:** Each service in `/var/lib/agora/services/services.json` carries independent `quic_enabled` and `onion_enabled` flags. You can expose a service over Agoranet QUIC only, Tor v3 `.onion` only, or both simultaneously from the exact same Unix socket.
4. **End-to-End Verification:** The full Published Services and `.onion` mirroring stack is validated by `scripts/test_published_services.py` (**28/28 passing**), covering `quic_disabled` gating on both remote and `self` tickets, stream handler teardown, socket validation, and `.onion` state management.

---

# Core Subsystems

### 1. The P2P Daemon (`daemon/agora_daemon.py` & `daemon/agora_services.py`)
- **Dual-ALPN Transport:** `iroh` **1.2.0** over QUIC with persistent Ed25519 `SecretKey` (with self-healing atomic key generation in `load_or_create_key()`) and shareable `EndpointTicket`, serving both **`agora/1`** (JSON RPCs, files, search, mail, chat, `[SITE]` engine, service discovery) and **`agora/svc/1`** (raw bidirectional byte-spliced web service streams).
- **Pooled Multiplexed QUIC (`PeerConnectionPool` & `ServiceConnectionPool`):** Reuses authenticated QUIC connections per peer with per-peer dial locking, a `120s` idle TTL, and automatic stale-drop retry. Inbound `agora/1` accepts up to 32 concurrent `accept_bi()` streams per session (512 KB cap), while `agora/svc/1` accepts up to 64 concurrent raw streams per session.
- **Byte-Range Streaming & Access Control:** Exposes `stat`, `get_range`, `peer_stat`, and `peer_get_range` (1 MB chunk cap) with strict `Path.is_relative_to()` sandboxing. Enforces independent **Node Sharing** (`node_online`) and **Chat / Comms** (`chat_online` / DND) toggles plus per-node `all` and `comms` blocklists across both ALPNs.
- **Dual Unix Socket Bridges:** Exposes `/run/agora/daemon.sock` (JSON control & data IPC) and `/run/agora/svc-bridge.sock` (raw stream proxy bridge into `ServiceConnectionPool` or local `/run/agora-services/*.sock`), both locked to `agora-net:agora 0660`.

### 2. Federated Discovery, Petnames & Blocklist (`indexer/agora_index.py`)
- **SQLite FTS5 Search:** Indexes `~/Agora` on startup (skipping `.agora-meta.json` and `.agora-site.json`), crawls remote peers on demand, supports filtering by all nodes, local-only, or single peer, and provides live QUIC `peer_search`.
- **Petname Contacts & Blocklist:** Maps local aliases (`nodeb`, `orders@nodeb`, `handle@shortid`) to cryptographic `endpoint_id`s and tickets. Enforces `all` (full block + index purge) or `comms` (mail, chat, site writes/visibility, and `agora/svc/1` service access).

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
Brings full wireless usability to bare-metal laptops and hotplugged USB dongles without ever exposing a radio to the root desktop namespace:

- **Privileged Isolated Helper (`/usr/local/sbin/agora-wifi`):** Runs under `#!/usr/bin/python3 -I` with `shell=False` and a narrow `%agora` NOPASSWD sudoers rule (`/etc/sudoers.d/agora-wifi`).
- **Zero Passphrase Leaks:** PSKs travel strictly via `stdin`; WPA2 passphrases derive PBKDF2-HMAC-SHA1 hex in-memory; SSIDs are hex-encoded in `wpa_supplicant` configs to eliminate directive injection. Saved networks live in `/var/lib/agora/wifi/networks.json` (`0600 root:root`).
- **MAC Randomization & Isolated DNS:** Generates a unicast locally-administered random MAC (`02:xx:xx:xx:xx:xx`) by default, writes `/etc/netns/agora-ns/resolv.conf` in-place, and uses `dhcpcd -4 -m 300` so wired Ethernet remains preferred when both are attached.
- **Backports Hotplug & GUI (`portal/wifi_dialog.py`):** Accessible via **Node → Wi-Fi Networks...** and the system tray menu, backed in `v0.03` by `trixie-backports` drivers/firmware and live `udev` USB radio sweeping.

### 7. Built-In BYO WireGuard VPN (`agora-vpn` & `portal/vpn_dialog.py`)
Shipped in `v0.02` and carried forward, Agora OS includes a native, bring-your-own-config WireGuard manager running strictly inside `agora-ns` (no centralized developer-run VPN exit server—ever):

- **Hardened Helper (`/usr/local/sbin/agora-vpn`):** Follows the same isolated privilege boundary as `agora-wifi`, storing imported `.conf` profiles under `/var/lib/agora/vpn/` (`0700 root:root`).
- **Kernel-Level Kill Switch & DNS Leak Guard:** Enforces WireGuard tunnel routing inside `agora-ns`, sets `/run/agora/vpn-active`, and coordinates with `/etc/dhcpcd.exit-hook` + `/run/agora/dhcp-resolv.conf` so routine DHCP renewals cannot overwrite VPN DNS inside `/etc/netns/agora-ns/resolv.conf`.
- **Portal GUI (`portal/vpn_dialog.py`):** Import, connect, disconnect, and inspect WireGuard tunnels directly from **Node → VPN...** (supports standard `.conf` files from no-logs providers such as Mullvad, IVPN, or Proton, or your own private single-user WireGuard VPS).

### 8. Portal GUI for Service Publisher (`portal/services_dialog.py`)
Introduced in **`v0.03.2-prebeta`**, `ServicesDialog` brings full graphical management for local Unix-socket Published Services directly into Agora Portal alongside the `agora-publish` CLI:
- **Live Monitoring & Status Badges:** Displays every registered service, its `/run/agora-services/<slug>.sock` liveness, `quic_enabled` state, and Tor v3 `.onion` mirroring status.
- **Transport Controls:** Toggle QUIC and `.onion` publishing per service, add/remove entries, and copy shareable `agora://service/...` or `.onion` addresses in one click.
- **Built-In HTTP Health Probing:** Runs live HTTP probes straight through `/run/agora/svc-bridge.sock` and displays status codes and round-trip latency inside the dialog.

### 9. Encrypted Identity Backup & Restore (`agora-backup` & `portal/backup_dialog.py`)
Introduced in **`v0.03.2-prebeta`**, Agora OS includes Polkit-gated (`org.agora.backup.policy`, `auth_admin`) encrypted backup, inspection, and restoration of your Ed25519 node identity and state via `/usr/local/sbin/agora-backup` and Portal's **`BackupDialog`** (with AST-verified menu registration and fixed vertical layout scrolling).

### 10. Modular Agora Portal (`viewer/agora_portal.py` & `viewer/portal/`)
A dark-mode 3-pane PyQt6 + QtWebEngine desktop hub running completely offline on the host (configured to autostart minimized to the system tray on boot):

| Module | Responsibilities |
| :--- | :--- |
| `config.py` | Dark/green brutalist QSS theme, `#dangerButton` styles, `MAILBOX_PRESETS`, `PDF_EXTS`, menu & template card styling. |
| `ipc.py` | Non-blocking Unix socket bridge (`/run/agora/daemon.sock`) with async workers for chunked downloads & metadata checks. |
| `media_bridge.py` | Ephemeral `127.0.0.1` HTTP 206 media + **`[SITE]` server**. Mints per-site capability tokens locked strictly to `(site_root, ticket_or_local)`, enforces CSP (`connect-src 'self'`), blocks hidden dotfiles, and injects the scoped `window.agora` API. |
| `service_proxy.py` | Background `asyncio` `ServiceProxyManager` spawning isolated `127.0.0.1:<ephemeral_port>` TCP-to-`/run/agora/svc-bridge.sock` forwarders per active `(ticket, slug)` web service, with full HTTP/1.1 + WebSocket byte splicing and dark-mode `502` fallback pages. |
| `services_dialog.py` | Live Service Publisher GUI for monitoring sockets, toggling QUIC / Tor v3 `.onion` mirroring, copying URLs, and probing HTTP health. |
| `backup_dialog.py` | Polkit-authenticated encrypted node identity export, inspection, and restore dialog. |
| `browser_tab.py` | Omnibox (`agora://visit`, `local`, `service`, `services`, `crawl`, `mail`, `chat`, `contact`), petname display, Published Services directory renderer, clickable directory fallback, `[SITE]` auto-detection, loopback-only HTTP navigation guard, peer profile banner, scoped/live QUIC search, and `.agora-meta.json` view-only controls. |
| `mail_tab.py` | Sortable Inbox/Outbox, editable `Box:` mailbox dropdown (`orders`, `moderation`, etc.), **Delete** with confirmation, 60s auto-refresh, and `#3b82f6` unread badge. |
| `chat_tab.py` | Hosted/Joined room sidebars, **Host Room** & **Join / Discover** dialogs, HTML-escaped transcript, member actions (**Mail / Save Contact / Block / Kick**), and unread badge. |
| `contacts_tab.py` | Petname Contacts editor, discovered peers list, and `ALL` vs. `COMMS` blocklist controls. |
| `sites_mod_tab.py` | **Portal-level Site Moderation Overview** across all local `[SITE]` folders: amber `#e06c3a` attention badge, XSS-safe plain-text Records Inspector, Flags queue, live DB Policy editor, **Lock Down Site** panic button, Audit Log viewer, and one-click **Block Author** sync. |
| `wifi_dialog.py` | Dark-mode GUI dialog for scanning, joining, and managing Wi-Fi networks strictly inside `agora-ns`. |
| `vpn_dialog.py` | Dark-mode GUI dialog for importing and toggling WireGuard `.conf` tunnels inside `agora-ns`. |
| `onboarding.py` | **WelcomeDialog** and **5 Node Templates** (`Universal Client`, `Dedicated Share Host`, `Web Store`, `Community Forum`, `Private Client`) with custom Site Name & auto-slugged folder creation. |
| `main_window.py` | `Node` menu bar, system tray icon with unread/mod badges, F11 fullscreen, left-pane **`Local` | `Peer`** collapsible folder trees, identity/template/presence panel, and cross-tab signal wiring. |

### 11. `agora-connect`: The Controlled Clearnet & Tor Gateway
Because Agora OS locks the entire desktop into an offline root namespace (`inet agora_root_cage`), **`agora-connect`** is the integral, intentional gateway that lets users, contributors, and auditors reach clearnet or Tor on demand—without ever dropping host isolation:

- **Process-Scoped Egress:** Running `agora-connect <command> [args...]` executes *only that specific process* inside `agora-ns`. The rest of your desktop stays completely offline, and egress ends the instant the command exits.
- **Sandboxed Store Handoff (`agora-connect store-bwrap`):** Enters `agora-ns`, drops privileges back to the desktop user via `runuser`, scrubs `SUDO_*`, and execs `/usr/bin/bwrap` exclusively for `Agora-Store` apps configured with `net_mode: "agora-ns"`.
- **Zero-Bloat Caged Tor Browser (`agora-connect tor`):** Downloads (on first run), GPG-verifies against `/usr/share/keyrings/tor-browser-developers.gpg`, launches Tor Browser foreground-attached inside `agora-ns`, and automatically scrubs the profile on exit. Also available via the desktop menu (**Tor Browser (Caged)**).
- **Sandboxed Clearnet Browser (`agora-connect firefox-esr`):** Pinned on the Cinnamon panel and menu as **Firefox (Sandboxed Clearnet)** (unsandboxed launcher diverted away). Runs Firefox ESR inside `agora-ns` + `firejail` AppArmor with dark theme, telemetry stripped, WebRTC/fingerprinting hardened, and uBlock Origin pre-installed. Pass `--ephemeral` for a burn-after-reading tmpfs session.
- **Package Management, Git & Online VSCodium:**
  ```bash
  agora-connect apt update && agora-connect apt upgrade
  agora-connect git clone https://github.com/<org>/<repo>.git
  agora-connect codium        # Online mode only when installing extensions; offline otherwise
  agora-connect tor           # GPG-verified caged Tor Browser with auto-scrub on close
  ```

---

# Built-In Moderation & Community Safety

Decentralized networks shouldn't have to choose between corporate censorship and lawless chaos. Agora OS enforces **host-sovereign moderation** across every `[SITE]`, chat room, mail drop, and published service:

- **Inline Site Controls:** Community Forum and Web Store templates include inline dark drawers for **Policy**, **Flag**, **Block Author** (Hide vs. Purge), **Mod Queue (Pending)**, **Flagged**, **Hidden**, and **Mod Log**.
- **Portal-Level Moderation Overview (`sites_mod_tab.py`):** Centralized tab overseeing *every* local `[SITE]` folder—including hand-written manifests—with live amber attention badges.
- **Emergency Site Lockdown:** One-click **Lock Down Site** flips every collection on a brigaded site to `owner_only` + `pre_moderated` immediately and logs the event to `mod_log`.
- **Cross-Subsystem Blocklist Enforcement:** Blocking a peer in **Contacts & Blocks** (`all` or `comms`) automatically blocks their mail, live chat, `[SITE]` writes/visibility, *and* inbound **`agora/svc/1`** published service streams—while `Full Block` purges their indexed files from FTS5.

---

# `.ova` Testing Guide (Single-Node & Dual-VM VirtualBox)

The clean, wiped golden **`.ova`** image is published on GitHub Releases as split parts with `SHA256SUMS` for easy downloading.

- **Default VM Credentials:** `agora` / `agora` *(root password is also `agora` for pre-beta VM testing — change both immediately with `passwd` for any real-world use)*
- **Single-VM Quickstart vs. Dual-VM Audit:** First boot includes a pre-loaded `~/Agora/index.html` with community test node tickets so you can test immediately with a single VM. For Service Publisher cross-node tests, moderation workflows, and security auditing, import two copies of the `.ova` into VirtualBox:

1. **Reassemble & verify checksums:**
   ```bash
   # Linux / macOS
   cat agora-os-v*.ova.part-* > agora-os.ova
   sha256sum -c SHA256SUMS
   ```
   *(Windows PowerShell: `cmd /c copy /b agora-os-*.ova.part-aa+agora-os-*.ova.part-ab agora-os.ova`)*
2. **Import Node A & Node B:** *File → Import Appliance...* → select the reassembled `.ova` twice (`agora-node-a` and `agora-node-b`). On **both** imports, set **MAC Address Policy → Generate new MAC addresses for all network adapters**.
3. **Boot & Verify Fresh First-Boot State:** Each node auto-generates its own fresh 32-byte Ed25519 `secret.key`, SQLite databases, and clean `/var/lib/agora/services/` directory.
4. **Test the Full Stack:**
   - **Agora-Store (150 Apps + 11 Services):** Click the **Agora-Store** icon on the panel (or run `agora-store`), filter across `Security`, `Creative`, `Media`, `Network`, `Dev & Audit`, and `Services`, install an offline or `agora-ns` app, verify `~/.agora-sandboxes/<app-id>` isolation, and enable any of the 11 Published Services (`agora-paste`, `agora-drop`, `agora-board`, `agora-card`, `agora-blog`, `agora-gallery`, `agora-wiki`, `agora-poll`, `agora-git`, `agora-bookmarks`, `demo-service`).
   - **ServicesDialog & Tor v3 `.onion` Mirroring:** Open **Node → Published Services...** in Agora Portal, toggle QUIC / Tor v3 `.onion` mirroring, copy the `.onion` or `agora://service/...` URL, and probe live health.
   - **Identity Backup:** Open **Node → Backup / Restore Identity...** to test Polkit-authenticated encrypted export and inspection.
   - **Caged Tor Browser, USB Wi-Fi Hotplug & BYO WireGuard VPN:** Test `agora-connect tor`, USB Wi-Fi hotplugging (`Node → Wi-Fi Networks...`), and WireGuard `.conf` import (`Node → VPN...`).

> **Pre-Beta Notice:** Agora OS is **unaudited software intended for security research, developer prototyping, and community testing**. Do not use the pre-beta test VM with default passwords for high-risk real-world activity.

---

# Development Roadmap

## Phase 1: Core Foundation (Complete)
- [x] **Base Image:** Minimal Debian 13 (Trixie) + Cinnamon desktop environment with VirtualBox dev workflow.
- [x] **Isolation Boundary (`sandbox/`):** Persistent `agora-ns`, `agora-ns.nft`, read-only `~/Agora` bind mount, `agora-cage.service`, and `agora-connect`.
- [x] **P2P Daemon & Bridge (`daemon/`):** Persistent Ed25519 `SecretKey` + `EndpointTicket` over `iroh` QUIC (`agora/1`), `/run/agora/daemon.sock`, and verified two-node transfer.
- [x] **Federated Indexer (`indexer/`) & Agora Portal (`viewer/`):** SQLite FTS5 full-text search and 3-pane PyQt6 + QtWebEngine desktop UI.

## Phase 2: Protocol, Media, Comms, Site Engine, Moderation & Wi-Fi (Complete)
- [x] **Byte-Range Media & Inline PDF Streaming:** HTTP 206 bridge with `Range: bytes=-N` suffix reads and Celluloid/mpv playback.
- [x] **Async P2P Mail (`mail/`) & RAM-Only Live Chat (`chat/`):** Ed25519 `v2` envelopes, verified site notices, host-authoritative rooms, anti-spoofing QUIC `remote_id` binding, kick, and DND/blocklist gating.
- [x] **Hardened 5-Layer Network Cage & Firejail Clearnet Browser:** Root loopback-only `inet agora_root_cage`, `sysctl` hardening, pre-DHCP ordering, multi-NIC/Wi-Fi `wiphy` sweeper, `systemd` hardening (`3.3 OK`), and `agora-connect firefox-esr [--ephemeral]`.
- [x] **Site Data Engine (`sites/`), Loopback `[SITE]` Bridge & Moderation Overview:** Isolated SQLite per `[SITE]`, host-bound Ed25519 writes, EXIF-stripped magic-byte image validation, atomic Webstore stock, Portal Moderation tab (**14/14** tests), and bare-metal Wi-Fi (**7/7** tests).

## Phase 3: Privacy Networking, Backports Hardware & Air-Gapped Service Publisher (`v0.02` → `v0.03-prebeta` — Released)
- [x] **Built-In BYO WireGuard VPN (`agora-vpn` & `portal/vpn_dialog.py`):** Caged WireGuard `.conf` management inside `agora-ns`, `nftables` kill switch, and `/etc/dhcpcd.exit-hook` DNS leak guard.
- [x] **Portal Autostart & Golden Wipe Automation (`agora-golden-wipe.sh`):** Minimized tray autostart and reproducible golden-image sanitization covering keys, VPN/Wi-Fi credentials, Tor bundles, and published service state.
- [x] **Debian 13 `trixie-backports` Kernel & Live USB Wi-Fi Hotplug:** Upgraded kernel/firmware stack with `udev` + `systemd` live radio sweeping into `agora-ns`.
- [x] **Zero-Bloat GPG-Verified Caged Tor Browser (`agora-connect tor`):** On-demand official download, pinned keyring `gpg --verify`, foreground-attached `agora-ns` execution, desktop menu launcher, and automatic `ghost-me` profile scrubbing on exit.
- [x] **Air-Gapped Service Publisher (`agora/svc/1` + `agora-publish` + `service_proxy.py`):** Dedicated `agora-svc` group boundary, `/run/agora-services/<slug>.sock` (`3770`), raw bidirectional QUIC byte splicing (HTTP/1.1 + WebSockets), `/run/agora/svc-bridge.sock`, per-service `127.0.0.1:<port>` origin isolation, and native `agora://services/<host>` + `agora://service/<host>/<slug>` Portal routing.
- [ ] **Community Security & Functionality Audit:** Gathering external feedback on `v0.03.3-prebeta` (10 custom Published Services, 150-app `Agora-Store` catalog, Service Publisher boundary, `agora-onion`, `agora-backup`, `agora-launch` / `agora-store-ctl`, `agora-tor-session`, `agora-vpn`, `agora-wifi`, `agora_sites.py`, and `media_bridge.py`).

## Phase 4: Identity Portability, `.onion` Mirroring, Portal GUI, `Agora-Store` & Sovereign Web Services (`v0.03.2` → `v0.03.3-prebeta` — In Progress)
- [x] **Identity Backup/Restore (`agora-backup` & `portal/backup_dialog.py`):** Polkit-authenticated encrypted backup, inspection, and restoration of node keys and state.
- [x] **One-Flag Tor v3 `.onion` Mirroring for Published Services (`agora-onion`):** Expose any `/run/agora-services/<slug>.sock` simultaneously over Agoranet QUIC and a Tor v3 Onion Service inside `agora-ns` (**28/28** tests passing).
- [x] **Portal GUI for Service Publisher (`portal/services_dialog.py`):** Live management, QUIC / `.onion` transport toggles, URL copying, and HTTP health probing inside Agora Portal.
- [x] **Standalone `Agora-Store` (`store/catalog.json` + `agora-launch` + `agora-store-ctl`):** Expanded to **150 curated Debian Trixie desktop apps** across `Security`, `Creative`, `Media`, `Network`, and `Dev & Audit` with `bubblewrap` per-app sandboxing and `.desktop` overrides (`DBusActivatable=false`).
- [x] **10 Custom Zero-TCP Published Services (`services/agora_*.py`):** Built-in `agora-paste`, `agora-drop`, `agora-board`, `agora-card`, `agora-blog`, `agora-gallery`, `agora-wiki`, `agora-poll`, `agora-git`, and `agora-bookmarks` wired into `Agora-Store`, `agora-publish`, Portal, and Tor v3 `.onion` mirroring.
- [ ] **Automated Bare-Metal ISO (`scripts/`):** Reproducible Debian 13 `live-build` hybrid live/install ISO codifying the full stack (deferred until core architecture is audited and finalized to keep test images lean).

## Phase 5: Offline AI Assistant, Legacy App Sandboxing & Ecosystem Scale (Planned)
- [ ] **Offline Local LLM & Voice Assistant (`agora-llm.service` + `agora-agent.service`):** `llama.cpp` bound strictly to `/run/agora/llm.sock` (zero TCP ports) with portable CPU + Vulkan support, SQLite FTS5 RAG over local Agora docs, and optional STT/TTS voice control docked in `portal/agent_tab.py`.
- [ ] **Isolated Native Wine Integration:** Disposable, offline Wine sandbox (Bubblewrap / Firejail + isolated prefix) for running legacy Windows `.exe` applications with zero network access and no host home write access.
- [ ] **Decoupled Catalog/Search Indexers & Seed Network:** Persistent desktop/headless seed nodes, `svc-bridge` native apps, opt-in self-hosted `iroh` relay docs, and Web-of-Trust advisory feeds (`nsfw`, `scam`, `malware`, `spam`).

## Phase 6: Mobile Companion & Voice Extensions (Future)
- [ ] **P2P Opus Voice Chat:** Encrypted live voice rooms layered on top of `agora/1`.
- [ ] **Android Companion Client (`iroh-ffi`):** Native Kotlin client sharing the exact Rust QUIC engine, `agora/1` & `agora/svc/1` ALPNs, `EndpointTicket` format, QR code pairing, and Media3/ExoPlayer byte-range streaming.

---

# Documentation & Community

- **[`THREAT_MODEL.md`](THREAT_MODEL.md)** — Detailed `v0.03.3` security architecture, trust boundaries (including all 10 custom Published Services, `agora-svc`, Service Publisher, `agora-onion`, `agora-backup`, `Agora-Store` / `bubblewrap`, `agora-tor-session`, and `agora-vpn`), cryptographic guarantees, known limitations, and explicit audit targets.
- **[`CONTRIBUTING.md`](CONTRIBUTING.md)** — Dual-VM setup, `agora-connect` developer workflow, complete `v0.03.3` repository map, requesting sandboxed `agora-ns` apps for `Agora-Store`, verification suites, safe coding conventions, and how to report vulnerabilities or submit patches.
- **[`/SCREENSHOTS`](SCREENSHOTS/)** — 40 screenshots showcasing Agora OS in action.

---

# License

Licensed under the GNU General Public License v3.0 (GPLv3). Free as in freedom.