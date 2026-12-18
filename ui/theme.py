"""Colours, type and the glass painting used by every widget.

The look comes from the SysSentinel logo: deep navy, lit by cyan running into electric blue.
Colour says where something runs: blue is this computer, orange is Linux in WSL, aqua is Docker, pink is a virtual machine
(checked to stay apart for colour-blind eyes on this background). Gauges of the whole machine go from the logo's cyan to amber to red as they pass
the limits in Settings, and always show the number too. Green only says that something runs or went well.
"""
from __future__ import annotations

import math
import re
import time

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QFontDatabase, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QRadialGradient)

from monitor.host import MAC, NAME

INK = QColor("#F0F6FF")
INK2 = QColor("#A6BCE2")
INK3 = QColor("#7F9ACB")
BG_TOP, BG_BOTTOM = QColor("#021238"), QColor("#010818")
SURFACE = QColor("#06173A")

WIN, WSL, DOCKER, VM = QColor("#1F7CFF"), QColor("#EC6A28"), QColor("#00AE8A"), QColor("#D55CC8")
CALM = QColor("#1CC4FF")            # a gauge below its limits
ICE = QColor("#B5E6FF")
SYSTEM = QColor("#5C77A8")
GLOW = QColor("#0050E0")
FREE = QColor(255, 255, 255, 16)
GOOD, WARN, BAD = QColor("#3CC26B"), QColor("#F2B23A"), QColor("#F0595B")

KIND_COLOR = {"win": WIN, "wsl": WSL, "docker": DOCKER, "vm": VM}
KIND_NAME = {"win": NAME, "wsl": "Linux", "docker": "Docker", "vm": "Virtual machine"}      # wsl gets its real name when it is known
# History lines: the first item of each source keeps its source colour, the others take these.
EXTRA_SERIES = [QColor(c) for c in ("#D28E05", "#E24D8B", "#9887EF", "#EB6263", "#0AAC23")]

GB, MB, KB = 1 << 30, 1 << 20, 1 << 10


class Icon:
    """Code points of Segoe Fluent Icons. assets/icons.ttf has free icons with the same numbers, for the Mac."""
    OVERVIEW, WINDOWS, TERMINAL, DOCKER, HISTORY = "", "", "", "", ""
    SETTINGS, PAUSE, PLAY, SEARCH, STOP, RESTART = "", "", "", "", "", ""
    SLOW, WARNING, SHIELD, LOCK, INFO, POWER = "", "", "", "", "", ""
    RIGHT, DOWN, CHECK, CLOSE, APP, FLAG = "", "", "", "", "", ""
    SPACE, FOLDER = "\uEDA2", "\uE838"
    ROBOT, GLASS, MACHINE = "\uE99A", "\uE790", "\uE977"
    SYSTEM, PANEL, BUSY = "", "", ""
    CLOCK, COPY, GROWTH, NORMAL = "", "", "", ""


# ---------------------------------------------------------------- type

_TEXT = [".AppleSystemUIFont", "Helvetica Neue"] if MAC else ["Segoe UI Variable Text", "Segoe UI"]
_TITLE = _TEXT if MAC else ["Segoe UI Variable Display", "Segoe UI"]
_NUMBERS = ["DIN Alternate", "Helvetica Neue"] if MAC else ["Bahnschrift", "Segoe UI"]
_ICONS = ["SysSentinel Icons"] if MAC else ["Segoe Fluent Icons", "Segoe MDL2 Assets"]


def load_fonts(folder):
    """Once, after the application object exists."""
    if MAC:
        QFontDatabase.addApplicationFont(str(Path(folder) / "icons.ttf"))


def ui(px, weight=400):
    f = QFont(_TEXT)
    f.setPixelSize(px)
    f.setWeight(QFont.Weight(weight))
    return f


def title(px, weight=600):
    f = QFont(_TITLE)
    f.setPixelSize(px)
    f.setWeight(QFont.Weight(weight))
    return f


def num(px, weight=400):
    """Numerals in the DIN road-sign face, which reads like an instrument."""
    f = QFont(_NUMBERS)
    f.setPixelSize(px)
    f.setWeight(QFont.Weight(weight))
    return f


def icon_font(px):
    f = QFont(_ICONS)
    f.setPixelSize(px)
    return f


def alpha(color, a):
    c = QColor(color)
    c.setAlpha(int(a))
    return c


def mix(a, b, t):
    return QColor(round(a.red() + (b.red() - a.red()) * t), round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t))


# Percent for the whole machine; one app, process or container is measured against the alert limits.
LIMITS = {"warn": 75.0, "bad": 90.0, "item_mem": 12.0 * GB, "item_cpu": 40.0}


def set_limits(settings):
    warn, bad = sorted((settings["level_warn"], settings["level_bad"]))
    LIMITS.update(warn=warn, bad=bad, item_mem=settings["alert_item_mem_gb"] * GB, item_cpu=settings["alert_item_cpu"])


def grade(value, limits, normal=CALM):
    """normal, amber or red for a value against (warn, bad)."""
    return normal if value < limits[0] else WARN if value < limits[1] else BAD


def level_color(pct):
    return grade(pct, (LIMITS["warn"], LIMITS["bad"]))


def memory_color(pct, level=None):
    """level: what the system itself says (0, 1 or 2), which counts more than the percentage. Only a Mac has one."""
    return level_color(pct) if level is None else (CALM, WARN, BAD)[level]


def item_color(item, what, normal=INK):
    """The number of one item: amber from three quarters of its alert limit, red above it."""
    limit = LIMITS["item_" + what]
    return grade(getattr(item, what), (limit * 0.75, limit), normal)


# ---------------------------------------------------------------- words and numbers

def split_bytes(b):
    if b >= 100 * GB:
        return f"{b / GB:.0f}", "GB"
    if b >= GB:
        return f"{b / GB:.1f}", "GB"
    if b >= MB:
        return f"{b / MB:.0f}", "MB"
    return (f"{b / KB:.0f}", "KB") if b >= KB else (f"{b:.0f}", "B")


def fmt_bytes(b):
    return " ".join(split_bytes(b))


def split_rate(b):
    if b >= GB:
        return f"{b / GB:.1f}", "GB/s"
    if b >= MB:
        return f"{b / MB:.1f}", "MB/s"
    return f"{b / KB:.0f}", "KB/s"


def fmt_rate(b):
    return "–" if b < 512 else " ".join(split_rate(b))


def fmt_pct(v):
    return f"{v:.0f}%" if v >= 10 else f"{v:.1f}%"


def fmt_age(started, now=None):
    if not started:
        return "–"
    s = max(0, (now or time.time()) - started)
    if s < 60:
        return f"{s:.0f} s"
    if s < 3600:
        return f"{s // 60:.0f} min"
    if s < 86400:
        return f"{s // 3600:.0f} h {s % 3600 // 60:.0f} min"
    return f"{s // 86400:.0f} d {s % 86400 // 3600:.0f} h"


# ---------------------------------------------------------------- painting

def rounded(rect, r):
    """The outline of a small shape. In the robot style: corners cut straight, pills cut deeper on one diagonal."""
    if ROBOT:
        short = min(rect.width(), rect.height())
        if r >= short / 2 - 1:
            return _cut(rect, short * 0.38, short * (0.14 if short >= 22 else 0.38))
        return _cut(rect, r * 0.8, r * 0.8)
    path = QPainterPath()
    path.addRoundedRect(rect, r, r)
    return path


# ---------------------------------------------------------------- the two styles: glass and robot

ROBOT = False


def set_style(robot):
    """Robot: the same glass, colours and readings, in armour plates instead of rounded rectangles."""
    global ROBOT
    ROBOT = bool(robot)


def stylesheet():
    return re.sub(r"border-radius: \d+px", "border-radius: 2px", QSS) if ROBOT else QSS


def _polygon(points):
    path = QPainterPath(QPointF(*points[0]))
    for x, y in points[1:]:
        path.lineTo(x, y)
    path.closeSubpath()
    return path


def _cut(rect, a, b):
    """A rectangle with corners cut off: a at top left and bottom right, b at the other two."""
    x0, y0, x1, y1 = rect.left(), rect.top(), rect.right(), rect.bottom()
    return _polygon([(x0 + a, y0), (x1 - b, y0), (x1, y0 + b), (x1, y1 - a), (x1 - a, y1), (x0 + b, y1), (x0, y1 - b), (x0, y0 + a)])


def _plate(rect, c):
    """The outline of an armour plate: cut corners, a slot for a light in the top edge, and joints in tall sides."""
    x0, y0, x1, y1 = rect.left(), rect.top(), rect.right(), rect.bottom()
    half, mid = _slot(rect) / 2, rect.center().x()
    left = right = []
    if rect.height() > 190:
        j, my = min(80.0, rect.height() * 0.2) / 2, rect.center().y()
        right = [(x1, my - j - 5), (x1 - 4, my - j), (x1 - 4, my + j), (x1, my + j + 5)]
        left = [(x0, my + j + 5), (x0 + 4, my + j), (x0 + 4, my - j), (x0, my - j - 5)]
    return _polygon([(x0 + c, y0), (mid - half - 6, y0), (mid - half, y0 + 6), (mid + half, y0 + 6), (mid + half + 6, y0), (x1 - c, y0),
                     (x1, y0 + c), *right, (x1, y1 - c), (x1 - c, y1), (mid + half * 0.7 + 4, y1), (mid + half * 0.7, y1 - 4),
                     (mid - half * 0.7, y1 - 4), (mid - half * 0.7 - 4, y1), (x0 + c, y1), (x0, y1 - c), *left, (x0, y0 + c)])


def _slot(rect):
    return max(36.0, min(130.0, rect.width() * 0.22))


def _is_plate(rect, r):
    return ROBOT and r >= 16 and rect.width() > 150 and rect.height() > 56


def pane(rect, r):
    """The outline of a whole pane."""
    return _plate(rect, r * 0.95) if _is_plate(rect, r) else rounded(rect, r)


def block(p, rect, r):
    """Any smaller shape, in the current style."""
    if ROBOT:
        p.drawPath(rounded(rect, r))
    else:
        p.drawRoundedRect(rect, r, r)


def hexagon(centre, radius):
    return _polygon([(centre.x() + radius * math.cos(math.pi / 3 * n + math.pi / 6), centre.y() + radius * math.sin(math.pi / 3 * n + math.pi / 6))
                     for n in range(6)])


def rivet(p, x, y):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 5, 20, 170))
    p.drawEllipse(QPointF(x, y + 0.6), 3.3, 3.3)
    p.setBrush(QBrush(vgrad(QRectF(x - 3, y - 3, 6, 6), (0, QColor("#CFE4FF")), (0.5, QColor("#5C8CD2")), (1, QColor("#173B7C")))))
    p.drawEllipse(QPointF(x, y), 2.5, 2.5)


def cells(p, rect, step, gap=1.6, shade=190):
    """Dark gaps that turn a filled bar into a row of energy cells."""
    x = rect.left() + step
    while x < rect.right() - 2:
        p.fillRect(QRectF(x, rect.top(), gap, rect.height()), QColor(1, 8, 30, shade))
        x += step


def _armour(p, rect, path, r, light, lift):
    """What makes a pane a robot plate: a steel rim, a lit edge, rivets and a light in the slot."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setClipPath(path)
    p.setPen(QPen(QBrush(vgrad(rect, (0, QColor("#7DB0F2")), (0.12, QColor("#2F62B4")), (0.6, QColor("#12336F")), (1, QColor("#2A5BAA")))), 6.5))
    p.drawPath(path)
    p.setPen(QPen(QColor(255, 255, 255, 120), 1.4))
    p.drawPath(path)
    p.setClipping(False)
    p.setPen(QPen(alpha(light, min(255, 80 * lift)), 1))
    p.drawPath(_plate(rect.adjusted(4.6, 4.6, -4.6, -4.6), r * 0.95 - 2))
    inset = r * 0.95 * 0.5 + 5
    for x in (rect.left() + inset, rect.right() - inset):
        for y in (rect.top() + inset, rect.bottom() - inset):
            rivet(p, x, y)
    half, mid = _slot(rect) / 2, rect.center().x()
    lamp = QRectF(mid - half + 1, rect.top() + 0.8, half * 2 - 2, 3)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(alpha(light, 70))
    p.drawRect(lamp.adjusted(-3, -2, 3, 2.5))
    p.setBrush(mix(QColor(light), QColor("white"), 0.35))
    p.drawRect(lamp)
    p.restore()


def vgrad(rect, *stops):
    g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    for pos, color in stops:
        g.setColorAt(pos, color)
    return g


def background(size, dpr):
    """The room the glass stands in: deep navy with the blue light of the logo rising from below."""
    pm = QPixmap(size * dpr)
    pm.setDevicePixelRatio(dpr)
    w, h = size.width(), size.height()
    p = QPainter(pm)
    full = QRectF(0, 0, w, h)
    p.fillRect(full, vgrad(full, (0, BG_TOP), (1, BG_BOTTOM)))
    for x, y, r, color, a in ((0.06, -0.04, 0.46, GLOW, 120), (0.62, 1.12, 0.62, GLOW, 190), (0.62, 1.10, 0.26, CALM, 60),
                              (1.02, -0.06, 0.40, GLOW, 70)):
        centre, radius = QPointF(w * x, h * y), max(w, h) * r
        g = QRadialGradient(centre, radius)
        for pos, f in ((0, 1), (0.35, 0.52), (0.7, 0.12), (1, 0)):
            g.setColorAt(pos, alpha(color, a * f))
        p.fillRect(full, g)
    p.end()
    return pm


def glass(p, rect, r=18, tint=None, lift=1.0, shadow=True):
    """A pane of glass: shadow, smoked body, curved reflection, lit rim."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path, plate = pane(rect, r), _is_plate(rect, r)
    if shadow and ROBOT:
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.translate(0, 2)
        for i in range(1, 6):
            p.setPen(QPen(QColor(0, 0, 0, 15), i * 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(path)
        p.translate(0, -2)
    elif shadow:
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(1, 6):
            p.setPen(QPen(QColor(0, 0, 0, 34 - i * 6), 2))
            p.drawRoundedRect(rect.adjusted(-i, -i + 2, i, i + 2), r + i, r + i)
    p.fillPath(path, vgrad(rect, (0, QColor(20, 54, 116, 178)), (0.5, QColor(8, 29, 72, 182)), (1, QColor(4, 17, 48, 196))))
    p.setClipPath(path)
    if tint:
        g = QRadialGradient(QPointF(rect.left() + rect.width() * 0.2, rect.top()), max(rect.width(), rect.height()) * 0.9)
        g.setColorAt(0, alpha(tint, 58 * lift))
        g.setColorAt(1, alpha(tint, 0))
        p.fillRect(rect, g)
    # Reflection: a wide ellipse hanging over the top edge, so its lower boundary curves across the pane.
    depth = min(rect.height() * 0.46, 84)
    sheen = QPainterPath()
    if plate:                           # the same reflection on a flat, bent plate
        x, y, w = rect.left(), rect.top(), rect.width()
        sheen = _polygon([(x, y), (x + w, y), (x + w, y + depth * 0.45), (x + w * 0.62, y + depth * 0.45), (x + w * 0.5, y + depth), (x, y + depth)])
    else:
        sheen.addEllipse(QRectF(rect.left() - rect.width() * 0.25, rect.top() - depth, rect.width() * 1.5, depth * 2))
    band = QRectF(rect.left(), rect.top(), rect.width(), depth)
    p.fillPath(sheen, vgrad(band, (0, QColor(255, 255, 255, int(30 * lift))), (1, QColor(255, 255, 255, int(4 * lift)))))
    p.restore()
    if plate:
        return _armour(p, rect, path, r, tint if tint in (WARN, BAD, WSL, DOCKER) else CALM, lift)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QBrush(vgrad(rect, (0, QColor(255, 255, 255, int(96 * lift))), (0.25, QColor(255, 255, 255, 30)),
                               (1, QColor(255, 255, 255, 20)))), 1))
    p.setBrush(Qt.BrushStyle.NoBrush)
    block(p, rect.adjusted(0.5, 0.5, -0.5, -0.5), r)
    p.restore()


def liquid(rect, color):
    """Coloured fill as seen through a glass cylinder: lit from above, darker core, light bounced from below."""
    c = QColor(color)
    if c.alpha() < 255:
        return QBrush(c)
    if c == CALM:                       # cyan into blue, like the shield
        return QBrush(vgrad(rect, (0, QColor("#9CF1FF")), (0.3, QColor("#1FD0FF")), (0.75, QColor("#0A74FF")), (1, QColor("#2E9BFF"))))
    return QBrush(vgrad(rect, (0, mix(c, QColor("white"), 0.30)), (0.42, c), (0.74, mix(c, QColor("black"), 0.26)),
                        (1, mix(c, QColor("white"), 0.10))))


def tube_shell(p, rect):
    """The empty tube, painted under the liquid."""
    r = rect.height() / 2
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255, 14))
    block(p, rect.adjusted(-2.5, -2.5, 2.5, 2.5), r + 2.5)
    p.setBrush(QBrush(vgrad(rect, (0, QColor(1, 8, 28, 235)), (0.6, QColor(6, 24, 60, 235)), (1, QColor(16, 52, 110, 235)))))
    block(p, rect, r)


def tube_gloss(p, rect, strength=1.0):
    """Reflections on the outside of the tube, painted over the liquid."""
    h = rect.height()
    r = h / 2
    if ROBOT:
        p.save()
        p.setClipPath(rounded(rect, r))
        cells(p, rect, *((16, 1.2, 70) if h > 30 else (max(7.0, h * 0.75), 1.8, 200)))      # faint on the memory tubes, which have real borders
        p.restore()
    inset = max(2.0, h * (0.36 if ROBOT else 0.16))
    top = QRectF(rect.left() + inset, rect.top() + h * 0.08, rect.width() - inset * 2, h * 0.34)
    if top.width() > top.height():
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(vgrad(top, (0, QColor(255, 255, 255, int(150 * strength))),
                                (1, QColor(255, 255, 255, int(16 * strength))))))
        block(p, top, top.height() / 2)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QBrush(vgrad(rect, (0, QColor(255, 255, 255, 110)), (0.4, QColor(255, 255, 255, 22)),
                               (1, QColor(255, 255, 255, 64)))), 1))
    block(p, rect.adjusted(0.5, 0.5, -0.5, -0.5), r)


def bar(p, rect, frac, color):
    """A small glossy meter."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r = rect.height() / 2
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(1, 7, 26, 150))
    block(p, rect, r)
    if frac > 0:
        fill = QRectF(rect.left(), rect.top(), max(rect.height(), rect.width() * min(1.0, frac)), rect.height())
        p.setBrush(liquid(fill, color))
        block(p, fill, r)
        if ROBOT:
            cells(p, fill, 7)
        elif rect.height() >= 5:
            shine = fill.adjusted(r * 0.7, rect.height() * 0.14, -r * 0.7, -rect.height() * 0.56)
            if shine.width() > 1:
                p.setBrush(QColor(255, 255, 255, 92))
                p.drawRoundedRect(shine, shine.height() / 2, shine.height() / 2)
    p.restore()


def text(p, rect, string, font, color=INK, align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elide=True):
    p.setFont(font)
    p.setPen(color)
    if elide:
        string = QFontMetricsF(font).elidedText(string, Qt.TextElideMode.ElideRight, rect.width() + 0.5)
    p.drawText(rect, int(align) | int(Qt.TextFlag.TextSingleLine), string)


def width(font, string):
    return QFontMetricsF(font).horizontalAdvance(string)


def number(p, x, baseline, value, unit, px, color=INK, unit_color=INK2):
    """A large numeral with a small unit. Returns the x after it."""
    f = num(px, 500)
    p.setFont(f)
    p.setPen(color)
    p.drawText(QPointF(x, baseline), value)
    x += width(f, value)
    if unit:
        f2 = ui(max(11, round(px * 0.46)), 500)
        p.setFont(f2)
        p.setPen(unit_color)
        x += px * 0.12
        p.drawText(QPointF(x, baseline), unit)
        x += width(f2, unit)
    return x


QSS = """
* { color: #F0F6FF; font-family: 'Segoe UI Variable Text', 'Segoe UI'; font-size: 13px; }
QMainWindow, QDialog { background: #010A20; }
QToolTip { background: #0A2454; color: #F0F6FF; border: 1px solid #2A62B8; padding: 6px 8px; font-size: 12px; }
QTreeView { background: transparent; border: none; outline: 0; }
QTreeView::item { border: none; }
QHeaderView { background: transparent; border: none; }
QHeaderView::section { background: transparent; color: #A6BCE2; border: none; border-bottom: 1px solid rgba(255,255,255,26);
    padding: 0 10px; height: 34px; font-size: 12px; font-weight: 600; }
QHeaderView::section:hover { color: #F0F6FF; background: rgba(255,255,255,10); }
QHeaderView::down-arrow, QHeaderView::up-arrow { width: 0; height: 0; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: rgba(120,200,255,70); border-radius: 3px; min-height: 36px; }
QScrollBar::handle:vertical:hover { background: rgba(120,200,255,130); }
QScrollBar:horizontal { height: 0; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { background: none; height: 0; width: 0; }
QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }
QMenu { background: #0A2250; border: 1px solid #1F56AE; border-radius: 8px; padding: 6px; }
QMenu::item { padding: 7px 26px 7px 14px; border-radius: 6px; }
QMenu::item:selected { background: rgba(255,255,255,28); }
QMenu::item:disabled { color: #6A86B8; }
QMenu::separator { height: 1px; background: rgba(255,255,255,24); margin: 5px 8px; }
QLineEdit { background: rgba(1,7,26,130); border: 1px solid rgba(255,255,255,38); border-radius: 17px;
    padding: 0 14px 0 36px; height: 32px; selection-background-color: #1F7CFF; }
QLineEdit:focus { border: 1px solid #1CC4FF; }
QDoubleSpinBox, QSpinBox { background: rgba(1,7,26,150); border: 1px solid rgba(255,255,255,42); border-radius: 8px;
    padding: 0 10px; height: 32px; min-width: 110px; font-family: Bahnschrift; font-size: 14px; }
QDoubleSpinBox:focus, QSpinBox:focus { border: 1px solid #1CC4FF; }
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button, QSpinBox::up-button, QSpinBox::down-button { width: 0; }
QCheckBox { spacing: 10px; }
QCheckBox::indicator { width: 18px; height: 18px; border-radius: 5px; border: 1px solid rgba(255,255,255,90);
    background: rgba(1,7,26,150); }
QCheckBox::indicator:checked { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #7FEBFF, stop:0.5 #1FA8FF, stop:1 #0A5FE8);
    border: 1px solid #A5EBFF; }
QCheckBox:focus { color: #A5EBFF; }
"""
if MAC:
    QSS = QSS.replace("'Segoe UI Variable Text', 'Segoe UI'", "'.AppleSystemUIFont', 'Helvetica Neue'").replace("Bahnschrift", "'DIN Alternate'")
