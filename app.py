"""Start SysSentinel."""
import os
import sys

from monitor.host import MAC


def main():
    if MAC and "--probe-sensors" in sys.argv:
        from monitor import system_mac
        os._exit(0 if system_mac.probe() else 1)        # a trial in a process of its own, see there
    if "--scan-space" in sys.argv:
        from monitor import space
        space.main(sys.argv)                            # looks through a drive for the window, then ends
    if not MAC:
        # Our own taskbar identity, so Windows shows our icon and not Python's.
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SysSentinel.Desktop")
    from monitor import errors, single, startup
    if not single.claim(sys.argv):
        return 0
    errors.start()
    from ui import screen
    screen.fit()
    from PySide6.QtCore import QEvent, QObject, Qt
    from PySide6.QtGui import QCursor
    from PySide6.QtWidgets import QApplication, QSystemTrayIcon
    from ui import theme
    from ui.main_window import MainWindow, asset

    app = QApplication(sys.argv)
    app.setApplicationName("SysSentinel")
    app.setStyle("Fusion")
    theme.load_fonts(os.path.dirname(asset("icon.png")))
    app.setFont(theme.ui(13))
    app.setStyleSheet(theme.QSS)
    app.setQuitOnLastWindowClosed(False)
    if MAC:
        app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    window = MainWindow()
    if startup.QUIET not in sys.argv or not QSystemTrayIcon.isSystemTrayAvailable():
        window.show()
        window.welcome()
    startup.follow()
    if MAC:                             # a click on the icon in the Dock brings a closed window back, one on the panel does not
        def dock(state):
            on_panel = window.panel and window.panel.geometry().contains(QCursor.pos())
            if state == Qt.ApplicationState.ApplicationActive and not (window.isVisible() or window.leaving or on_panel):
                window.bring_up()
        app.applicationStateChanged.connect(dock)
    single.listen(window.bring_up, window.quit)

    class Leaving(QObject):
        """Cmd-Q, Quit in the Dock, a log-off: the system asks the app to end. Then the window must not only hide."""
        def eventFilter(self, _, e):
            if e.type() == QEvent.Type.Quit:
                window.leaving = True
            return False
    leaving = Leaving()
    app.installEventFilter(leaving)
    app.aboutToQuit.connect(window.shut)
    code = app.exec()
    window.shut()
    errors.flush()
    os._exit(code)          # threads are stopped and files closed; the teardown of Qt by Python could only crash now


if __name__ == "__main__":
    sys.exit(main())
