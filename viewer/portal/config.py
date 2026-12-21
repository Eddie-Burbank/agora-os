from pathlib import Path

SOCKET_PATH = "/run/agora/daemon.sock"
STREAM_CHUNK_SIZE = 512 * 1024  # 512 KB per range read

PROFILE_DIR = Path.home() / ".config" / "agora"
PROFILE_PATH = PROFILE_DIR / "profile.json"
AVATAR_EXTS = (".png", ".jpg", ".jpeg", ".webp")
MAX_AVATAR_DIM = 256
MAX_AVATAR_BYTES = 128 * 1024
MAX_USERNAME_LEN = 32
MAX_BIO_LEN = 280

MAILBOX_PRESETS = ("main", "orders", "support", "bookings", "inquiries", "general")

AUDIO_EXTS = (".mp3", ".flac", ".ogg", ".wav", ".m4a", ".opus", ".aac")
VIDEO_EXTS = (".mp4", ".webm", ".mkv", ".ogv", ".mov")
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")
PDF_EXTS = (".pdf",)

HOME_HTML = (
    "<body style='background:#121212;color:#e0e0e0;font-family:sans-serif;padding:24px;'>"
    "<h2 style='color:#35a854;'>Agora Portal</h2>"
    "<p>Your desktop is offline. Pick a local file or peer tree entry on the left, paste an "
    "<code>agora://</code> address, saved petname, or peer ticket above, or search your index.</p>"
    "</body>"
)

DARK_STYLE = """
QMainWindow, QWidget, QDialog {
    background-color: #121212;
    color: #e0e0e0;
    font-family: 'Liberation Sans', sans-serif;
    font-size: 13px;
}
QLineEdit, QListWidget, QTreeWidget, QTextEdit, QComboBox {
    background-color: #1a1a1a;
    color: #e0e0e0;
    border: 1px solid #2e2e2e;
    padding: 6px;
}
QComboBox::drop-down {
    border: none;
    width: 22px;
}
QComboBox QAbstractItemView {
    background-color: #1a1a1a;
    color: #e0e0e0;
    border: 1px solid #35a854;
    selection-background-color: #2b593f;
    selection-color: #ffffff;
}
QHeaderView::section {
    background-color: #1f1f1f;
    color: #b0b0b0;
    border: 1px solid #2e2e2e;
    padding: 5px 6px;
    font-weight: bold;
}
QListWidget::item:selected, QTreeWidget::item:selected {
    background-color: #2b593f;
    color: #ffffff;
}
QPushButton {
    background-color: #222222;
    color: #e0e0e0;
    border: 1px solid #3a3a3a;
    padding: 6px 10px;
}
QPushButton:hover {
    background-color: #2b593f;
    border-color: #35a854;
}
QPushButton#dangerButton:hover {
    background-color: #5a2222;
    border-color: #d9534f;
}
QPushButton:disabled {
    color: #666666;
    border-color: #262626;
    background-color: #181818;
}
QCheckBox {
    spacing: 8px;
    padding: 2px 0;
}
QCheckBox::indicator {
    width: 14px;
    height: 14px;
    border: 1px solid #3a3a3a;
    background-color: #1a1a1a;
}
QCheckBox::indicator:checked {
    background-color: #35a854;
    border-color: #35a854;
}
QLabel#sectionHeader {
    font-weight: bold;
    color: #35a854;
    padding: 4px 0;
}
QTabWidget::pane {
    border: 1px solid #2e2e2e;
    background-color: #121212;
}
QTabBar::tab {
    background-color: #1a1a1a;
    color: #b0b0b0;
    border: 1px solid #2e2e2e;
    padding: 7px 14px;
    margin-right: 2px;
}
QTabBar::tab:selected {
    background-color: #2b593f;
    color: #ffffff;
    border-color: #35a854;
}
QMenuBar {
    background-color: #181818;
    color: #e0e0e0;
    border-bottom: 1px solid #2e2e2e;
}
QMenuBar::item:selected {
    background-color: #2b593f;
    color: #ffffff;
}
QMenu {
    background-color: #1a1a1a;
    color: #e0e0e0;
    border: 1px solid #35a854;
}
QMenu::item {
    padding: 6px 20px;
}
QMenu::item:selected {
    background-color: #2b593f;
    color: #ffffff;
}
QRadioButton {
    spacing: 8px;
}
QRadioButton::indicator {
    width: 14px;
    height: 14px;
    border-radius: 7px;
    border: 1px solid #3a3a3a;
    background-color: #1a1a1a;
}
QRadioButton::indicator:checked {
    background-color: #35a854;
    border-color: #35a854;
}
QFrame#templateCard {
    background-color: #1a1a1a;
    border: 1px solid #2e2e2e;
}
QFrame#templateCard[selected="true"] {
    background-color: #1d2620;
    border: 1px solid #35a854;
}
"""