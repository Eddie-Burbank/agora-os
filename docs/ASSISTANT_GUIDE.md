# Agora OS Complete User & Assistant Reference Guide (v0.03.3-prebeta)

This guide covers every major feature, command, path, URL scheme, service, and workflow in Agora OS `v0.03.3-prebeta`, plus the Local Offline AI Assistant and Phase 5 Isolated Native Wine Runner. It is written as the primary local lookup manual for both users and the assistant's FTS5 documentation index (`/opt/agora/docs/`).

---

## Quick Orientation: Golden Rules of Agora OS

Agora OS runs on Debian 13 (Trixie) with a `trixie-backports` kernel and the Cinnamon desktop.

1. **The desktop is offline by default.** The root network namespace only allows loopback (`lo`) traffic via `inet agora_root_cage`. Plain `firefox`, `apt`, `git`, `curl`, or desktop apps cannot reach the clearnet directly.
2. **All external traffic goes through `agora-connect`.** Prefix terminal commands with `agora-connect` to run only that process inside the isolated `agora-ns` namespace.
3. **Zero open TCP listening ports.** Neither `agora-daemon`, the Service Publisher, nor `agora-onion` opens listening TCP ports on the host or inside `agora-ns`.
4. **Default `.ova` test credentials:** User `agora` / password `agora` (root password is also `agora` for pre-beta testing; change both with `passwd` before real-world use).
5. **Dual-VM testing:** Import the `.ova` twice (`agora-node-a`, `agora-node-b`) and set **MAC Address Policy → Generate new MAC addresses for all network adapters** on both VMs.

---

## 1. The 5-Layer Network Cage & Diagnostics

### Layer Overview
- **Layer 1 — Root Loopback Cage (`agora-root-lockdown.service`):** Loads `/etc/nftables.d/agora-root-cage.nft` (`inet agora_root_cage`, priority `-10`, policy `drop` on `input`, `output`, `forward`; accepts `lo` only). Also included by `/etc/nftables.conf` and reinforced by `/etc/sysctl.d/99-agora-root-hardening.conf` (forwarding, `accept_ra`, and IPv6 `autoconf` disabled).
- **Layer 2 — Pre-DHCP Cage Ordering (`agora-cage.service`):** Runs `/usr/local/sbin/agora-setup-cage.sh` before `network-pre.target`, creates `agora-ns`, loads `agora-ns.nft` before moving the primary NIC inside, creates `/etc/netns/agora-ns/resolv.conf`, and bind-mounts `~/Agora` read-only to `/var/lib/agora/public`. If no wired NIC appears within 5 seconds, boot continues cleanly for Wi-Fi-only systems.
- **Layer 3 — Namespace Firewall (`agora-ns.nft`):** Table `inet agora_filter` inside `agora-ns` drops inbound and forwarded packets by default, allowing only `lo`, `ct state established,related`, DHCPv4 renewals (`udp sport 67 dport 68`), and rate-limited ICMP/ICMPv6 PMTU messages.
- **Layer 4 — NIC & Wi-Fi Radio Hotplug Sweeper (`agora-sweep-nics.service`):** `/opt/agora/sandbox/agora-sweep-nics.sh` triggered at boot and on USB hotplug via `/etc/udev/rules.d/99-agora-net-cage.rules`. Moves extra Ethernet NICs `DOWN` into `agora-ns`, and moves entire Wi-Fi radios via `iw phy <phy> set netns name agora-ns`. Fails closed (`DOWN` in root) if `agora-ns` or `iw` is missing.
- **Layer 5 — Daemon systemd Sandbox (`agora-daemon.service`):** Runs as unprivileged `agora-net:agora` (with supplementary group `agora-svc`), empty capabilities, `NoNewPrivileges=true`, `ProtectSystem=strict`, `ProtectHome=read-only`, `PrivateTmp=true`, exposure rating `3.3 OK`. Drop-ins live in `/etc/systemd/system/agora-daemon.service.d/20-services.conf` and `key-guard.conf`.

### Checking Isolation & Health
```bash
# Check core services
systemctl is-active agora-root-lockdown agora-cage agora-daemon

# Check daemon security score and recent logs
systemd-analyze security agora-daemon.service | tail -n 3
journalctl -u agora-daemon -n 40 --no-pager

# Confirm zero stray TCP ports in root and inside agora-ns
ss -tulnp
sudo ip netns exec agora-ns ss -tulnp

# Inspect nftables rules and drop counters
sudo nft list table inet agora_root_cage
sudo ip netns exec agora-ns nft list table inet agora_filter
```

---

## 2. Reaching the Clearnet & Tor (`agora-connect`)

Never advise users to disable `inet agora_root_cage`. Use `/usr/local/bin/agora-connect` to scope clearnet or Tor egress to one process at a time.

### Common `agora-connect` Commands
```bash
# Update packages and install Debian packages
sudo agora-connect apt update && sudo agora-connect apt install <package>

# Git operations
agora-connect git clone https://github.com/<org>/<repo>.git
agora-connect git pull

# HTTP checks
agora-connect curl -I https://example.org

# Online VSCodium (for installing extensions only; run offline otherwise)
agora-connect codium
```

### Sandboxed Clearnet Browser (`firefox-esr`)
- Launches Firefox ESR inside `agora-ns` wrapped in Firejail AppArmor, dark theme, stripped telemetry, WebRTC/fingerprinting hardening, and pre-installed uBlock Origin.
- Also pinned on the Cinnamon panel/menu as **Firefox (Sandboxed Clearnet)**.
```bash
agora-connect firefox-esr              # Persistent profile (~/.agora-firefox)
agora-connect firefox-esr --ephemeral  # Burn-after-reading tmpfs session
```

### Zero-Bloat GPG-Verified Caged Tor Browser (`agora-connect tor`)
- Fetches the official Tor Project release on first launch inside `agora-ns` via `/usr/local/libexec/agora-tor-session`.
- Verifies `.tar.xz` against its `.asc` signature in an isolated temporary `GNUPGHOME` using the pinned keyring `/usr/share/keyrings/tor-browser-developers.gpg`.
- Runs foreground-attached inside `agora-ns` and automatically sanitizes session artifacts on close.
- Menu launcher: **Tor Browser (Caged)**.
```bash
agora-connect tor
journalctl -t agora-tor -n 20 --no-pager
```

---

## 3. Bare-Metal Wi-Fi (`agora-wifi`) & BYO WireGuard VPN (`agora-vpn`)

Never tell users to run `nmcli` or `NetworkManager` — NetworkManager is locked with `unmanaged-devices=*`.

### Caged Wi-Fi
- **GUI:** Agora Portal → **Node → Wi-Fi Networks...** (also accessible from the Portal tray menu).
- **CLI:** `/usr/local/bin/agora-wifi` wraps privileged `/usr/local/sbin/agora-wifi` (`python3 -I`, `shell=False`).
- **Behavior:** Defaults to a locally-administered random MAC (`02:xx:xx:xx:xx:xx`), derives WPA2 PSK in memory via `stdin`, hex-encodes SSIDs for `wpa_supplicant`, stores saved profiles in `/var/lib/agora/wifi/networks.json` (`0600 root:root`), writes `/etc/netns/agora-ns/resolv.conf`, and runs `dhcpcd -4 -m 300` so wired Ethernet stays preferred.
```bash
agora-wifi status --json
```

### BYO WireGuard VPN
- **GUI:** Agora Portal → **Node → VPN...** (`portal/vpn_dialog.py`).
- **Helper:** `/usr/local/sbin/agora-vpn`; imported `.conf` profiles live in `/var/lib/agora/vpn/` (`0700 root:root`).
- **Kill Switch & DNS Guard:** Applies WireGuard routing and `nftables` kill-switch rules strictly inside `agora-ns`. Active flag `/run/agora/vpn-active` coordinates with `/etc/dhcpcd.exit-hook` and `/run/agora/dhcp-resolv.conf` so DHCP renewals do not overwrite VPN DNS.

---

## 4. Agora Portal, Peer-to-Peer Networking & `agora://` URLs

Agora Portal (`viewer/agora_portal.py`, modularized in `/opt/agora/viewer/portal/`) is a dark-mode 3-pane PyQt6 + QtWebEngine desktop hub running completely offline on the host, autostarted minimized to the system tray.

### Key Sockets & Directories
- **Daemon RPC & Data Socket:** `/run/agora/daemon.sock` (`agora-net:agora 0660`)
- **Service Publisher Bridge Socket:** `/run/agora/svc-bridge.sock` (`agora-net:agora 0660`)
- **Published Services Directory:** `/run/agora-services/` (`3770 root:agora-svc`)
- **Public Share Folder:** `~/Agora` (bind-mounted read-only to `/var/lib/agora/public`)
- **Node Ed25519 Key:** `/var/lib/agora/node/secret.key` (`0600 agora-net:agora`)
- **Daemon CLI Helper:** `/opt/agora/daemon/agora_ctl.py`
- **Transport:** `iroh` `1.2.0` over QUIC with dual ALPNs: `agora/1` (RPC, files, search, mail, chat, sites) and `agora/svc/1` (raw bidirectional byte-spliced web service tunnel).

### Agora Portal Omnibox URLs
- `agora://visit` — Visit a remote node by ticket or petname alias
- `agora://local` — Browse your local `~/Agora` share
- `agora://services/local` — List local Published Services
- `agora://service/local/<slug>` — Open a local Published Service (e.g., `agora://service/local/paste`)
- `agora://service/<alias-or-ticket>/<slug>` — Open a remote peer's Published Service
- `agora://crawl` — Crawl a remote peer for SQLite FTS5 indexing
- `agora://mail` — Open async Ed25519 P2P mail
- `agora://chat` — Open RAM-only live P2P chat
- `agora://contact` — Open Contacts & Blocklist

### First-Boot Templates (`onboarding.py`)
Five Node Templates are offered during Welcome / onboarding:
1. `Universal Client`
2. `Dedicated Share Host`
3. `Web Store`
4. `Community Forum`
5. `Private Client`

### Presence, Contacts & Blocklist (`indexer/agora_index.py`)
- Independent **Node Sharing** (`node_online`) and **Chat / Comms** (`chat_online` / DND) toggles.
- **Petname Contacts** map human aliases (e.g., `nodeb`, `orders@nodeb`, `handle@shortid`) to `endpoint_id`s and tickets.
- **Two-tier blocklist:**
  - `all` (Full Block): blocks mail, chat, sites, `agora/svc/1` service access, and purges the peer's indexed files from FTS5.
  - `comms`: blocks mail, chat, site writes/visibility, and `agora/svc/1` service access while leaving public browse state intact.
- **Search:** Local + crawled SQLite FTS5 index (`indexer/agora_index.py`, skipping `.agora-meta.json` and `.agora-site.json`) plus live QUIC `peer_search`.

### Encrypted Identity Backup & Restore
- **GUI:** Agora Portal → **Node → Backup / Restore Identity...** (`portal/backup_dialog.py`).
- **Helper:** `/usr/local/sbin/agora-backup`, gated by Polkit action `org.agora.backup.policy` (`auth_admin`).

---

## 5. Async Ed25519 Mail (`mail/agora_mail.py`) & RAM-Only Chat (`chat/agora_chat.py`)

### P2P Mail
- Stored in `/var/lib/agora/mail/mail.db` using canonically signed Ed25519 `v2` envelopes.
- Mailbox presets: `main`, `orders`, `support`, `bookings`, `inquiries`, `general`, `moderation` (plus custom tags).
- Offline/DND messages stay queued in the Outbox and auto-retry roughly every 60 seconds.
- Portal's `Mail` tab supports sortable Inbox/Outbox, deletion/retry cancellation, and unread badges (`#3b82f6`).
- Verified Webstore orders land in `orders@` and visitor content flags land in `moderation@`.

### Live P2P Chat
- Strictly **RAM-only** (zero disk persistence): each room keeps a `deque(maxlen=200)` ring buffer that clears when closed or when the daemon restarts.
- Host-authoritative public or invite-only rooms (e.g., `#general`, `#lounge`) with `sender_id` stamped from the QUIC handshake (`remote_id`).
- Sliding-window rate limit: 10 messages / 5 seconds; stale members pruned at 90 seconds; supports **Kick**, **Mail**, **Save Contact**, and **Block**.

---

## 6. Declarative `[SITE]` Apps & Moderation (`sites/agora_sites.py`)

Any folder in `~/Agora` with `.agora-site.json` becomes a database-backed P2P web app (forums, live webstores, etc.) without exposing raw SQL.

- **Isolation:** Per-site WAL SQLite DBs live in `/var/lib/agora/sites/<slug>_<hash>.db` (never inside `~/Agora`).
- **Loopback Bridge (`media_bridge.py`):** Serves assets on an ephemeral `127.0.0.1` port with HTTP 206 byte-range streaming, per-site capability tokens, strict CSP (`connect-src 'self'`), and scoped `window.agora`.
- **Signed Writes & Clock Skew:** Ed25519 writes bound to `(host_id, site_id, collection)` with a ±300-second clock-skew window and `record_id` replay protection.
- **Images:** `window.agora.compressImage(file)` strips EXIF/GPS tags client-side (`<= 900px`, WebP/JPEG). Server validates binary magic bytes (`RIFF/WEBP`, `\xff\xd8\xff`, `\x89PNG`); SVG uploads are rejected.
- **Webstores & Forums:** Supports `parent_collection`/`parent_field` thread replies/locking, `owner_or_author` private orders, atomic `stock_collection` decrements (`BEGIN IMMEDIATE`), and `notify_mailbox: "orders"`.
- **Portal Site Moderation Tab (`sites_mod_tab.py`):** Oversees all local `[SITE]` folders with amber attention badges (`#e06c3a`), plain-text Records Inspector, Flags queue, live `site_policy` overrides (`open` vs. `pre_moderated`, `read`/`write`, `rate_limit_sec`, `hide_blocked`), **Audit Log (`mod_log`)**, **Block Author**, and emergency **Lock Down Site** (flips every collection to `owner_only` + `pre_moderated`).

---

## 7. Air-Gapped Service Publisher (`agora/svc/1`) & Tor v3 `.onion` Mirroring

Host full web apps (built-in Python services, Nginx, Node, Python, Go) strictly offline in the host namespace bound to `/run/agora-services/<slug>.sock` (`0660`, directory `3770 root:agora-svc`), tunneled over encrypted `iroh` QUIC (`agora/svc/1`) and optionally mirrored onto Tor v3 `.onion`.

- **Registry:** `/var/lib/agora/services/services.json` (independent `quic_enabled` and `onion_enabled` flags per service).
- **Portal GUI:** Agora Portal → **Node → Published Services...** (`services_dialog.py`) — live socket status, QUIC / `.onion` toggles, URL copying, and HTTP health probes over `/run/agora/svc-bridge.sock`.
- **Origin Isolation (`service_proxy.py`):** Each active `(ticket, slug)` gets its own ephemeral `127.0.0.1:<port>` origin so root paths work and cookies/`localStorage` stay isolated.
- **Caveats for third-party apps:** Bundle JS/CSS/fonts locally (no clearnet CDNs) and enable reverse-proxy HTTP mode (transport TLS is already provided by QUIC or Tor v3).

### Service Publisher & `.onion` Commands
```bash
# List and health-probe published services
agora-publish list
agora-publish probe local <slug>

# Mirror a published service onto Tor v3 .onion inside agora-ns
agora-publish set <slug> --onion on && sudo agora-onion sync
sudo agora-onion status --json

# Check service logs
journalctl -u agora-<service> -n 30 --no-pager
```
*(Sudoers policy `/etc/sudoers.d/agora-onion` allows `/usr/local/sbin/agora-onion` strictly with `sync`, `sync --json`, `status`, `status --json`, and `purge *`. Stock `nginx.service` and `tor.service` stay masked/disabled.)*

---

## 8. Built-In Zero-TCP Published Services (11 Services)

All 10 custom services in `/opt/agora/services/agora_*.py` are stdlib-only, zero-JavaScript, strict CSP (`default-src 'none'`), and run under hardened systemd units (`PrivateNetwork=yes`, `NoNewPrivileges=yes`, `ProtectSystem=strict`, `ProtectHome=yes`, `PrivateTmp=yes`).

| Service ID | Slug / Socket | Unit | Storage | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `demo-service` | `demo` (`demo.sock`) | `nginx.service` | Static Nginx root | Reference zero-TCP static service |
| `agora-paste` | `paste` (`paste.sock`) | `agora-paste.service` | RAM-only | Pastebin (256 KB max, 200 pastes, TTL, POST burn-after-read, `/raw/<id>`) |
| `agora-drop` | `drop` (`drop.sock`) | `agora-drop.service` | `/var/lib/agora/drop/{inbox,outbox}` | Upload-only quarantine inbox (16 MB/file, 256 MB cap) + public downloadable outbox |
| `agora-board` | `board` (`board.sock`) | `agora-board.service` | `/var/lib/agora/board/board.db` | Bulletin & barter board (`General`, `Barter / Trade`, `Services`, `Events`, `Wanted`) |
| `agora-card` | `card` (`card.sock`) | `agora-card.service` | Read-only `/var/lib/agora/node/profile.json` | Public node card listing handle, bio, enabled services & `.onion` mirrors |
| `agora-blog` | `blog` (`blog.sock`) | `agora-blog.service` | `/var/lib/agora/blog/` (ro) | Flat-file Markdown/text blog with `#tag` filter & `/feed.xml` Atom feed |
| `agora-gallery` | `gallery` (`gallery.sock`) | `agora-gallery.service` | `/var/lib/agora/gallery/` (ro) | Raster image grid (`.png`, `.jpg`, `.jpeg`, `.webp`, `.gif`, 20 MB cap; no `.svg`) |
| `agora-wiki` | `wiki` (`wiki.sock`) | `agora-wiki.service` | `/var/lib/agora/wiki/wiki.db` | Markdown wiki with `[[WikiLinks]]` (500 pages, 64 KB/page, 50 revisions) |
| `agora-poll` | `poll` (`poll.sock`) | `agora-poll.service` | `/var/lib/agora/poll/poll.db` | Anonymous consensus polls (2–10 options, 100 polls, pure-CSS bars) |
| `agora-git` | `git` (`git.sock`) | `agora-git.service` | `/var/lib/agora/git/` (ro) | Read-only `cgit`-style Git viewer (commits, diffs, trees, 512 KB cap) |
| `agora-bookmarks` | `links` (`links.sock`) | `agora-bookmarks.service` | `/var/lib/agora/bookmarks/bookmarks.db` | Curated linkroll (500 entries, `agora://`, `http://`, `https://` only) |

### Enabling & Populating Services
```bash
# Enable a service via CLI (or use Agora-Store -> Services tab)
pkexec /usr/local/sbin/agora-store-ctl install agora-paste
agora-publish probe local paste

# Add a bare Git repo to Agora Git
git clone --bare /path/to/repo /var/lib/agora/git/my-project.git
```
- **Agora Blog:** Place `.md` or `.txt` files in `/var/lib/agora/blog/` with optional header lines `Title:`, `Date:`, `Tags:`.
- **Agora Gallery:** Copy `.png`/`.jpg`/`.jpeg`/`.webp`/`.gif` files into `/var/lib/agora/gallery/` (strip EXIF/GPS metadata first using Metadata Cleaner from Agora-Store).
- **Agora Drop:** Public downloads go into `/var/lib/agora/drop/outbox/`; visitor uploads stay quarantined in `/var/lib/agora/drop/inbox/`.
- **Agora Node Card:** Automatically reflects **Node → Profile** (`/var/lib/agora/node/profile.json`).

---

## 9. `Agora-Store` & `bubblewrap` App Sandboxing (150 Apps + 11 Services)

`Agora-Store` (`/opt/agora/store/agora_store.py`) installs curated Debian Trixie apps strictly from the root-owned allowlist `/opt/agora/store/catalog.json` (`0644 root:root`, 161 total entries) without Snap, Flatpak, or PackageKit.

### Network Modes
- **`none` (default):** Unprivileged `bwrap --unshare-net` (pure offline sandbox — used by Security, Creative, Media, and Dev & Audit categories).
- **`agora-ns`:** Runs via `sudo -n /usr/local/bin/agora-connect store-bwrap <args>` which drops back to the desktop user via `runuser` before `exec`ing `/usr/bin/bwrap` (used by Network apps such as Thunderbird, qBittorrent, Gajim, Dino, Liferea, OnionShare, Transmission).
- **`svc-bridge`:** Offline `bwrap --unshare-net` with only `/run/agora/svc-bridge.sock` bound.
- **`published-service`:** Headless zero-TCP Unix-socket service registered via `agora_services`.

### Isolation & Overrides
- Per-app isolated `$HOME`: `~/.agora-sandboxes/<app-id>`.
- Cleared environment (`--clearenv`), blanked `DBUS_SESSION_BUS_ADDRESS`, isolated `/tmp` and `/run/user/<uid>` (`0700`).
- `.desktop` overrides placed in `/usr/local/share/applications/` rewrite `Exec=`/`TryExec=` to `/usr/local/bin/agora-launch <app-id>`, force `DBusActivatable=false`, and tag `X-Agora-Store-Managed=true`.
- **Known X11 note:** On Debian 13 Cinnamon (X11), GUI apps bind `/tmp/.X11-unix/X0` (Wayland/nested `Xephyr` is planned for stricter GUI isolation).

### `Agora-Store` Commands
```bash
# Launch GUI
agora-store

# Check installed catalog status
agora-store-ctl status

# Dry-run exact bubblewrap command for auditing
agora-launch --dry-run keepassxc
agora-launch --dry-run qbittorrent
agora-launch --dry-run agora-paste

# Privileged CLI install/update/remove (Polkit auth_admin_keep via org.agora.store.policy)
pkexec /usr/local/sbin/agora-store-ctl refresh
pkexec /usr/local/sbin/agora-store-ctl install keepassxc
pkexec /usr/local/sbin/agora-store-ctl update
```

### Catalog Categories
- **Security (22 apps, `none`):** e.g., `keepassxc`, `bleachbit`, `clamtk`, `metadata-cleaner`, `otpclient`, `seahorse`, `sirikali`, `zulucrypt-gui`, `gtkhash`, `kleopatra`.
- **Creative (25 apps, `none`):** e.g., `blender`, `gimp`, `inkscape`, `krita`, `kdenlive`, `audacity`, `ardour`, `darktable`, `libreoffice`, `obs-studio`, `scribus`, `shotcut`.
- **Media (19 apps, `none`):** e.g., `mpv`, `vlc`, `celluloid`, `calibre`, `foliate`, `evince`, `okular`, `audacious`, `strawberry`, `nomacs`.
- **Network (38 apps, `agora-ns`):** e.g., `thunderbird`, `claws-mail`, `qbittorrent`, `transmission-gtk`, `deluge-gtk`, `dino-im`, `gajim`, `onionshare`, `liferea`, `rssguard`, `filezilla`, `remmina`, `hexchat`, `mumble`.
- **Dev & Audit (46 apps, `none`):** e.g., `wireshark`, `sqlitebrowser`, `meld`, `geany`, `vim-gtk3`, `emacs-gtk`, `qtcreator`, `kdiff3`, `cherrytree`, `ghex`, `okteta`, `thonny`, `spyder`, `git-cola`.
- **Services (11 entries, `published-service`):** `demo-service` + the 10 custom Agora services listed in Section 8.

---

## 10. Local Offline AI Assistant (Gemma 4 + Whisper + Piper/Kokoro + RAG + Web Search)

Agora OS includes a lightweight, GPU-optional, Unix-socket local AI assistant that runs entirely on CPU and RAM by default (no `cuda-toolkit` or PyTorch bloat baked into the base `.ova`).

### Architecture & Key Paths
- **Inference Daemon:** `agora-llm.service` (dedicated system user `agora-llm`, group `agora`, `PrivateNetwork=yes`, `RestrictAddressFamilies=AF_UNIX`, `ProtectSystem=strict`, `InaccessiblePaths=` blocking node keys/mail/sites/VPN/Wi-Fi/`.onion`).
- **Unix Socket:** `/run/agora-llm/llm.sock` (zero TCP ports).
- **Launcher:** `/usr/local/libexec/agora-llm-run` (picks `llama-server-cpu`, `llama-server-vulkan`, or `llama-server-cuda` based on `config.json`).
- **Polkit Controller:** `/usr/local/sbin/agora-llm-ctl` (`org.agora.llm.policy`, `auth_admin_keep`).
- **GPU Offload Script:** `/usr/local/sbin/agora-llm-setup-gpu <vulkan|cuda>`.
- **Binaries & Venvs:** `/opt/agora/llm/bin/{llama-server,whisper-cli}`, `/opt/agora/llm/piper-venv/`, optional `/opt/agora/llm/kokoro-venv/`.
- **State & Weights:** `/var/lib/agora/llm/{models,whisper,voices,kokoro}/`, `config.json`, `manifest.json` (scrubbed before `.ova` export by `agora-golden-wipe.sh`).
- **Tray UI:** `/opt/agora/assistant/agora_tray.py`, launcher `/usr/local/bin/agora-assistant`, icon `/opt/agora/assistant/agora-assistant.svg`, autostart `/etc/xdg/autostart/agora-assistant.desktop` (`--minimized`), menu entry `/usr/local/share/applications/agora-assistant.desktop` (`--tray-or-toggle`).
- **RAG Indexer:** `/opt/agora/assistant/agora_docs_rag.py` indexing `/opt/agora/docs/` into `~/.cache/agora-assistant/docs.db`.
- **Web Search Helper:** `/opt/agora/assistant/agora_web_search.py` (DuckDuckGo HTML/Lite via `agora-connect curl`).

### RAM-Tier Recommendations (Auto-Selected on First Boot)
- **`< 5.6 GiB` RAM:** Gemma 4 E2B-it (`gemma-4-E2B-it-Q4_K_M.gguf`, `-c 2048`) + Whisper `tiny.en` + Piper.
- **`5.6 – 10 GiB` RAM:** Gemma 4 E2B-it (`-c 4096`) + Whisper `base.en` + Piper.
- **`10 – 18 GiB` RAM:** Gemma 4 E4B-it (`gemma-4-E4B-it-Q4_K_M.gguf`, `-c 8192`) + Whisper `small.en` + Piper (optional Kokoro).
- **`>= 18 GiB` RAM:** Gemma 4 E4B-it default (`-c 8192`; optional `gemma-4-12b-it-Q4_K_M.gguf`) + Whisper `small.en`.
- **Thinking Mode:** Defaults to `off` (`--reasoning off`) for responsive CPU replies; toggleable in **Models & GPU** (slower on CPU).

### Voice Pipeline (STT & Streaming TTS)
- **Whisper STT (`whisper-cli`):** Uses PipeWire (`pw-record`) when reachable, falling back to `arecord`. Filters `[BLANK_AUDIO]` noise tokens. **Auto-Send** (on by default) submits transcribed prompts immediately after clicking **Stop Rec**.
- **Piper TTS (default fast CPU):** Female `en_US-lessac-medium` and Male `en_US-ryan-medium`, plus custom BYO `.onnx` + `.onnx.json` import.
- **Kokoro-82M TTS (optional natural upgrade):** Click **Use Kokoro (Install F+M)** in **Models & GPU** to pull `kokoro-onnx` (CPU `onnxruntime`), `kokoro-v1.0.onnx`, and `voices-v1.0.bin` (Female `af_heart`, Male `am_michael`). Unloads automatically after 60 seconds idle to free RAM.
- **Streaming Speech:** Check **Speak** to synthesize sentence-by-sentence while the reply streams; fenced bash blocks are skipped and announced as `"Here's the command in the chat window."` Click **Mute** or **Stop** to interrupt playback immediately.

### Tray Controls & Single-Shot Web Search
- **Tray-only operation:** Opens and closes from the system tray icon as a compact utility window anchored bottom-right (no panel window button on typical X11/Muffin setups). Single-instance socket prevents duplicate tray icons.
- **`Docs` toggle (default ON):** Injects top FTS5 snippets from `/opt/agora/docs/`.
- **`Web` toggle (default OFF, amber when armed):** Single-shot opt-in DuckDuckGo search routed through `agora-connect curl` inside `agora-ns`, automatically resetting back to **OFF** after each send. Results are wrapped as untrusted data inside `<web_results>` delimiters and shown in a copyable **Sources** card (links never launch outside the cage). If DuckDuckGo rate-limits (`HTTP 202`), the UI reports the error cleanly without answering silently from stale weights.

### Local AI Commands
```bash
# Status, RAM recommendation, logs & socket health
/usr/local/sbin/agora-llm-ctl status
/usr/local/sbin/agora-llm-ctl recommend
journalctl -u agora-llm -n 30 --no-pager
curl -sf --unix-socket /run/agora-llm/llm.sock http://localhost/health

# Fetch recommended stack / install Kokoro / switch voice or model via Polkit
pkexec /usr/local/sbin/agora-llm-ctl fetch --llm auto --whisper auto --voice both
pkexec /usr/local/sbin/agora-llm-ctl install-kokoro --voice female
pkexec /usr/local/sbin/agora-llm-ctl select --tts-engine piper --voice-file en_US-ryan-medium.onnx

# Bring-your-own GGUF model or Piper ONNX voice
pkexec /usr/local/sbin/agora-llm-ctl import-llm /path/to/model.gguf
pkexec /usr/local/sbin/agora-llm-ctl import-voice /path/to/voice.onnx /path/to/voice.onnx.json

# Bare-metal GPU offload setup (compiles separate binary, adds render/video drop-in)
pkexec /usr/local/sbin/agora-llm-ctl setup-gpu vulkan
pkexec /usr/local/sbin/agora-llm-ctl setup-gpu cuda

# RAG index inspection & web search CLI test
python3 /opt/agora/assistant/agora_docs_rag.py --status
python3 /opt/agora/assistant/agora_docs_rag.py --search "agora-drop quota"
python3 /opt/agora/assistant/agora_web_search.py "debian trixie backports"

# PipeWire microphone check & default input selection
wpctl status
wpctl set-default <SOURCE_ID>
```

---

## 11. Common Troubleshooting

- **Command fails with "Could not resolve host" or "Network unreachable":** Expected inside the root namespace. Re-run the command with `agora-connect <cmd>`.
- **USB microphone records silence / `[BLANK_AUDIO]`:** Check `systemctl --user status pipewire wireplumber`, then run `wpctl status` and `wpctl set-default <MIC_SOURCE_ID>`. On VirtualBox, ensure **Settings → Audio → Enable Audio Input** is checked.
- **`agora-llm.service` stays offline:** Check `ls -la /var/lib/agora/llm/config.json` (the unit uses `ConditionPathExists=`) and `journalctl -u agora-llm -n 40 --no-pager`. First model load on a VM can take 5–30 seconds (`HTTP 503` on `/health` until ready).
- **Web search returns HTTP `202`:** DuckDuckGo temporarily challenged automated traffic from the exit IP. Retry later, connect through a different `agora-vpn` WireGuard endpoint, or turn **Web** off to query offline.
- **Published Service returns `502` in Portal:** Run `agora-publish probe local <slug>` and `journalctl -u agora-<service> -n 30 --no-pager`.
- **Verify Published Services end-to-end (28/28 suite):**
```bash
python3 scripts/test_published_services.py
```
- **Preparing a clean `.ova` golden image:** Run `scripts/agora-golden-wipe.sh` before exporting. It removes node keys, VPN/Wi-Fi credentials, `.onion` keys, Tor bundles, service data, Store apps/sandboxes, Wine prefixes/packages (and unused `i386` arch), downloaded LLM/Whisper/Piper/Kokoro weights, GPU drop-ins, and RAG caches while leaving compiled CPU binaries, `agora-wine` launcher/GUI, `/opt/agora/docs/`, and pinned keyrings intact.

---

## 12. Repository Layout & Contribution Quick Map

- `sandbox/` — isolation scripts, nftables configs, `agora-connect`, `agora-tor-session`, `agora-wifi`, `agora-vpn`, `agora-publish`, `agora-onion`, `agora-backup`, `agora-launch`, `agora-store-ctl`, `agora-llm-run`, `agora-llm-ctl`, `agora-llm-setup-gpu`, `agora-wine`, `agora-wine-entry`, `agora-wine-ctl`, `agora_wine_gui.py`, `agora-wine-gui`, `agora-wine.svg`, `agora-wine.desktop`, systemd units, Polkit policies.
- `services/` — 10 zero-JS stdlib Published Services (`agora_paste.py` .. `agora_bookmarks.py`).
- `store/` — `agora_store.py`, `catalog.json` (150 apps + 11 services), `agora-store.svg`.
- `daemon/`, `indexer/`, `mail/`, `chat/`, `sites/` — core P2P engine, FTS5 search, mail, chat, declarative site engine.
- `viewer/portal/` — modular PyQt6 + QtWebEngine Portal UI.
- `assistant/` — `agora_tray.py`, `agora_docs_rag.py`, `agora_web_search.py`, `kokoro_worker.py`, `agora-assistant`, `agora-assistant.desktop`, `agora-assistant.svg`.
- `docs/` — `README.md`, `CONTRIBUTING.md`, `THREAT_MODEL.md`, `ASSISTANT_GUIDE.md` (installed to `/opt/agora/docs/`).
- `scripts/` — `build-agora-llm.sh`, `agora-golden-wipe.sh`, `test_published_services.py`.

---

## 13. Isolated Native Wine Runner (`agora-wine` & `agora-wine-gui`)

Agora OS includes an offline, `bubblewrap`-isolated Wine runner (`agora-wine`) and a wide dark-mode PyQt6 launcher (`agora-wine-gui`, also available in Cinnamon and Nemo **Open With → Agora Wine (Offline Sandbox)**) for running legacy Windows `.exe` / `.msi` apps. Wine itself installs on demand so the base `.ova` stays lean.

### Installing & Managing Wine On Demand
```bash
# Check installed runtime status (JSON)
/usr/local/sbin/agora-wine-ctl status

# 64-bit only (lean amd64; no i386 multiarch)
pkexec /usr/local/sbin/agora-wine-ctl install-64

# 32-bit only (enables i386 multiarch; no wine64)
pkexec /usr/local/sbin/agora-wine-ctl install-32-only

# Both 64-bit and 32-bit (recommended for mixed/legacy Windows installers)
pkexec /usr/local/sbin/agora-wine-ctl install-both

# Remove all Wine packages (keeps ~/.agora-wine-prefixes/)
pkexec /usr/local/sbin/agora-wine-ctl remove
```
*(In the GUI top strip, **Install 64-bit Only**, **Install 32-bit Only**, **Install Both (64 + 32-bit)**, and **Remove Wine** invoke the same Polkit actions. `install-32` remains as a deprecated CLI alias for `install-both`.)*

### Key Behavior, Flags & Examples
- **Offline by default:** `--unshare-net` is always enabled; never launch Wine via `sudo` or `agora-connect`.
- **Disposable mode (default):** Ephemeral RAM-capped `tmpfs` (`min(2 GiB, max(512 MiB, ~40% MemAvailable))`) wiped automatically on exit.
- **Persistent named prefixes:** Stored at `~/.agora-wine-prefixes/<name>` (regex `^[a-z0-9][a-z0-9_-]{0,31}$`, locked to `.agora-wine-arch` and `fcntl.flock`).
- **Safe staging:** Only the selected `.exe`/`.msi` (or `--dir-ro` parent folder) is bound read-only at `/in` (`D:\`). Add `--share-out <dir>` for an explicit writable exchange folder at `/out` (`E:\`). `dosdevices/z:` is stripped on every run.
- **Opt-in hardware access:** `--audio` (PipeWire/Pulse) and `--gpu` (`/dev/dri`) are off by default. Use `--no-x11` for CLI apps to unmount host X11 and enable `--unshare-ipc`.

```bash
# Open the PyQt6 launcher GUI (optional .exe pre-populates without auto-running)
agora-wine-gui
agora-wine-gui ~/Downloads/app.exe

# Preview exact bubblewrap argv without executing or modifying disk
agora-wine --dry-run --no-x11 --builtin cmd

# Run a portable folder with explicit writable output dir & opt-in audio
agora-wine --dir-ro --share-out ~/wine-out --audio ~/Downloads/mytool/mytool.exe

# Create, inspect, use, and purge a persistent prefix
agora-wine --init-prefix legacy-app --arch win64
agora-wine --prefix legacy-app --builtin winecfg
agora-wine --list
agora-wine --purge legacy-app
```

### Caveats & Troubleshooting
- **`wine: failed to open L"C:\\windows\\syswow64\\rundll32.exe": c0000135`:** Common on lean `wine64`-only installs (`install-64`) when `wineboot` tries to initialize the 32-bit subsystem without `wine32:i386`. Usually harmless for 64-bit apps; install **Both (64 + 32-bit)** (`install-both`) if you need legacy 32-bit installers or apps.
- **X11 `:0` shared socket:** GUI apps share the host Cinnamon X11 socket unless `--no-x11` is used (see `THREAT_MODEL.md` Section 4.3).
- **Low-RAM laptops (~6 GB):** Pass `--scratch-disk` for large installers that exceed the RAM `tmpfs` cap, or adjust with `--tmpfs-size <MiB>` (`256–8192`).
- **Mono/Gecko disabled:** `WINEDLLOVERRIDES="mscoree,mshtml,winemenubuilder.exe="` suppresses download prompts and Linux desktop menu entries.
- **Golden wipe:** `scripts/agora-golden-wipe.sh` scrubs `~/.agora-wine-prefixes`, `~/.cache/agora-wine/ephemeral`, and on-demand Wine packages (plus unused `i386` arch) while keeping the launcher, GUI, `.desktop`, and Polkit files.

### Key Installed Paths
- `/usr/local/bin/agora-wine` (`sandbox/agora-wine`) — zero-shell `bubblewrap` launcher
- `/usr/local/libexec/agora-wine-entry` (`sandbox/agora-wine-entry`) — in-sandbox entrypoint
- `/usr/local/sbin/agora-wine-ctl` (`sandbox/agora-wine-ctl`) — Polkit runtime manager
- `/opt/agora/sandbox/agora_wine_gui.py` & `/usr/local/bin/agora-wine-gui` — PyQt6 launcher GUI
- `/opt/agora/sandbox/agora-wine.svg` & `/usr/local/share/applications/agora-wine.desktop` — icon & Nemo/Cinnamon entry
- `/usr/share/polkit-1/actions/org.agora.wine.policy` — Polkit action (`auth_admin_keep`)

# Agora OS Complete User & Assistant Reference Guide (v0.05)

This guide covers every major feature, command, path, URL scheme, service, and workflow in Agora OS `v0.05`, plus the Local Offline AI Assistant, local Unix-socket SearXNG, Isolated Native Wine Runner (with nested `Xephyr` & JSON recipes), `agora-audit`, Portal Feeds, `.agorapkg` offline bundles, and opt-in `agora-card` discovery. It is the primary local lookup manual for both users and the assistant's FTS5 documentation index (`/opt/agora/docs/`).

---

## Quick Orientation: Golden Rules of Agora OS

Agora OS runs on Debian 13 (Trixie) with a `trixie-backports` kernel and the Cinnamon desktop.

1. **The desktop is offline by default.** The root network namespace only allows loopback (`lo`) traffic via `inet agora_root_cage`. Plain `firefox`, `apt`, `git`, `curl`, or desktop apps cannot reach the clearnet directly.
2. **All external traffic goes through `agora-connect`.** Prefix terminal commands with `agora-connect` to run only that process inside `agora-ns`.
3. **Zero open TCP listening ports.** Neither `agora-daemon`, the Service Publisher, `agora-onion`, `agora-llm.service`, nor `agora-searxng.service` opens listening TCP ports.
4. **Default `.ova` test credentials:** User `agora` / password `agora` (root password is also `agora` for pre-beta testing; change both with `passwd` before real-world use).
5. **Dual-VM testing:** Import the `.ova` twice (`agora-node-a`, `agora-node-b`) and set **MAC Address Policy → Generate new MAC addresses for all network adapters** on both VMs.

---

## 1. The 5-Layer Network Cage & Diagnostics

- **Layer 1 — Root Loopback Cage (`agora-root-lockdown.service`):** `inet agora_root_cage`, priority `-10`, policy `drop` on `input`, `output`, `forward`; accepts `lo` only.
- **Layer 2 — Pre-DHCP Cage Ordering (`agora-cage.service`):** Creates `agora-ns`, loads `agora-ns.nft` before moving the primary NIC inside, creates `/etc/netns/agora-ns/resolv.conf`, and bind-mounts `~/Agora` read-only to `/var/lib/agora/public`.
- **Layer 3 — Namespace Firewall (`agora-ns.nft`):** `inet agora_filter` drops inbound/forwarded traffic by default, allowing `lo`, `established,related`, DHCPv4 renewals, and rate-limited PMTU ICMP/ICMPv6.
- **Layer 4 — NIC & Wi-Fi Radio Hotplug Sweeper (`agora-sweep-nics.service`):** Moves extra Ethernet NICs `DOWN` into `agora-ns` and moves Wi-Fi radios via `iw phy <phy> set netns name agora-ns`.
- **Layer 5 — Daemon systemd Sandbox (`agora-daemon.service`):** `agora-net:agora` (+ supplementary `agora-svc`), empty capabilities, `ProtectSystem=strict`, exposure `3.3 OK`. Drop-ins: `20-services.conf`, `30-discovery.conf`, `key-guard.conf`.

```bash
sudo agora-audit
systemctl is-active agora-root-lockdown agora-cage agora-daemon agora-searxng
ss -tulnp
sudo ip netns exec agora-ns ss -tulnp
```

---

## 2. Reaching the Clearnet & Tor (`agora-connect`)

```bash
sudo agora-connect apt update && sudo agora-connect apt install <package>
agora-connect git clone https://github.com/<org>/<repo>.git
agora-connect codium
agora-connect firefox-esr              # Persistent Firejail profile (~/.agora-firefox)
agora-connect firefox-esr --ephemeral  # Burn-after-reading tmpfs session
agora-connect tor                      # GPG-verified caged Tor Browser + auto-scrub on exit
```

---

## 3. Bare-Metal Wi-Fi (`agora-wifi`) & BYO WireGuard VPN (`agora-vpn`)

Never use `nmcli` or `NetworkManager` (`unmanaged-devices=*`).

- **Wi-Fi:** Agora Portal → **Node → Wi-Fi Networks...** or `agora-wifi status --json`.
- **VPN:** Agora Portal → **Node → VPN...** (`/usr/local/sbin/agora-vpn`, profiles in `/var/lib/agora/vpn/`, kill switch + DNS guard via `/etc/dhcpcd.exit-hook`).

---

## 4. Agora Portal, `iroh 2.0.0` (Rust `1.7.0`) & `agora://` URLs

- **Daemon RPC Socket:** `/run/agora/daemon.sock` (`agora-net:agora 0660`)
- **Service Publisher Bridge Socket:** `/run/agora/svc-bridge.sock` (`agora-net:agora 0660`)
- **Published Services Directory:** `/run/agora-services/` (`3770 root:agora-svc`; built-in services isolated in `2750 agora-svc-<slug>:agora-svc` subdirs)
- **Transport:** PyPI **`iroh` `2.0.0`** (wrapping Rust **`1.7.0`**, hybrid PQ `X25519MLKEM768` / `ml-kem` + `noq`) with dual ALPNs: `agora/1` and `agora/svc/1`.
- **Omnibox URLs:** `agora://visit`, `agora://local`, `agora://services/local`, `agora://service/local/<slug>`, `agora://service/<alias-or-ticket>/<slug>`, `agora://crawl`, `agora://mail`, `agora://chat`, `agora://contact`.
- **Templates:** `Universal Client`, `Dedicated Share Host`, `Web Store`, `Community Forum`, `Private Client`.
- **Two-tier blocklist:** `all` (Full Block + FTS5 purge) and `comms` (blocks mail, chat, sites, feeds, bundles, discovery, and `agora/svc/1`).

---

## 5. Built-In Zero-TCP Published Services (11 Services)

All 10 custom services in `/opt/agora/services/agora_*.py` are stdlib-only, zero-JS, strict CSP, and run under dedicated non-login `agora-svc-<slug>` users (supplementary group `agora-svc` only, excluded from `agora`) with `RestrictAddressFamilies=AF_UNIX`, `PrivateNetwork=yes`, and `InaccessiblePaths=` blocking `secret.key` and sibling directories. `agora_services.py` verifies `SO_PEERCRED` peer UIDs on connect.

| Service ID | Slug / Socket | Unit | Storage | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| `demo-service` | `demo` (`demo.sock`) | `nginx.service` | Static Nginx root | Reference zero-TCP static service |
| `agora-paste` | `paste` (`paste/paste.sock`) | `agora-paste.service` | RAM-only | Pastebin (256 KB max, 200 pastes, TTL, POST burn-after-read) |
| `agora-drop` | `drop` (`drop/drop.sock`) | `agora-drop.service` | `/var/lib/agora/drop/{inbox,outbox}` | Upload-only quarantine inbox + public outbox |
| `agora-board` | `board` (`board/board.sock`) | `agora-board.service` | `/var/lib/agora/board/board.db` | Bulletin & barter board |
| `agora-card` | `card` (`card/card.sock`) | `agora-card.service` | Read-only `/var/lib/agora/card/snapshot.json` | Public node card & directory |
| `agora-blog` | `blog` (`blog/blog.sock`) | `agora-blog.service` | `/var/lib/agora/blog/` (ro) | Flat-file Markdown blog + `/feed.xml` Atom feed |
| `agora-gallery` | `gallery` (`gallery/gallery.sock`) | `agora-gallery.service` | `/var/lib/agora/gallery/` (ro) | Raster image grid (no `.svg`) |
| `agora-wiki` | `wiki` (`wiki/wiki.sock`) | `agora-wiki.service` | `/var/lib/agora/wiki/wiki.db` | Markdown wiki with `[[WikiLinks]]` & revisions |
| `agora-poll` | `poll` (`poll/poll.sock`) | `agora-poll.service` | `/var/lib/agora/poll/poll.db` | Anonymous consensus polls |
| `agora-git` | `git` (`git/git.sock`) | `agora-git.service` | `/var/lib/agora/git/` (ro) | Read-only Git viewer |
| `agora-bookmarks` | `links` (`links/links.sock`) | `agora-bookmarks.service` | `/var/lib/agora/bookmarks/bookmarks.db` | Curated linkroll (`agora://`, `http://`, `https://`) |

---

## 6. `Agora-Store` & `bubblewrap` App Sandboxing

- **Network modes:** `none` (offline `bwrap --unshare-net`), `agora-ns` (`agora-connect store-bwrap`), `svc-bridge`, `published-service`.
- **X11 / Nested `Xephyr` isolation:** Default `Shared :0` GUI launches bind `/tmp/.X11-unix/X0`. Pass `--nested-x11 [--xephyr-size 1280x800]` (or set `"nested_x11": true` in `catalog.json`) to isolate a GUI app inside `/usr/bin/Xephyr` with an ephemeral `0600` `XAUTHORITY` cookie, `-nolisten tcp`, `-extension MIT-SHM`, and `--unshare-ipc`. Under Wayland sessions, `agora-launch` omits `DISPLAY` / Xwayland unless `"xwayland": true` is explicitly set.

```bash
agora-store
agora-store-ctl status
agora-launch --dry-run --nested-x11 keepassxc
agora-launch --nested-x11 --xephyr-size 1280x800 keepassxc
```

---

## 7. Local Offline AI Assistant & Local Unix-Socket SearXNG

- **Inference Daemon:** `agora-llm.service` (`agora-llm:agora`, `PrivateNetwork=yes`, `/run/agora-llm/llm.sock`).
- **Voice Pipeline:** PipeWire Whisper STT (`pw-record`, auto-send on stop) + streaming Piper TTS or optional Kokoro-82M (`kokoro-onnx`, 60s idle auto-unload).
- **Docs RAG:** `/opt/agora/assistant/agora_docs_rag.py` indexing `/opt/agora/docs/` into `~/.cache/agora-assistant/docs.db`.
- **Web Search Helper:** `/opt/agora/assistant/agora_web_search.py` queries **local single-user Unix-socket SearXNG** (`agora-searxng.service`, `/run/agora-searxng/searxng.sock` inside `agora-ns`, zero TCP ports, zero query-time `sudo`). Replaces earlier rate-limited DuckDuckGo HTML/Lite scraping.
- **`Web` toggle (default OFF, amber when armed):** Single-shot opt-in search that auto-resets OFF immediately after Send. Results are wrapped inside `<web_results>` delimiters and displayed in a copyable Sources card.

```bash
/usr/local/sbin/agora-llm-ctl status
python3 /opt/agora/assistant/agora_docs_rag.py --search "agora-drop quota"
python3 /opt/agora/assistant/agora_web_search.py "debian trixie backports"
systemctl status agora-searxng.service --no-pager -n 15
```

---

## 8. Isolated Native Wine Runner (`agora-wine` & `agora-wine-gui`)

- **On-Demand Polkit Runtime:** `pkexec /usr/local/sbin/agora-wine-ctl {install-64|install-32-only|install-both|remove}`.
- **Offline by default:** `--unshare-net` always on, `dosdevices/z:` stripped on every run, `D:\` (`/in`) and optional `E:\` (`/out`), disposable RAM-capped `tmpfs` (or `--scratch-disk`), persistent prefixes under `~/.agora-wine-prefixes/<name>`.
- **Display modes:** `Shared :0` (default), `--nested-x11 [--xephyr-size WxH]` (isolated `Xephyr`, `--unshare-ipc`, ephemeral `XAUTHORITY`), or `--no-x11` (CLI only, `--unshare-ipc`).
- **Curated JSON Compatibility Recipes:** `/opt/agora/sandbox/wine-recipes.json` (`root:root 0644`, 8 text-only presets) applied via `--recipe <id>` or the preset bar in `agora-wine-gui`.

```bash
agora-wine --list-recipes
agora-wine --dry-run --nested-x11 --builtin notepad
agora-wine --dry-run --recipe portable-tool-64 ~/Downloads/tool/tool.exe
agora-wine-gui
```

---

## 9. `v0.05` Audit, Feeds, Offline Bundles & Discovery

### One-Command Security Self-Check (`agora-audit`)
- **CLI:** `/usr/local/bin/agora-audit [--json] [--no-color] [--strict]` (read-only). Checks `inet agora_root_cage`, `inet agora_filter`, sysctls, TCP listeners, `catalog.json`, `agora-daemon` exposure/`secret.key`, Track 2 isolation, Wine `dosdevices/z:`, and `iroh` version.
- **Portal GUI:** **Node → Security Audit...** (also in tray menu and right pane). **Full Audit (Admin)** uses `pkexec` via `org.agora.audit.policy`.

### Portal Atom/RSS Feed Subscriptions (`Feeds` Tab)
- Located beside **P2P Mail** with a `#3b82f6` unread dot and tray counter.
- Polls `agora://service/<target>/<slug>/feed.xml` strictly over `/run/agora/svc-bridge.sock` (`agora/svc/1`) and caches plain-text items in `~/.local/share/agora/feeds.db`.
- Hardened stdlib `xml.parsers.expat` parser (DTDs/entities rejected, `512 KiB` cap, UTF-8/ASCII only), plain-text HTML stripping, `3xx` redirect and `agora://ui/` blocking, blocklist (`all`/`comms`) and `Private Client` / offline enforcement.

### Signed Offline Sneakernet Bundles (`.agorapkg`)
- **CLI:** `/usr/local/bin/agora-bundle {export|verify|import}` (and **Node → Offline Bundles (.agorapkg)...**).
- Deterministic gzip-tar (`agorapkg-v1`) with `manifest.json` + 64-byte `manifest.sig` verified first using domain-separated Ed25519 (`AGORA-BUNDLE-v1\x00` via `agora-daemon`'s `bundle_sign` RPC).
- Supports `blog`, `card`, `site`, and `drop-outbox`. Rejects symlinks, hardlinks, tar-slip, duplicates, `.svg`/`.svgz` and disguised SVG content, and bad magic bytes. `card` imports default to `~/.local/share/agora/imported-cards/<shortid>` with zero `+x` bits.

### Opt-In Decentralized `agora-card` Discovery
- **OFF by default; hard-locked OFF in `Private Client` mode.** Manage under **Node → Node Discovery...**.
- Publishes `agora-disc-v1` Ed25519-signed public card summaries (`username`, short `bio`, enabled+QUIC service slugs, `EndpointTicket` — never `.onion` addresses). Config lives in `/var/lib/agora/discovery/config.json` (`0750 agora-net:agora`).
- Uses `agora/1` PEX gossip, optional LAN multicast (`239.255.77.88:44788`), and optional BEP-5 Mainline DHT (off by default; discloses exit IP/UDP port).

```bash
sudo agora-audit
agora-bundle export --kind blog --out ~/Downloads/blog.agorapkg
agora-bundle verify ~/Downloads/blog.agorapkg
```
