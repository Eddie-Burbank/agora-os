# Agora OS

**Your computer. Your data. Your server. Your internet.**

---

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

Agora OS is a sovereign, privacy-focused, Debian-based Linux operating system designed around a simple premise: the internet should live on people's desks, not inside corporate data centers. Built on a lean Debian 13 (Trixie) base with a `trixie-backports` hardware-enablement kernel and the Cinnamon desktop, Agora OS pairs **strict multi-layer host-level network isolation** with a native, tracker-free, cryptographically authenticated peer-to-peer ecosystem—featuring a **general-purpose, air-gapped Service Publisher** with **Tor v3 `.onion` mirroring**, **11 zero-TCP Published Services** (isolated under dedicated system users and anti-squat socket subdirectories), a **standalone `bubblewrap`-sandboxed `Agora-Store`**, an **offline-first local AI assistant & voice stack (`agora-llm.service`) with local Unix-socket SearXNG search**, an **offline `bubblewrap`-isolated Native Wine Runner (`agora-wine`)** with optional nested **`Xephyr`** and JSON compatibility recipes, **one-command `agora-audit`**, **Portal Atom/RSS feed subscriptions**, **signed offline `.agorapkg` sneakernet bundles**, and **opt-in decentralized `agora-card` discovery**.

> **Latest Release — Agora OS `v0.05` (Pre-ISO Freeze)**
>
> **What's New in `v0.05` (Tracks 1–9):**
> 1. **Nested `Xephyr` (`--nested-x11`) & Wayland Guard (`agora-wine`, `agora-launch`):** Optional isolated X11 display backed by `/usr/bin/Xephyr` (`:100`–`:199`, `-nolisten tcp`, `-extension MIT-SHM`, ephemeral `0600` `XAUTHORITY` cookie, `--unshare-ipc`), plus a dynamic display selector in `agora-wine-gui` and hardened `WAYLAND_DISPLAY` handling in `agora-launch`.
> 2. **Per-Service Isolation Off `agora-net` & Anti-Squat Sockets:** All 10 built-in Python Published Services run under dedicated non-login `agora-svc-<slug>` users (excluded from group `agora`), `RestrictAddressFamilies=AF_UNIX`, full `InaccessiblePaths=` isolation, persistent `2750` `/run/agora-services/<slug>/<slug>.sock` subdirectories, and `SO_PEERCRED` verification. `agora-card` reads a public-only `/var/lib/agora/card/snapshot.json` written atomically by `agora-daemon`, and `agora-onion.service` no longer holds write access to `/run/agora-services`.
> 3. **One-Command `agora-audit` CLI & Portal Audit Dialog:** Read-only self-check tool (`/usr/local/bin/agora-audit`, `--json` / `--no-color` / `--strict`) plus **Node → Security Audit...** (`portal/audit_dialog.py`, `org.agora.audit.policy`) verifying firewall cages, sysctls, TCP listeners, `catalog.json`, `agora-daemon` exposure/`secret.key`, Track 2 isolation, Wine `dosdevices/z:` hygiene, and `iroh` version.
> 4. **Post-Quantum Transport Upgrade (`iroh` `2.0.0` / Rust `1.7.0`):** Upgraded `/opt/agora/venv` to PyPI `iroh==2.0.0` bundling Rust `iroh 1.7.0` with hybrid post-quantum `X25519MLKEM768` (`ml-kem`) TLS key exchange and `noq`.
> 5. **Curated Wine JSON Compatibility Recipes (`wine-recipes.json`):** Root-owned text-only allowlist (`/opt/agora/sandbox/wine-recipes.json`, 8 presets) with `--recipe <id>`, `--list-recipes [--json]`, strict schema/env validation (protecting `mscoree`, `mshtml`, `winemenubuilder.exe=`), and a preset selector inside `agora-wine-gui`.
> 6. **Portal Atom/RSS Feed Subscriptions (`Feeds` Tab):** Located directly beside **P2P Mail** with `#3b82f6` unread badge. Polls subscribed peer feeds strictly over `/run/agora/svc-bridge.sock` (`agora/svc/1`), parses XML via hardened stdlib `xml.parsers.expat` (DTD/XXE/CVE-2026-4224 mitigations), strips HTML to plain text, and honors `all`/`comms` blocklists plus `Offline` and `Private Client` modes.
> 7. **Signed Offline Sneakernet Bundles (`.agorapkg`):** Deterministic gzip-tar (`agorapkg-v1`) CLI (`/usr/local/bin/agora-bundle {export|verify|import}`) and **Node → Offline Bundles (.agorapkg)...** dialog using domain-separated Ed25519 signatures (`AGORA-BUNDLE-v1\x00` via `agora-daemon`'s `bundle_sign` RPC), strict tar/gzip/SVG/magic-byte validation, and zero auto-execution.
> 8. **Opt-In Decentralized `agora-card` Discovery:** Strictly OFF by default and hard-locked OFF in `Private Client` mode (**Node → Node Discovery...**). Uses `agora-disc-v1` Ed25519-signed announcements (excluding `.onion` addresses) over `agora/1` PEX gossip, optional LAN multicast (`239.255.77.88:44788`), and optional BEP-5 Mainline DHT.
> 9. **Local AI Assistant, Unix-Socket SearXNG & `catalog.json` Verification:** Includes `agora-llm.service` (Gemma 4 + Whisper + Piper/Kokoro + Schema v2 Docs FTS5 RAG), single-user Unix-socket `agora-searxng.service` (`/run/agora-searxng/searxng.sock`, replacing DuckDuckGo scraping), and automated `catalog.json` auditing (`scripts/audit_catalog.py`).

---

# Core Subsystems Overview

1. **5-Layer Network Cage (`inet agora_root_cage` + `agora-ns`):** Root namespace is loopback-only (`priority -10`, `policy drop`). All external traffic passes through `agora-connect` or scoped `agora-ns` daemons.
2. **Air-Gapped Service Publisher (`agora/svc/1`) & 11 Built-In Services:** Zero-JS stdlib Python services (`paste`, `drop`, `board`, `card`, `blog`, `gallery`, `wiki`, `poll`, `git`, `links`) plus `demo-service`, optionally mirrored onto Tor v3 `.onion` via `agora-onion`.
3. **`Agora-Store` & `bubblewrap` App Sandboxing:** Root-owned `store/catalog.json` allowlist, per-app `$HOME` (`~/.agora-sandboxes/<app-id>`), `DBusActivatable=false` menu overrides, and explicit network modes (`none`, `agora-ns`, `svc-bridge`, `published-service`).
4. **Local AI Assistant & Voice Stack (`agora-llm.service` + `agora-searxng.service`):** CPU-by-default inference over `/run/agora-llm/llm.sock`, PipeWire Whisper STT, streaming Piper/Kokoro TTS, FTS5 Docs RAG, and single-shot amber **`Web`** toggle routed through local Unix-socket SearXNG.
5. **Isolated Native Wine Runner (`agora-wine` + `agora-wine-gui`):** On-demand Polkit 3-tier install (`64-bit Only`, `32-bit Only`, `Both`, `Remove`), disposable RAM-capped `tmpfs` or `--scratch-disk`, named persistent prefixes, `Z:` stripping, optional `--nested-x11`, and 8 curated JSON recipes.
6. **Self-Audit, Feeds, Sneakernet Bundles & Opt-In Discovery:** `agora-audit` (+ Portal `AuditDialog`), `Feeds` tab, `.agorapkg` bundles (`agora-bundle` + `BundleDialog`), and opt-in `agora-card` discovery (`agora_discovery.py` + `DiscoveryDialog`).

---

# Testing & Golden Image Notes

- **Default VM Credentials:** `agora` / `agora` (root password is also `agora` for pre-beta VM testing — change both with `passwd` before real-world use).
- **Dual-VM Testing:** Import the `.ova` twice (`agora-node-a`, `agora-node-b`) and set **MAC Address Policy → Generate new MAC addresses for all network adapters** on both VMs.
- **Automated Verification Suites (`scripts/`):**
  - `sudo agora-audit` — full read-only security self-check
  - `python3 scripts/test_published_services.py` — 28/28 Published Services & `.onion` suite
  - `sudo python3 scripts/test_track2_isolation.py` — 18/18 per-service isolation & anti-squat suite
  - `python3 scripts/test_track4_iroh.py [--peer <ticket>]` — `iroh 2.0.0` (Rust `1.7.0`) interop check
  - `sudo python3 scripts/test_track5_recipes.py` — Wine JSON recipes & tamper-rejection suite
  - `python3 scripts/test_track6_feeds.py` — Atom/RSS XML parser, blocklist, privacy & UI suite
  - `python3 scripts/test_track7_bundles.py` — `.agorapkg` export/verify/import & 14-attack suite
  - `python3 scripts/test_track8_discovery.py` — discovery crypto, replay, rate-limit & `Private Client` suite
  - `python3 scripts/test_v004_dual_node.py --peer <ticket>` — unified dual-node golden-image check

---

# Documentation

- **[`THREAT_MODEL.md`](THREAT_MODEL.md)** — `v0.05` security architecture, trust boundaries, known limitations, and audit targets.
- **[`CONTRIBUTING.md`](CONTRIBUTING.md)** — Dual-VM setup, `agora-connect` workflow, complete `v0.05` repository map, and coding conventions.
- **[`docs/ASSISTANT_GUIDE.md`](docs/ASSISTANT_GUIDE.md)** — RAG-indexed user & assistant manual hosted at `/opt/agora/docs/`.

# License

Licensed under the GNU General Public License v3.0 (GPLv3).
