"""The window: side bar, the always-visible totals, the pages, and the threads that feed them."""
from __future__ import annotations

import ctypes
import gc
import os
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QRunnable, QSize, Qt, QThread, QThreadPool, QTimer, Signal
from PySide6.QtGui import (QAction, QBrush, QColor, QIcon, QKeySequence, QLinearGradient, QPainter, QPen, QPixmap, QRadialGradient,
                           QShortcut)
from PySide6.QtWidgets import (QAbstractButton, QApplication, QHBoxLayout, QMainWindow, QMenu, QStackedWidget, QSystemTrayIcon,
                               QVBoxLayout, QWidget)

from monitor import actions, native, single, voice
from monitor.config import Settings, folder
from monitor.docker import DockerSampler
from monitor.history import Alerts, Archive, History
from monitor.system import SystemSampler
from monitor.windows import Sampler
from monitor.wsl import DISTRO, WslSampler
from . import theme as T
from .dialogs import ConfirmDialog, SettingsDialog
from .history_page import HistoryPage
from .overview import OverviewPage
from .pages import DetailDialog, ProcessPage, set_chips
from .robot import RobotFace
from .speaker import Speaker
from .system_page import DesktopPanel, Live, SystemPage
from .widgets import AA, AL, FlowTile, GaugeTile, GlassButton, Toast, column, row


class Poller(QThread):
    """Calls a sampler on a schedule, away from the UI."""

    ready = Signal(object)
    failed = Signal(str)

    def __init__(self, make, interval, parent=None):
        super().__init__(parent)
        self._make, self.interval = make, interval
        self.idle = False               # waits without reading anything until now() is called
        self._wake, self._stop = threading.Event(), False

    def run(self):
        sampler = self._make()
        while not self._stop:
            t = time.perf_counter()
            self._wake.clear()
            if not self.idle:
                try:
                    self.ready.emit(sampler.sample())
                except Exception as e:                  # one bad reading must not end the thread
                    self.failed.emit(f"{type(e).__name__}: {e}")
            self._wake.wait(None if self.idle else max(0.2, self.interval - (time.perf_counter() - t)))
        if hasattr(sampler, "close"):
            sampler.close()

    def now(self):
        self._wake.set()

    def stop(self):
        self._stop = True
        self._wake.set()


class _Job(QRunnable):
    def __init__(self, fn, done):
        super().__init__()
        self.fn, self.done = fn, done

    def run(self):
        self.done.emit(self.fn())


class _Bridge(QObject):
    done = Signal(object)


class NavButton(QAbstractButton):
    def __init__(self, icon, name, color, parent=None):
        super().__init__(parent)
        self.glyph, self.color, self.value = icon, color, ""
        self.setText(name)
        self.setAccessibleName(name)
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setFixedHeight(46)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def set_value(self, v):
        if v != self.value:
            self.value = v
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(AA)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.isChecked():
            T.glass(p, r, 14, self.color, 1.5, shadow=False)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(T.liquid(QRectF(r.left() + 5, r.top() + 12, 4, r.height() - 24), self.color)))
            T.block(p, QRectF(r.left() + 5, r.top() + 12, 4, r.height() - 24), 2)
        elif self.underMouse():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 18))
            T.block(p, r, 14)
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor("#A5EBFF"), 1.5))
            T.block(p, r, 14)
        on = self.isChecked()
        T.text(p, QRectF(r.left() + 19, r.top(), 22, r.height()), self.glyph, T.icon_font(17), T.INK if on else T.INK2, elide=False)
        T.text(p, QRectF(r.left() + 49, r.top(), 90, r.height()), self.text(), T.ui(14, 600 if on else 500), T.INK if on else T.INK2)
        T.text(p, QRectF(r.left(), r.top(), r.width() - 14, r.height()), self.value, T.num(13), T.INK if on else T.INK2,
               AL.AlignRight | AL.AlignVCenter, elide=False)


class Brand(QWidget):
    def __init__(self, pixmap, parent=None):
        super().__init__(parent)
        self.pm, self._scaled = pixmap, None
        self.setFixedHeight(70)
        self.setAccessibleName("SysSentinel")

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(AA)
        dpr = self.devicePixelRatioF()
        if self._scaled is None or self._scaled.devicePixelRatio() != dpr:
            side = round(54 * dpr)
            self._scaled = self.pm.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            self._scaled.setDevicePixelRatio(dpr)
        halo = QRadialGradient(QPointF(29, 30), 30)
        halo.setColorAt(0, T.alpha(T.WIN, 120))
        halo.setColorAt(1, T.alpha(T.WIN, 0))
        p.fillRect(QRectF(-1, 0, 60, 60), halo)
        p.drawPixmap(QPointF(2, 3), self._scaled)
        f = T.num(21, 700)
        x, line = 63, QRectF(63, 12, 137, 26)
        T.text(p, line, "Sys", f, elide=False)
        x += T.width(f, "Sys")
        p.setPen(QPen(QBrush(T.vgrad(line, (0.1, QColor("#2BDCFF")), (0.9, QColor("#0A78FF")))), 1))
        p.drawText(line.adjusted(x - line.left(), 0, 8, 0), int(AL.AlignLeft | AL.AlignVCenter), "Sentinel")
        T.text(p, QRectF(64, 36, 136, 16), "Monitor. Protect. Recover.", T.ui(10, 500), T.INK2, elide=False)
        flare = QLinearGradient(0, 0, 196, 0)           # the line of light under the logo
        for at, color, a in ((0, T.WIN, 0), (0.5, T.CALM, 255), (1, T.WIN, 0)):
            flare.setColorAt(at, T.alpha(color, a))
        p.fillRect(QRectF(0, 65, 196, 1.5), flare)


class Shell(QWidget):
    """Paints the lit background once per size."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._bg = None

    def paintEvent(self, e):
        dpr = self.devicePixelRatioF()
        if self._bg is None or self._bg.size() != self.size() * dpr:
            self._bg = T.background(self.size(), dpr)
        p = QPainter(self)
        p.drawPixmap(0, 0, self._bg)


def asset(name):
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return str(base / "assets" / name)


def dark_title_bar(win):
    """Let the native title bar melt into the window (Windows 11; older versions ignore it)."""
    try:
        hwnd, dwm = int(win.winId()), ctypes.windll.dwmapi
        for attr, value in ((20, 1), (35, 0x00381202), (36, 0x00FFF6F0), (34, 0x00803A12)):     # dark, caption, text, border
            dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), attr, ctypes.byref(ctypes.c_int(value)), 4)
    except (OSError, AttributeError):
        pass


class MainWindow(QMainWindow):
    PAGES = (("over", T.Icon.OVERVIEW, "Overview", T.CALM), ("win", T.Icon.WINDOWS, "Windows", T.WIN),
             ("wsl", T.Icon.TERMINAL, "Ubuntu", T.WSL), ("docker", T.Icon.DOCKER, "Docker", T.DOCKER),
             ("history", T.Icon.HISTORY, "History", T.CALM), ("system", T.Icon.SYSTEM, "System", T.CALM))

    def __init__(self, settings=None, start=True):
        super().__init__()
        self.settings = settings or Settings()
        self.history, self.alerts, self.archive = History(), Alerts(self.settings), None
        self.win = self.wsl = self.docker = None
        self.admin = native.is_admin()
        self.paused = self._quitting = False
        self._busy = set()
        self.live, self.panel, self.sys_poller, self.detail = Live(), None, None, None
        self.pool = QThreadPool(self)
        self.speaker, self._said, self._unsaid = Speaker(self), {}, {}
        T.set_limits(self.settings)
        self.setWindowTitle("SysSentinel")
        self.setWindowIcon(QIcon(asset("icon.ico")))
        self.setMinimumSize(1240, 800)
        area = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1560, area.width() - 60), min(940, area.height() - 60))
        self._build()
        self.set_style(self.settings["robot_style"], save=False)
        self._tray()
        dark_title_bar(self)
        self._open_archive()
        # Python's garbage collector runs on whichever thread happens to trigger it. On a reading thread it would free Qt
        # objects while this thread paints with them, which crashes. So it only runs here, on a timer.
        gc.disable()
        self._cleaner = QTimer(self, interval=10_000, timeout=self._collect)
        self._cleaner.start()
        self._cleanings = 0
        self.pollers, self._start = [], start
        if start:
            self._poll(Sampler, 2.0, self.on_windows)
            self._poll(WslSampler, 5.0, self.on_wsl)
            self._poll(DockerSampler, 5.0, self.on_docker)
        if self.settings["desktop_panel"]:
            self.set_panel(True)

    def _collect(self):
        self._cleanings += 1
        gc.collect(2 if self._cleanings % 6 == 0 else 0)        # everything once a minute, new objects in between

    def _poll(self, make, every, slot):
        t = Poller(make, every, self)
        t.ready.connect(slot)
        t.failed.connect(lambda msg: actions.log("read", "sampler", "FAILED: " + msg))
        t.start()
        self.pollers.append(t)
        return t

    # ------------------------------------------------------------ layout
    def _build(self):
        shell = Shell()
        shell.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setCentralWidget(shell)
        self.nav, self.pages, self.stack = {}, {}, QStackedWidget()
        side = QVBoxLayout()
        side.setContentsMargins(0, 6, 0, 8)
        side.setSpacing(5)
        side.addWidget(Brand(QPixmap(asset("icon.png"))))
        side.addSpacing(10)
        self.pages = {"over": OverviewPage(), "win": ProcessPage("win", self.settings), "wsl": ProcessPage("wsl", self.settings),
                      "docker": ProcessPage("docker", self.settings), "history": HistoryPage(self.history),
                      "system": SystemPage(self.live)}
        for n, (key, icon, name, color) in enumerate(self.PAGES):
            b = NavButton(icon, name, color)
            b.clicked.connect(lambda _=False, k=key: self.go(k))
            b.setToolTip(f"Ctrl+{n + 1}")
            self.nav[key] = b
            side.addWidget(b)
            self.stack.addWidget(self.pages[key])
            QShortcut(QKeySequence(f"Ctrl+{n + 1}"), self, activated=lambda k=key: self.go(k))
        self.face = RobotFace()
        self.face.clicked.connect(self.say_status)
        self.speaker.talking.connect(self.face.talk)
        self.speaker.failed.connect(self._no_voice)
        side.addStretch(1)
        side.addWidget(self.face)
        side.addStretch(1)
        self.pause = GlassButton("Pause", T.Icon.PAUSE)
        self.pause.setToolTip("Hold the tables still. Alerts and history keep running. (Ctrl+P)")
        self.pause.clicked.connect(self.toggle_pause)
        settings = GlassButton("Settings", T.Icon.SETTINGS)
        settings.clicked.connect(self.open_settings)
        self.style_button = GlassButton("Robot style", T.Icon.ROBOT)
        self.style_button.clicked.connect(lambda: self.set_style(not T.ROBOT))
        self.elevate = GlassButton("Run as administrator", T.Icon.SHIELD)
        self.elevate.setToolTip("Some Windows processes can only be stopped or slowed down by an administrator.")
        self.elevate.clicked.connect(self.restart_as_admin)
        if self.admin:
            self.elevate.hide()
        for b in (self.elevate, self.style_button, self.pause, settings):
            side.addWidget(b)
        QShortcut(QKeySequence("Ctrl+P"), self, activated=self.toggle_pause)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.focus_search)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh_now)

        self.t_cpu, self.t_mem = GaugeTile("Processor"), GaugeTile("Memory")
        self.t_disk, self.t_net = FlowTile("Disk", "Read", "Write"), FlowTile("Network", "Down", "Up")
        tiles = row(self.t_cpu, self.t_mem, self.t_disk, self.t_net, spacing=4)
        for n in range(4):
            tiles.setStretch(n, 1)
        for t in (self.t_cpu, self.t_mem, self.t_disk, self.t_net):
            t.setFixedHeight(118)
        rail = QWidget()
        rail.setLayout(side)
        rail.setFixedWidth(200)
        lay = QHBoxLayout(shell)
        lay.setContentsMargins(14, 8, 12, 10)
        lay.setSpacing(12)
        lay.addWidget(rail)
        main = column(tiles, self.stack, spacing=8)
        main.setStretch(1, 1)
        lay.addLayout(main, 1)

        for key in ("win", "wsl", "docker"):
            self.pages[key].act.connect(self.ask)
        self.pages["over"].open_item.connect(self.open_item)
        self.pages["over"].act.connect(self.ask)
        self.pages["over"].details.connect(self.show_details)
        self.pages["system"].panel_wanted.connect(self.set_panel)
        self.pages["system"].shown.connect(self._watch_system)
        stop_wsl = GlassButton("Shut down WSL", T.Icon.POWER)
        stop_wsl.clicked.connect(self.ask_shutdown)
        self.pages["wsl"].extra.addWidget(stop_wsl)
        self.shutdown_button = stop_wsl
        self.toast = Toast(shell)
        self.nav["over"].setChecked(True)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.toast.place()

    def showEvent(self, e):
        super().showEvent(e)
        self.centralWidget().setFocus()         # no focus ring until someone uses the keyboard

    def _tray(self):
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip("SysSentinel")
        menu = QMenu(self)
        menu.addAction("Open", self.bring_up)
        self.mute = QAction("Alerts", menu, checkable=True, checked=self.settings["alerts"])
        self.mute.toggled.connect(self._set_alerts)
        menu.addAction(self.mute)
        self.voice_on = QAction("Voice", menu, checkable=True, checked=self.settings["voice"])
        self.voice_on.toggled.connect(self._set_voice)
        menu.addAction(self.voice_on)
        menu.addSeparator()
        menu.addAction("Quit", self.quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda why: why == QSystemTrayIcon.ActivationReason.Trigger and self.bring_up())
        self.tray.messageClicked.connect(self._open_alert)
        self._alert_key = None
        self.tray.show()

    # ------------------------------------------------------------ navigation
    def go(self, key):
        self.nav[key].setChecked(True)
        self.stack.setCurrentWidget(self.pages[key])
        self._watch_system()

    def find(self, kind, key):
        return next((m for i in self.pages[kind].items for m in (i, *i.children) if m.key == key), None)

    def show_details(self, kind, key):
        """A flagged item in its own window. It stays live, and closes before anything is done."""
        if self.detail:
            return
        d = self.detail = DetailDialog(self, kind)
        d.target = kind, key
        self._feed_detail()
        d.exec()
        item, choice, self.detail = self.find(kind, key), d.choice, None
        d.deleteLater()
        if choice == "table":
            self.open_item(kind, key)
        elif choice and item:
            self.ask(item, choice)

    def _feed_detail(self):
        if self.detail:
            kind, key = self.detail.target
            item, page = self.find(kind, key), self.pages[kind]
            icon = page.table.painter_delegate.icons.get(item.path) if item and kind == "win" else None
            self.detail.feed(item, page.trails.get(key, ()), icon)

    # ------------------------------------------------------------ the computer itself
    def set_panel(self, on):
        if on and not self.panel:
            self.panel = DesktopPanel(self.live, self.settings)
            self.panel.setWindowIcon(self.windowIcon())
            self.panel.open_app.connect(self.bring_up)
            self.panel.closed.connect(lambda: self.set_panel(False))
            self.panel.quit_app.connect(self.quit)
            self.panel.show()
        elif not on and self.panel:
            self.panel.hide()
            self.panel.deleteLater()
            self.panel = None
            if not self.isVisible():
                self.bring_up()                     # never leave the app running with nothing to see
        self.pages["system"].pin.setChecked(on)
        if self.settings["desktop_panel"] != on:
            self.settings["desktop_panel"] = on
            self.settings.save()
        self._watch_system()

    def _watch_system(self):
        """Temperatures, drives and ping are only read while the System screen or the desktop panel shows them."""
        wanted = bool(self.panel) or (self.isVisible() and not self.isMinimized() and self.pages["system"].isVisible())
        t = self.sys_poller
        if wanted and not t and self._start:
            self.sys_poller = self._poll(lambda: SystemSampler(self.settings), 2.0, self.on_system)
        elif t and t.idle == wanted:
            t.idle = not wanted
            if wanted:
                self.live.restart()
                t.now()

    def on_system(self, s):
        self.live.feed_system(s)
        self.pages["system"].refresh()
        if self.panel:
            self.panel.refresh()

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.Type.WindowStateChange and hasattr(self, "_start"):
            self._watch_system()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._watch_system()

    def open_item(self, kind, key):
        self.go(kind)
        if key:
            self.pages[kind].open_key(key)

    def focus_search(self):
        page = self.stack.currentWidget()
        if not isinstance(page, ProcessPage):
            self.go("win")
            page = self.pages["win"]
        page.search.setFocus()
        page.search.selectAll()

    def toggle_pause(self):
        self.paused = not self.paused
        self.pause.set_label("Resume" if self.paused else "Pause", T.Icon.PLAY if self.paused else T.Icon.PAUSE)
        for key in ("win", "wsl", "docker"):
            self.pages[key].frozen = self.paused
        if not self.paused:
            self.refresh_now()

    def _speak_alerts(self):
        """During a game, a presentation or a locked screen they wait, and are dropped if the trouble is over by then."""
        self._unsaid = {k: said for k, said in self._unsaid.items() if k in self.alerts.current and self.settings["voice"]}
        if self._unsaid and not voice.bad_moment():
            self.speaker.say(voice.join(list(self._unsaid.values())))
            self._unsaid = {}

    def _no_voice(self, why):
        actions.log("voice", "Windows voice", "FAILED: " + why)
        QApplication.beep()

    def say_status(self):
        """How the computer is doing, out loud. Asking again while it talks makes it stop."""
        if self.speaker.busy:
            return self.speaker.stop()
        self.speaker.say(voice.status(*self.face.values, self.face.words, self.pages["over"].attention.total))

    def set_style(self, robot, save=True):
        """Only shapes change. Every screen, button and reading stays as it is."""
        T.set_style(robot)
        self.style_button.set_label("Glass style" if robot else "Robot style", T.Icon.GLASS if robot else T.Icon.ROBOT)
        self.style_button.setToolTip("Back to rounded glass" if robot else "The same screens, built like a robot")
        self.face.setVisible(robot)
        QApplication.instance().setStyleSheet(T.stylesheet())
        for w in (*self.findChildren(QWidget), *([self.panel] if self.panel else [])):
            w.update()
        if save:
            self.settings["robot_style"] = robot
            self.settings.save()

    def refresh_now(self):
        for t in self.pollers:
            t.now()

    def bring_up(self):
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    # ------------------------------------------------------------ data
    def on_windows(self, s):
        self.win = s
        pct = s.mem_used / s.mem_total * 100
        self.t_cpu.feed(s.cpu, f"{s.procs} processes", f"{s.threads:,} threads")
        self.t_mem.feed(pct, f"{T.fmt_bytes(s.mem_used)} used", f"{T.fmt_bytes(s.mem_free)} free")
        self.t_disk.feed(s.disk_r, s.disk_w, s.disk_busy)
        self.t_net.feed(s.net_rx, s.net_tx)
        self.face.feed(s.cpu, pct, s.disk_busy)
        self.nav["win"].set_value(T.fmt_bytes(s.apps_mem))
        page = self.pages["win"]
        page.feed(s.groups)
        page.sub.setText(f"{len(s.groups)} apps, {s.procs} processes, {T.fmt_bytes(s.apps_mem)} of their own memory")
        self.pages["over"].set_windows(s)
        self.live.feed_windows(s)
        self._feed_detail()

        everything = [g for g in s.groups if not g.key.startswith(("g:vmmem", "g:memory compression"))]
        everything += (self.wsl.items if self.wsl else []) + (self.docker.items if self.docker else [])
        self.history.add_total(s.ts, s.cpu, pct)
        added = self.history.add_items(s.ts, everything)
        if self.archive:
            self.archive.add(s.ts, s.cpu, pct, added, self.history.labels)
        if added or len(self.history.totals) < 5:
            self.pages["history"].refresh()
        for key, title, text, said in self.alerts.check(s.ts, pct, everything):
            fresh = s.ts - self._said.get((key, title), 0) > 3600   # the whole explanation once an hour, short reminders between
            self._unsaid[key, title] = said if fresh else voice.again(said)
            if fresh:
                self._said[key, title] = s.ts
            actions.log("alert", title, text)
            if self.settings["popup"]:
                self._alert_key = key
                if not (self.settings["voice"] and native.silent_message(title, text)):     # the voice takes the place of the beep
                    self.tray.showMessage(title, text, QSystemTrayIcon.MessageIcon.Warning, 8000)
        self._speak_alerts()
        self.tray.setToolTip(f"CPU {s.cpu:.0f}%, memory {pct:.0f}%")

    def on_wsl(self, s):
        self.wsl = s
        page = self.pages["wsl"]
        self.nav["wsl"].set_value(T.fmt_bytes(s.mem_ubuntu) if s.items else "off" if not s.running else "")
        page.feed(s.items, (s.message + " Start it from a terminal with: wsl -d Ubuntu") if "not running" in s.message else s.message)
        chips = [(f"{name} {state.lower()}", T.GOOD if state == "Running" else T.SYSTEM) for name, state, _, _ in s.distros]
        if s.nifi:
            chips.insert(0, (f"NiFi {T.fmt_bytes(s.nifi.mem)}, CPU {T.fmt_pct(s.nifi.cpu)}", T.WSL))
        set_chips(page.chips, chips)
        page.fit_chips()
        page.sub.setText(f"{len(s.items)} processes, {T.fmt_bytes(s.mem_ubuntu)}" if s.items else s.message)
        self.shutdown_button.setEnabled(any(d[1] == "Running" for d in s.distros))
        self.pages["over"].set_wsl(s)

    def on_docker(self, s):
        self.docker = s
        page = self.pages["docker"]
        on = [i for i in s.items if i.extra["state"] == "running"]
        self.nav["docker"].set_value(T.fmt_bytes(s.mem) if s.running else "off")
        page.feed(s.items, s.message)
        off = len(s.items) - len(on)
        page.sub.setText(f"{len(on)} running, {T.fmt_bytes(s.mem)}" + (f". {s.message}" if s.message else "")
                         if s.running else s.message)
        page.stopped.set_label(f"Show {off} stopped" if off else "Show stopped")
        page.stopped.setEnabled(bool(off))
        self.pages["over"].set_docker(s)

    # ------------------------------------------------------------ actions
    def ask(self, item, action):
        """Confirm, warn where it matters, then run in the background."""
        if item.key in self._busy:
            return
        blocked = actions.protected_reason(item)
        if blocked and action != "start":
            self.toast.show_message("Not possible", blocked, ok=False)
            return
        name = item.extra.get("label") or item.name
        verb, doing = {"stop": ("Stop", "Stopping"), "restart": ("Restart", "Restarting"), "start": ("Start", "Starting"),
                       "slow": ("Slow down", "Slowing down"), "slowest": ("Slow down", "Slowing down"),
                       "normal": ("Set back", "Setting back")}[action]
        service = actions.data_service(item) if action in ("stop", "restart") else ""
        title = f"{verb} {name}?" if action != "normal" else f"Set {name} back to normal?"
        procs = actions.members(item)
        target = actions.describe(item)
        if item.kind == "win" and 1 < len(procs):
            pids = ", ".join(str(p.pid) for p in procs[:12])
            target += f"\nPID {pids}" + (f" and {len(procs) - 12} more" if len(procs) > 12 else "")
        ok = ConfirmDialog.ask(self, title, target, actions.consequences(item, action), verb if action != "normal" else "Set to normal",
                               danger=action in ("stop", "restart"),
                               warning=("This is a data service", service) if service else None,
                               must_tick="I understand that work in progress is interrupted" if service else "")
        if ok and action == "stop" and actions.needs_double_confirm(item):
            ok = ConfirmDialog.ask(self, "Are you sure about Explorer?", target,
                                   ["Your taskbar and desktop will disappear. To bring them back, press Ctrl+Shift+Esc, "
                                    "choose Run new task, and type explorer."], "Stop Explorer")
        if not ok:
            return
        page = self.pages[item.kind]
        self._busy.add(item.key)
        page.set_busy(item.key, doing + "…")
        self.toast.show_message(f"{doing} {name}…", "You can keep using the app.", busy=True)

        def finished(result):
            self._busy.discard(item.key)
            page.set_busy(item.key, "")
            self.toast.show_message(f"{name}", result[1], ok=result[0])
            self.refresh_now()
        self._run(lambda: actions.perform(item, action), finished)

    def ask_shutdown(self):
        dk = len([i for i in self.docker.items if i.extra["state"] == "running"]) if self.docker else 0
        lines = [f"This ends {DISTRO} and everything in it" + (f", and stops Docker with its {dk} running containers." if dk else ".")]
        if not ConfirmDialog.ask(self, "Shut down all of WSL?", "wsl --shutdown", lines, "Shut down WSL",
                                 warning=("This stops your data services", "NiFi, ClickHouse and every database in Docker stop at once. "
                                          "Running loads are interrupted, and you have to start NiFi again yourself."),
                                 must_tick="I understand that NiFi and Docker will stop"):
            return
        self.shutdown_button.setEnabled(False)
        self.toast.show_message("Shutting down WSL…", "This can take a few seconds.", busy=True)

        def finished(result):
            self.toast.show_message("WSL", result[1], ok=result[0])
            self.refresh_now()
        self._run(actions.shutdown_wsl, finished)

    def _run(self, fn, finished):
        bridge = _Bridge(self)
        bridge.done.connect(finished)
        bridge.done.connect(bridge.deleteLater)
        self.pool.start(_Job(fn, bridge.done))

    # ------------------------------------------------------------ settings, tray, leaving
    def open_settings(self):
        d = SettingsDialog(self, self.settings, self.say_status)
        if d.exec():
            d.apply()
            T.set_limits(self.settings)
            self.refresh_now()
            self.mute.setChecked(self.settings["alerts"])
            self.voice_on.setChecked(self.settings["voice"])
            self._open_archive()
            self.set_panel(self.settings["desktop_panel"])
            for key in ("win", "wsl", "docker"):
                self.pages[key].refresh(True)

    def _set_voice(self, on):
        if not on:
            self.speaker.stop()
        if self.settings["voice"] != on:
            self.settings["voice"] = on
            self.settings.save()

    def _set_alerts(self, on):
        if self.settings["alerts"] != on:
            self.settings["alerts"] = on
            self.settings.save()

    def _open_archive(self):
        want = self.settings["keep_history"]
        if want and not self.archive:
            try:
                self.archive = Archive(str(folder("data") / "history.sqlite"))
            except Exception as e:
                actions.log("history", "history.sqlite", f"FAILED: {e}")
        elif not want and self.archive:
            self.archive.close(self.history.labels)
            self.archive = None
            self.pages["history"].range.choose("1")
        self.pages["history"].archive = self.archive
        self.pages["history"].refresh()

    def _open_alert(self):
        self.bring_up()
        kind = {"g": "win", "w": "win", "u": "wsl", "d": "docker"}.get((self._alert_key or "t")[0])
        if kind and self._alert_key != "total":
            item = self.find(kind, self._alert_key)
            if item and any(flag == "busy" for flag, _ in item.flags):
                self.show_details(kind, self._alert_key)
            else:
                self.open_item(kind, self._alert_key)
        else:
            self.go("over")

    def restart_as_admin(self):
        if getattr(sys, "frozen", False):
            exe, args = sys.executable, single.WAIT
            os.environ["PYINSTALLER_RESET_ENVIRONMENT"] = "1"       # let the new copy unpack itself afresh
        else:
            exe, args = sys.executable, f'"{Path(__file__).resolve().parent.parent / "app.py"}" {single.WAIT}'
        if ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, args, None, 1) > 32:
            self.quit()
        else:
            self.toast.show_message("Still running as a standard user", "Windows did not give administrator rights.", ok=False)

    def closeEvent(self, e):
        if (self.settings["close_to_tray"] or self.panel) and not self._quitting:
            e.ignore()
            self.hide()
            return
        self.shut()
        e.accept()
        QApplication.quit()

    def quit(self):
        self._quitting = True
        self.close()

    def shut(self):
        if self.panel:
            self.panel.hide()
        self.hide()
        self.tray.hide()
        self.speaker.close()
        for t in self.pollers:
            t.stop()
        for t in self.pollers:
            t.wait(6000)
        self.pollers = []
        if self.archive:
            self.archive.close(self.history.labels)
            self.archive = None
