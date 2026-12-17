"""Confirm and settings dialogs: glass panes over a dimmed window."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QDialog, QDoubleSpinBox, QGridLayout, QSpinBox, QVBoxLayout, QWidget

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
    WIDTH = 560

    def __init__(self, parent, settings, hear=None):
        super().__init__(parent, T.WIN)
        self.setWindowTitle("Settings")
        self.s, self.fields = settings, {}
        self.box.addWidget(Label("Settings", T.title(20, 600)))
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(0, 1)
        r = 0

        def head(text):
            nonlocal r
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

        head("“Heavy only” filter")
        field("heavy_mem_gb", "Memory above", 0.1, 512, " GB")
        field("heavy_cpu", "or CPU above", 0.5, 100, " %")
        head("Gauge colours")
        field("level_warn", "Processor, memory and disks turn amber above", 10, 99, " %")
        field("level_bad", "and red above", 10, 100, " %")
        head("Alerts")
        check("alerts", "Warn me when a limit is passed")
        check("voice", "Say alerts out loud")
        if hear:
            sample = GlassButton("Hear it", height=28)
            sample.clicked.connect(hear)
            grid.addWidget(sample, r - 1, 1, Qt.AlignmentFlag.AlignRight)
        check("popup", "Also show a message in the corner of the screen")
        field("alert_total_mem", "Total memory above", 10, 99, " %")
        field("alert_item_mem_gb", "One app, process or container above", 0.1, 512, " GB")
        field("alert_item_cpu", "or its CPU above", 1, 100, " %")
        field("alert_seconds", "for longer than", 5, 3600, " seconds", whole=True)
        head("Running")
        check("keep_history", "Keep 7 days of history on disk")
        check("desktop_panel", "Show the system panel on my desktop")
        check("online", "Show ping and public address on the System screen")
        check("close_to_tray", "Keep watching from the tray when I close the window")
        self.box.addLayout(grid)
        self.box.addSpacing(8)
        save, cancel = GlassButton("Save", tone="primary", height=38), GlassButton("Cancel", height=38)
        save.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        self.box.addLayout(row(None, cancel, save))

    def apply(self):
        for key, w in self.fields.items():
            self.s[key] = w.isChecked() if isinstance(w, Check) else w.value()
        self.s.save()
