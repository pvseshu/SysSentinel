"""Glass building blocks: cards, buttons, the stat tiles, sparklines and toasts."""
from __future__ import annotations

from collections import deque

from PySide6.QtCore import (QAbstractAnimation, QEasingCurve, QPointF, QPropertyAnimation, QRectF, QSize, Qt, QTimer,
                            QVariantAnimation, Signal)
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QAbstractButton, QCheckBox, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLineEdit, QSizePolicy,
                               QVBoxLayout, QWidget)

from . import theme as T

AA = QPainter.RenderHint.Antialiasing
AL = Qt.AlignmentFlag


class GlassCard(QFrame):
    """A pane other widgets sit on. The margin leaves room for its shadow."""

    M = 6

    def __init__(self, parent=None, tint=None, radius=18):
        super().__init__(parent)
        self.tint, self.radius = tint, radius

    def pane(self):
        return QRectF(self.rect()).adjusted(self.M, self.M - 2, -self.M, -self.M)

    def paintEvent(self, _):
        p = QPainter(self)
        T.glass(p, self.pane(), self.radius, self.tint)


class Label(QLabel):
    def __init__(self, text="", font=None, color=T.INK, wrap=False, parent=None):
        super().__init__(text, parent)
        self.setFont(font or T.ui(13))
        self.setWordWrap(wrap)
        if not wrap:
            self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.tone(color)

    def setFont(self, f):
        self._f = f
        super().setFont(f)

    def tone(self, color):
        fam = self._f.families()[0]
        self.setStyleSheet(f"color: {QColor(color).name()}; font-family: '{fam}'; font-size: {self._f.pixelSize()}px;"
                           f" font-weight: {int(self._f.weight())}; background: transparent;")


class GlassButton(QAbstractButton):
    """tone: 'plain', 'primary' or 'danger'. Checkable buttons light up when on."""

    def __init__(self, text="", icon="", tone="plain", parent=None, height=34):
        super().__init__(parent)
        self.setText(text)
        self.setAccessibleName(text)
        self.glyph, self.tone, self._h = icon, tone, height
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def sizeHint(self):
        w = T.width(T.ui(13, 600), self.text()) + (24 if self.glyph and self.text() else 0)
        return QSize(int(w + 30) if self.text() else self._h, self._h)

    minimumSizeHint = sizeHint

    def set_label(self, text, icon=None):
        self.setText(text)
        self.setAccessibleName(text)
        self.glyph = self.glyph if icon is None else icon
        self.updateGeometry()
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(AA)
        if not self.isEnabled():
            p.setOpacity(0.38)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        rad = r.height() / 2
        hover, down, on = self.underMouse() and self.isEnabled(), self.isDown(), self.isChecked()
        base = {"primary": T.WIN, "danger": QColor("#D2383D")}.get(self.tone)
        if on:
            base = T.mix(T.WIN, QColor("#0A2250"), 0.18)
        p.setPen(Qt.PenStyle.NoPen)
        if base:
            p.setBrush(T.liquid(r, T.mix(base, QColor("black"), 0.16) if down else
                                T.mix(base, QColor("white"), 0.10) if hover else base))
        else:
            a = 52 if hover else 30
            p.setBrush(QBrush(T.vgrad(r, (0, QColor(120, 180, 255, a + 34)), (0.5, QColor(90, 150, 255, a + 8)),
                                      (1, QColor(90, 150, 255, a)))))
        T.block(p, r, rad)
        if not down:
            shine = r.adjusted(rad * 0.55, 2, -rad * 0.55, -r.height() * 0.54)
            p.setBrush(QBrush(T.vgrad(shine, (0, QColor(255, 255, 255, 104 if base else 44)), (1, QColor(255, 255, 255, 10)))))
            T.block(p, shine, shine.height() / 2)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#A5EBFF") if self.hasFocus() else QColor(255, 255, 255, 64), 1.6 if self.hasFocus() else 1))
        T.block(p, r, rad)
        f = T.ui(13, 600)
        tw = T.width(f, self.text())
        total = tw + (24 if self.glyph and self.text() else 16 if self.glyph else 0)
        x = r.center().x() - total / 2
        if self.glyph:
            T.text(p, QRectF(x, r.top(), 18, r.height()), self.glyph, T.icon_font(14), T.INK, elide=False)
            x += 24
        if self.text():
            T.text(p, QRectF(x, r.top() - 0.5, tw + 4, r.height()), self.text(), f, T.INK, elide=False)


class Check(QCheckBox):
    """A check box with a visible tick."""

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.isChecked():
            p = QPainter(self)
            T.text(p, QRectF(0, 0, 20, self.height()), T.Icon.CHECK, T.icon_font(12), QColor("white"), AL.AlignCenter, elide=False)


class SearchBox(QLineEdit):
    def __init__(self, hint, parent=None):
        super().__init__(parent)
        self.setPlaceholderText(hint)
        self.setAccessibleName(hint)
        self.setClearButtonEnabled(False)
        self.setFixedWidth(250)

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        T.text(p, QRectF(13, 0, 18, self.height()), T.Icon.SEARCH, T.icon_font(14), T.INK2, elide=False)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape and self.text():
            self.clear()
        else:
            super().keyPressEvent(e)


def spark_path(values, rect, top):
    n = len(values)
    step = rect.width() / max(1, n - 1)
    return QPolygonF([QPointF(rect.left() + i * step, rect.bottom() - min(1, v / top) * rect.height())
                      for i, v in enumerate(values)])


def paint_spark(p, rect, values, color, top, fill=True, capacity=None):
    """Newest value at the right edge. Short series start part-way instead of being stretched."""
    if len(values) < 2 or top <= 0:
        return
    if capacity and len(values) < capacity:
        rect = QRectF(rect.right() - rect.width() * (len(values) - 1) / (capacity - 1), rect.top(),
                      rect.width() * (len(values) - 1) / (capacity - 1), rect.height())
    p.setRenderHint(AA)
    poly = spark_path(list(values), rect, top)
    if fill:
        area = QPainterPath()
        area.addPolygon(poly)
        area.lineTo(rect.bottomRight())
        area.lineTo(rect.bottomLeft())
        area.closeSubpath()
        p.fillPath(area, T.vgrad(rect, (0, T.alpha(color, 96)), (1, T.alpha(color, 4))))
    p.setPen(QPen(color, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPolyline(poly)


def flow_top(values):
    """The upper end of the scale for a speed. A few kilobytes stay near the ground instead of filling the graph."""
    return max(max(values, default=0), 256 * T.KB) * 1.15


class Animated(QWidget):
    """Eases shown values towards new ones. Skips the animation when hidden or when nothing visible changes."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._shown, self._from, self._to = [], [], []
        self._anim = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=420)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._step)

    def glide(self, values, threshold):
        values = [float(v) for v in values]
        if len(values) != len(self._shown) or not self.isVisible() or \
                max((abs(a - b) for a, b in zip(values, self._shown)), default=0) < threshold:
            self._anim.stop()
            self._shown = values
            self.update()
            return
        self._from, self._to = list(self._shown), values
        self._anim.stop()
        self._anim.start(QAbstractAnimation.DeletionPolicy.KeepWhenStopped)

    def _step(self, t):
        self._shown = [a + (b - a) * t for a, b in zip(self._from, self._to)]
        self.update()


class GaugeTile(Animated):
    """CPU and memory: a glossy ring with the number inside, words and two minutes of history beside it."""

    POINTS = 60

    def __init__(self, name, parent=None):
        super().__init__(parent)
        self.name, self.lines, self.level = name, (), None
        self.trail = deque(maxlen=self.POINTS)
        self._shown = [0.0]
        self.setMinimumSize(210, 118)

    def feed(self, pct, *lines, level=None):
        self.lines, self.level = lines, level
        self.trail.append(pct)
        self.setAccessibleName(f"{self.name} {pct:.0f} percent, {', '.join(lines)}")
        self.glide([pct], 0.4)

    def paintEvent(self, _):
        p = QPainter(self)
        pane = QRectF(self.rect()).adjusted(6, 4, -6, -6)
        pct = self._shown[0]
        color = T.memory_color(pct, self.level)
        T.glass(p, pane, tint=color if color is not T.CALM else None, lift=1.4 if color is not T.CALM else 1.0)
        p.setRenderHint(AA)
        d = pane.height() - 28
        ring = QRectF(pane.left() + 16, pane.top() + 14, d, d)
        w = 10.0
        arc = ring.adjusted(w / 2, w / 2, -w / 2, -w / 2)
        (self._eye if T.ROBOT else self._ring)(p, ring, arc, w, pct, color, self.level is None)
        # number inside the ring
        value = f"{pct:.0f}"
        f, fu = T.num(27, 500), T.num(13, 400)
        total = T.width(f, value) + T.width(fu, "%") + 1
        x = ring.center().x() - total / 2
        T.text(p, QRectF(x, ring.top(), 60, ring.height()), value, f, T.INK, elide=False)
        T.text(p, QRectF(x + T.width(f, value) + 1, ring.top() + 5, 20, ring.height()), "%", fu, T.INK2, elide=False)
        # words and history
        left = ring.right() + 16
        right = pane.right() - 16
        T.text(p, QRectF(left, pane.top() + 13, right - left, 20), self.name, T.title(14, 600))
        for n, line in enumerate(self.lines):
            T.text(p, QRectF(left, pane.top() + 33 + n * 16, right - left, 17), line, T.ui(12), T.INK2)
        spark = QRectF(left, pane.top() + 70, right - left, pane.height() - 83)
        paint_spark(p, spark, self.trail, color, 100, capacity=self.POINTS)

    @staticmethod
    def _ring(p, ring, arc, w, pct, color, limits):
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(1, 7, 26, 170), w))
        p.drawEllipse(arc)
        warn, bad = T.LIMITS["warn"], T.LIMITS["bad"]           # where the limits are, always visible on the empty ring
        for a, b, c in ((warn, bad, T.WARN), (bad, 100, T.BAD)) if limits else ():
            p.setPen(QPen(T.alpha(c, 105), w * 0.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            p.drawArc(arc, round((90 - a * 3.6) * 16), round(-(b - a) * 3.6 * 16))
        span = -int(max(1.5, pct) / 100 * 360 * 16)
        for extra, a in ((9, 16), (5, 30)):
            p.setPen(QPen(T.alpha(color, a), w + extra, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(arc, 90 * 16, span)
        p.setPen(QPen(T.liquid(ring, color), w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(arc, 90 * 16, span)
        p.setPen(QPen(QColor(255, 255, 255, 150), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(arc.adjusted(-2.4, -2.4, 2.4, 2.4), 90 * 16, span)

    @staticmethod
    def _eye(p, ring, arc, w, pct, color, limits):
        """Robot style: 36 separate lights around a lens."""
        p.setPen(QPen(T.alpha(color, 90), 1))
        p.setBrush(QColor(1, 7, 26, 150))
        p.drawEllipse(ring.adjusted(w + 3, w + 3, -w - 3, -w - 3))
        p.setBrush(Qt.BrushStyle.NoBrush)
        lit, flat = pct / 100 * 36, Qt.PenCapStyle.FlatCap
        for n in range(36):
            at = n / 36 * 100
            part = min(1.0, max(0.0, lit - n)) if n else max(0.35, min(1.0, lit))
            off = QColor(90, 150, 255, 38) if not limits else T.alpha(T.BAD, 105) if at >= T.LIMITS["bad"] else T.alpha(T.WARN, 95) if at >= T.LIMITS["warn"] else QColor(90, 150, 255, 38)
            start = round((90 - n * 10 - 1.5) * 16)
            p.setPen(QPen(off, w * 0.8, Qt.PenStyle.SolidLine, flat))
            p.drawArc(arc, start, -7 * 16)
            if part > 0:
                shade = T.mix(QColor("#2BE3FF"), QColor("#1270FF"), n / 35) if color is T.CALM else color
                for wide, a in ((w + 5, 40), (w, 255)):
                    p.setPen(QPen(T.alpha(shade, a * part), wide, Qt.PenStyle.SolidLine, flat))
                    p.drawArc(arc, start, -7 * 16)


class FlowTile(QWidget):
    """Disk and network: two speeds, each with its own graph below it."""

    POINTS = 60

    def __init__(self, name, a_name, b_name, parent=None):
        super().__init__(parent)
        self.name, self.names = name, (a_name, b_name)
        self.a, self.b = deque([0.0], maxlen=self.POINTS), deque([0.0], maxlen=self.POINTS)
        self.busy = None
        self.setMinimumSize(210, 118)

    def feed(self, a, b, busy=None):
        """busy: percent of the time it was working, if it has such a thing."""
        self.a.append(a)
        self.b.append(b)
        self.busy = busy
        self.setAccessibleName(f"{self.name}: {self.names[0]} {T.fmt_rate(a)}, {self.names[1]} {T.fmt_rate(b)}")
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        pane = QRectF(self.rect()).adjusted(6, 4, -6, -6)
        tone = T.CALM if self.busy is None else T.level_color(self.busy)
        T.glass(p, pane, tint=tone if tone is not T.CALM else None, lift=1.4 if tone is not T.CALM else 1.0)
        p.setRenderHint(AA)
        left, half = pane.left() + 18, (pane.width() - 36) / 2
        T.text(p, QRectF(left, pane.top() + 13, half, 20), self.name, T.title(14, 600))
        if self.busy is not None:
            label = f"{self.busy:.0f}% busy"
            tw = T.width(T.ui(12, 600), label)
            T.text(p, QRectF(pane.right() - 18 - tw, pane.top() + 13, tw + 2, 20), label, T.ui(12, 600), T.INK if tone is T.CALM else tone,
                   elide=False)
            paint_orb(p, QPointF(pane.right() - 18 - tw - 11, pane.top() + 23), 4.2, tone)
        light, deep = T.ICE, QColor("#5B9BEF")
        for i, (series, color) in enumerate(((self.a, light), (self.b, deep))):
            x = left + i * half
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            T.block(p, QRectF(x, pane.top() + 69, 10, 3), 1.5)
            T.text(p, QRectF(x + 15, pane.top() + 61, half - 16, 18), self.names[i], T.ui(12), T.INK2)
            value, unit = T.split_rate(series[-1])
            T.number(p, x, pane.top() + 58, value, unit, 22)
            paint_spark(p, QRectF(x, pane.bottom() - 28, half - 10, 18), series, color, flow_top(series), capacity=self.POINTS)


class Chip(QWidget):
    """A small fact in a pill, with a status dot."""

    def __init__(self, text="", color=None, parent=None):
        super().__init__(parent)
        self.text, self.color = text, color
        self.setFixedHeight(28)

    def set(self, text, color=None):
        self.text, self.color = text, color
        self.setAccessibleName(text)
        self.updateGeometry()
        self.update()

    def sizeHint(self):
        return QSize(int(T.width(T.ui(12, 500), self.text)) + (38 if self.color else 24), 28)

    minimumSizeHint = sizeHint

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(AA)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.setBrush(QColor(255, 255, 255, 16))
        T.block(p, r, 14)
        x = r.left() + 12
        if self.color:
            paint_orb(p, QPointF(x + 4, r.center().y()), 4.5, self.color)
            x += 15
        T.text(p, QRectF(x, r.top(), r.right() - x - 4, r.height()), self.text, T.ui(12, 500), T.INK)


def paint_orb(p, centre, radius, color, lit=True):
    """A glossy bead that marks where something runs."""
    p.save()
    p.setRenderHint(AA)
    p.setPen(Qt.PenStyle.NoPen)
    if T.ROBOT:                         # a six-sided light
        if lit:
            p.setBrush(T.alpha(color, 60))
            p.drawPath(T.hexagon(centre, radius + 3))
        p.setBrush(T.liquid(QRectF(centre.x() - radius, centre.y() - radius, radius * 2, radius * 2), color if lit else T.SYSTEM))
        p.drawPath(T.hexagon(centre, radius + 0.6))
        p.restore()
        return
    if lit:
        p.setBrush(T.alpha(color, 50))
        p.drawEllipse(centre, radius + 2.5, radius + 2.5)
    box = QRectF(centre.x() - radius, centre.y() - radius, radius * 2, radius * 2)
    p.setBrush(T.liquid(box, color if lit else T.SYSTEM))
    p.drawEllipse(box)
    p.setBrush(QColor(255, 255, 255, 150 if lit else 70))
    p.drawEllipse(QRectF(box.left() + radius * 0.45, box.top() + radius * 0.2, radius * 1.1, radius * 0.7))
    p.restore()


class Segmented(QWidget):
    """Two or three choices in one pill."""

    changed = Signal(str)

    def __init__(self, options, parent=None):
        super().__init__(parent)
        self.options, self.value = options, options[0][0]
        self.setFixedHeight(30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName(" or ".join(o[1] for o in options))

    def sizeHint(self):
        return QSize(sum(self._widths()) + 6, 30)

    minimumSizeHint = sizeHint

    def _widths(self):
        return [int(T.width(T.ui(12, 600), o[1])) + 26 for o in self.options]

    def choose(self, value):
        if value != self.value:
            self.value = value
            self.update()
            self.changed.emit(value)

    def mousePressEvent(self, e):
        x = 3
        for (value, _), w in zip(self.options, self._widths()):
            if x <= e.position().x() < x + w:
                self.choose(value)
            x += w

    def keyPressEvent(self, e):
        keys = [o[0] for o in self.options]
        step = {Qt.Key.Key_Right: 1, Qt.Key.Key_Left: -1}.get(e.key())
        if step:
            self.choose(keys[(keys.index(self.value) + step) % len(keys)])
        else:
            super().keyPressEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(AA)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor("#A5EBFF") if self.hasFocus() else QColor(255, 255, 255, 40), 1))
        p.setBrush(QColor(1, 7, 26, 120))
        T.block(p, r, 15)
        x = 3.0
        for (value, label), w in zip(self.options, self._widths()):
            cell = QRectF(x, 3, w, 24)
            on = value == self.value
            if on:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(T.vgrad(cell, (0, QColor(255, 255, 255, 84)), (0.5, QColor(255, 255, 255, 40)),
                                          (1, QColor(255, 255, 255, 30)))))
                T.block(p, cell, 12)
            T.text(p, cell, label, T.ui(12, 600), T.INK if on else T.INK2, AL.AlignCenter, elide=False)
            x += w


class Toast(QWidget):
    """Says what an action did, then leaves."""

    def __init__(self, parent):
        super().__init__(parent)
        self.hide()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.icon, self.head, self.body, self.color = "", "", "", T.GOOD
        self._fx = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._fx)
        self._fade = QPropertyAnimation(self._fx, b"opacity", self, duration=260)
        self._fade.finished.connect(lambda: self._fx.opacity() < 0.05 and self.hide())
        self._timer = QTimer(self, singleShot=True, timeout=lambda: self._to(0.0))

    def _to(self, value):
        self._fade.stop()
        self._fade.setStartValue(self._fx.opacity())
        self._fade.setEndValue(value)
        self._fade.start()

    def show_message(self, head, body, ok=True, busy=False):
        self.icon = T.Icon.CLOCK if busy else T.Icon.CHECK if ok else T.Icon.WARNING
        self.color = T.ICE if busy else T.GOOD if ok else T.WARN
        self.head, self.body = head, body
        w = max(T.width(T.ui(14, 600), head), T.width(T.ui(12), body)) + 92
        self.resize(int(min(max(w, 260), 560)), 74)
        self.place()
        if not self.isVisible():
            self._fx.setOpacity(0.0)
        self.show()
        self.raise_()
        self.update()
        self._to(1.0)
        self._timer.start(60000 if busy else 5200 if ok else 9000)

    def place(self):
        parent = self.parentWidget()
        self.move(parent.width() - self.width() - 22, parent.height() - self.height() - 20)

    def paintEvent(self, _):
        p = QPainter(self)
        pane = QRectF(self.rect()).adjusted(6, 4, -6, -6)
        p.setRenderHint(AA)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(6, 27, 68, 244))
        p.drawPath(T.pane(pane, 16))
        T.glass(p, pane, 16, self.color)
        T.text(p, QRectF(pane.left() + 18, pane.top(), 26, pane.height()), self.icon, T.icon_font(20), self.color, elide=False)
        box = QRectF(pane.left() + 54, pane.top() + 11, pane.width() - 70, 21)
        T.text(p, box, self.head, T.ui(14, 600))
        T.text(p, box.translated(0, 21), self.body, T.ui(12), T.INK2)


def _fill(lay, widgets, spacing, margins):
    """Add widgets, layouts and None (stretch) in order."""
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for w in widgets:
        if w is None:
            lay.addStretch(1)
        elif isinstance(w, QWidget):
            lay.addWidget(w)
        else:
            lay.addLayout(w)
    return lay


def row(*widgets, spacing=10, margins=(0, 0, 0, 0)):
    return _fill(QHBoxLayout(), widgets, spacing, margins)


def column(*widgets, spacing=8, margins=(0, 0, 0, 0)):
    return _fill(QVBoxLayout(), widgets, spacing, margins)
