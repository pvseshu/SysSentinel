"""The System screen and the optional desktop panel. Both draw the same readings, and nothing is read while neither shows."""
from __future__ import annotations

import time
from collections import deque

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QMenu, QSizePolicy, QWidget

from . import pictures, theme as T
from .widgets import AA, AL, GlassButton, GlassCard, Label, column, paint_spark, row

POINTS = 60
CPU_LIMIT, GPU_LIMIT, SSD_LIMIT, DISK_LIMIT = (85, 95), (80, 90), (70, 80), (55, 65)     # warm, too hot, in °C
PING_LIMIT = (60, 150)                  # ms
DEEP = QColor("#5B9BEF")


class Live:
    """The newest readings and two minutes of history, shared by the screen and the panel."""

    def __init__(self):
        self.sys = self.win = None
        self.trails = {k: deque(maxlen=POINTS) for k in ("cpu", "cpu_temp", "gpu_temp", "gpu_load", "ping", "rx", "tx")}

    def feed_windows(self, s):
        self.win = s
        for key, v in (("cpu", s.cpu), ("rx", s.net_rx), ("tx", s.net_tx)):
            self.trails[key].append(v)

    def feed_system(self, s):
        self.sys = s
        for key in ("cpu_temp", "gpu_temp", "gpu_load", "ping"):
            v = getattr(s, key)
            if v is not None:
                self.trails[key].append(v)

    def restart(self):
        """After a break, old points would sit right next to new ones as if no time had passed."""
        for key in ("cpu_temp", "gpu_temp", "gpu_load", "ping"):
            self.trails[key].clear()


def size(b):
    return f"{b / (1 << 40):.1f} TB" if b >= 1000 * T.GB else T.fmt_bytes(b)


def tone(value, limits):
    return T.SYSTEM if value is None else T.grade(value, limits)


def levels():
    return T.LIMITS["warn"], T.LIMITS["bad"]


def tube(p, rect, frac, color, limits=None):
    """limits: (warn, bad) in percent, shown as an amber and a red stretch on the empty part."""
    T.tube_shell(p, rect)
    if limits:
        p.save()
        p.setClipPath(T.rounded(rect, rect.height() / 2))
        for a, b, c in ((limits[0], limits[1], T.WARN), (limits[1], 100, T.BAD)):
            p.fillRect(QRectF(rect.left() + rect.width() * a / 100, rect.top(), rect.width() * (b - a) / 100, rect.height()),
                       T.alpha(c, 92))
        p.restore()
    if frac:
        fill = QRectF(rect.left(), rect.top(), max(rect.height(), rect.width() * min(1.0, frac)), rect.height())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.liquid(fill, color))
        T.block(p, fill, rect.height() / 2)
    T.tube_gloss(p, rect)


def pair(p, x, y, w, label, value, color=T.INK, size_px=13):
    """Label left, value right, on one line."""
    vf = T.num(size_px + 1, 500)
    vw = T.width(vf, value)
    T.text(p, QRectF(x, y, w - vw - 10, 20), label, T.ui(size_px), T.INK2)
    T.text(p, QRectF(x + w - vw - 1, y, vw + 2, 20), value, vf, color, elide=False)


def degrees(v):
    return "–" if v is None else f"{v:.0f}°"


# ---------------------------------------------------------------- sections: draw at (x, y), return the height used

def reading(p, x, y, w, name, detail, value, unit, frac, color, limits, words, picture):
    """One big number: name, detail, picture, tube, and a word on either side below it. 146 high."""
    T.text(p, QRectF(x, y, w - 150, 20), name, T.title(14, 600))
    T.text(p, QRectF(x, y + 20, w - 136, 18), detail or "", T.ui(12), T.INK2)
    picture(p, QRectF(x + w - 132, y - 4, 132, 94))
    T.number(p, x, y + 88, value or "–", unit if value else "", 46,
             T.INK3 if not value else T.INK if color is T.CALM else color)
    tube(p, QRectF(x, y + 104, w, 15), frac, color, limits)
    (left, left_color), right = words
    T.text(p, QRectF(x, y + 125, w - 90, 18), left, T.ui(13, 600), left_color)
    T.text(p, QRectF(x, y + 125, w, 18), right, T.ui(12), T.INK2, AL.AlignRight | AL.AlignVCenter)


def heat(live, p, x, y, w, name, model, key, limits, picture):
    v = getattr(live.sys, key) if live.sys else None
    if v is None:
        word = "" if not live.sys else "Start HWiNFO to see this" if key == "cpu_temp" else "No NVIDIA card answered", T.INK2
    else:
        word = ("Normal", T.CALM) if v < limits[0] else ("Hot" if v < limits[1] else "Too hot", tone(v, limits))
    reading(p, x, y, w, name, model, "" if v is None else f"{v:.1f}", "°C", (v or 0) / 100, tone(v, limits), limits,
            (word, f"hot from {limits[0]}°"), picture)


def plot(p, x, y, w, h, trail, color, top):
    """Two minutes of history, if there is room for it."""
    if h < 34:
        return
    box = QRectF(x, y, w, h)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(1, 7, 26, 110))
    T.block(p, box, 9)
    paint_spark(p, box.adjusted(5, 6, -5, -4), trail, color, top, capacity=POINTS)


def processor(s):
    """The processor picture with its model number on the lid."""
    words = (s.cpu_name if s else "").split()
    label = next((x for x in reversed(words) if any(c.isdigit() for c in x) and len(x) < 9), "")
    return lambda p, r: pictures.chip(p, r, label)


def meter(p, x, y, w, label, value, frac):
    pair(p, x, y, w, label, value)
    tube(p, QRectF(x, y + 23, w, 11), frac, T.level_color(frac * 100), levels())


def drive(d, p, x, y, w, full=True):
    used = 1 - d.free / d.total if d.total else 0
    limits = DISK_LIMIT if d.spins else SSD_LIMIT
    if full:
        (pictures.disk if d.spins else pictures.ssd)(p, QRectF(x, y - 7, 62, 36))
        T.text(p, QRectF(x + 72, y + 2, 30, 22), f"{d.letter}:", T.title(15, 600), elide=False)
        T.text(p, QRectF(x + 98, y + 3, w - 138, 22), d.model, T.ui(12), T.INK2)
        T.text(p, QRectF(x, y + 2, w, 22), degrees(d.temp), T.num(15, 500), tone(d.temp, limits) if d.temp else T.INK3,
               AL.AlignRight | AL.AlignVCenter)
        tube(p, QRectF(x, y + 36, w, 11), used, T.level_color(used * 100), levels())
        pair(p, x, y + 51, w, f"{'Hard disk' if d.spins else 'SSD'}, {used * 100:.0f}% full", f"{size(d.free)} free of {size(d.total)}",
             T.INK2, 12)
        return 72
    pair(p, x, y, w, f"{d.letter}:   {size(d.free)} free of {size(d.total)}", degrees(d.temp),
         tone(d.temp, limits) if d.temp and d.temp >= limits[0] else T.INK)
    T.bar(p, QRectF(x, y + 22, w, 6), used, T.level_color(used * 100))
    return 34


def addresses(live):
    s = live.sys
    if not s:
        return []
    off = "turned off in Settings"
    slow = T.INK if not s.online else T.BAD if s.ping is None else T.grade(s.ping, PING_LIMIT, T.INK)
    return [("Ping", off if not s.online else f"{s.ping} ms" if s.ping is not None else "no answer", slow),
            ("Local address", s.local_ip or "not connected", T.INK if s.local_ip else T.BAD),
            ("Public address", off if not s.online else s.public_ip or "not found", T.INK)]


# ---------------------------------------------------------------- the screen

class Board(QWidget):
    """The inside of one card: a heading and a painter method that fills the rest."""

    def __init__(self, live, paint, height, parent=None):
        super().__init__(parent)
        self.live, self.paint = live, paint
        self.setMinimumHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(AA)
        self.paint(self.live, p, self.width(), self.height())


def _chips_board(live, p, w, h):
    s, win, gap = live.sys, live.win, 24
    each = (h - gap) / 2
    heat(live, p, 0, 0, w, "Processor", s and s.cpu_name, "cpu_temp", CPU_LIMIT, processor(s))
    if win:
        meter(p, 0, 154, w, "Load", T.fmt_pct(win.cpu), win.cpu / 100)
        cpu = live.trails["cpu"]
        plot(p, 0, 198, w, each - 198, cpu, T.level_color(win.cpu), max(20, max(cpu) * 1.2))
    y = each + gap
    heat(live, p, 0, y, w, "Graphics", s and s.gpu_name, "gpu_temp", GPU_LIMIT, pictures.card)
    if s and s.gpu_load is not None:
        meter(p, 0, y + 154, w, "Load", f"{s.gpu_load:.0f}%", s.gpu_load / 100)
        if s.gpu_total:
            meter(p, 0, y + 196, w, "Graphics memory", f"{T.fmt_bytes(s.gpu_used or 0)} of {T.fmt_bytes(s.gpu_total)}",
                  (s.gpu_used or 0) / s.gpu_total)
            plot(p, 0, y + 242, w, each - 242, live.trails["gpu_load"], T.level_color(s.gpu_load), 100)


def _storage_board(live, p, w, h):
    s, win = live.sys, live.win
    if win:
        part = win.mem_used / win.mem_total
        word = {T.CALM.name(): "Plenty free", T.WARN.name(): "Getting full", T.BAD.name(): "Almost full"}[T.level_color(part * 100).name()]
        reading(p, 0, 0, w, "Memory", f"{T.fmt_bytes(s.ram)} installed" if s and s.ram else "", *T.split_bytes(win.mem_used), part,
                T.level_color(part * 100), levels(), ((word, T.level_color(part * 100)), f"{T.fmt_bytes(win.mem_free)} free, {part * 100:.0f}% used"), pictures.memory)
    y = 172
    T.text(p, QRectF(0, y, w, 20), "Drives", T.title(14, 600))
    y += 30
    drives = live.sys.drives if live.sys else []
    fit = max(1, int((h - y + 14) // 86))
    shown = drives if len(drives) <= fit else drives[:max(1, int((h - y - 4) // 86))]
    gap = 14 if len(shown) < len(drives) else max(14, min(44, (h - y - 72 * len(shown)) / max(1, len(shown) - 1)))
    for d in shown:
        y += drive(d, p, 0, y, w) + gap
    if len(shown) < len(drives):
        T.text(p, QRectF(0, y - 4, w, 18), "More on " + ", ".join(d.letter + ":" for d in drives[len(shown):])
               + " in a taller window", T.ui(12), T.INK3)


def _network_board(live, p, w, h):
    T.text(p, QRectF(0, 0, w, 20), "Network", T.title(14, 600))
    pictures.globe(p, QRectF(w - 60, 0, 60, 60))
    rx, tx, half = live.trails["rx"], live.trails["tx"], w / 2
    for n, (label, trail, color) in enumerate((("Down", rx, T.ICE), ("Up", tx, DEEP))):
        x = n * half
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        T.block(p, QRectF(x, 43, 10, 3), 1.5)
        T.text(p, QRectF(x + 16, 35, half - 16, 18), label, T.ui(12), T.INK2)
        T.number(p, x, 86, *T.split_rate(trail[-1] if trail else 0), 30)
    facts = addresses(live)
    room = max(50, (h - 28 * 3 - 102 - 34 - 8) / 2)         # two plots, the line between them, three facts
    top = max(max(rx, default=0), max(tx, default=0), 256 * T.KB) * 1.15
    box = QRectF(0, 102, w, room)
    for b in (box, box.translated(0, box.height() + 34)):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(1, 7, 26, 110))
        T.block(p, b, 9)
    inner = box.adjusted(5, 8, -5, -5)
    paint_spark(p, inner, tx, DEEP, top, fill=False, capacity=POINTS)
    paint_spark(p, inner, rx, T.ICE, top, capacity=POINTS)
    pings = live.trails["ping"]
    second = box.translated(0, box.height() + 34)
    T.text(p, QRectF(0, box.bottom() + 9, w, 20), f"Ping, last two minutes (scale to {max(40, max(pings, default=0) * 1.2):.0f} ms)",
           T.ui(12), T.INK2)
    paint_spark(p, second.adjusted(5, 8, -5, -5), pings, T.grade(pings[-1] if pings else 0, PING_LIMIT), max(40, max(pings, default=0) * 1.2), capacity=POINTS)
    y = second.bottom() + 14
    for label, value, color in facts:
        pair(p, 0, y, w, label, value, color)
        y += 28


class SystemPage(QWidget):
    panel_wanted = Signal(bool)
    shown = Signal()

    def __init__(self, live, parent=None):
        super().__init__(parent)
        self.live = live
        self.sub = Label("Reading…", T.ui(13), T.INK2)
        self.pin = GlassButton("Show on desktop", T.Icon.PANEL)
        self.pin.setCheckable(True)
        self.pin.setToolTip("A small panel with these readings on your desktop. Drag it anywhere; right-click it for more.")
        self.pin.clicked.connect(self.panel_wanted)
        head = row(column(Label("System", T.title(20, 600)), self.sub, spacing=1), None, self.pin, margins=(8, 4, 6, 2))
        self.boards, cards = [], row(spacing=4)
        for paint in (_chips_board, _storage_board, _network_board):
            board, card = Board(live, paint, 430), GlassCard()
            card.setLayout(column(board, margins=(28, 24, 28, 26)))
            cards.addWidget(card, 1)
            self.boards.append(board)
        lay = column(head, cards, spacing=8)
        lay.setStretch(1, 1)
        self.setLayout(lay)

    def refresh(self):
        if not self.isVisible():
            return
        s = self.live.sys
        if s:
            self.sub.setText(f"{s.host}, {s.os}, running for {T.fmt_age(s.boot)}")
        for b in self.boards:
            b.update()

    def showEvent(self, e):
        super().showEvent(e)
        self.shown.emit()
        self.refresh()


# ---------------------------------------------------------------- the desktop panel

class DesktopPanel(QWidget):
    """A frameless pane on the desktop. It keeps its place, and can stay behind or above other windows."""

    open_app = Signal()
    closed = Signal()
    quit_app = Signal()
    W, PAD = 344, 30

    def __init__(self, live, settings):
        super().__init__(None, self._flags(settings["panel_on_top"]))
        self.live, self.settings, self._drag, self._moved = live, settings, None, False
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("SysSentinel panel")
        self.setToolTip("")
        self.resize(self.W, self._height())
        self._place()

    @staticmethod
    def _flags(on_top):
        W = Qt.WindowType
        return W.Tool | W.FramelessWindowHint | W.NoDropShadowWindowHint | (W.WindowStaysOnTopHint if on_top else W.WindowStaysOnBottomHint)

    def _height(self):
        return 592 + 38 * len(self.live.sys.drives if self.live.sys else ())

    def _place(self):
        try:
            at = QPoint(*(int(v) for v in self.settings["panel_pos"].split(",")))
        except (TypeError, ValueError):
            at = None
        if at is None or not QGuiApplication.screenAt(at + QPoint(self.W // 2, 40)):      # never opens on a missing monitor
            area = QGuiApplication.primaryScreen().availableGeometry()
            at = QPoint(area.right() - self.W - 18, area.top() + 18)
        self.move(at)

    def refresh(self):
        if self.height() != self._height():
            self.resize(self.W, self._height())
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(AA)
        pane = QRectF(self.rect()).adjusted(8, 7, -8, -10)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(3, 17, 48, 214))
        p.drawPath(T.pane(pane, 22))
        T.glass(p, pane, 22, T.WIN, 1.1)
        live, s, win = self.live, self.live.sys, self.live.win
        x, w, y = self.PAD, self.width() - 2 * self.PAD, 24
        T.text(p, QRectF(x, y, w, 30), s.host if s else "Reading…", T.title(22, 600), T.INK, AL.AlignCenter)
        T.text(p, QRectF(x, y + 29, w, 18), f"{s.os}, up {T.fmt_age(s.boot)}" if s else "", T.ui(12), T.INK2, AL.AlignCenter)
        y += 64
        if win:
            pair(p, x, y, w, f"Processor, {len(win.cores)} threads", T.fmt_pct(win.cpu))
            paint_spark(p, QRectF(x, y + 24, w, 24), live.trails["cpu"], T.level_color(win.cpu),
                        max(20, max(live.trails["cpu"]) * 1.2), capacity=POINTS)
            part = win.mem_used / win.mem_total
            pair(p, x, y + 58, w, "Memory", f"{T.fmt_bytes(win.mem_used)} of {T.fmt_bytes(win.mem_total)}")
            T.bar(p, QRectF(x, y + 80, w, 6), part, T.level_color(part * 100))
        y += 98
        if s and s.gpu_load is not None:
            pair(p, x, y, w, "Graphics card", f"{s.gpu_load:.0f}%")
            T.bar(p, QRectF(x, y + 22, w, 6), s.gpu_load / 100, T.level_color(s.gpu_load))
            if s.gpu_total:
                pair(p, x, y + 38, w, "Graphics memory", f"{T.fmt_bytes(s.gpu_used or 0)} of {T.fmt_bytes(s.gpu_total)}")
                T.bar(p, QRectF(x, y + 60, w, 6), (s.gpu_used or 0) / s.gpu_total, T.level_color((s.gpu_used or 0) / s.gpu_total * 100))
        y += 82
        for d in s.drives if s else ():
            drive(d, p, x, y, w, full=False)
            y += 38
        y += 6
        rows = [("Download", T.fmt_rate(win.net_rx), T.INK), ("Upload", T.fmt_rate(win.net_tx), T.INK)] if win else []
        for label, value, color in rows + addresses(live):
            pair(p, x, y, w, label, value, color)
            y += 26
        y += 14
        for key, name, model, limits in (("cpu_temp", "Processor", s and s.cpu_name, CPU_LIMIT),
                                         ("gpu_temp", "Graphics", s and s.gpu_name, GPU_LIMIT)):
            v = getattr(s, key) if s else None
            color = tone(v, limits)
            T.number(p, x, y + 34, "–" if v is None else f"{v:.1f}", "" if v is None else "°C", 38, T.INK if v is None or v < limits[0] else color)
            (processor(s) if key == "cpu_temp" else pictures.card)(p, QRectF(x + 112, y - 2, 58, 42))
            T.text(p, QRectF(x + 120, y + 2, w - 120, 18), name, T.ui(13, 600), T.INK, AL.AlignRight | AL.AlignVCenter)
            T.text(p, QRectF(x + 120, y + 19, w - 120, 18), model or "", T.ui(12), T.INK2, AL.AlignRight | AL.AlignVCenter)
            tube(p, QRectF(x, y + 46, w, 11), (v or 0) / 100, color, limits)
            y += 76

    # -- moving and the menu --
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag, self._moved = e.globalPosition().toPoint() - self.pos(), False

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.MouseButton.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)
            self._moved = True

    def mouseReleaseEvent(self, _):
        if self._moved:
            self.settings["panel_pos"] = f"{self.x()},{self.y()}"
            self.settings.save()
        self._drag, self._moved = None, False

    def mouseDoubleClickEvent(self, _):
        self.open_app.emit()

    def contextMenuEvent(self, e):
        menu = QMenu(self)
        menu.addAction("Open SysSentinel", self.open_app.emit)
        top = menu.addAction("Keep above other windows")
        top.setCheckable(True)
        top.setChecked(self.settings["panel_on_top"])
        top.toggled.connect(self.set_on_top)
        menu.addSeparator()
        menu.addAction("Close this panel", self.closed.emit)
        menu.addAction("Quit SysSentinel", self.quit_app.emit)
        menu.exec(e.globalPos())
        menu.deleteLater()

    def set_on_top(self, on):
        self.settings["panel_on_top"] = on
        self.settings.save()
        self.setWindowFlags(self._flags(on))            # this hides the window
        self.show()
