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