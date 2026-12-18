"""Confirm and settings dialogs: glass panes over a dimmed window."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QApplication, QDialog, QDoubleSpinBox, QGridLayout, QPlainTextEdit, QSpinBox, QVBoxLayout, QWidget

from monitor import about, startup
from monitor.host import MAC, NAME
from . import theme as T
from .widgets import AA, Check, GlassButton, Label, column, row


class _Dim(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setGeometry(parent.rect())
        self.show()

    def paintEvent(self, _):
        QPainter(self).fillRect(self.rect(), QColor(0, 5, 18, 168))


class GlassDialog(QDialog):
    WIDTH = 500

    def __init__(self, parent, tint=None):
        super().__init__(parent, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.tint = tint
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(42, 38, 42, 38)
        self.box.setSpacing(12)
        self.setFixedWidth(self.WIDTH)

    def exec(self):
        dim = _Dim(self.parentWidget()) if self.parentWidget() else None
        self.adjustSize()
        if dim:
            c = self.parentWidget().mapToGlobal(self.parentWidget().rect().center())
            self.move(c.x() - self.width() // 2, c.y() - self.height() // 2)
        try:
            return super().exec()
        finally:
            if dim:
                dim.deleteLater()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(AA)
        pane = QRectF(self.rect()).adjusted(14, 12, -14, -16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(6, 24, 60, 252))
        p.drawPath(T.pane(pane, 22))
        T.glass(p, pane, 22, self.tint, 1.1)


class _Warning(QWidget):
    """An amber pane with the one thing to know before going on."""

    def __init__(self, head, body, parent=None):
        super().__init__(parent)
        lay = column(Label(head, T.ui(13, 600), T.INK), Label(body, T.ui(13), QColor("#E9DDC3"), wrap=True), spacing=3,
                     margins=(50, 12, 16, 13))
        self.setLayout(lay)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(AA)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(T.alpha(T.WARN, 150), 1))
        p.setBrush(T.alpha(T.WARN, 30))
        T.block(p, r, 12)
        T.text(p, QRectF(17, 12, 24, 22), T.Icon.WARNING, T.icon_font(18), T.WARN, elide=False)


class ConfirmDialog(GlassDialog):
    """Names the target and says what will happen. Cancel is the default, so Enter never stops anything."""

    def __init__(self, parent, title, target, lines, button, danger=True, warning=None, must_tick=""):
        super().__init__(parent, QColor("#D2383D") if danger else T.WIN)
        self.setWindowTitle(title)
        self.box.addWidget(Label(title, T.title(20, 600), wrap=True))
        if target:
            t = Label(target, T.ui(13), T.INK2, wrap=True)
            t.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.box.addWidget(t)
        for line in lines:
            self.box.addWidget(Label(line, T.ui(14), T.INK, wrap=True))
        if warning:
            self.box.addWidget(_Warning(*warning))
        self.yes = GlassButton(button, tone="danger" if danger else "primary", height=38)
        no = GlassButton("Cancel", height=38)
        if must_tick:
            tick = Check(must_tick)
            tick.toggled.connect(self.yes.setEnabled)
            self.yes.setEnabled(False)
            self.box.addWidget(tick)
            self.tick = tick
        self.box.addSpacing(8)
        self.box.addLayout(row(None, no, self.yes))
        self.yes.clicked.connect(self.accept)
        no.clicked.connect(self.reject)
        no.setFocus()
        self._no = no

    def showEvent(self, e):
        super().showEvent(e)
        self._no.setFocus()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            focus = self.focusWidget()
            if isinstance(focus, GlassButton):
                focus.click()
            return
        super().keyPressEvent(e)

    @classmethod
    def ask(cls, *args, **kw):
        return cls(*args, **kw).exec() == QDialog.DialogCode.Accepted


class SettingsDialog(GlassDialog):
    WIDTH = 900                         # two columns, so it also fits on a small laptop

    def __init__(self, parent, settings, hear=None, about=None):
        super().__init__(parent, T.WIN)
        self.setWindowTitle("Settings")
        self.s, self.fields = settings, {}
        self.box.addWidget(Label("Settings", T.title(20, 600)))
        grids = []
        for _ in range(2):
            g = QGridLayout()
            g.setHorizontalSpacing(18)
            g.setVerticalSpacing(5)
            g.setColumnStretch(0, 1)
            grids.append(g)
        grid, r = grids[0], 0

        def head(text):
            nonlocal r
            if r:
                grid.setRowMinimumHeight(r, 10)
                r += 1
            grid.addWidget(Label(text, T.ui(13, 600), T.ICE), r, 0, 1, 2)
            r += 1

        def field(key, label, lo, hi, suffix, whole=False):
            nonlocal r
            box = QSpinBox() if whole else QDoubleSpinBox()
            if not whole:
                box.setDecimals(1)
            box.setRange(lo, hi)
            box.setSuffix(suffix)
            box.setValue(settings[key])
            box.setAccessibleName(label)
            grid.addWidget(Label(label, T.ui(13), T.INK), r, 0)
            grid.addWidget(box, r, 1)
            self.fields[key] = box
            r += 1

        def check(key, label):
            nonlocal r
            box = Check(label)
            box.setChecked(settings[key])
            grid.addWidget(box, r, 0, 1, 2)
            self.fields[key] = box
            r += 1

        head("General")
        self.start = Check(f"Start automatically when I sign in to {'this Mac' if MAC else NAME}")
        self.start.setChecked(startup.enabled())
        self.start.setEnabled(startup.settled())
        if not startup.settled():
            self.start.setToolTip("Move SysSentinel to your Applications folder first.")
        grid.addWidget(self.start, r, 0, 1, 2)
        r += 1
        check("close_to_tray", "Keep running in the background when I close the window")
        check("keep_history", "Keep 7 days of history on this computer")
        check("online", "Measure the ping and look up the public address")
        check("count_me", "Count this computer in the anonymous user count")
        self.fields["count_me"].setToolTip("Once a day SysSentinel adds one to a count of users, so its maker knows how many people use it. "
                                           "Only Windows or Mac and the version are sent, nothing about you or this computer.")
        head("Floating panel" if MAC else "Desktop panel")
        check("desktop_panel", "Show the floating panel" if MAC else "Show on desktop")
        self.fields["desktop_panel"].setToolTip(("A small panel above your windows with processor, memory, drives and network. " if MAC else
                                                 "A small panel with temperatures, memory, drives and network. ")
                                                + "The same as the button on the System screen.")
        if MAC:                                     # it always floats there; Windows keeps the one panel it has
            check("panel_small", "Small: only the main readings")
        else:
            check("panel_on_top", "Keep the panel above other windows")
        head("Gauge colors")
        field("level_warn", "Amber (high) above", 10, 99, " %")
        field("level_bad", "Red (critical) above", 10, 100, " %")
        head("“Heavy only” filter in the tables")
        field("heavy_mem_gb", "Memory above", 0.1, 512, " GB")
        field("heavy_cpu", "or CPU above", 0.5, 100, " %")
        grid.setRowStretch(r, 1)
        grid, r = grids[1], 0
        head("Alerts")
        check("alerts", "Alert me when a limit is exceeded")
        check("voice", "Read alerts aloud")
        if hear:
            sample = GlassButton("Play sample", height=28)
            sample.clicked.connect(hear)
            grid.addWidget(sample, r - 1, 1, Qt.AlignmentFlag.AlignRight)
        check("popup", "Also show desktop notifications")
        field("alert_total_mem", "Total memory above", 10, 99, " %")
        field("alert_item_mem_gb", "One app or container: memory above", 0.1, 512, " GB")
        field("alert_item_cpu", "One app or container: CPU above", 1, 100, " %")
        field("alert_seconds", "Only if it lasts longer than", 5, 3600, " seconds", whole=True)
        grid.setRowStretch(r, 1)
        self.box.addLayout(row(*grids, spacing=44))
        self.box.addSpacing(10)
        save, cancel = GlassButton("Save", tone="primary", height=38), GlassButton("Cancel", height=38)
        save.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        left = []
        if about:
            info = GlassButton("About", height=38)
            info.clicked.connect(about)
            left = [info]
        self.box.addLayout(row(*left, None, cancel, save))

    def apply(self):
        if self.start.isChecked() != startup.enabled():
            startup.enable(self.start.isChecked())
        for key, w in self.fields.items():
            self.s[key] = w.isChecked() if isinstance(w, Check) else w.value()
        self.s.save()


class StartDialog(GlassDialog):
    """Shown once, at the first start."""

    def __init__(self, parent):
        super().__init__(parent, T.WIN)
        self.setWindowTitle("Start automatically")
        place = "in the menu bar" if MAC else "next to the clock"
        self.box.addWidget(Label("Start SysSentinel automatically?", T.title(20, 600), wrap=True))
        self.box.addWidget(Label(f"SysSentinel can start when you sign in to {'this Mac' if MAC else NAME} and monitor your system in the background, "
                                 f"even when its window is closed. Open it at any time from its icon {place}.", T.ui(14), T.INK, wrap=True))
        self.box.addWidget(Label("To exit, right-click the icon and choose Quit. You can change this at any time in Settings.", T.ui(13), T.INK2,
                                 wrap=True))
        self.box.addWidget(Label("Once a day SysSentinel adds one to an anonymous count of users. Only Windows or Mac and the version are sent. "
                                 "Turn it off in Settings if you prefer.", T.ui(13), T.INK2, wrap=True))
        yes, no = GlassButton("Start automatically", tone="primary", height=38), GlassButton("Not now", height=38)
        yes.clicked.connect(self.accept)
        no.clicked.connect(self.reject)
        self.box.addSpacing(8)
        self.box.addLayout(row(None, no, yes))
        self._yes = yes

    def showEvent(self, e):
        super().showEvent(e)
        self._yes.setFocus()


class AboutDialog(GlassDialog):
    WIDTH = 560

    def __init__(self, parent, report):
        """report: a function that returns the text for a problem report."""
        super().__init__(parent, T.WIN)
        self.setWindowTitle("About SysSentinel")
        self.box.addWidget(Label("SysSentinel", T.title(24, 700)))
        self.box.addWidget(Label(f"Version {about.VERSION}, developed by {about.AUTHOR}", T.ui(14), T.INK))
        self.box.addWidget(Label(about.PROMISE, T.ui(13), T.INK2, wrap=True))
        self.box.addWidget(self._links(("Website and source code", about.HOME), ("Report a problem", about.ISSUES),
                                       *((("Write an email", "mailto:" + about.EMAIL),) if about.EMAIL else ())))
        self.box.addWidget(Label("Having a problem? Copy this report and paste it into a new issue on GitHub. It contains no program names, "
                                 "personal data or network details, and nothing is sent automatically.", T.ui(13), T.INK, wrap=True))
        self.text = QPlainTextEdit(report())
        self.text.setReadOnly(True)
        self.text.setFixedHeight(210)
        self.text.setStyleSheet("QPlainTextEdit { background: rgba(2, 10, 32, 170); border: 1px solid rgba(120, 170, 255, 70); border-radius: 8px;"
                                " padding: 6px; } QPlainTextEdit > QWidget { background: transparent; }")
        self.text.setAccessibleName("Report")
        self.box.addWidget(self.text)
        self.box.addWidget(Label("Free software under the MIT license. Built with Python, Qt (PySide6, LGPL), psutil and Fluent icons.",
                                 T.ui(12), T.INK2, wrap=True))
        self.copy, done = GlassButton("Copy report", height=38), GlassButton("Close", tone="primary", height=38)
        self.copy.clicked.connect(self._copy)
        done.clicked.connect(self.accept)
        self.box.addSpacing(4)
        self.box.addLayout(row(self.copy, None, done))

    def _links(self, *links):
        label = Label("", T.ui(13, 600), T.CALM)
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setText("&nbsp;&nbsp;&nbsp;&nbsp;".join(f'<a style="color:{T.CALM.name()}" href="{to}">{text}</a>' for text, to in links))
        label.setOpenExternalLinks(True)
        return label

    def _copy(self):
        QApplication.clipboard().setText(self.text.toPlainText())
        self.copy.setText("Copied")
