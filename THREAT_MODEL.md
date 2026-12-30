# Agora OS — Threat Model & Security Audit Guide (`v0.05`)

> **Status:** Pre-ISO Hardening Release (`v0.05`) — **AVAILABLE FOR TESTING / NOT YET INDEPENDENTLY AUDITED.**
> This document defines Agora OS's security goals, privilege and trust boundaries, enforced mitigations across all `v0.05` subsystems, explicit non-goals, and concrete attack surfaces where we invite security researchers to try to break the system.

## 1. Security Philosophy & Design Goals

1. **Ordinary desktop software leaks by default.** The kernel locks the root namespace into a loopback-only firewall (`inet agora_root_cage`), confines external networking to `agora-ns`, and isolates `Agora-Store` apps and legacy Windows binaries (`agora-wine`) inside per-app `bubblewrap` (`bwrap`) sandboxes.
2. **Hosted web applications will eventually be compromised.** Hosted web apps run air-gapped in the offline host namespace (and built-in Agora services enforce `PrivateNetwork=yes` + dedicated `agora-svc-*` users), bound exclusively to `/run/agora-services/` with zero clearnet egress and zero access to node keys.
3. **Peer-to-peer networks, feeds, bundles, and web search results must treat every remote input as hostile.** Every boundary validates independently and fails closed.
4. **Local AI should never become a shadow telemetry or exfiltration channel.** `agora-llm.service` runs completely offline over `/run/agora-llm/llm.sock`. Web search is **OFF by default**, single-shot, and routed strictly through local Unix-socket `agora-searxng.service` inside `agora-ns`.

### Assets We Protect

| Asset | Location | Ownership / Mode | Sensitivity |
| :--- | :--- | :--- | :--- |
| Node Ed25519 Private Key | `/var/lib/agora/node/secret.key` | `agora-net:agora` (`0600`) | **Critical** — Full node identity, mail, bundle & site signing key |
| Tor v3 `.onion` Service Keys | `/var/lib/agora/onion/*` | `root` / `debian-tor` (`0700`) | **Critical** — Private Ed25519 onion service identity keys |
| Saved WireGuard VPN Profiles | `/var/lib/agora/vpn/profiles/*` | `root:root` (`0700` dir / `0600` files) | **Critical** — VPN private keys & endpoint credentials |
| Saved Wi-Fi Profiles & PSKs | `/var/lib/agora/wifi/networks.json` | `root:root` (`0600`) | **High** — Wireless network credentials |
| SearXNG Config & Secret Key | `/etc/searxng/settings.yml` | `agora-searxng:root` (`0600`) | **High** — Local SearXNG HMAC/session secret |
| Agora-Store Catalog | `/opt/agora/store/catalog.json` | `root:root` (`0644`) | **High** — Sole allowlist for privileged APT installs, units & `bwrap` policies |
| Wine Compatibility Recipes | `/opt/agora/sandbox/wine-recipes.json` | `root:root` (`0644`) | **High** — Allowlisted text-only presets & safe Wine env hints |
| Built-In Service Scripts | `/opt/agora/services/agora_*.py` | `root:root` (`0755`) | **High** — Code executed by `agora-*.service` units |
| Published Service Data Stores | `/var/lib/agora/{drop,board,blog,gallery,wiki,poll,git,bookmarks}` | `agora-svc-<slug>:agora` (`2770` rw) / `agora:agora-svc-<slug>` (`2750` ro) | **Medium–High** — Isolated per-service dead-drop inbox, SQLite DBs, blogs/galleries/repos |
| Node Card Public Snapshot | `/var/lib/agora/card/snapshot.json` | `agora-net:agora-svc-card` (`0640` in `2750` dir) | **Low** — Public-only profile & enabled QUIC services snapshot |
| Discovery Config | `/var/lib/agora/discovery/config.json` | `agora-net:agora` (`0660` in `0750` dir) | **Medium** — Opt-in flag, bootstrap tickets & `Private Client` lock |
| Feed Cache & Imported Cards | `~/.local/share/agora/{feeds.db,imported-cards/}` | `agora:agora` (`0600` / `0750`) | **Low–Medium** — Plain-text feed cache & verified sneakernet cards |
| Local AI Weights & Config | `/var/lib/agora/llm/{models,whisper,voices,kokoro}/` | `root:agora` (`2770` dirs) | **Medium** — Model weights (scrubbed before `.ova` export) |
| Private Mail / Site DBs | `/var/lib/agora/{mail,sites}/*.db` | `agora-net:agora` (`0750` dir) | **High** — Signed dead-drops, orders & mod logs |
| Sandboxes & Wine Prefixes | `~/.agora-sandboxes/*`, `~/.agora-wine-prefixes/*` | `agora:agora` (`0700`) | **Medium–High** — Isolated app & Windows state |

## 2. Enforced Mitigations by Subsystem (`v0.05`)

### 2.1 Network Cage, Hotplug, Tor Browser & `agora-connect`
- `inet agora_root_cage` (`priority -10`, `policy drop`, `lo` only) + root sysctls (`ip_forward=0`, `accept_ra=0`, `autoconf=0`).
- Pre-DHCP `agora-ns.nft` (`inet agora_filter`) + `trixie-backports` kernel/udev `wiphy` sweeper.
- `agora-connect` scopes egress to one process (`firefox-esr [--ephemeral]`, GPG-verified `tor`, and privilege-dropping `store-bwrap`).

### 2.2 Per-Service Isolation & Anti-Squat Sockets (Track 2)
- All 10 built-in services run under dedicated non-login `agora-svc-{paste,drop,board,card,blog,gallery,wiki,poll,git,links}` users with supplementary group `agora-svc` only (excluded from `agora`).
- Units enforce `RestrictAddressFamilies=AF_UNIX`, `RestrictNamespaces=yes`, empty capabilities, `PrivateNetwork=yes`, `NoNewPrivileges=yes`, `ProtectSystem=strict`, `ProtectHome=yes`, `PrivateTmp=yes`, `UMask=0007`, and `InaccessiblePaths=` blocking node keys, mail, sites, VPN, Wi-Fi, Tor, LLM, backups, and all sibling service directories.
- Persistent `2750 agora-svc-<slug>:agora-svc` subdirectories (`/run/agora-services/<slug>/<slug>.sock`) plus `SO_PEERCRED` verification inside `agora_services.py` prevent sibling socket squatting even while services are stopped.
- `agora-card` reads only public `/var/lib/agora/card/snapshot.json` (generated atomically by `agora_daemon.py`), and `agora-onion.service` drops `/run/agora-services` from `ReadWritePaths`.

### 2.3 `Agora-Store`, `agora-launch` & Nested `Xephyr` (Track 1)
- `agora-launch` (`#!/usr/bin/python3 -I`) validates `/usr/bin/bwrap`, `/usr/bin/Xephyr`, and `/usr/local/bin/agora-connect` as root-owned non-writable executables.
- When `WAYLAND_DISPLAY` is set, X11 sockets, `DISPLAY`, and `XAUTHORITY` are omitted unless a catalog entry explicitly sets `"xwayland": true`; malformed `DISPLAY` values fail closed instead of mounting all of `/tmp/.X11-unix`.
- Optional `--nested-x11` (or catalog `"nested_x11": true`) runs GUI apps inside `/usr/bin/Xephyr` (`:100`–`:199`, `-nolisten tcp`, `-noreset`, `-br`, `-extension MIT-SHM`, `PR_SET_PDEATHSIG`, ephemeral `0600` `FamilyWild` `MIT-MAGIC-COOKIE-1` cookie in `/run/user/<uid>/agora-xephyr-*`, `--unshare-ipc`).

### 2.4 Isolated Native Wine & JSON Recipes (Tracks 1 & 5)
- On-demand Polkit 3-tier installation (`install-64`, `install-32-only`, `install-both`, `remove`) via `agora-wine-ctl` (`org.agora.wine.policy`).
- Offline-only `--unshare-net` `bubblewrap`, `dosdevices/z:` stripped on every run, `D:\` (`/in`) and optional `E:\` (`/out`), RAM-capped `tmpfs` or `--scratch-disk`, `flock`-locked persistent prefixes, opt-in `--audio`/`--gpu`, and `--nested-x11` / `--no-x11`.
- Curated presets live in root-owned `/opt/agora/sandbox/wine-recipes.json` (`0644`, `<= 256 KiB`, strict schema, duplicate-key & symlink rejection). Allowlisted `env` keys (`WINEDLLOVERRIDES`, `PULSE_LATENCY_MSEC`, `WINE_LARGE_ADDRESS_AWARE`, `WINEDEBUG`, `LIBGL_ALWAYS_SOFTWARE`, `MESA_GL_VERSION_OVERRIDE`) cannot override `mscoree`, `mshtml`, or `winemenubuilder(.exe)`.

### 2.5 Audit CLI, PQ Transport, Feeds, Bundles & Discovery (Tracks 3, 4, 6–8)
- **Read-Only Self-Audit (`agora-audit`, `org.agora.audit.policy`, `audit_dialog.py`):** Zero-write CLI checking cages, sysctls, TCP listeners, `catalog.json`, `agora-daemon` exposure/`secret.key`, Track 2 isolation, Wine `dosdevices/z:`, and `iroh` version. Supports `PKEXEC_UID` desktop lookup.
- **Transport Upgrade (`iroh` `2.0.0` / Rust `1.7.0`):** `/opt/agora/venv` pins PyPI `iroh==2.0.0` bundling Rust `iroh 1.7.0` with hybrid post-quantum `X25519MLKEM768` (`ml-kem`) TLS key exchange and `noq`.
- **Hardened Atom/RSS Feeds (`agora_feeds.py`, `feeds_tab.py`):** Polls strictly over `/run/agora/svc-bridge.sock` (`agora/svc/1`), `512 KiB` cap, `3xx` redirect rejection, hardened stdlib `xml.parsers.expat` (DTDs/entities rejected; no `ElementDeclHandler` for CVE-2026-4224 mitigation; depth `24`, elements `4000`, UTF-8/ASCII only), plain-text HTML stripping, `agora://ui/` link blocking, and `all`/`comms` blocklist + `Private Client` / offline enforcement.
- **Signed Offline Bundles (`agora-bundle`, `bundle_sign`, `bundle_dialog.py`):** `.agorapkg` (`agorapkg-v1`) stores `manifest.json` first and raw 64-byte `manifest.sig` second inside deterministic gzip-tar. `bundle_sign` signs only canonical manifests prefixed with `AGORA-BUNDLE-v1\x00` matching `endpoint_id`. Enforces `32 MiB`/`64 MiB`/`500`-file caps, regular-file-only tar members, exact manifest↔tar equality, magic-byte validation, `.svg`/`.svgz` and disguised SVG rejection, zero `+x` bits, and blocklist checks.
- **Opt-In `agora-card` Discovery (`agora_discovery.py`, `discovery_dialog.py`):** Strictly OFF by default and hard-locked OFF under `Private Client`. Uses domain-separated `agora-disc-v1` Ed25519 announcements (`AGORA-DISC-v1\x00`) bound to `ticket -> endpoint_id`, excluding `.onion` addresses, with TTL/clock-skew/replay checks, sliding-window rate limits, and blocklist filtering. `agora/1` PEX gossip and optional LAN multicast (`239.255.77.88:44788`) work without central servers; optional BEP-5 Mainline DHT is off by default with explicit IP disclosure.

### 2.6 Local AI Assistant & Local Single-User SearXNG
- `agora-llm.service` runs as `agora-llm:agora` with `PrivateNetwork=yes`, `RestrictAddressFamilies=AF_UNIX`, and `InaccessiblePaths=` blocking node/mail/sites/VPN/Wi-Fi/`.onion` secrets.
- `agora-searxng.service` runs `gunicorn` (`1w/4t`) as `agora-searxng:agora` inside `agora-ns` bound strictly to `/run/agora-searxng/searxng.sock` (zero TCP ports, zero query-time `sudo`), blocking all `/var/lib/agora/*` and `/run/{agora,agora-services,agora-llm}` paths.
- `agora_web_search.py` caps responses at `1 MiB`, strips control chars, allows only `http://`/`https://` URLs, frames results in `<web_results>`, and `agora_tray.py` resets `Web` off after Send with `setOpenExternalLinks(False)`.

## 3. Explicit Non-Goals & Known Limitations (`v0.05`)

1. **Agoranet (`iroh` QUIC), Discovery & SearXNG Are Not Anonymity Networks:** Direct QUIC peers and upstream search engines may see your exit IP unless using `agora-vpn`, Tor v3 `.onion`, or `agora-connect tor`. Opting into `agora-card` discovery publishes your `EndpointTicket` (IP/relay metadata); optional BEP-5 Mainline DHT also sends your exit IP and UDP port to public DHT nodes.
2. **X11 Shared Display vs. Optional Nested `Xephyr`:** Default `Shared :0` GUI launches share host X11 `:0`. Optional `--nested-x11` isolates host `:0` windows, clipboard, and unfocused keystrokes (focused input inside Xephyr still reaches the app). Full Wayland migration remains deferred (~2027/2028).
3. **Custom Third-Party Services:** All 10 built-in services are isolated off `agora-net` (Track 2). Third-party apps (e.g., `demo-service` on Nginx) still share `3770 root:agora-svc` unless configured with `owner_user` and a dedicated subdirectory.
4. **LLM Indirect Prompt Injection & Unpinned Secondary Hashes:** Quantized models remain susceptible to indirect prompt injection despite `<web_results>` framing. Always inspect copied commands. Secondary AI/voice download hashes remain unpinned until verified.
5. **Single-User SearXNG Key Rotation:** Rotate or delete `/etc/searxng/settings.yml` before exporting a public `.ova` so VMs do not share a static `secret_key`.
6. **Pre-Beta VM Defaults:** Default test credentials (`agora:agora`, root `agora`) without LUKS until Track 10 bare-metal `.iso`.

## 4. Reporting Vulnerabilities

Please avoid posting weaponized exploits publicly before we can patch them. Open a private Security Advisory on GitHub with reproduction steps on an isolated dual-VM pair.