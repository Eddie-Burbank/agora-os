import html
import json
from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QSizePolicy
)

from portal.config import PROFILE_DIR

NODE_SETUP_PATH = PROFILE_DIR / "node_setup.json"
AGORA_ROOT = Path.home() / "Agora"

NODE_TEMPLATES: dict[str, dict] = {
    "universal": {
        "name": "Universal Client",
        "tagline": "Balanced personal desktop node for browsing, sharing, and P2P mail.",
        "node_online": True,
        "chat_online": True,
        "files_preview": [
            "~/Agora/about/index.html  (personal bio card + mail link)",
            "~/Agora/public/README.txt  (drop public files here)",
        ],
    },
    "share_host": {
        "name": "Dedicated Share Host",
        "tagline": "File & media library node with a public folder and a view-only vault.",
        "node_online": True,
        "chat_online": False,
        "files_preview": [
            "~/Agora/shares/README.txt  (downloadable public shares)",
            "~/Agora/vault/.agora-meta.json  (downloadable: false)",
            "~/Agora/vault/README.txt  (view-only showcase folder)",
        ],
    },
    "web_store": {
        "name": "Web Store",
        "tagline": "Independent storefront using [SITE] collapsing and orders@/support@ mail links.",
        "node_online": True,
        "chat_online": True,
        "files_preview": [
            "~/Agora/my-store/.agora-site.json  (collapses as [SITE] my-store)",
            "~/Agora/my-store/catalog.json  (editable product catalog JSON)",
            "~/Agora/my-store/index.html  (self-contained dark storefront + mail buttons)",
        ],
    },
    "private_client": {
        "name": "Private Client",
        "tagline": "Browse-only stealth posture — sharing and incoming comms turned off.",
        "node_online": False,
        "chat_online": False,
        "files_preview": [
            "(No folders or files created)",
        ],
    },
}


def load_node_setup() -> dict:
    defaults = {
        "show_welcome_on_startup": True,
        "template_id": "universal",
        "template_applied": False,
    }
    if not NODE_SETUP_PATH.exists():
        return defaults
    try:
        raw = json.loads(NODE_SETUP_PATH.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            defaults.update({k: raw[k] for k in defaults if k in raw})
    except Exception:
        pass
    if defaults["template_id"] not in NODE_TEMPLATES:
        defaults["template_id"] = "universal"
    return defaults


def save_node_setup(setup: dict) -> None:
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    NODE_SETUP_PATH.write_text(json.dumps(setup, indent=2), encoding="utf-8")


def template_display_name(template_id: str) -> str:
    return NODE_TEMPLATES.get(template_id, NODE_TEMPLATES["universal"])["name"]


def _write_file(
    rel_path: str,
    content: str,
    overwrite: bool,
    created: list[str],
    skipped: list[str],
) -> None:
    dest = AGORA_ROOT / rel_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not overwrite:
        skipped.append(rel_path)
        return
    dest.write_text(content, encoding="utf-8")
    created.append(rel_path)


def _mail_target(ticket: str, mail_address: str, username: str) -> str:
    # Prefer full ticket so un-saved visitors can compose orders directly.
    return ticket.strip() or mail_address.strip() or username.strip()


def _build_root_index_html(template_id: str, username: str, mail_address: str, ticket: str) -> str:
    safe_user = html.escape(username or "citizen")
    safe_addr = html.escape(mail_address or username or "citizen")
    t_name = html.escape(template_display_name(template_id))
    safe_target = html.escape(_mail_target(ticket, mail_address, username))

    if template_id == "share_host":
        links = (
            f"<p><a style='color:#35a854;' href='agora://visit/{safe_target}/shares/README.txt'>shares/</a> — public downloadable archive</p>"
            f"<p><a style='color:#35a854;' href='agora://visit/{safe_target}/vault/README.txt'>vault/</a> — view-only showcase (.agora-meta.json)</p>"
        )
    elif template_id == "web_store":
        links = (
            f"<p><a style='color:#35a854;' href='agora://visit/{safe_target}/my-store/index.html'>Open Storefront ([SITE] my-store)</a></p>"
            f"<p><a style='color:#35a854;' href='agora://mail/{safe_target}/orders'>Message orders@</a> &nbsp;|&nbsp; "
            f"<a style='color:#35a854;' href='agora://mail/{safe_target}/support'>Message support@</a></p>"
        )
    else:
        links = (
            f"<p><a style='color:#35a854;' href='agora://visit/{safe_target}/about/index.html'>About this node</a> &nbsp;|&nbsp; "
            f"<a style='color:#35a854;' href='agora://mail/{safe_target}/main'>Send P2P Mail</a></p>"
        )

    return (
        "<!doctype html>\n"
        "<html lang='en'><head><meta charset='utf-8'>"
        f"<title>{safe_user} — Agora Node</title></head>\n"
        "<body style='background:#121212;color:#e0e0e0;font-family:sans-serif;padding:28px;max-width:720px;'>\n"
        f"<h1 style='color:#35a854;margin-bottom:4px;'>{safe_user}</h1>\n"
        f"<p style='color:#888888;font-family:monospace;margin-top:0;'>{safe_addr} &middot; {t_name}</p>\n"
        "<hr style='border:0;border-top:1px solid #2e2e2e;margin:18px 0;'>\n"
        f"{links}\n"
        "</body></html>\n"
    )


def _build_store_html(username: str, mail_address: str, ticket: str, catalog: list[dict]) -> str:
    safe_user = html.escape(username or "Agora Merchant")
    safe_addr = html.escape(mail_address or username or "merchant")
    safe_target = html.escape(_mail_target(ticket, mail_address, username))
    catalog_inline = json.dumps(catalog, indent=2).replace("</", "<\\/")

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{safe_user} — Store</title>
<style>
  body {{ background:#121212; color:#e0e0e0; font-family:sans-serif; padding:24px; max-width:820px; }}
  h1 {{ color:#35a854; margin-bottom:4px; }}
  .sub {{ color:#888888; font-family:monospace; font-size:12px; margin-bottom:20px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(220px, 1fr)); gap:14px; }}
  .card {{ background:#1a1a1a; border:1px solid #2e2e2e; padding:14px; }}
  .price {{ color:#35a854; font-weight:bold; font-family:monospace; }}
  a.btn {{ display:inline-block; margin-top:10px; padding:6px 10px; background:#222222;
           color:#e0e0e0; border:1px solid #35a854; text-decoration:none; font-size:12px; }}
  a.btn:hover {{ background:#2b593f; color:#ffffff; }}
  .bar {{ margin-top:22px; padding-top:14px; border-top:1px solid #2e2e2e; font-size:12px; color:#999999; }}
</style>
</head>
<body>
  <h1>{safe_user} Shop</h1>
  <div class="sub">{safe_addr} &middot; Direct P2P Merchant Node</div>
  <div id="items" class="grid"></div>
  <div class="bar">
    Questions? <a style="color:#35a854;" href="agora://mail/{safe_target}/support">Message support@</a>
    &nbsp;|&nbsp; Orders route directly to <code style="color:#e0e0e0;">orders@</code> via signed P2P dead-drop.
  </div>
  <script type="application/json" id="catalog-data">{catalog_inline}</script>
  <script>
    const items = JSON.parse(document.getElementById('catalog-data').textContent || '[]');
    const host = document.getElementById('items');
    for (const item of items) {{
      const card = document.createElement('div');
      card.className = 'card';
      const title = document.createElement('h3');
      title.style.margin = '0 0 6px 0';
      title.textContent = item.name;
      const desc = document.createElement('p');
      desc.style.cssText = 'color:#b0b0b0;font-size:12px;margin:0 0 10px 0;';
      desc.textContent = item.description;
      const price = document.createElement('div');
      price.className = 'price';
      price.textContent = item.price + ' (' + item.status + ')';
      const btn = document.createElement('a');
      btn.className = 'btn';
      btn.href = 'agora://mail/{safe_target}/orders';
      btn.textContent = 'Order via orders@';
      card.append(title, desc, price, btn);
      host.appendChild(card);
    }}
  </script>
</body>
</html>
"""


def apply_node_template(
    template_id: str,
    username: str,
    mail_address: str,
    ticket: str,
    create_root_index: bool = False,
    overwrite: bool = False,
) -> tuple[list[str], list[str], tuple[bool, bool]]:
    if template_id not in NODE_TEMPLATES:
        raise ValueError(f"Unknown template: {template_id}")

    tmpl = NODE_TEMPLATES[template_id]
    AGORA_ROOT.mkdir(parents=True, exist_ok=True)
    created: list[str] = []
    skipped: list[str] = []

    if template_id == "universal":
        safe_user = html.escape(username or "citizen")
        safe_addr = html.escape(mail_address or username or "citizen")
        safe_target = html.escape(_mail_target(ticket, mail_address, username))
        _write_file(
            "about/index.html",
            "<!doctype html>\n<html><head><meta charset='utf-8'><title>About</title></head>\n"
            "<body style='background:#121212;color:#e0e0e0;font-family:sans-serif;padding:24px;'>\n"
            f"<h2 style='color:#35a854;'>{safe_user}</h2>\n"
            f"<p style='color:#888;font-family:monospace;'>{safe_addr}</p>\n"
            "<p>Personal Agora node. Edit <code>~/Agora/about/index.html</code> to customize this page.</p>\n"
            f"<p><a style='color:#35a854;' href='agora://mail/{safe_target}/main'>Send a signed P2P message</a></p>\n"
            "</body></html>\n",
            overwrite,
            created,
            skipped,
        )
        _write_file(
            "public/README.txt",
            "Public Agora Folder\n"
            "-------------------\n"
            "Files placed here are indexed into FTS5 and downloadable by peers.\n"
            "Add a .agora-meta.json file with {\"downloadable\": false} to mark a folder view-only.\n",
            overwrite,
            created,
            skipped,
        )

    elif template_id == "share_host":
        _write_file(
            "shares/README.txt",
            "Dedicated Share Host — Public Archive\n"
            "-------------------------------------\n"
            "Drop documents, images, PDFs, audio, or video files in this folder.\n"
            "Peers can browse this tree directly and stream or download files over QUIC.\n",
            overwrite,
            created,
            skipped,
        )
        _write_file(
            "vault/.agora-meta.json",
            json.dumps({"downloadable": False}, indent=2) + "\n",
            overwrite,
            created,
            skipped,
        )
        _write_file(
            "vault/README.txt",
            "View-Only Vault\n"
            "---------------\n"
            "This folder includes .agora-meta.json (downloadable: false).\n"
            "Visitors can read or stream items here inside Agora Portal without Download controls.\n",
            overwrite,
            created,
            skipped,
        )

    elif template_id == "web_store":
        catalog = [
            {
                "id": "item-001",
                "name": "Example Print Pack",
                "price": "$25 AUD",
                "status": "In Stock",
                "description": "Edit my-store/catalog.json and inline catalog-data in index.html to list your own items.",
            },
            {
                "id": "item-002",
                "name": "Custom Commission Slot",
                "price": "$80 AUD",
                "status": "Open",
                "description": "Clicking Order opens P2P Mail pre-addressed to this node's orders@ mailbox.",
            },
        ]
        _write_file(
            "my-store/.agora-site.json",
            json.dumps({"template": "web_store", "name": f"{username or 'Agora'} Shop"}, indent=2) + "\n",
            overwrite,
            created,
            skipped,
        )
        _write_file(
            "my-store/catalog.json",
            json.dumps(catalog, indent=2) + "\n",
            overwrite,
            created,
            skipped,
        )
        _write_file(
            "my-store/index.html",
            _build_store_html(username, mail_address, ticket, catalog),
            overwrite,
            created,
            skipped,
        )

    if create_root_index and template_id != "private_client":
        _write_file(
            "index.html",
            _build_root_index_html(template_id, username, mail_address, ticket),
            overwrite,
            created,
            skipped,
        )

    return created, skipped, (bool(tmpl["node_online"]), bool(tmpl["chat_online"]))


class NodeTemplateDialog(QDialog):
    """Lets users pick a node role preset, inspect exact effects, and scaffold ~/Agora."""

    def __init__(self, current_template_id: str = "universal", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Agora Node Templates")
        self.resize(680, 520)
        self._selected_id = current_template_id if current_template_id in NODE_TEMPLATES else "universal"
        self._cards: dict[str, QFrame] = {}
        self._radios: dict[str, QRadioButton] = {}

        layout = QVBoxLayout(self)

        title = QLabel("CHOOSE NODE TEMPLATE")
        title.setObjectName("sectionHeader")
        layout.addWidget(title)

        sub = QLabel(
            "Templates configure your Sharing / Comms presence posture and optionally scaffold "
            "starter folders in ~/Agora. Existing files are kept safe unless overwrite is checked."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet("color:#999999;font-size:12px;")
        layout.addWidget(sub)

        grid = QGridLayout()
        grid.setSpacing(10)
        self._btn_group = QButtonGroup(self)

        for idx, (tid, meta) in enumerate(NODE_TEMPLATES.items()):
            card = QFrame()
            card.setObjectName("templateCard")
            c_layout = QVBoxLayout(card)
            c_layout.setContentsMargins(10, 10, 10, 10)

            rb = QRadioButton(meta["name"])
            rb.setStyleSheet("font-weight:bold;color:#e0e0e0;border:none;")
            rb.toggled.connect(lambda checked, key=tid: checked and self._select(key))
            self._btn_group.addButton(rb)
            self._radios[tid] = rb
            self._cards[tid] = card

            tag = QLabel(meta["tagline"])
            tag.setWordWrap(True)
            tag.setStyleSheet("color:#b0b0b0;font-size:11px;border:none;")

            n_txt = "ON" if meta["node_online"] else "OFF"
            c_txt = "ACCEPTING" if meta["chat_online"] else "DND"
            posture = QLabel(f"Sharing: {n_txt}   |   Comms: {c_txt}")
            posture.setStyleSheet("color:#35a854;font-family:monospace;font-size:11px;border:none;")

            c_layout.addWidget(rb)
            c_layout.addWidget(tag, 1)
            c_layout.addWidget(posture)
            grid.addWidget(card, idx // 2, idx % 2)

        layout.addLayout(grid)

        lbl_prev = QLabel("TEMPLATE PREVIEW")
        lbl_prev.setObjectName("sectionHeader")
        layout.addWidget(lbl_prev)

        self.preview_box = QTextEdit()
        self.preview_box.setReadOnly(True)
        self.preview_box.setMaximumHeight(120)
        layout.addWidget(self.preview_box)

        self.chk_root_index = QCheckBox(
            "Create root ~/Agora/index.html (unchecked keeps missing-index directory listing active)"
        )
        self.chk_overwrite = QCheckBox("Overwrite existing starter files if they already exist")
        layout.addWidget(self.chk_root_index)
        layout.addWidget(self.chk_overwrite)

        btns = QHBoxLayout()
        btns.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        self.btn_apply = QPushButton("Apply Template")
        self.btn_apply.clicked.connect(self.accept)
        btns.addWidget(btn_cancel)
        btns.addWidget(self.btn_apply)
        layout.addLayout(btns)

        self._radios[self._selected_id].setChecked(True)
        self._select(self._selected_id)

    def _select(self, tid: str):
        self._selected_id = tid
        for key, card in self._cards.items():
            card.setProperty("selected", key == tid)
            card.style().unpolish(card)
            card.style().polish(card)

        meta = NODE_TEMPLATES[tid]
        n_txt = "ONLINE" if meta["node_online"] else "OFFLINE"
        c_txt = "ACCEPTING" if meta["chat_online"] else "DND"
        lines = [
            f"Role:     {meta['name']}",
            f"Presence: Node Sharing = {n_txt}   |   Chat / Comms = {c_txt}",
            "Files:",
        ]
        for entry in meta["files_preview"]:
            lines.append(f"  - {entry}")
        if tid == "web_store":
            lines.append("")
            lines.append(
                "Note: index.html embeds catalog-data inline for offline QWebEngine viewing; "
                "catalog.json sits hidden inside [SITE] my-store for easy editing."
            )
        self.preview_box.setPlainText("\n".join(lines))

        is_priv = tid == "private_client"
        self.chk_root_index.setEnabled(not is_priv)
        self.chk_overwrite.setEnabled(not is_priv)
        if is_priv:
            self.chk_root_index.setChecked(False)
            self.chk_overwrite.setChecked(False)

    def result_options(self) -> tuple[str, bool, bool]:
        return (
            self._selected_id,
            self.chk_root_index.isChecked(),
            self.chk_overwrite.isChecked(),
        )


class WelcomeDialog(QDialog):
    """Non-modal Mint/Parrot-style Getting Started guide for Agora Portal."""

    action_requested = pyqtSignal(str)
    startup_toggled = pyqtSignal(bool)

    def __init__(self, show_on_startup: bool = True, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Welcome to Agora")
        self.resize(780, 600)
        self.setMinimumSize(700, 560)

        layout = QVBoxLayout(self)

        # Header banner
        banner = QFrame()
        banner.setStyleSheet("background-color:#181818;border:1px solid #2e2e2e;padding:10px;")
        b_layout = QVBoxLayout(banner)
        b_layout.setContentsMargins(12, 10, 12, 10)
        h_title = QLabel("Welcome to Agora OS")
        h_title.setStyleSheet("font-size:20px;font-weight:bold;color:#35a854;border:none;")
        h_sub = QLabel("Your desktop, your data, no data centres. All peer traffic stays inside agora-ns over encrypted QUIC.")
        h_sub.setWordWrap(True)
        h_sub.setStyleSheet("color:#b0b0b0;font-size:12px;border:none;")
        self.identity_lbl = QLabel("Identity: loading...")
        self.identity_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.identity_lbl.setStyleSheet("color:#e0e0e0;font-family:monospace;font-size:11px;border:none;margin-top:4px;")
        b_layout.addWidget(h_title)
        b_layout.addWidget(h_sub)
        b_layout.addWidget(self.identity_lbl)
        layout.addWidget(banner)

        tabs = QTabWidget()

        # Tab 1: First Steps
        steps_tab = QWidget()
        steps_grid = QGridLayout(steps_tab)
        steps_grid.setSpacing(10)
        steps_grid.setContentsMargins(12, 14, 12, 14)

        actions = [
            ("1. Edit Profile & Avatar", "Set your handle, bio, and avatar published to peers.", "edit_profile"),
            ("2. Choose Node Template", "Pick Universal Client, Share Host, Web Store, or Private Client.", "templates"),
            ("3. Copy Ticket & Mail", "Share your EndpointTicket so friends can pair with you.", "copy_ticket"),
            ("4. Add a Contact / Peer", "Paste a friend's ticket, fetch their profile, and assign a petname.", "add_contact"),
            ("5. Open ~/Agora Folder", "Drop sites, PDFs, audio, or video files into your shared folder.", "open_folder"),
            ("6. Reindex Local Files", "Refresh SQLite FTS5 after adding or editing files in ~/Agora.", "reindex"),
        ]
        for idx, (label, desc, key) in enumerate(actions):
            box = QFrame()
            box.setStyleSheet("background-color:#1a1a1a;border:1px solid #2e2e2e;")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(10, 10, 10, 10)
            bl.setSpacing(6)
            btn = QPushButton(label)
            btn.clicked.connect(lambda _c=False, k=key: self.action_requested.emit(k))
            d_lbl = QLabel(desc)
            d_lbl.setWordWrap(True)
            d_lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            d_lbl.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.MinimumExpanding)
            d_lbl.setMinimumHeight(36)
            d_lbl.setStyleSheet("color:#999999;font-size:11px;border:none;")
            bl.addWidget(btn)
            bl.addWidget(d_lbl, 1)
            steps_grid.addWidget(box, idx // 2, idx % 2)
        for row in range(3):
            steps_grid.setRowMinimumHeight(row, 96)

        tabs.addTab(steps_tab, "First Steps")

        # Tab 2: Quick Guide
        guide_tab = QWidget()
        g_layout = QVBoxLayout(guide_tab)
        guide_box = QTextEdit()
        guide_box.setReadOnly(True)
        guide_box.setHtml(
            "<div style='color:#e0e0e0;font-family:sans-serif;line-height:1.5;'>"
            "<h3 style='color:#35a854;margin-top:4px;'>Agora:// Links &amp; Petnames</h3>"
            "<p>Save a friend's ticket once in <b>Contacts &amp; Blocks</b> and assign a petname "
            "(for example <code>nodeb</code>). Visit them directly with <code>nodeb/b-shop/index.html</code> "
            "or browse their entire shared tree under the left-pane <b>Peer</b> tab.</p>"
            "<h3 style='color:#35a854;'>Signed P2P Mail &amp; Mailboxes</h3>"
            "<p>Messages are Ed25519-signed dead-drops delivered over QUIC. Route them into tags like "
            "<code>orders@alias</code> or pick a preset from the <b>Box:</b> dropdown. Offline/DND peers "
            "stay queued and auto-retry every 60 seconds.</p>"
            "<h3 style='color:#35a854;'>View-Only &amp; Collapsed Sites</h3>"
            "<p>Any folder containing <code>{\"downloadable\": false}</code> in <code>.agora-meta.json</code> "
            "disables Downloads and external player buttons. Any folder containing <code>index.html</code> or "
            "<code>.agora-site.json</code> collapses neatly into a single <code>[SITE]</code> entry.</p>"
            "<h3 style='color:#35a854;'>Network Isolation</h3>"
            "<p>All peer networking runs inside the isolated <code>agora-ns</code> namespace via "
            "<code>agora-daemon</code>; the Portal desktop itself never touches the open internet directly.</p>"
            "</div>"
        )
        g_layout.addWidget(guide_box)
        tabs.addTab(guide_tab, "Quick Guide")

        layout.addWidget(tabs, 1)

        footer = QHBoxLayout()
        self.chk_startup = QCheckBox("Show this dialog at startup")
        self.chk_startup.setChecked(show_on_startup)
        self.chk_startup.toggled.connect(self.startup_toggled.emit)
        btn_tmpl = QPushButton("Node Templates...")
        btn_tmpl.clicked.connect(lambda: self.action_requested.emit("templates"))
        btn_close = QPushButton("Start Using Agora")
        btn_close.clicked.connect(self.close)
        footer.addWidget(self.chk_startup)
        footer.addStretch()
        footer.addWidget(btn_tmpl)
        footer.addWidget(btn_close)
        layout.addLayout(footer)

    def update_identity(self, username: str, mail_address: str, template_name: str):
        addr = mail_address or username or "loading..."
        self.identity_lbl.setText(f"Identity: {addr}   |   Template: {template_name}")