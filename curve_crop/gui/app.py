"""程序入口：创建 QApplication 并显示主窗口。"""
from __future__ import annotations

import sys

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from .main_window import APP_TITLE, MainWindow

__all__ = ["create_app", "main"]


def create_app(argv=None) -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(list(argv) if argv else sys.argv)
    app.setApplicationName(APP_TITLE)
    app.setOrganizationName("LocalTools")
    for family in ("Microsoft YaHei UI", "Microsoft YaHei", "SimHei", "Noto Sans CJK SC"):
        font = QFont(family, 9)
        if font.exactMatch() or family == "Microsoft YaHei UI":
            app.setFont(font)
            break
    return app


def main(argv=None) -> int:
    app = create_app(argv)
    folder = None
    args = list(argv if argv is not None else sys.argv[1:])
    if args:
        folder = args[0]
    window = MainWindow(folder=folder)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
