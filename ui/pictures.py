"""Pictures of the hardware, drawn with code: no image files, sharp at every size, and no memory kept."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QConicalGradient, QPainterPath, QPen, QRadialGradient

from . import theme as T

NOPEN = Qt.PenStyle.NoPen
GOLD, GOLD_DARK = QColor("#F0CE7C"), QColor("#A87B2C")


def _stage(p, rect, w, h):
    """Scale so a drawing of w by h units fits the rectangle, centred."""
    k = min(rect.width() / w, rect.height() / h)
    p.save()
    p.setRenderHint(p.RenderHint.Antialiasing)
    p.translate(rect.center().x() - w * k / 2, rect.center().y() - h * k / 2)
    p.scale(k, k)


def _shadow(p, r, radius):
    p.setPen(NOPEN)
    for n in range(4):
        p.setBrush(QColor(0, 0, 0, 34))
        p.drawRoundedRect(r.adjusted(-n, 1 - n, n, 3 + n), radius + n, radius + n)


def _block(p, r, radius, top, bottom, edge=70):
    p.setPen(QPen(QBrush(T.vgrad(r, (0, QColor(255, 255, 255, edge)), (1, QColor(255, 255, 255, edge // 5)))), 0.8))
    p.setBrush(QBrush(T.vgrad(r, (0, QColor(top)), (1, QColor(bottom)))))
    p.drawRoundedRect(r, radius, radius)


def chip(p, rect, label=""):
    """A desktop processor seen from above: board, gold contacts, brushed metal lid."""
    _stage(p, rect, 100, 100)
    body = QRectF(5, 4, 90, 90)
    _shadow(p, body, 6)
    _block(p, body, 5, "#1F6A5C", "#0E3A38")
    p.setPen(NOPEN)
    for n in range(13):                                     # parts around the lid
        at = 14 + n * 5.8
        for r in (QRectF(at, 7.5, 3.4, 3), QRectF(at, 87.5, 3.4, 3), QRectF(8.2, at - 1, 3, 3.4), QRectF(88.8, at - 1, 3, 3.4)):
            p.setBrush(GOLD if n % 3 else GOLD_DARK)
            p.drawRect(r)
    lid = QPainterPath()
    lid.addRoundedRect(QRectF(15, 14, 70, 70), 5, 5)
    for x, y in ((15, 31), (15, 67), (85, 31), (85, 67), (32, 14), (68, 14), (32, 84), (68, 84)):      # the cut-outs of the lid
        hole = QPainterPath()
        hole.addRoundedRect(QRectF(x - 4.5, y - 4.5, 9, 9), 3, 3)
        lid = lid.subtracted(hole)
    metal = QConicalGradient(QPointF(50, 49), 35)
    for pos, c in ((0, "#F4F8FD"), (0.13, "#9FAEC2"), (0.28, "#E2E9F2"), (0.42, "#8797AD"), (0.58, "#EEF3F9"), (0.72, "#98A8BD"),
                   (0.86, "#D5DEEA"), (1, "#F4F8FD")):
        metal.setColorAt(pos, QColor(c))
    p.setPen(QPen(QColor(255, 255, 255, 190), 0.9))
    p.setBrush(QBrush(metal))
    p.drawPath(lid)
    if label:
        T.text(p, QRectF(20, 38, 60, 18), label, T.title(14, 700), QColor("#2B3A50"), Qt.AlignmentFlag.AlignCenter, elide=False)
        p.setPen(QPen(QColor(43, 58, 80, 130), 1.1))
        p.drawLine(QPointF(34, 58), QPointF(66, 58))
    tri = QPainterPath(QPointF(8, 91))                      # the corner mark
    tri.lineTo(14, 91)
    tri.lineTo(8, 85)
    p.fillPath(tri, GOLD)
    p.restore()


def _fan(p, c, r, turn):
    p.setPen(QPen(QColor(255, 255, 255, 60), 0.8))
    p.setBrush(QColor("#070C15"))
    p.drawEllipse(c, r, r)
    p.setPen(NOPEN)
    for n in range(9):
        p.save()
        p.translate(c)
        p.rotate(turn + n * 40)
        blade = QPainterPath(QPointF(r * 0.22, 0))
        blade.cubicTo(r * 0.5, -r * 0.38, r * 0.78, -r * 0.42, r * 0.93, -r * 0.16)
        blade.cubicTo(r * 0.8, -r * 0.08, r * 0.5, r * 0.02, r * 0.26, r * 0.2)
        blade.closeSubpath()
        g = QRadialGradient(QPointF(0, 0), r)
        g.setColorAt(0.2, QColor("#33435C"))
        g.setColorAt(1, QColor("#8298B8"))
        p.fillPath(blade, QBrush(g))
        p.restore()
    hub = QRadialGradient(QPointF(c.x() - r * 0.08, c.y() - r * 0.1), r * 0.3)
    hub.setColorAt(0, QColor("#DCE7F5"))
    hub.setColorAt(1, QColor("#44566F"))
    p.setBrush(QBrush(hub))
    p.drawEllipse(c, r * 0.25, r * 0.25)


def card(p, rect):
    """A graphics card with three fans."""
    _stage(p, rect, 190, 96)
    body = QRectF(12, 8, 172, 68)
    _shadow(p, body, 8)
    p.setPen(NOPEN)
    edge = QRectF(42, 74, 84, 12)                           # gold contacts
    p.setBrush(QColor("#0F3B38"))
    p.drawRect(edge)
    for n in range(19):
        if n != 4:
            p.setBrush(GOLD if n % 2 else GOLD_DARK)
            p.drawRect(QRectF(44 + n * 4.3, 78, 3, 8))
    _block(p, QRectF(3, 2, 8, 86), 1.5, "#DCE5F0", "#7B8BA2")        # the bracket
    p.setPen(NOPEN)
    p.setBrush(QColor("#1A2638"))
    for y in (14, 30, 46):
        p.drawRoundedRect(QRectF(4.8, y, 4.4, 11), 1, 1)
    _block(p, body, 8, "#3C4D68", "#131C2B", 130)
    p.setPen(NOPEN)
    sheen = QPainterPath()
    sheen.addRoundedRect(QRectF(15, 10, 166, 20), 7, 7)
    p.fillPath(sheen, T.vgrad(QRectF(15, 10, 166, 20), (0, QColor(255, 255, 255, 70)), (1, QColor(255, 255, 255, 4))))
    for n, x in enumerate((43, 98, 153)):
        _fan(p, QPointF(x, 42), 25, n * 17)
    p.setBrush(T.liquid(QRectF(16, 70.5, 164, 2.4), QColor("#1CC4FF")))        # a strip of light
    p.drawRoundedRect(QRectF(16, 70.5, 164, 2.4), 1.2, 1.2)
    p.restore()


def memory(p, rect):
    """Two memory sticks, one behind the other."""
    _stage(p, rect, 180, 92)
    for dx, dy, dim in ((14, 0, 0.35), (0, 18, 0.0)):
        p.save()
        p.translate(dx, dy)
        board = QRectF(4, 12, 156, 50)
        _shadow(p, board, 3)
        _block(p, board, 2, "#1F6A5C", "#0E3A38")
        p.setPen(NOPEN)
        for n in range(37):
            if n != 20:                                     # the notch
                p.setBrush(T.mix(GOLD if n % 2 else GOLD_DARK, QColor("black"), dim))
                p.drawRect(QRectF(8 + n * 4.05, 56, 2.9, 9))
        top = QPainterPath(QPointF(4, 52))                  # the heat spreader, with a stepped upper edge
        for x, y in ((4, 10), (34, 10), (42, 3), (122, 3), (130, 10), (160, 10), (160, 52)):
            top.lineTo(x, y)
        top.closeSubpath()
        area = QRectF(4, 3, 156, 49)
        p.setPen(QPen(QColor(255, 255, 255, int(150 * (1 - dim))), 0.9))
        p.setBrush(QBrush(T.vgrad(area, (0, T.mix(QColor("#8FA3C0"), QColor("black"), dim)),
                                  (0.45, T.mix(QColor("#42546F"), QColor("black"), dim)),
                                  (1, T.mix(QColor("#1C283A"), QColor("black"), dim)))))
        p.drawPath(top)
        p.setPen(QPen(QColor(255, 255, 255, 34), 1.2))
        for n in range(5):
            p.drawLine(QPointF(14 + n * 7, 46), QPointF(24 + n * 7, 18))
            p.drawLine(QPointF(118 + n * 7, 46), QPointF(128 + n * 7, 18))
        p.setPen(NOPEN)
        light = QRectF(46, 5.5, 72, 3.2)
        p.setBrush(T.liquid(light, T.mix(QColor("#1CC4FF"), QColor("black"), dim)))
        p.drawRoundedRect(light, 1.6, 1.6)
        plate = QRectF(56, 20, 52, 20)
        p.setBrush(T.liquid(plate, T.mix(QColor("#D9E5F4"), QColor("black"), dim)))
        p.drawRoundedRect(plate, 2.5, 2.5)
        if not dim:
            T.text(p, plate, "RAM", T.title(13, 700), QColor("#2B3A50"), Qt.AlignmentFlag.AlignCenter, elide=False)
        p.restore()
    p.restore()


def ssd(p, rect):
    """An M.2 stick."""
    _stage(p, rect, 120, 44)
    body = QRectF(4, 5, 108, 32)
    _shadow(p, body, 3)
    p.setPen(NOPEN)
    for n in range(11):
        if n != 7:
            p.setBrush(GOLD if n % 2 else GOLD_DARK)
            p.drawRect(QRectF(109, 7.5 + n * 2.6, 7, 1.8))
    _block(p, body, 2.5, "#2C3B52", "#0F1826", 110)
    _block(p, QRectF(10, 9, 34, 24), 2, "#202B3C", "#0A101A", 60)       # memory
    _block(p, QRectF(48, 9, 34, 24), 2, "#202B3C", "#0A101A", 60)
    _block(p, QRectF(86, 12, 17, 18), 1.5, "#B9C6D8", "#6D7E97", 160)   # controller
    label = QRectF(12, 13, 68, 13)
    p.setPen(NOPEN)
    p.setBrush(T.liquid(label, QColor("#D9E5F4")))
    p.drawRoundedRect(label, 1.5, 1.5)
    p.setBrush(QColor("#31445F"))
    for x, w in ((16, 26), (46, 10), (59, 16)):
        p.drawRect(QRectF(x, 17.6, w, 3.4))
    p.setBrush(QColor("#0A101A"))
    p.drawEllipse(QPointF(4, 21), 3.6, 3.6)                 # the screw notch
    p.restore()


def disk(p, rect):
    """A hard disk with the lid off: platter, spindle and arm."""
    _stage(p, rect, 120, 84)
    body = QRectF(4, 3, 112, 76)
    _shadow(p, body, 5)
    _block(p, body, 5, "#C3CEDD", "#66768F", 200)
    _block(p, QRectF(9, 8, 102, 66), 4, "#1A2536", "#0B121D", 60)
    c = QPointF(48, 41)
    g = QConicalGradient(c, 60)
    for pos, v in ((0, "#FFFFFF"), (0.1, "#94A4BA"), (0.25, "#DCE5F0"), (0.4, "#7F90A8"), (0.5, "#FFFFFF"), (0.62, "#94A4BA"),
                   (0.76, "#D3DDEA"), (0.9, "#7F90A8"), (1, "#FFFFFF")):
        g.setColorAt(pos, QColor(v))
    p.setPen(QPen(QColor(255, 255, 255, 150), 0.8))
    p.setBrush(QBrush(g))
    p.drawEllipse(c, 31, 31)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(40, 56, 80, 60), 0.7))
    for r in (15, 20, 25):
        p.drawEllipse(c, r, r)
    p.setPen(NOPEN)
    p.setBrush(QColor("#33435C"))
    p.drawEllipse(c, 8.5, 8.5)
    p.setBrush(QColor("#D5DFEC"))
    p.drawEllipse(c, 5, 5)
    pivot = QPointF(97, 62)
    arm = QPainterPath(QPointF(pivot.x() - 5, pivot.y() - 6))
    arm.lineTo(62, 33)
    arm.lineTo(60, 37)
    arm.lineTo(pivot.x() - 8, pivot.y() + 4)
    arm.closeSubpath()
    p.setPen(QPen(QColor(10, 16, 26, 160), 0.7))
    p.setBrush(QColor("#E8EEF6"))
    p.drawPath(arm)
    _block(p, QRectF(pivot.x() - 8.5, pivot.y() - 8.5, 17, 17), 8.5, "#E8EEF6", "#6D7E97", 200)
    p.restore()


def stick(p, rect):
    """A USB drive."""
    _stage(p, rect, 120, 60)
    _block(p, QRectF(86, 17, 28, 26), 1.5, "#E8EEF6", "#7B8BA2", 200)   # the plug
    p.setPen(NOPEN)
    p.setBrush(QColor("#1A2638"))
    for y in (22, 33):
        p.drawRect(QRectF(101, y, 7, 5))
    body = QRectF(6, 9, 82, 42)
    _shadow(p, body, 9)
    _block(p, body, 9, "#3C4D68", "#131C2B", 130)
    p.setPen(NOPEN)
    p.setBrush(T.vgrad(QRectF(10, 11, 74, 15), (0, QColor(255, 255, 255, 80)), (1, QColor(255, 255, 255, 4))))
    p.drawRoundedRect(QRectF(10, 11, 74, 15), 6, 6)
    p.setBrush(T.liquid(QRectF(18, 37, 40, 4), QColor("#1CC4FF")))
    p.drawRoundedRect(QRectF(18, 37, 40, 4), 2, 2)
    p.restore()


def cloud(p, rect):
    """A drive whose files are kept somewhere else."""
    _stage(p, rect, 120, 74)
    shape = QPainterPath()
    shape.setFillRule(Qt.FillRule.WindingFill)
    shape.addRoundedRect(QRectF(12, 36, 96, 30), 15, 15)
    shape.addEllipse(QPointF(44, 36), 20, 20)
    shape.addEllipse(QPointF(72, 30), 25, 25)
    shape = shape.simplified()
    area = QRectF(12, 4, 96, 62)
    p.setPen(QPen(QColor(0, 0, 0, 60), 4))
    p.drawPath(shape)
    p.setPen(QPen(QColor(255, 255, 255, 170), 1.2))
    p.setBrush(QBrush(T.vgrad(area, (0, QColor("#E9F7FF")), (0.4, QColor("#6CC8FF")), (0.8, QColor("#1C7DF0")), (1, QColor("#0B4FC4")))))
    p.drawPath(shape)
    p.setPen(NOPEN)
    p.setBrush(T.vgrad(QRectF(52, 8, 40, 20), (0, QColor(255, 255, 255, 170)), (1, QColor(255, 255, 255, 10))))
    p.drawEllipse(QRectF(54, 9, 36, 19))
    p.restore()


def globe(p, rect):
    """The network: a glass globe."""
    _stage(p, rect, 100, 100)
    c, r = QPointF(50, 48), 40.0
    p.setPen(NOPEN)
    for n in range(5):
        p.setBrush(T.alpha(T.WIN, 16))
        p.drawEllipse(c, r + 2 + n * 2, r + 2 + n * 2)
    g = QRadialGradient(QPointF(38, 30), 66)
    for pos, v in ((0, "#9DEBFF"), (0.35, "#1C9DFF"), (0.75, "#0B4FC4"), (1, "#04205E")):
        g.setColorAt(pos, QColor(v))
    p.setBrush(QBrush(g))
    p.drawEllipse(c, r, r)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(225, 240, 255, 130), 1.5))
    for k in (0.36, 0.76):
        p.drawEllipse(c, r * k, r)
    p.drawLine(QPointF(50, 48 - r), QPointF(50, 48 + r))
    for dy in (-22, 0, 22):
        half = math.sqrt(r * r - dy * dy)
        p.drawLine(QPointF(50 - half, 48 + dy), QPointF(50 + half, 48 + dy))
    p.setPen(QPen(QColor(255, 255, 255, 170), 1.4))
    p.drawEllipse(c, r, r)
    shine = QRectF(24, 11, 52, 30)
    p.setPen(NOPEN)
    p.setBrush(QBrush(T.vgrad(shine, (0, QColor(255, 255, 255, 170)), (1, QColor(255, 255, 255, 8)))))
    p.drawEllipse(shine)
    p.restore()
