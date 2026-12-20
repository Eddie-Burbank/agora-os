#!/usr/bin/env python3
import sys

from PyQt6.QtWidgets import QApplication

from portal.config import DARK_STYLE
from portal.main_window import AgoraPortal


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyleSheet(DARK_STYLE)
    window = AgoraPortal()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())