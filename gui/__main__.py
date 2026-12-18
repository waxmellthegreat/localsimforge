"""Start the desktop app:  python -m gui"""
import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from .main_window import MainWindow
from .server_control import resource_path


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("simforge")
    app.setOrganizationName("simforge")
    app.setDesktopFileName("simforge")          # matches simforge.desktop, for the taskbar icon
    app.setWindowIcon(QIcon(str(resource_path("gui/assets/simforge.png"))))
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
