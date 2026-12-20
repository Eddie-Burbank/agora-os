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

agora-os/
├── sandbox/    # Network namespace isolation (agora-ns), nftables firewall, & read-only ~/Public bind mount
├── daemon/     # Python + iroh P2P node & local Unix socket bridge
├── indexer/    # Directory manifest watcher & SQLite FTS5 federated search
├── viewer/     # Unified 3-pane Agora Portal (file tree, sandboxed HTML/CSS/JS viewer, peer chat, & local LLM)
└── scripts/    # Base OS provisioning & Debian live-build ISO automation

---

## Core Components
The Isolation Cage (sandbox/): Moves the host's physical network interface into an isolated Linux network namespace (agora-ns) behind a default-drop nftables firewall. The Cinnamon desktop has no direct route to the internet and communicates with the network strictly over a local Unix socket.

The P2P Daemon (daemon/): Runs as an unprivileged agora-net user inside the cage, exposing /var/lib/agora/public (mounted read-only) over direct, encrypted QUIC streams.

Federated Discovery (indexer/): Lightweight manifest indexing with SQLite FTS5, allowing users and businesses to be discovered without a single centralized server controlling the network.

The Agora Portal (viewer/): A dedicated desktop interface combining your local ~/Public directory, a sandboxed peer browser, peer-to-peer chat, and an offline local LLM assistant for system and Debian help.

Disposable Compatibility: Planned offline, containerized Wine execution for running legacy Windows applications without exposing the host system.

---

## Project Status
[x] Day 0: Lean Debian 13 + Cinnamon golden base

[x] Module 1 (sandbox/): Persistent agora-ns network isolation cage, nftables default-drop firewall, and read-only ~/Public mount

[ ] Module 2 (daemon/): Python + iroh P2P publisher and Unix socket bridge

[ ] Module 3 (indexer/): Manifest watcher and federated SQLite FTS5 search

[ ] Module 4 (viewer/): Unified 3-pane Agora Portal GUI + offline local LLM helper

[ ] Module 5 (scripts/): Automated live-build bootable ISO compilation

---

## License
Licensed under the GNU General Public License v3.0 (GPLv3). Free as in freedom.

