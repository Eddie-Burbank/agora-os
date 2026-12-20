import getpass
import json
from pathlib import Path

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PyQt6.QtGui import QPixmap, QTextCursor
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)

from portal.config import (
    AVATAR_EXTS,
    MAX_AVATAR_BYTES,
    MAX_AVATAR_DIM,
    MAX_BIO_LEN,
    MAX_USERNAME_LEN,
    PROFILE_DIR,
    PROFILE_PATH,
)


def default_username() -> str:
    try:
        name = getpass.getuser().strip()
        return name[:MAX_USERNAME_LEN] if name else "citizen"
    except Exception:
        return "citizen"


def load_profile() -> dict:
    defaults = {
        "username": default_username(),
        "bio": "",
        "avatar_file": "",
        "node_online": True,
        "chat_online": True,
    }
    try:
        if PROFILE_PATH.is_file():
            raw = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                defaults["username"] = str(raw.get("username") or defaults["username"])[:MAX_USERNAME_LEN]
                defaults["bio"] = str(raw.get("bio") or "")[:MAX_BIO_LEN]
                defaults["avatar_file"] = str(raw.get("avatar_file") or "")
                defaults["node_online"] = bool(raw.get("node_online", True))
                defaults["chat_online"] = bool(raw.get("chat_online", True))
    except Exception:
        pass
    return defaults


def save_profile(profile: dict) -> tuple[bool, str | None]:
    try:
        PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        PROFILE_PATH.write_text(json.dumps(profile, indent=2), encoding="utf-8")
        return True, None
    except Exception as e:
        return False, str(e)


def get_avatar_path(profile: dict) -> Path | None:
    name = profile.get("avatar_file", "")
    if not name or "/" in name or "\\" in name:
        return None
    candidate = PROFILE_DIR / name
    return candidate if candidate.is_file() else None


def encode_avatar(src_path: Path) -> tuple[bytes | None, str | None, str | None]:
    """Validate raster avatar, clamp to 256x256, and fit within 128 KB (no SVG)."""
    if src_path.suffix.lower() not in AVATAR_EXTS:
        return None, None, "Only PNG, JPEG, or WebP raster images are allowed (no SVG)."

    pm = QPixmap(str(src_path))
    if pm.isNull():
        return None, None, "Could not decode image file."

    if pm.width() > MAX_AVATAR_DIM or pm.height() > MAX_AVATAR_DIM:
        pm = pm.scaled(
            MAX_AVATAR_DIM,
            MAX_AVATAR_DIM,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )

    def _to_bytes(fmt: str, quality: int = -1) -> bytes:
        arr = QByteArray()
        buf = QBuffer(arr)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        ok = pm.save(buf, fmt, quality)
        buf.close()
        return bytes(arr.data()) if ok else b""

    png_bytes = _to_bytes("PNG")
    if png_bytes and len(png_bytes) <= MAX_AVATAR_BYTES:
        return png_bytes, ".png", None

    for quality in (85, 75, 65, 50):
        jpg_bytes = _to_bytes("JPEG", quality)
        if jpg_bytes and len(jpg_bytes) <= MAX_AVATAR_BYTES:
            return jpg_bytes, ".jpg", None

    return None, None, f"Image still exceeds {MAX_AVATAR_BYTES // 1024} KB after resizing."


class ProfileDialog(QDialog):
    """Local profile editor (username, plain-text bio, 256x256 raster avatar)."""

    def __init__(self, profile: dict, avatar_path: Path | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edit Local Profile")
        self.setMinimumWidth(420)
        self.pending_avatar_bytes: bytes | None = None
        self.pending_avatar_ext: str | None = None
        self.avatar_cleared = False

        root = QVBoxLayout(self)

        avatar_row = QHBoxLayout()
        self.preview_label = QLabel()
        self.preview_label.setFixedSize(96, 96)
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setStyleSheet(
            "background-color:#1a1a1a;border:1px solid #35a854;"
            "color:#35a854;font-weight:bold;font-size:24px;"
        )
        avatar_btns = QVBoxLayout()
        btn_pick = QPushButton("Choose Avatar (PNG/JPG/WebP)")
        btn_pick.clicked.connect(self._pick_avatar)
        btn_clear = QPushButton("Clear Avatar")
        btn_clear.clicked.connect(self._clear_avatar)
        self.avatar_err = QLabel("Max 256x256, 128 KB (raster only).")
        self.avatar_err.setWordWrap(True)
        self.avatar_err.setStyleSheet("color:#888888;font-size:11px;")
        avatar_btns.addWidget(btn_pick)
        avatar_btns.addWidget(btn_clear)
        avatar_btns.addWidget(self.avatar_err)
        avatar_btns.addStretch()
        avatar_row.addWidget(self.preview_label)
        avatar_row.addLayout(avatar_btns)
        root.addLayout(avatar_row)

        form = QFormLayout()
        self.username_edit = QLineEdit(profile.get("username", default_username()))
        self.username_edit.setMaxLength(MAX_USERNAME_LEN)
        form.addRow("Username:", self.username_edit)

        self.bio_edit = QTextEdit()
        self.bio_edit.setAcceptRichText(False)
        self.bio_edit.setPlainText(profile.get("bio", ""))
        self.bio_edit.setMaximumHeight(110)
        self.bio_edit.setPlaceholderText("Short node description / about (max 280 chars)...")
        self.bio_edit.textChanged.connect(self._enforce_bio_limit)
        form.addRow("Bio / About:", self.bio_edit)

        self.bio_count = QLabel()
        self.bio_count.setStyleSheet("color:#888888;font-size:11px;")
        form.addRow("", self.bio_count)
        root.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self._show_preview(avatar_path, profile.get("username", "AG"))
        self._enforce_bio_limit()

    def _show_preview(self, path: Path | None, fallback_name: str):
        if path and path.is_file():
            pm = QPixmap(str(path))
            if not pm.isNull():
                self.preview_label.setPixmap(
                    pm.scaled(
                        94,
                        94,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
                return
        self.preview_label.clear()
        initials = (fallback_name.strip()[:2] or "AG").upper()
        self.preview_label.setText(initials)

    def _pick_avatar(self):
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Select Avatar Image",
            str(Path.home()),
            "Raster Images (*.png *.jpg *.jpeg *.webp)",
        )
        if not chosen:
            return
        data, ext, err = encode_avatar(Path(chosen))
        if err or not data or not ext:
            self.avatar_err.setText(err or "Invalid image.")
            self.avatar_err.setStyleSheet("color:#d9534f;font-size:11px;")
            return
        self.pending_avatar_bytes = data
        self.pending_avatar_ext = ext
        self.avatar_cleared = False
        pm = QPixmap()
        pm.loadFromData(data)
        self.preview_label.setPixmap(
            pm.scaled(
                94,
                94,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        self.avatar_err.setText(f"Ready: {len(data) / 1024:.1f} KB ({ext.lstrip('.').upper()})")
        self.avatar_err.setStyleSheet("color:#35a854;font-size:11px;")

    def _clear_avatar(self):
        self.pending_avatar_bytes = None
        self.pending_avatar_ext = None
        self.avatar_cleared = True
        self._show_preview(None, self.username_edit.text() or "AG")
        self.avatar_err.setText("Avatar cleared (click Save to apply).")
        self.avatar_err.setStyleSheet("color:#888888;font-size:11px;")

    def _enforce_bio_limit(self):
        text = self.bio_edit.toPlainText()
        if len(text) > MAX_BIO_LEN:
            self.bio_edit.blockSignals(True)
            self.bio_edit.setPlainText(text[:MAX_BIO_LEN])
            cur = self.bio_edit.textCursor()
            cur.movePosition(QTextCursor.MoveOperation.End)
            self.bio_edit.setTextCursor(cur)
            self.bio_edit.blockSignals(False)
            text = text[:MAX_BIO_LEN]
        self.bio_count.setText(f"{len(text)} / {MAX_BIO_LEN} chars")

    def result_fields(self) -> tuple[str, str]:
        username = self.username_edit.text().strip()[:MAX_USERNAME_LEN] or default_username()
        bio = self.bio_edit.toPlainText().strip()[:MAX_BIO_LEN]
        return username, bio