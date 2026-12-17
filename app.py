"""Start SysSentinel."""
import ctypes
import sys


def main():
    # Our own taskbar identity, so Windows shows our icon and not Python's.
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SysSentinel.Desktop")
    from monitor import single
    if not single.claim(sys.argv):
        return 0
    from PySide6.QtWidgets import QApplication
    from ui import theme
    from ui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName("SysSentinel")
    app.setStyle("Fusion")
    app.setFont(theme.ui(13))
    app.setStyleSheet(theme.QSS)
    app.setQuitOnLastWindowClosed(False)
    window = MainWindow()
    window.show()
    single.listen(window.bring_up, window.quit)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
