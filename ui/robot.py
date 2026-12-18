"""The face in the side bar of the robot style. Its eyes, lights and mouth show real readings."""
from __future__ import annotations

import random
from collections import deque

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient
from PySide6.QtWidgets import QWidget

from . import theme as T

WORDS = {"Processor": ("Processor is busy", "Processor is overloaded"), "Memory": ("Memory is filling up", "Memory is almost full"),
         "Disk": ("Disk is busy", "Disk is overloaded")}


def verdict(cpu, mem, disk, level=None):
    """(0 calm, 1 amber or 2 red, what to say) for the worst of the three."""
    values = {"Processor": cpu, "Memory": mem, "Disk": disk or 0}
    rank = {n: (v >= T.LIMITS["warn"]) + (v >= T.LIMITS["bad"]) for n, v in values.items()}
    if level is not None:               # the system knows better than the percentage
        rank["Memory"] = level
    worst = max(values, key=lambda n: (rank[n], values[n]))
    return rank[worst], WORDS[worst][rank[worst] - 1] if rank[worst] else "All systems normal"


def _poly(*points):
    path = QPainterPath()
    path.addPolygon(QPolygonF([QPointF(*a) for a in points]))
    path.closeSubpath()
    return path


class RobotFace(QWidget):
    """Eyes: the worst level of the machine. Three lights: processor, memory, disk. Mouth: the last processor readings, or
    speech while the voice talks. A click asks it how the computer is doing."""

    clicked = Signal()

    BARS = 11

    def __init__(self, parent=None):
        super().__init__(parent)
        self.values, self.level, self.words = (0.0, 0.0, 0.0), 0, "Starting…"
        self.lights = (T.CALM,) * 3
        self.trail = deque([0.0] * self.BARS, maxlen=self.BARS)
        self.setMinimumHeight(120)
        self.setMaximumHeight(178)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._speech, self._beat = None, QTimer(self, interval=90, timeout=self._move_mouth)      # runs only during speech

    def sizeHint(self):
        return QSize(184, 178)

    def feed(self, cpu, mem, disk, level=None):
        self.values = cpu, mem, disk or 0
        self.lights = T.level_color(cpu), T.memory_color(mem, level), T.level_color(disk or 0)
        self.trail.append(cpu)
        self.level, self.words = verdict(cpu, mem, disk, level)
        self.setAccessibleName(self.words)
        self.setToolTip(f"Processor {cpu:.0f}%, memory {mem:.0f}%, disk {disk or 0:.0f}% busy\nClick for a spoken summary")
        self.update()

    def talk(self, on):
        if on:
            self._beat.start()
        else:
            self._beat.stop()
            self._speech = None
        self.update()

    def _move_mouth(self):
        if self.isVisible():
            middle = self.BARS // 2
            self._speech = [random.uniform(15, 100) * (1 - abs(n - middle) / (middle + 2)) for n in range(self.BARS)]
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.clicked.emit()
        else:
            super().keyPressEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        tone = (T.CALM, T.WARN, T.BAD)[self.level]
        p.save()
        scale = (self.height() - 24) / 154              # smaller in a small window
        p.translate((self.width() - 184 * scale) / 2, 0)
        p.scale(scale, scale)
        self._head(p, tone)
        self._visor(p, tone)
        self._mouth(p, tone)
        p.restore()
        T.text(p, QRectF(0, self.height() - 24, self.width(), 20), self.words, T.ui(12, 600), T.INK if not self.level else tone,
               Qt.AlignmentFlag.AlignCenter)
        if self.hasFocus():
            p.setPen(QPen(QColor("#A5EBFF"), 1.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            T.block(p, QRectF(self.rect()).adjusted(1, 1, -1, -1), 12)

    def _head(self, p, tone):
        halo = QRadialGradient(QPointF(92, 78), 92)
        halo.setColorAt(0, T.alpha(tone, 70))
        halo.setColorAt(1, T.alpha(tone, 0))
        p.fillRect(QRectF(0, 0, 184, 152), halo)
        p.setPen(QPen(QColor("#5E8FD6"), 2.4))
        p.drawLine(QPointF(92, 24), QPointF(92, 11))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.alpha(tone, 70))
        p.drawEllipse(QPointF(92, 8), 7, 7)
        p.setBrush(T.liquid(QRectF(88, 4, 8, 8), tone))
        p.drawEllipse(QPointF(92, 8), 4, 4)
        steel = T.vgrad(QRectF(0, 50, 1, 40), (0, QColor("#6FA0E6")), (0.5, QColor("#1D478F")), (1, QColor("#0B2355")))
        for x, s in ((14, -1), (170, 1)):                                           # ears
            p.setBrush(QBrush(steel))
            p.drawPath(_poly((x, 50), (x + 8 * s, 56), (x + 8 * s, 84), (x, 90)))
            p.setBrush(tone)
            p.drawRect(QRectF(x + (3 if s > 0 else -5), 62, 2, 16))
        head = _poly((38, 22), (146, 22), (168, 42), (168, 94), (148, 122), (124, 140), (60, 140), (36, 122), (16, 94), (16, 42))
        box = head.boundingRect()
        p.setBrush(QBrush(T.vgrad(box, (0, QColor("#2A5CAE")), (0.4, QColor("#123272")), (1, QColor("#061A45")))))
        p.setPen(QPen(QBrush(T.vgrad(box, (0, QColor("#B4D6FF")), (0.3, QColor("#3E74C8")), (1, QColor("#1B438C")))), 2.2))
        p.drawPath(head)
        p.setPen(Qt.PenStyle.NoPen)                                                 # light on the forehead, as on the panes
        p.setBrush(QBrush(T.vgrad(QRectF(0, 24, 1, 26), (0, QColor(255, 255, 255, 80)), (1, QColor(255, 255, 255, 6)))))
        p.drawPath(_poly((40, 25), (145, 25), (163, 42), (110, 42), (96, 50), (20, 50), (20, 43)))
        p.setPen(QPen(QColor(1, 8, 28, 150), 1.2))                                  # seams of the jaw
        p.drawLine(QPointF(17, 94), QPointF(52, 100))
        p.drawLine(QPointF(167, 94), QPointF(132, 100))
        for n, light in enumerate(self.lights):                                       # one light per reading
            box = QRectF(72 + n * 15, 30, 10, 4)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(light)
            p.drawRect(box)
        for x, y in ((28, 46), (156, 46), (44, 116), (140, 116)):
            T.rivet(p, x, y)

    def _visor(self, p, tone):
        visor = _poly((34, 52), (150, 52), (159, 62), (152, 86), (142, 92), (42, 92), (32, 86), (25, 62))
        box = visor.boundingRect()
        p.setPen(QPen(T.alpha(tone, 150), 1.4))
        p.setBrush(QBrush(T.vgrad(box, (0, QColor("#010615")), (1, QColor("#06204F")))))
        p.drawPath(visor)
        p.setPen(Qt.PenStyle.NoPen)
        for x, s in ((62, 1), (122, -1)):
            glow = QRadialGradient(QPointF(x, 72), 26)
            glow.setColorAt(0, T.alpha(tone, 130))
            glow.setColorAt(1, T.alpha(tone, 0))
            p.fillRect(QRectF(x - 26, 53, 52, 38), glow)
            # Calm eyes are open, amber ones narrow, red ones frown.
            if self.level == 0:
                eye = _poly((x - 13, 72), (x - 7, 61), (x + 7, 61), (x + 13, 72), (x + 7, 83), (x - 7, 83))
            elif self.level == 1:
                eye = _poly((x - 14, 68), (x + 14, 68), (x + 8, 81), (x - 8, 81))
            else:
                eye = _poly((x - 14 * s, 62), (x + 14 * s, 72), (x + 8 * s, 82), (x - 9 * s, 80))
            p.setBrush(T.liquid(eye.boundingRect(), tone))
            p.drawPath(eye)
            p.setBrush(QColor(255, 255, 255, 190))
            p.drawEllipse(QPointF(x - 3, 70 if not self.level else 73), 2.6, 2.6)

    def _mouth(self, p, tone):
        box = QRectF(56, 103, 72, 25)
        p.setPen(QPen(QColor(120, 180, 255, 110), 1))
        p.setBrush(QColor(1, 7, 26, 210))
        p.drawPath(_poly((56, 103), (128, 103), (128, 117), (118, 128), (66, 128), (56, 117)))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tone)
        step = (box.width() - 22) / self.BARS
        for n, v in enumerate(self._speech or self.trail):
            h = 2 + 17 * min(1.0, v / 100)
            p.drawRect(QRectF(box.left() + 11 + n * step + 0.8, box.center().y() - h / 2, step - 1.6, h))
