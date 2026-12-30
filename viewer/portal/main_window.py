import base64
import ctypes
import os
import shutil
import subprocess
from pathlib import Path, PurePosixPath

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QIcon, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QPushButton,
    QSplitter,
    QSystemTrayIcon,
    QTabWidget,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from portal.browser_tab import BrowserTab
from portal.chat_tab import ChatTab
from portal.config import PROFILE_DIR
from portal.contacts_tab import ContactsTab
from portal.ipc import run_daemon_async
from portal.feeds_tab import FeedsTab
from portal.mail_tab import MailTab
from portal.media_bridge import MediaBridge, detect_external_player
from portal.sites_mod_tab import SitesModTab
from portal.wifi_dialog import WifiDialog
from portal.vpn_dialog import VpnDialog, _VpnCmdWorker
from portal.services_dialog import ServicesDialog
from portal.backup_dialog import BackupDialog
from portal.audit_dialog import AuditDialog
from portal.bundle_dialog import BundleDialog
from portal.discovery_dialog import DiscoveryDialog
from portal.onboarding import (
    AGORA_ROOT,
    NodeTemplateDialog,
    WelcomeDialog,
    apply_node_template,
    load_node_setup,
    save_node_setup,
    template_display_name,
)
from portal.profile import (
    ProfileDialog,
    default_username,
    get_avatar_path,
    load_profile,
    save_profile,
)

HIDDEN_META_FILES = {".agora-meta.json", ".agora-site.json"}


def _make_dot_icon(color_hex: str = "#3b82f6", size: int = 10) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(color_hex))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(1, 1, size - 2, size - 2)
    painter.end()
    return QIcon(pm)


PORTAL_LOGO_CANDIDATES = (
    Path(__file__).resolve().parent.parent / "assets" / "agora-logo.png",
    Path("/usr/share/icons/hicolor/256x256/apps/agora-portal.png"),
)


def _load_portal_logo_pixmap() -> QPixmap:
    for p in PORTAL_LOGO_CANDIDATES:
        if p.is_file():
            pm = QPixmap(str(p))
            if not pm.isNull():
                return pm
    return QPixmap()


def _make_portal_tray_icon(unread: bool = False) -> QIcon:
    base_pm = _load_portal_logo_pixmap()
    icon = QIcon()

    for size in (24, 32, 48, 64):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        if not base_pm.isNull():
            scaled = base_pm.scaled(
                size,
                size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            painter.drawPixmap((size - scaled.width()) // 2, (size - scaled.height()) // 2, scaled)
        else:
            painter.setBrush(QColor("#111111"))
            painter.setPen(QPen(QColor("#35a854"), 2))
            painter.drawRoundedRect(2, 2, size - 4, size - 4, 5, 5)
            font = QFont("monospace", int(size * 0.52), QFont.Weight.Bold)
            painter.setFont(font)
            painter.setPen(QColor("#35a854"))
            painter.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, "A")

        if unread:
            dot_sz = max(8, int(size * 0.30))
            painter.setBrush(QColor("#3b82f6"))
            painter.setPen(QPen(QColor("#111111"), 1.5))
            painter.drawEllipse(size - dot_sz - 1, 1, dot_sz, dot_sz)

        painter.end()
        icon.addPixmap(pm)

    return icon


def _set_x11_skip_taskbar(win_id: int, skip_pager: bool = False) -> bool:
    """Ask the X11 window manager (Muffin/Cinnamon) to omit this window from the panel taskbar."""
    if not win_id or not os.environ.get("DISPLAY"):
        return False
    try:
        libx11 = ctypes.cdll.LoadLibrary("libX11.so.6")
    except OSError:
        return False

    class _XClientMessageData(ctypes.Union):
        _fields_ = [
            ("b", ctypes.c_char * 20),
            ("s", ctypes.c_short * 10),
            ("l", ctypes.c_long * 5),
        ]

    class _XClientMessageEvent(ctypes.Structure):
        _fields_ = [
            ("type", ctypes.c_int),
            ("serial", ctypes.c_ulong),
            ("send_event", ctypes.c_int),
            ("display", ctypes.c_void_p),
            ("window", ctypes.c_ulong),
            ("message_type", ctypes.c_ulong),
            ("format", ctypes.c_int),
            ("data", _XClientMessageData),
        ]

    class _XEvent(ctypes.Union):
        _fields_ = [
            ("type", ctypes.c_int),
            ("xclient", _XClientMessageEvent),
            ("pad", ctypes.c_long * 24),
        ]

    libx11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    libx11.XOpenDisplay.restype = ctypes.c_void_p
    libx11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    libx11.XDefaultRootWindow.restype = ctypes.c_ulong
    libx11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    libx11.XInternAtom.restype = ctypes.c_ulong
    libx11.XSendEvent.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_int,
        ctypes.c_long,
        ctypes.POINTER(_XEvent),
    ]
    libx11.XSendEvent.restype = ctypes.c_int
    libx11.XFlush.argtypes = [ctypes.c_void_p]
    libx11.XFlush.restype = ctypes.c_int
    libx11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    libx11.XCloseDisplay.restype = ctypes.c_int

    dpy = libx11.XOpenDisplay(None)
    if not dpy:
        return False
    try:
        root = libx11.XDefaultRootWindow(dpy)
        wm_state = libx11.XInternAtom(dpy, b"_NET_WM_STATE", 0)
        skip_tb = libx11.XInternAtom(dpy, b"_NET_WM_STATE_SKIP_TASKBAR", 0)
        skip_pg = libx11.XInternAtom(dpy, b"_NET_WM_STATE_SKIP_PAGER", 0) if skip_pager else 0

        ev = _XEvent()
        ev.xclient.type = 33  # ClientMessage
        ev.xclient.serial = 0
        ev.xclient.send_event = 1
        ev.xclient.display = dpy
        ev.xclient.window = int(win_id)
        ev.xclient.message_type = wm_state
        ev.xclient.format = 32
        ev.xclient.data.l[0] = 1  # _NET_WM_STATE_ADD
        ev.xclient.data.l[1] = skip_tb
        ev.xclient.data.l[2] = skip_pg
        ev.xclient.data.l[3] = 1  # Normal application source
        ev.xclient.data.l[4] = 0

        mask = (1 << 20) | (1 << 19)  # SubstructureRedirectMask | SubstructureNotifyMask
        libx11.XSendEvent(dpy, root, 0, mask, ctypes.byref(ev))
        libx11.XFlush(dpy)
        return True
    finally:
        libx11.XCloseDisplay(dpy)


class AgoraPortal(QMainWindow):
    def __init__(self, start_hidden: bool = False, start_fullscreen: bool = False):
        super().__init__()
        self.setWindowTitle("Agora Portal")
        self.resize(1340, 790)
        self.my_endpoint_id = ""
        self.my_ticket = ""
        self.my_mail_address = ""
        self._raw_local_files: list[str] = []
        self._raw_peer_files: list[str] = []
        self._tree_peer: dict | None = None
        self._contacts_cache: list[dict] = []
        self._peers_cache: list[dict] = []
        self._daemon_avatar_bytes: bytes | None = None
        self._presence_synced = False
        self._unread_dot_icon = _make_dot_icon("#3b82f6", 10)
        self._mod_dot_icon = _make_dot_icon("#e06c3a", 10)
        self._tray_icon_normal = _make_portal_tray_icon(unread=False)
        self._tray_icon_unread = _make_portal_tray_icon(unread=True)
        self._mail_unread = 0
        self._feeds_unread = 0
        self._chat_unread = 0
        self._mod_attention = 0
        self._welcome_dlg: WelcomeDialog | None = None
        self._welcome_pending = True
        self._really_quit = False
        self._cleaned_up = False
        self._was_fullscreen = bool(start_fullscreen)
        self._tray: QSystemTrayIcon | None = None
        self._tray_act_mail = None
        self._tray_act_feeds = None
        self._tray_act_chat = None
        self._tray_act_mod = None
        self._tray_act_vpn = None
        self._vpn_status: dict = {}
        self._vpn_poll_busy = False
        self._workers: list = []
        self.profile = load_profile()
        self.node_setup = load_node_setup()

        self.setWindowIcon(self._tray_icon_normal)

        self._media_bridge = MediaBridge()
        self._media_bridge.start()
        self.external_player = detect_external_player()

        self._build_menu_bar()
        self._build_ui()
        self._setup_tray()
        self._setup_shortcuts()
        self._apply_profile_ui()
        self.refresh_status()
        self.refresh_local_files()
        self.mail_tab.refresh_mail()
        self.feeds_tab.refresh_feeds(silent=True)
        self.contacts_tab.refresh_all()
        self.sites_mod_tab.refresh_sites(silent=True)
        self.refresh_vpn_status()
        self._vpn_timer = QTimer(self)
        self._vpn_timer.setInterval(15000)
        self._vpn_timer.timeout.connect(self.refresh_vpn_status)
        self._vpn_timer.start()

        if not start_hidden:
            QTimer.singleShot(450, self._maybe_show_welcome)

    def _setup_shortcuts(self):
        self._sc_fullscreen = QShortcut(QKeySequence("F11"), self)
        self._sc_fullscreen.activated.connect(self.toggle_fullscreen)

    def _setup_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            # Retry once after 3s in case autostart ran slightly before Cinnamon's systray mounted
            QTimer.singleShot(3000, self._retry_tray_init)
            return
        self._init_tray_icon()

    def _retry_tray_init(self):
        if self._tray is None and QSystemTrayIcon.isSystemTrayAvailable():
            self._init_tray_icon()

    def _init_tray_icon(self):
        tray = QSystemTrayIcon(self._tray_icon_normal, self)
        tray.setToolTip("Agora Portal — Ready")

        menu = QMenu()
        act_open = menu.addAction("Open Agora Portal")
        act_open.triggered.connect(lambda: self.present_window())
        menu.setDefaultAction(act_open)

        menu.addSeparator()
        act_files = menu.addAction("Files & Media")
        act_files.triggered.connect(lambda: self._open_to_tab(self.browser_tab))

        self._tray_act_mail = menu.addAction("P2P Mail")
        self._tray_act_mail.triggered.connect(lambda: self._open_to_tab(self.mail_tab))

        self._tray_act_feeds = menu.addAction("Feeds")
        self._tray_act_feeds.triggered.connect(lambda: self._open_to_tab(self.feeds_tab))

        self._tray_act_chat = menu.addAction("Live Chat")
        self._tray_act_chat.triggered.connect(lambda: self._open_to_tab(self.chat_tab))

        self._tray_act_mod = menu.addAction("Moderation")
        self._tray_act_mod.triggered.connect(lambda: self._open_to_tab(self.sites_mod_tab))

        act_wifi = menu.addAction("Wi-Fi Networks...")
        act_wifi.triggered.connect(self.open_wifi_dialog)
        self._tray_act_vpn = menu.addAction("VPN Tunnel...")
        self._tray_act_vpn.triggered.connect(self.open_vpn_dialog)
        act_audit = menu.addAction("Security Audit...")
        act_audit.triggered.connect(self.open_audit_dialog)

        menu.addSeparator()
        act_quit = menu.addAction("Quit Agora Portal")
        act_quit.triggered.connect(self.quit_portal)

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray = tray
        self._update_tray_badge()

    def _on_tray_activated(self, reason):
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            if self.isVisible() and not self.isMinimized() and self.isActiveWindow():
                self.hide()
            else:
                self.present_window()

    def _open_to_tab(self, tab_widget: QWidget):
        self.center_tabs.setCurrentWidget(tab_widget)
        self.present_window()

    def _update_tray_badge(self):
        if self._tray is None:
            return
        total = self._mail_unread + self._feeds_unread + self._chat_unread + self._mod_attention
        self._tray.setIcon(self._tray_icon_unread if total > 0 else self._tray_icon_normal)
        if total > 0:
            parts = []
            if self._mail_unread:
                parts.append(f"{self._mail_unread} mail")
            if self._feeds_unread:
                parts.append(f"{self._feeds_unread} feed")
            if self._chat_unread:
                parts.append(f"{self._chat_unread} chat")
            if self._mod_attention:
                parts.append(f"{self._mod_attention} mod")
            self._tray.setToolTip(f"Agora Portal — {', '.join(parts)} pending")
        else:
            self._tray.setToolTip("Agora Portal — Online")

        if self._tray_act_mail is not None:
            self._tray_act_mail.setText(
                f"P2P Mail ({self._mail_unread})" if self._mail_unread > 0 else "P2P Mail"
            )
        if self._tray_act_feeds is not None:
            self._tray_act_feeds.setText(
                f"Feeds ({self._feeds_unread})" if self._feeds_unread > 0 else "Feeds"
            )
        if self._tray_act_chat is not None:
            self._tray_act_chat.setText(
                f"Live Chat ({self._chat_unread})" if self._chat_unread > 0 else "Live Chat"
            )
        if self._tray_act_mod is not None:
            self._tray_act_mod.setText(
                f"Moderation ({self._mod_attention})" if self._mod_attention > 0 else "Moderation"
            )
        if self._tray_act_vpn is not None:
            vst = str(self._vpn_status.get("state", "disconnected"))
            if vst == "connected":
                prof = self._vpn_status.get("active_profile") or "wg0"
                self._tray_act_vpn.setText(f"VPN: {prof} (ON)")
            elif vst == "killswitch_lockdown":
                self._tray_act_vpn.setText("VPN: LOCKDOWN")
            else:
                self._tray_act_vpn.setText("VPN Tunnel... (OFF)")

    def _apply_skip_taskbar(self):
        if QApplication.platformName() == "xcb" and self.isVisible():
            _set_x11_skip_taskbar(int(self.winId()))

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._apply_skip_taskbar)
        QTimer.singleShot(80, self._apply_skip_taskbar)

    def present_window(self, fullscreen: bool = False):
        if fullscreen:
            self._was_fullscreen = True
        if self.isMinimized():
            self.showNormal()
        if self._was_fullscreen:
            self.showFullScreen()
        else:
            self.showMaximized()
        self.raise_()
        self.activateWindow()
        QTimer.singleShot(50, self._apply_skip_taskbar)
        if self._welcome_pending:
            QTimer.singleShot(250, self._maybe_show_welcome)

    def toggle_fullscreen(self):
        if self.isFullScreen():
            self._was_fullscreen = False
            self.showMaximized()
        else:
            self._was_fullscreen = True
            self.showFullScreen()
        QTimer.singleShot(50, self._apply_skip_taskbar)

    def handle_external_command(self, payload: dict):
        cmd = str(payload.get("cmd", "")).strip().lower()
        fs = bool(payload.get("fullscreen", False))
        if cmd == "noop":
            return
        if cmd == "quit":
            self.quit_portal()
            return
        if cmd == "open_url":
            url = str(payload.get("url", "")).strip()
            self.present_window(fullscreen=fs)
            if url:
                self.browser_tab.handle_agora_url(url)
            return
        self.present_window(fullscreen=fs)

    def cleanup_resources(self):
        if self._cleaned_up:
            return
        self._cleaned_up = True
        if self._welcome_dlg is not None:
            self._welcome_dlg.close()
        if self._tray is not None:
            self._tray.hide()
        self._media_bridge.stop()
        self.feeds_tab.stop_polling()
        self.chat_tab.stop_polling()
        self.sites_mod_tab.stop_polling()
        if hasattr(self, "_vpn_timer"):
            self._vpn_timer.stop()

    def quit_portal(self):
        self._really_quit = True
        self.cleanup_resources()
        self.close()
        QApplication.quit()

    def closeEvent(self, event):
        if not self._really_quit and self._tray is not None and self._tray.isVisible():
            event.ignore()
            if self._welcome_dlg is not None:
                self._welcome_dlg.hide()
            self.hide()
            self.log("[UI] Minimized to tray (click tray or launcher to reopen instantly; Ctrl+Q to quit).")
            return
        self.cleanup_resources()
        super().closeEvent(event)

    def log(self, msg: str):
        self.log_box.append(msg)

    def _build_menu_bar(self):
        menu = self.menuBar().addMenu("Node")
        act_welcome = menu.addAction("Getting Started...")
        act_welcome.triggered.connect(self.open_getting_started)
        act_tmpl = menu.addAction("Node Templates...")
        act_tmpl.triggered.connect(self.open_node_templates)
        act_mod = menu.addAction("Site Moderation Overview")
        act_mod.triggered.connect(lambda: self._open_to_tab(self.sites_mod_tab))
        act_wifi = menu.addAction("Wi-Fi Networks...")
        act_wifi.triggered.connect(self.open_wifi_dialog)
        act_vpn = menu.addAction("VPN Tunnel...")
        act_vpn.triggered.connect(self.open_vpn_dialog)
        act_backup = menu.addAction("Backup & Restore Identity...")
        act_backup.triggered.connect(self.open_backup_dialog)
        act_svcs = menu.addAction("Published Services...")
        act_svcs.triggered.connect(self.open_services_dialog)
        act_audit = menu.addAction("Security Audit...")
        act_audit.triggered.connect(self.open_audit_dialog)
        act_bundle = menu.addAction("Offline Bundles (.agorapkg)...")
        act_bundle.triggered.connect(self.open_bundle_dialog)
        act_disc = menu.addAction("Node Discovery...")
        act_disc.triggered.connect(self.open_discovery_dialog)
        menu.addSeparator()
        act_open_dir = menu.addAction("Open ~/Agora Folder")
        act_open_dir.triggered.connect(self.open_agora_folder)
        act_reindex = menu.addAction("Reindex Local Files")
        act_reindex.triggered.connect(self.reindex_local)
        menu.addSeparator()
        act_fs = menu.addAction("Toggle Fullscreen (F11)")
        act_fs.triggered.connect(self.toggle_fullscreen)
        act_hide = menu.addAction("Hide to Tray")
        act_hide.triggered.connect(self.close)
        menu.addSeparator()
        act_quit = menu.addAction("Quit")
        act_quit.setShortcut("Ctrl+Q")
        act_quit.triggered.connect(self.quit_portal)

    def _build_ui(self):
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # --- LEFT PANE: Local / Peer Folder Trees & Peer Crawler ---
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)

        self.left_tabs = QTabWidget()

        local_tab = QWidget()
        local_layout = QVBoxLayout(local_tab)
        local_layout.setContentsMargins(6, 6, 6, 6)

        self.local_tree = QTreeWidget()
        self.local_tree.setHeaderHidden(True)
        self.local_tree.itemClicked.connect(self.open_local_file)
        local_layout.addWidget(self.local_tree, 1)

        self.chk_show_site_files = QCheckBox("Show site internal files")
        self.chk_show_site_files.setToolTip(
            "When unchecked, folders containing index.html or .agora-site.json collapse into [SITE]"
        )
        self.chk_show_site_files.toggled.connect(self._populate_local_tree)
        local_layout.addWidget(self.chk_show_site_files)

        btn_reindex = QPushButton("Reindex Local Files")
        btn_reindex.clicked.connect(self.reindex_local)
        local_layout.addWidget(btn_reindex)
        self.left_tabs.addTab(local_tab, "Local")

        peer_tab = QWidget()
        peer_layout = QVBoxLayout(peer_tab)
        peer_layout.setContentsMargins(6, 6, 6, 6)

        peer_pick_row = QHBoxLayout()
        self.peer_tree_combo = QComboBox()
        self.peer_tree_combo.setMinimumWidth(120)
        btn_load_peer = QPushButton("Load")
        btn_load_peer.clicked.connect(self.load_selected_peer_tree)
        peer_pick_row.addWidget(self.peer_tree_combo, 1)
        peer_pick_row.addWidget(btn_load_peer)
        peer_layout.addLayout(peer_pick_row)

        self.peer_tree_status = QLabel("Pick a peer and click Load.")
        self.peer_tree_status.setWordWrap(True)
        self.peer_tree_status.setStyleSheet("color:#888888;font-size:11px;")
        peer_layout.addWidget(self.peer_tree_status)

        self.peer_tree = QTreeWidget()
        self.peer_tree.setHeaderHidden(True)
        self.peer_tree.itemClicked.connect(self.open_peer_tree_file)
        peer_layout.addWidget(self.peer_tree, 1)

        self.chk_show_peer_site_files = QCheckBox("Show site internal files")
        self.chk_show_peer_site_files.toggled.connect(self._populate_peer_tree)
        peer_layout.addWidget(self.chk_show_peer_site_files)
        self.left_tabs.addTab(peer_tab, "Peer")

        left_layout.addWidget(self.left_tabs, 1)

        lbl_crawl = QLabel("CRAWL REMOTE PEER")
        lbl_crawl.setObjectName("sectionHeader")
        left_layout.addWidget(lbl_crawl)

        self.crawl_input = QLineEdit()
        self.crawl_input.setPlaceholderText("Paste peer ticket or saved alias...")
        left_layout.addWidget(self.crawl_input)

        btn_crawl = QPushButton("Crawl & Index Peer")
        btn_crawl.clicked.connect(self.crawl_peer)
        left_layout.addWidget(btn_crawl)

        btn_crawl_page = QPushButton("Crawl All Links on Page")
        left_layout.addWidget(btn_crawl_page)

        # --- CENTER PANE: Tabs (Files & Media | P2P Mail | Live Chat | Contacts & Blocks) ---
        self.center_tabs = QTabWidget()

        self.browser_tab = BrowserTab(self._media_bridge.port, self.external_player)
        self.browser_tab.log_message.connect(self.log)
        self.browser_tab.activate_tab.connect(lambda: self.center_tabs.setCurrentWidget(self.browser_tab))
        btn_crawl_page.clicked.connect(self.browser_tab.crawl_all_on_page)
        self.center_tabs.addTab(self.browser_tab, "Files & Media")

        self.mail_tab = MailTab(username=self.profile.get("username") or default_username())
        self.mail_tab.log_message.connect(self.log)
        self.mail_tab.activate_tab.connect(lambda: self.center_tabs.setCurrentWidget(self.mail_tab))
        self.mail_tab.unread_count_changed.connect(self._update_mail_tab_badge)
        self.center_tabs.addTab(self.mail_tab, "P2P Mail")

        self.feeds_tab = FeedsTab(is_private_client=self._is_private_client_template())
        self.feeds_tab.log_message.connect(self.log)
        self.feeds_tab.unread_count_changed.connect(self._update_feeds_tab_badge)
        self.feeds_tab.open_agora_url.connect(self._open_feed_url_in_portal)
        self.center_tabs.addTab(self.feeds_tab, "Feeds")

        self.chat_tab = ChatTab(username=self.profile.get("username") or default_username())
        self.chat_tab.log_message.connect(self.log)
        self.chat_tab.activate_tab.connect(lambda: self.center_tabs.setCurrentWidget(self.chat_tab))
        self.chat_tab.unread_count_changed.connect(self._update_chat_tab_badge)
        self.center_tabs.addTab(self.chat_tab, "Live Chat")
        self.center_tabs.currentChanged.connect(
            lambda _idx: self.chat_tab.set_tab_active(self.center_tabs.currentWidget() is self.chat_tab)
        )

        self.contacts_tab = ContactsTab()
        self.contacts_tab.log_message.connect(self.log)
        self.center_tabs.addTab(self.contacts_tab, "Contacts & Blocks")

        self.sites_mod_tab = SitesModTab()
        self.sites_mod_tab.log_message.connect(self.log)
        self.sites_mod_tab.attention_count_changed.connect(self._update_mod_tab_badge)
        self.sites_mod_tab.open_site_requested.connect(self.browser_tab.open_local_path)
        self.sites_mod_tab.blocklist_changed.connect(self.contacts_tab.refresh_all)
        self.sites_mod_tab.open_blocklist_requested.connect(self._open_blocklist_tab)
        self.center_tabs.addTab(self.sites_mod_tab, "Moderation")
        self.center_tabs.currentChanged.connect(
            lambda _idx: self.center_tabs.currentWidget() is self.sites_mod_tab
            and self.sites_mod_tab.refresh_sites(silent=True)
        )

        # Cross-tab signal wiring (zero circular imports)
        self.browser_tab.mail_requested.connect(self.mail_tab.compose_to)
        self.browser_tab.save_contact_requested.connect(self.contacts_tab.open_save_contact_dialog)
        self.browser_tab.block_node_requested.connect(self.contacts_tab.open_block_dialog)
        self.browser_tab.browse_peer_requested.connect(self.load_peer_tree_for)

        self.mail_tab.save_contact_requested.connect(self.contacts_tab.open_save_contact_dialog)
        self.mail_tab.block_node_requested.connect(self.contacts_tab.open_block_dialog)

        self.contacts_tab.visit_target.connect(self.browser_tab.handle_agora_url)
        self.contacts_tab.crawl_target.connect(self.browser_tab.crawl_ticket)
        self.contacts_tab.mail_target.connect(self.mail_tab.compose_to)
        self.contacts_tab.directory_changed.connect(self._on_directory_changed)

        self.browser_tab.chat_requested.connect(self.chat_tab.join_target)
        self.chat_tab.mail_requested.connect(self.mail_tab.compose_to)
        self.chat_tab.save_contact_requested.connect(self.contacts_tab.open_save_contact_dialog)
        self.chat_tab.block_node_requested.connect(self.contacts_tab.open_block_dialog)

        # --- RIGHT PANE: Profile, Presence, Node Identity & Activity Log ---
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)

        lbl_node = QLabel("NODE IDENTITY")
        lbl_node.setObjectName("sectionHeader")
        right_layout.addWidget(lbl_node)

        profile_row = QHBoxLayout()
        self.avatar_label = QLabel("AG")
        self.avatar_label.setFixedSize(64, 64)
        self.avatar_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.avatar_label.setStyleSheet(
            "background-color:#1a1a1a;border:1px solid #35a854;"
            "color:#35a854;font-weight:bold;font-size:18px;"
        )
        identity_col = QVBoxLayout()
        self.username_label = QLabel(default_username())
        self.username_label.setTextFormat(Qt.TextFormat.PlainText)
        self.username_label.setStyleSheet("font-weight:bold;font-size:15px;color:#35a854;")
        self.mail_addr_label = QLabel("")
        self.mail_addr_label.setTextFormat(Qt.TextFormat.PlainText)
        self.mail_addr_label.setStyleSheet("font-size:12px;color:#e0e0e0;font-family:monospace;")
        self.template_label = QLabel("")
        self.template_label.setStyleSheet("font-size:11px;color:#35a854;font-family:monospace;")
        self.status_label = QLabel("Connecting to daemon...")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("font-size:11px;color:#999999;")
        identity_col.addWidget(self.username_label)
        identity_col.addWidget(self.mail_addr_label)
        identity_col.addWidget(self.template_label)
        identity_col.addWidget(self.status_label)
        identity_col.addStretch()
        profile_row.addWidget(self.avatar_label)
        profile_row.addLayout(identity_col, 1)
        right_layout.addLayout(profile_row)

        self.bio_label = QLabel()
        self.bio_label.setTextFormat(Qt.TextFormat.PlainText)
        self.bio_label.setWordWrap(True)
        right_layout.addWidget(self.bio_label)

        id_btns = QHBoxLayout()
        btn_copy_mail = QPushButton("Copy Mail")
        btn_copy_mail.clicked.connect(self.copy_mail_address)
        btn_copy_ticket = QPushButton("Copy Ticket")
        btn_copy_ticket.clicked.connect(self.copy_ticket)
        btn_edit_profile = QPushButton("Edit Profile")
        btn_edit_profile.clicked.connect(self.edit_profile)
        id_btns.addWidget(btn_copy_mail)
        id_btns.addWidget(btn_copy_ticket)
        id_btns.addWidget(btn_edit_profile)
        right_layout.addLayout(id_btns)

        lbl_presence = QLabel("PRESENCE")
        lbl_presence.setObjectName("sectionHeader")
        right_layout.addWidget(lbl_presence)

        self.chk_node_online = QCheckBox("Node Sharing: Online")
        self.chk_node_online.toggled.connect(self._on_presence_toggled)
        self.chk_chat_online = QCheckBox("Chat / Comms: Accepting")
        self.chk_chat_online.toggled.connect(self._on_presence_toggled)
        self.presence_hint = QLabel()
        self.presence_hint.setStyleSheet("color:#888888;font-size:11px;")
        right_layout.addWidget(self.chk_node_online)
        right_layout.addWidget(self.chk_chat_online)
        right_layout.addWidget(self.presence_hint)
        
        lbl_vpn = QLabel("VPN TUNNEL")
        lbl_vpn.setObjectName("sectionHeader")
        right_layout.addWidget(lbl_vpn)

        vpn_row = QHBoxLayout()
        self.vpn_status_label = QLabel("VPN: Checking...")
        self.vpn_status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.vpn_status_label.setStyleSheet("color:#888888;font-size:11px;font-family:monospace;")
        btn_vpn = QPushButton("VPN...")
        btn_vpn.clicked.connect(self.open_vpn_dialog)
        vpn_row.addWidget(self.vpn_status_label, 1)
        vpn_row.addWidget(btn_vpn)
        right_layout.addLayout(vpn_row)

        btn_audit = QPushButton("Security Audit...")
        btn_audit.clicked.connect(self.open_audit_dialog)
        right_layout.addWidget(btn_audit)

        lbl_log = QLabel("ACTIVITY LOG")
        lbl_log.setObjectName("sectionHeader")
        right_layout.addWidget(lbl_log)

        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        right_layout.addWidget(self.log_box, 1)

        splitter.addWidget(left_widget)
        splitter.addWidget(self.center_tabs)
        splitter.addWidget(right_widget)
        splitter.setSizes([250, 800, 290])

        self.setCentralWidget(splitter)
        self._update_template_label()

    # --- Onboarding & Node Templates ---
    def _update_template_label(self):
        t_name = template_display_name(self.node_setup.get("template_id", "universal"))
        self.template_label.setText(f"Template: {t_name}")
        if self._welcome_dlg is not None:
            self._welcome_dlg.update_identity(
                self.profile.get("username") or default_username(),
                self.my_mail_address,
                t_name,
            )

    def _maybe_show_welcome(self):
        if not self._welcome_pending or not self.isVisible():
            return
        self._welcome_pending = False
        if self.node_setup.get("show_welcome_on_startup", True):
            self.open_getting_started()

    def open_getting_started(self):
        if self._welcome_dlg is None:
            dlg = WelcomeDialog(
                show_on_startup=bool(self.node_setup.get("show_welcome_on_startup", True)),
                parent=self,
            )
            dlg.action_requested.connect(self._on_welcome_action)
            dlg.startup_toggled.connect(self._on_welcome_startup_toggled)
            dlg.finished.connect(lambda _r: setattr(self, "_welcome_dlg", None))
            self._welcome_dlg = dlg
        self._update_template_label()
        self._welcome_dlg.show()
        self._welcome_dlg.raise_()
        self._welcome_dlg.activateWindow()

    def _on_welcome_startup_toggled(self, checked: bool):
        self.node_setup["show_welcome_on_startup"] = bool(checked)
        save_node_setup(self.node_setup)

    def _on_welcome_action(self, action: str):
        if action == "edit_profile":
            self.edit_profile()
        elif action == "templates":
            self.open_node_templates()
        elif action == "copy_ticket":
            self.copy_ticket()
        elif action == "add_contact":
            self.center_tabs.setCurrentWidget(self.contacts_tab)
            self.contacts_tab.open_save_contact_dialog({"ticket": ""})
        elif action == "open_folder":
            self.open_agora_folder()
        elif action == "reindex":
            self.reindex_local()

    def open_node_templates(self):
        dlg = NodeTemplateDialog(self.node_setup.get("template_id", "universal"), self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        tid, create_root_index, overwrite = dlg.result_options()
        try:
            created, skipped, (node_on, chat_on) = apply_node_template(
                tid,
                self.profile.get("username") or default_username(),
                self.my_mail_address,
                self.my_ticket,
                create_root_index=create_root_index,
                overwrite=overwrite,
            )
        except Exception as e:
            self.log(f"[ERR] Template apply failed: {e}")
            return

        self.node_setup["template_id"] = tid
        self.node_setup["template_applied"] = True
        save_node_setup(self.node_setup)
        self._update_template_label()
        self.feeds_tab.set_private_client(self._is_private_client_template())
        run_daemon_async(
            self._workers,
            {"cmd": "disc_set_private", "private_client": self._is_private_client_template()},
            lambda _r: None,
        )

        # Sync presence posture live on daemon
        self.profile["node_online"] = node_on
        self.profile["chat_online"] = chat_on
        self.chk_node_online.blockSignals(True)
        self.chk_chat_online.blockSignals(True)
        self.chk_node_online.setChecked(node_on)
        self.chk_chat_online.setChecked(chat_on)
        self.chk_node_online.blockSignals(False)
        self.chk_chat_online.blockSignals(False)
        save_profile(self.profile)
        self._update_presence_hint()
        run_daemon_async(
            self._workers,
            {"cmd": "set_presence", "node_online": node_on, "chat_online": chat_on},
            self._on_presence_ack,
        )

        t_name = template_display_name(tid)
        self.log(f"[TEMPLATE] Applied '{t_name}' ({len(created)} created, {len(skipped)} kept).")
        if created:
            self.reindex_local()
        else:
            self.refresh_local_files()
        self.sites_mod_tab.refresh_sites(silent=True)

    def open_wifi_dialog(self):
        dlg = WifiDialog(self)
        dlg.log_message.connect(self.log)
        dlg.exec()
        
    def open_vpn_dialog(self):
        dlg = VpnDialog(self)
        dlg.log_message.connect(self.log)
        dlg.status_changed.connect(self._apply_vpn_status)
        dlg.exec()
        self.refresh_vpn_status()

    def open_backup_dialog(self):
        short_id = (getattr(self.browser_tab, "my_endpoint_id", "") or "")[:8]
        dlg = BackupDialog(short_id=short_id, parent=self)
        dlg.identity_restored.connect(self._on_identity_restored)
        dlg.exec()

    def _on_identity_restored(self, resp: dict):
        short_id = str(resp.get("short_id") or "")
        self.log(f"[BACKUP] Restored node identity agora@{short_id}. Refreshing Portal...")
        self.refresh_status()
        self.refresh_local_files()
        if hasattr(self, "sites_mod_tab") and hasattr(self.sites_mod_tab, "refresh_sites"):
            self.sites_mod_tab.refresh_sites(silent=True)
        for tab_name, fn_name in (
            ("mail_tab", "refresh_mail"),
            ("contacts_tab", "refresh_all"),
            ("contacts_tab", "refresh_contacts"),
        ):
            tab = getattr(self, tab_name, None)
            fn = getattr(tab, fn_name, None) if tab is not None else None
            if callable(fn):
                try:
                    fn()
                except TypeError:
                    pass

    def open_services_dialog(self):
        short_id = (getattr(self.browser_tab, "my_endpoint_id", "") or "")[:8]
        dlg = ServicesDialog(short_id=short_id, parent=self)
        dlg.log_message.connect(self.log)
        dlg.open_service_requested.connect(self._open_service_url_in_portal)
        dlg.exec()

    def open_audit_dialog(self):
        dlg = AuditDialog(self)
        dlg.exec()

    def open_bundle_dialog(self):
        dlg = BundleDialog(self)
        dlg.exec()

    def open_discovery_dialog(self):
        dlg = DiscoveryDialog(private_client=self._is_private_client_template(), parent=self)
        dlg.log_message.connect(self.log)
        dlg.open_service_requested.connect(self._open_service_url_in_portal)
        dlg.save_contact_requested.connect(self.contacts_tab.open_save_contact_dialog)
        dlg.block_node_requested.connect(self.contacts_tab.open_block_dialog)
        dlg.exec()

    def _open_service_url_in_portal(self, url: str):
        self._open_to_tab(self.browser_tab)
        for attr in ("navigate", "load_url", "open_url"):
            fn = getattr(self.browser_tab, attr, None)
            if callable(fn):
                fn(url)
                return
        self.log(f"[SERVICES] Open in browser: {url}")

    def refresh_vpn_status(self):
        if self._vpn_poll_busy:
            return
        self._vpn_poll_busy = True
        worker = _VpnCmdWorker(["status", "--json"], timeout=10)

        def _on_done(resp: dict):
            self._vpn_poll_busy = False
            if worker in self._workers:
                self._workers.remove(worker)
            worker.wait(500)
            if resp.get("ok"):
                self._apply_vpn_status(resp)

        worker.done.connect(_on_done)
        self._workers.append(worker)
        worker.start()

    def _apply_vpn_status(self, resp: dict):
        self._vpn_status = dict(resp)
        st = str(resp.get("state", "disconnected"))
        ks = bool(resp.get("kill_switch_armed"))
        if st == "connected":
            prof = resp.get("active_profile") or "wg0"
            hs_ok = bool(resp.get("handshake_ok"))
            ks_tag = "KS" if ks else "no KS"
            color = "#35a854" if hs_ok else "#e5b567"
            self.vpn_status_label.setText(f"ON: {prof} ({ks_tag})")
            self.vpn_status_label.setStyleSheet(f"color:{color};font-size:11px;font-family:monospace;")
        elif st == "killswitch_lockdown":
            self.vpn_status_label.setText("LOCKDOWN (Kill Switch)")
            self.vpn_status_label.setStyleSheet("color:#e5b567;font-size:11px;font-family:monospace;")
        else:
            self.vpn_status_label.setText("OFF (Clearnet)")
            self.vpn_status_label.setStyleSheet("color:#888888;font-size:11px;font-family:monospace;")
        self._update_tray_badge()

    def open_agora_folder(self):
        AGORA_ROOT.mkdir(parents=True, exist_ok=True)
        opener = shutil.which("xdg-open")
        if not opener:
            self.log(f"[INFO] Shared folder path: {AGORA_ROOT} (xdg-open not found)")
            return
        try:
            subprocess.Popen(
                [opener, str(AGORA_ROOT)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            self.log(f"[OK] Opened {AGORA_ROOT}")
        except Exception as e:
            self.log(f"[ERR] Could not open {AGORA_ROOT}: {e}")

    def _is_private_client_template(self) -> bool:
        tid = str(self.node_setup.get("template_id") or "").strip().lower()
        tname = template_display_name(tid).strip().lower()
        return ("private" in tid) or ("private client" in tname)

    def _open_feed_url_in_portal(self, url: str):
        self._open_to_tab(self.browser_tab)
        self.browser_tab.handle_agora_url(url)

    def _update_feeds_tab_badge(self, unread: int):
        self._feeds_unread = max(0, int(unread))
        idx = self.center_tabs.indexOf(self.feeds_tab)
        if idx >= 0:
            if self._feeds_unread > 0:
                self.center_tabs.setTabIcon(idx, self._unread_dot_icon)
                self.center_tabs.setTabText(idx, f"Feeds ({self._feeds_unread})")
            else:
                self.center_tabs.setTabIcon(idx, QIcon())
                self.center_tabs.setTabText(idx, "Feeds")
        self._update_tray_badge()

    def _update_mail_tab_badge(self, unread: int):
        self._mail_unread = max(0, int(unread))
        idx = self.center_tabs.indexOf(self.mail_tab)
        if idx >= 0:
            if self._mail_unread > 0:
                self.center_tabs.setTabIcon(idx, self._unread_dot_icon)
                self.center_tabs.setTabText(idx, f"P2P Mail ({self._mail_unread})")
            else:
                self.center_tabs.setTabIcon(idx, QIcon())
                self.center_tabs.setTabText(idx, "P2P Mail")
        self._update_tray_badge()

    def _update_chat_tab_badge(self, unread: int):
        self._chat_unread = max(0, int(unread))
        idx = self.center_tabs.indexOf(self.chat_tab)
        if idx >= 0:
            if self._chat_unread > 0:
                self.center_tabs.setTabIcon(idx, self._unread_dot_icon)
                self.center_tabs.setTabText(idx, f"Live Chat ({self._chat_unread})")
            else:
                self.center_tabs.setTabIcon(idx, QIcon())
                self.center_tabs.setTabText(idx, "Live Chat")
        self._update_tray_badge()

    def _update_mod_tab_badge(self, count: int):
        self._mod_attention = max(0, int(count))
        idx = self.center_tabs.indexOf(self.sites_mod_tab)
        if idx >= 0:
            if self._mod_attention > 0:
                self.center_tabs.setTabIcon(idx, self._mod_dot_icon)
                self.center_tabs.setTabText(idx, f"Moderation ({self._mod_attention})")
            else:
                self.center_tabs.setTabIcon(idx, QIcon())
                self.center_tabs.setTabText(idx, "Moderation")
        self._update_tray_badge()

    def _open_blocklist_tab(self):
        self.center_tabs.setCurrentWidget(self.contacts_tab)
        self.contacts_tab.subtabs.setCurrentIndex(2)

    def _on_directory_changed(self, contacts: list, peers: list):
        self._contacts_cache = list(contacts)
        self._peers_cache = list(peers)
        self.mail_tab.set_directory(contacts, peers)
        self.feeds_tab.set_directory(contacts, peers)
        self.browser_tab.set_directory(contacts, peers)
        self.mail_tab.refresh_mail(silent=True)
        self._refresh_peer_tree_combo()
        self.chat_tab.set_directory(contacts, peers)

    def _refresh_peer_tree_combo(self):
        prev = self.peer_tree_combo.currentData()
        prev_ticket = prev.get("ticket") if isinstance(prev, dict) else ""

        self.peer_tree_combo.blockSignals(True)
        self.peer_tree_combo.clear()
        seen: set[str] = {self.my_endpoint_id} if self.my_endpoint_id else set()

        for c in sorted(self._contacts_cache, key=lambda x: x.get("alias", "").lower()):
            eid = c.get("endpoint_id", "")
            ticket = c.get("ticket", "")
            if not ticket or eid in seen:
                continue
            seen.add(eid)
            alias = c.get("alias") or eid[:8]
            self.peer_tree_combo.addItem(f"@{alias}", {"ticket": ticket, "label": alias, "endpoint_id": eid})

        for p in self._peers_cache:
            eid = p.get("endpoint_id", "")
            ticket = p.get("ticket", "")
            if not ticket or eid in seen or p.get("block_scope") == "all":
                continue
            seen.add(eid)
            lbl = p.get("handle") or eid[:10]
            self.peer_tree_combo.addItem(f"~{lbl}", {"ticket": ticket, "label": lbl, "endpoint_id": eid})

        if prev_ticket:
            for i in range(self.peer_tree_combo.count()):
                d = self.peer_tree_combo.itemData(i)
                if isinstance(d, dict) and d.get("ticket") == prev_ticket:
                    self.peer_tree_combo.setCurrentIndex(i)
                    break
        self.peer_tree_combo.blockSignals(False)

    # --- Profile & Presence Sync ---
    def _apply_profile_ui(self):
        username = self.profile.get("username") or default_username()
        bio = self.profile.get("bio", "").strip()
        self.username_label.setText(username)
        self.mail_tab.set_username(username)
        self.chat_tab.set_username(username)
        if self.my_mail_address:
            self.mail_addr_label.setText(self.my_mail_address)

        if bio:
            self.bio_label.setText(bio)
            self.bio_label.setStyleSheet("color:#c8c8c8;font-size:12px;")
        else:
            self.bio_label.setText("No bio set yet.")
            self.bio_label.setStyleSheet("color:#777777;font-size:12px;font-style:italic;")

        pm = QPixmap()
        if self._daemon_avatar_bytes:
            pm.loadFromData(self._daemon_avatar_bytes)
        else:
            av = get_avatar_path(self.profile)
            if av:
                pm = QPixmap(str(av))

        if not pm.isNull():
            self.avatar_label.setPixmap(
                pm.scaled(
                    62,
                    62,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        else:
            self.avatar_label.clear()
            self.avatar_label.setText((username[:2] or "AG").upper())

        node_on = bool(self.profile.get("node_online", True))
        chat_on = bool(self.profile.get("chat_online", True))
        self.chk_node_online.blockSignals(True)
        self.chk_chat_online.blockSignals(True)
        self.chk_node_online.setChecked(node_on)
        self.chk_chat_online.setChecked(chat_on)
        self.chk_node_online.blockSignals(False)
        self.chk_chat_online.blockSignals(False)
        self._update_presence_hint()
        self._update_template_label()

    def _update_presence_hint(self):
        n_txt = "ON" if self.profile.get("node_online", True) else "OFF"
        c_txt = "ON" if self.profile.get("chat_online", True) else "DND"
        sync = "live on daemon" if self._presence_synced else "local"
        self.presence_hint.setText(f"Sharing: {n_txt}  |  Comms: {c_txt}  ({sync})")

    def _push_local_profile_to_daemon(self):
        payload: dict = {
            "cmd": "set_profile",
            "username": self.profile.get("username") or default_username(),
            "bio": self.profile.get("bio", ""),
        }
        av = get_avatar_path(self.profile)
        if av:
            payload["avatar_b64"] = base64.b64encode(av.read_bytes()).decode("ascii")
            payload["avatar_ext"] = av.suffix.lower()

        def _on_migrated(resp):
            if resp.get("ok"):
                self.my_mail_address = resp.get("mail_address", self.my_mail_address)
                self.mail_tab.set_identity(self.my_endpoint_id, self.my_ticket, self.my_mail_address)
                self._apply_profile_ui()
                self.log(f"[PROFILE] Synced existing local profile to daemon ({self.my_mail_address}).")

        run_daemon_async(self._workers, payload, _on_migrated)
        run_daemon_async(
            self._workers,
            {
                "cmd": "set_presence",
                "node_online": bool(self.profile.get("node_online", True)),
                "chat_online": bool(self.profile.get("chat_online", True)),
            },
            lambda r: self._on_presence_ack(r, silent=True),
        )

    def _on_presence_ack(self, resp: dict, silent: bool = False):
        if resp.get("ok"):
            self._presence_synced = True
            self.profile["node_online"] = bool(resp.get("node_online", True))
            self.profile["chat_online"] = bool(resp.get("chat_online", True))
            save_profile(self.profile)
            self._update_presence_hint()
            if not silent:
                n_state = "ONLINE" if self.profile["node_online"] else "OFFLINE"
                c_state = "ACCEPTING" if self.profile["chat_online"] else "DND"
                self.log(f"[PRESENCE] Live on daemon -> Node={n_state} Chat={c_state}")
        else:
            self.log(f"[ERR] Presence sync failed: {resp.get('error')}")

    def _on_presence_toggled(self):
        self.profile["node_online"] = self.chk_node_online.isChecked()
        self.profile["chat_online"] = self.chk_chat_online.isChecked()
        save_profile(self.profile)
        self._update_presence_hint()
        run_daemon_async(
            self._workers,
            {
                "cmd": "set_presence",
                "node_online": self.profile["node_online"],
                "chat_online": self.profile["chat_online"],
            },
            self._on_presence_ack,
        )

    def edit_profile(self):
        dlg = ProfileDialog(self.profile, get_avatar_path(self.profile), self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        username, bio = dlg.result_fields()
        self.profile["username"] = username
        self.profile["bio"] = bio

        daemon_payload: dict = {"cmd": "set_profile", "username": username, "bio": bio}

        if dlg.avatar_cleared:
            old = get_avatar_path(self.profile)
            if old:
                old.unlink(missing_ok=True)
            self.profile["avatar_file"] = ""
            self._daemon_avatar_bytes = None
            daemon_payload["clear_avatar"] = True
        elif dlg.pending_avatar_bytes and dlg.pending_avatar_ext:
            PROFILE_DIR.mkdir(parents=True, exist_ok=True)
            old = get_avatar_path(self.profile)
            if old:
                old.unlink(missing_ok=True)
            dest_name = f"avatar{dlg.pending_avatar_ext}"
            (PROFILE_DIR / dest_name).write_bytes(dlg.pending_avatar_bytes)
            self.profile["avatar_file"] = dest_name
            self._daemon_avatar_bytes = dlg.pending_avatar_bytes
            daemon_payload["avatar_b64"] = base64.b64encode(dlg.pending_avatar_bytes).decode("ascii")
            daemon_payload["avatar_ext"] = dlg.pending_avatar_ext

        save_profile(self.profile)
        self._apply_profile_ui()

        def _on_saved(resp):
            if resp.get("ok"):
                self.my_mail_address = resp.get("mail_address", self.my_mail_address)
                self.mail_tab.set_identity(self.my_endpoint_id, self.my_ticket, self.my_mail_address)
                self._apply_profile_ui()
                self.log(f"[PROFILE] Saved & published to daemon ({self.my_mail_address}).")
            else:
                self.log(f"[ERR] Daemon profile sync failed: {resp.get('error')}")

        run_daemon_async(self._workers, daemon_payload, _on_saved)

    # --- Daemon Status, Shared Tree Builder (Local + Peer) & Actions ---
    def refresh_status(self):
        def _on_status(resp):
            if not resp.get("ok"):
                self.status_label.setText(f"Daemon offline: {resp.get('error')}")
                self.log(f"[ERR] {resp.get('error')}")
                return
            self.my_endpoint_id = resp.get("endpoint_id", "")
            self.my_ticket = resp.get("ticket", "")
            self.my_mail_address = resp.get("mail_address", "")

            self.browser_tab.set_identity(self.my_endpoint_id, self.my_ticket)
            self.mail_tab.set_identity(self.my_endpoint_id, self.my_ticket, self.my_mail_address)
            self.contacts_tab.set_identity(self.my_endpoint_id)
            self.chat_tab.set_identity(self.my_endpoint_id, self.my_ticket)

            daemon_is_default = (
                resp.get("username", "agora") == "agora"
                and not resp.get("bio")
                and not resp.get("avatar_b64")
            )
            local_has_custom = (
                self.profile.get("username", "agora") != "agora"
                or bool(self.profile.get("bio"))
                or bool(get_avatar_path(self.profile))
            )

            if daemon_is_default and local_has_custom:
                self._push_local_profile_to_daemon()
            else:
                self.profile["username"] = resp.get("username") or self.profile["username"]
                self.profile["bio"] = resp.get("bio", "")
                self.profile["node_online"] = bool(resp.get("node_online", True))
                self.profile["chat_online"] = bool(resp.get("chat_online", True))
                if resp.get("avatar_b64"):
                    try:
                        self._daemon_avatar_bytes = base64.b64decode(resp["avatar_b64"])
                    except Exception:
                        self._daemon_avatar_bytes = None
                self._presence_synced = True
                save_profile(self.profile)
                self._apply_profile_ui()

            run_daemon_async(
                self._workers,
                {"cmd": "disc_set_private", "private_client": self._is_private_client_template()},
                lambda _r: None,
            )
            short_id = f"{self.my_endpoint_id[:10]}...{self.my_endpoint_id[-6:]}"
            self.status_label.setText(
                f"Online (agora-ns) | ID: {short_id} | Files: {resp.get('public_files', 0)}"
            )
            self.log(f"[OK] Connected to /run/agora/daemon.sock ({self.my_mail_address})")

        run_daemon_async(self._workers, {"cmd": "status"}, _on_status)

    def _populate_file_tree(
        self,
        tree: QTreeWidget,
        raw_files: list[str],
        show_internals: bool,
    ) -> set[str]:
        tree.clear()
        found_files: set[str] = set()

        site_roots: dict[str, str] = {}
        if not show_internals:
            for rel_path in raw_files:
                p = PurePosixPath(rel_path)
                parent_str = p.parent.as_posix()
                if parent_str != "." and p.name in ("index.html", ".agora-site.json"):
                    if parent_str not in site_roots or p.name == "index.html":
                        site_roots[parent_str] = f"{parent_str}/index.html"

        collapsed_roots: dict[str, str] = {}
        for folder in sorted(site_roots, key=lambda s: s.count("/")):
            if not any(folder.startswith(r + "/") for r in collapsed_roots):
                collapsed_roots[folder] = site_roots[folder]

        visible_entries: list[tuple[str, str, bool]] = []
        added_sites: set[str] = set()

        for rel_path in raw_files:
            name = PurePosixPath(rel_path).name
            if name in HIDDEN_META_FILES:
                continue
            found_files.add(rel_path)

            matched_site = None
            for root_dir in collapsed_roots:
                if rel_path.startswith(root_dir + "/"):
                    matched_site = root_dir
                    break

            if matched_site:
                if matched_site not in added_sites:
                    added_sites.add(matched_site)
                    entry_file = collapsed_roots[matched_site]
                    if entry_file not in raw_files:
                        entry_file = rel_path
                    visible_entries.append((matched_site, entry_file, True))
            else:
                visible_entries.append((rel_path, rel_path, False))

        visible_entries.sort(key=lambda e: (e[0].count("/") == 0, e[0].lower()))
        folder_nodes: dict[tuple[str, ...], QTreeWidgetItem] = {}

        for disp_path, target_path, is_site in visible_entries:
            parts = disp_path.split("/")
            parent = tree.invisibleRootItem()

            for i in range(len(parts) - 1):
                key = tuple(parts[: i + 1])
                if key not in folder_nodes:
                    dir_item = QTreeWidgetItem([f"{parts[i]}/"])
                    dir_item.setData(0, Qt.ItemDataRole.UserRole, None)
                    parent.addChild(dir_item)
                    folder_nodes[key] = dir_item
                parent = folder_nodes[key]

            label = f"[SITE] {parts[-1]}" if is_site else parts[-1]
            item = QTreeWidgetItem([label])
            item.setData(0, Qt.ItemDataRole.UserRole, target_path)
            parent.addChild(item)

        return found_files

    def refresh_local_files(self):
        def _on_list(resp):
            if not resp.get("ok"):
                self._raw_local_files = []
                self.local_tree.clear()
                self.browser_tab.set_local_files(set())
                return
            self._raw_local_files = list(resp.get("files", []))
            self.browser_tab.set_known_node_files(None, self._raw_local_files)
            self._populate_local_tree()

        run_daemon_async(self._workers, {"cmd": "list"}, _on_list)

    def _populate_local_tree(self):
        found = self._populate_file_tree(
            self.local_tree,
            self._raw_local_files,
            self.chk_show_site_files.isChecked(),
        )
        self.browser_tab.set_local_files(found)

    def load_selected_peer_tree(self):
        data = self.peer_tree_combo.currentData()
        if not isinstance(data, dict) or not data.get("ticket"):
            self.peer_tree_status.setText("No peer selected (save a contact or crawl a peer first).")
            return
        self.load_peer_tree_for(data["ticket"], data.get("label") or data["ticket"][:10])

    def load_peer_tree_for(self, ticket: str, label: str):
        self.left_tabs.setCurrentIndex(1)
        self._tree_peer = {"ticket": ticket, "label": label}
        self.peer_tree.clear()
        self.peer_tree_status.setText(f"Loading files from {label} over QUIC...")

        found_idx = -1
        for i in range(self.peer_tree_combo.count()):
            d = self.peer_tree_combo.itemData(i)
            if isinstance(d, dict) and d.get("ticket") == ticket:
                found_idx = i
                break
        if found_idx < 0:
            self.peer_tree_combo.blockSignals(True)
            self.peer_tree_combo.addItem(f"~{label[:16]}", {"ticket": ticket, "label": label})
            self.peer_tree_combo.setCurrentIndex(self.peer_tree_combo.count() - 1)
            self.peer_tree_combo.blockSignals(False)
        else:
            self.peer_tree_combo.setCurrentIndex(found_idx)

        def _on_list(resp):
            if not resp.get("ok"):
                self._raw_peer_files = []
                self.peer_tree.clear()
                err = resp.get("error", "Unknown error")
                self.peer_tree_status.setText(f"Failed: {err}")
                self.log(f"[ERR] Peer file tree ({label}) failed: {err}")
                return
            self._raw_peer_files = list(resp.get("files", []))
            self.browser_tab.set_known_node_files(ticket, self._raw_peer_files)
            self._populate_peer_tree()
            visible = sum(
                1 for p in self._raw_peer_files if PurePosixPath(p).name not in HIDDEN_META_FILES
            )
            self.peer_tree_status.setText(f"{label} — {visible} public file(s)")
            self.log(f"[TREE] Loaded {visible} file(s) from {label}")

        run_daemon_async(self._workers, {"cmd": "peer_list", "ticket": ticket}, _on_list)

    def _populate_peer_tree(self):
        self._populate_file_tree(
            self.peer_tree,
            self._raw_peer_files,
            self.chk_show_peer_site_files.isChecked(),
        )

    def open_peer_tree_file(self, item: QTreeWidgetItem, _column: int = 0):
        path = item.data(0, Qt.ItemDataRole.UserRole)
        if not path:
            item.setExpanded(not item.isExpanded())
            return
        if self._tree_peer and self._tree_peer.get("ticket"):
            self.browser_tab.open_peer_path(
                self._tree_peer["ticket"],
                path,
                display_target=self._tree_peer.get("label"),
            )

    def reindex_local(self):
        self.log("[...] Reindexing ~/Agora...")

        def _on_reindex(resp):
            if resp.get("ok"):
                self.log(f"[OK] Indexed {resp.get('indexed_files')} local file(s).")
                self.refresh_local_files()
                self.sites_mod_tab.refresh_sites(silent=True)
            else:
                self.log(f"[ERR] Reindex failed: {resp.get('error')}")

        run_daemon_async(self._workers, {"cmd": "reindex"}, _on_reindex)

    def open_local_file(self, item: QTreeWidgetItem, _column: int = 0):
        path = item.data(0, Qt.ItemDataRole.UserRole)
        if not path:
            item.setExpanded(not item.isExpanded())
            return
        self.browser_tab.open_local_path(path)

    def crawl_peer(self):
        ticket = self.crawl_input.text().strip()
        if ticket:
            self.crawl_input.clear()
            self.browser_tab.crawl_ticket(ticket)

    def copy_mail_address(self):
        if self.my_mail_address:
            QApplication.clipboard().setText(self.my_mail_address)
            self.log(f"[OK] Mail address copied: {self.my_mail_address}")

    def copy_ticket(self):
        if self.my_ticket:
            QApplication.clipboard().setText(self.my_ticket)
            self.log("[OK] Ticket copied to clipboard.")