"""Overview: where memory goes, with the virtual machine of WSL and Docker opened up."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QToolTip, QVBoxLayout, QWidget

from monitor import native
from monitor.host import MAC, NAME, SYSTEM, TASKS, VM_LABEL
from . import theme as T
from .widgets import AA, AL, Animated, GlassCard, Label, Segmented, column, paint_orb, row


def together(wins, wsl, docker, vms):
    """Everything that can be heavy, each thing once: a virtual machine also is a process of this computer."""
    wins = [g for g in wins if not g.key.startswith(("g:vmmem", "g:memory compression"))]
    if MAC and docker and docker.running:
        wins = [g for g in wins if g.extra.get("exe", "").lower() not in native.VMS]      # the one that holds the containers
    if vms and vms.pids:
        wins = [g for g in wins if not all(p.pid in vms.pids for p in g.children or g.extra.get("procs") or [g])]
    return wins + [i for s in (wsl, docker, vms) if s for i in s.items]


class Segment:
    __slots__ = ("key", "name", "value", "color", "tip", "page", "item")

    def __init__(self, key, name, value, color, tip="", page="", item=""):
        self.key, self.name, self.value, self.color = key, name, value, color
        self.tip, self.page, self.item = tip, page, item


def inside_wsl(wsl, docker, vmmem):
    """Segments of the lower tube: big items by name, the rest folded per source."""
    segs = []
    whole = max(vmmem, (wsl.mem_ubuntu if wsl else 0) + (docker.mem if docker else 0), 1)
    for snap, kind, rest, page in ((wsl, "wsl", f"Other {T.KIND_NAME['wsl']}", "wsl"), (docker, "docker", "Other containers", "docker")):
        items = [i for i in (snap.items if snap else []) if i.mem > 0]
        big = [i for i in items if i.mem / whole >= 0.055][:4]
        base = T.KIND_COLOR[kind]
        for n, i in enumerate(big):
            # Alternate two depths of the same colour so neighbours separate but still read as one source.
            color = base if n % 2 == 0 else T.mix(base, QColor("black"), 0.22)
            segs.append(Segment(i.key, i.name, i.mem, color, f"{i.name}: {T.fmt_bytes(i.mem)} in {T.KIND_NAME[kind]}",
                                page, i.key))
        small = sum(i.mem for i in items) - sum(i.mem for i in big)
        if small > 0:
            count = len(items) - len(big)
            segs.append(Segment(kind + "-rest", rest, small, T.mix(base, T.SURFACE, 0.45),
                                f"{rest}: {T.fmt_bytes(small)} in {count} more", page))
    known = sum(s.value for s in segs)
    if vmmem - known > 0.01 * whole:
        segs.append(Segment("kernel", "Linux system", vmmem - known, T.SYSTEM,
                            f"Linux kernel, Docker engine and file cache: {T.fmt_bytes(vmmem - known)}"))
    return segs


def inside_apps(apps):
    """Segments of the lower tube on a computer without WSL and Docker: the largest apps by name."""
    apps = sorted((a for a in apps if a.mem > 0), key=lambda a: -a.mem)
    whole = sum(a.mem for a in apps) or 1
    big = [a for a in apps if a.mem / whole >= 0.035][:7]
    segs = [Segment(a.key, a.name, a.mem, T.WIN if n % 2 == 0 else T.mix(T.WIN, QColor("black"), 0.26),
                    f"{a.name}: {T.fmt_bytes(a.mem)}", "win", a.key) for n, a in enumerate(big)]
    rest = whole - sum(a.mem for a in big)
    if len(apps) > len(big):
        segs.append(Segment("apps-rest", "Other apps", rest, T.mix(T.WIN, T.SURFACE, 0.55),
                            f"Other apps: {T.fmt_bytes(rest)} in {len(apps) - len(big)} more", "win"))
    return segs


class MemoryLens(Animated):
    """Two glass tubes. The upper one is all the RAM; the WSL slice, or else the apps, open into the lower one."""

    open_item = Signal(str, str)        # page, item key

    H = 46

    def __init__(self, parent=None):
        super().__init__(parent)
        self.top, self.low = [], []
        self.total = 1
        self.vmmem = 0
        self.opened = "vmmem"           # the slice of the upper tube that the lower one shows
        self._hover = None
        self.setMouseTracking(True)
        self.setMinimumHeight(268)

    def feed(self, snap, wsl, docker, apps=()):
        self.total, self.vmmem = snap.mem_total, snap.vmmem
        ub, dk = (wsl.mem_ubuntu if wsl else 0), (docker.mem if docker else 0)
        squeezed = snap.compressed if MAC else 0        # on Windows it belongs to the system
        system = max(0, snap.mem_used - snap.apps_mem - snap.vmmem - snap.vms_mem - squeezed)
        tops = [Segment("apps", f"{NAME} apps", snap.apps_mem, T.WIN,
                        f"{NAME} apps: {T.fmt_bytes(snap.apps_mem)} in {snap.procs} processes", "win")]
        if snap.vmmem > 64 * T.MB:
            tops.append(Segment("vmmem", VM_LABEL, snap.vmmem, T.WSL if ub >= dk else T.DOCKER,
                                f"{VM_LABEL}: {T.fmt_bytes(snap.vmmem)}. Details below.", "wsl" if ub >= dk and ub else "docker"))
        if snap.vms_mem > 64 * T.MB:
            tops.append(Segment("vms", "Other machines", snap.vms_mem, T.VM,
                                f"Hyper-V, Windows Sandbox and emulators: {T.fmt_bytes(snap.vms_mem)}", "vm"))
        if squeezed:
            tops.append(Segment("squeezed", "Compressed", squeezed, T.mix(T.WIN, T.SYSTEM, 0.6),
                                f"Compressed: {T.fmt_bytes(squeezed)}. macOS squeezes what apps do not need right now, so more fits."))
        extra = f" and {T.fmt_bytes(snap.compressed)} of compressed memory" if snap.compressed and not MAC else ""
        tops.append(Segment("system", f"{SYSTEM} system" if not MAC else "macOS", system, T.SYSTEM,
                            f"{SYSTEM} itself: {T.fmt_bytes(system)}. Kernel, drivers, shared memory{extra}."))
        tops.append(Segment("free", "Available", snap.mem_free, T.FREE, f"Available: {T.fmt_bytes(snap.mem_free)}"))
        self.top = tops
        self.opened = "vmmem" if snap.vmmem > 64 * T.MB else "apps"
        self.low = inside_wsl(wsl, docker, snap.vmmem) if self.opened == "vmmem" else inside_apps(apps)
        self.share = ub / max(1, ub + dk)
        self.setAccessibleName("Memory: " + ", ".join(f"{s.name} {T.fmt_bytes(s.value)}" for s in self.top + self.low))
        low_total = sum(s.value for s in self.low) or 1
        self.glide([s.value / self.total for s in self.top] + [s.value / low_total for s in self.low], 0.002)

    # -- geometry --
    def _tubes(self):
        w = self.width()
        top = QRectF(4, 50, w - 8, self.H)
        low = QRectF(4, self.height() - self.H - 52, w - 8, self.H)
        return top, low

    def _spans(self):
        """[(segment, rect)] for both tubes, from the animated fractions."""
        out, (top, low) = [], self._tubes()
        shown = self._shown
        for tube, segs, fracs in ((top, self.top, shown[:len(self.top)]), (low, self.low, shown[len(self.top):])):
            x = tube.left()
            for s, f in zip(segs, fracs):
                w = f * tube.width()
                out.append((s, QRectF(x, tube.top(), w, tube.height())))
                x += w
        return out

    def _at(self, pos):
        return next(((s, r) for s, r in self._spans() if r.contains(pos)), (None, None))

    def mouseMoveEvent(self, e):
        seg, _ = self._at(e.position())
        if (seg.key if seg else None) != self._hover:
            self._hover = seg.key if seg else None
            self.update()
        self.setCursor(Qt.CursorShape.PointingHandCursor if seg and seg.page else Qt.CursorShape.ArrowCursor)
        if seg:
            QToolTip.showText(e.globalPosition().toPoint(), seg.tip, self)
        else:
            QToolTip.hideText()

    def leaveEvent(self, _):
        self._hover = None
        self.update()

    def mousePressEvent(self, e):
        seg, _ = self._at(e.position())
        if seg and seg.page:
            self.open_item.emit(seg.page, seg.item)

    # -- painting --
    def paintEvent(self, _):
        if not self.top:
            return
        p = QPainter(self)
        p.setRenderHint(AA)
        top, low = self._tubes()
        spans = self._spans()
        tops, lows = spans[:len(self.top)], spans[len(self.top):]
        slit = next((r for s, r in tops if s.key == self.opened), None)
        if lows and slit:
            self._light(p, slit, low)
        self._tube(p, top, tops)
        self._labels(p, tops, top.top() - 11, up=True)
        if lows:
            self._tube(p, low, lows)
            self._labels(p, lows, low.bottom() + 11, up=False)

    def _light(self, p, slit, low):
        """Light falling from the opened slice onto the lower tube."""
        y0, y1 = slit.bottom(), low.top()
        path = QPainterPath(QPointF(slit.left(), y0))
        mid = (y0 + y1) / 2
        if T.ROBOT:                     # a duct with straight walls
            a, b = y0 + (y1 - y0) * 0.24, y0 + (y1 - y0) * 0.76
            for x, y in ((slit.left(), a), (low.left() + 14, b), (low.left() + 14, y1), (low.right() - 14, y1), (low.right() - 14, b),
                         (slit.right(), a), (slit.right(), y0)):
                path.lineTo(x, y)
        else:
            path.cubicTo(QPointF(slit.left(), mid), QPointF(low.left() + 14, mid), QPointF(low.left() + 14, y1))
            path.lineTo(low.right() - 14, y1)
            path.cubicTo(QPointF(low.right() - 14, mid), QPointF(slit.right(), mid), QPointF(slit.right(), y0))
        path.closeSubpath()
        split = low.left() + low.width() * self.share
        g = QLinearGradient(QPointF(low.left(), 0), QPointF(low.right(), 0))
        edge = max(0.02, min(0.98, (split - low.left()) / low.width()))
        first, second = (T.WIN, T.WIN) if self.opened == "apps" else (T.WSL if self.share else T.DOCKER, T.DOCKER)
        g.setColorAt(0, T.alpha(first, 92))
        g.setColorAt(max(0, edge - 0.16), T.alpha(first, 74))
        g.setColorAt(min(1, edge + 0.16), T.alpha(second, 74))
        g.setColorAt(1, T.alpha(second, 92))
        p.fillPath(path, g)
        p.setPen(QPen(QColor(255, 255, 255, 44), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

    def _tube(self, p, tube, spans):
        T.tube_shell(p, tube)
        p.save()
        p.setClipPath(T.rounded(tube, tube.height() / 2))
        for s, r in spans:
            color = s.color
            if s.key == self._hover and s.key != "free":
                color = T.mix(QColor(color), QColor("white"), 0.22)
            if s.key == "vmmem":            # the slice already shows what is inside it
                a = QRectF(r.left(), r.top(), r.width() * self.share, r.height())
                p.fillRect(a, T.liquid(a, T.mix(T.WSL, QColor("white"), 0.22) if s.key == self._hover else T.WSL))
                b = QRectF(a.right(), r.top(), r.width() - a.width(), r.height())
                p.fillRect(b, T.liquid(b, T.mix(T.DOCKER, QColor("white"), 0.22) if s.key == self._hover else T.DOCKER))
            elif s.key != "free":
                p.fillRect(r, T.liquid(r, color))
            if s is not spans[-1][0]:
                p.fillRect(QRectF(r.right() - 1, r.top(), 2, r.height()), QColor(2, 10, 32, 235))
        p.restore()
        T.tube_gloss(p, tube)

    def _labels(self, p, spans, y, up):
        """Name and size beside each segment, pushed apart so they never overlap."""
        name_f, val_f = T.ui(12, 500), T.num(15, 500)
        boxes = [(s, r, max(T.width(name_f, s.name) + 14, T.width(val_f, T.fmt_bytes(s.value)) + 14)) for s, r in spans]
        limit, placed, x = self.width() - 4, [], 4.0
        for s, r, w in boxes:
            x = max(x, r.left() + (16 if r.left() < 10 else 3))
            placed.append([s, r, x, w])
            x += w + 14
        edge = limit
        for item in reversed(placed):                       # pull back what ran past the right edge
            item[2] = max(4.0, min(item[2], edge - item[3]))
            edge = item[2] - 14
        last = -1.0
        for s, r, x, w in placed:
            if x < last:
                continue                                    # no room at all: the tooltip still names it
            last = x + w
            foot = min(max(x + 4, r.left() + 2), r.right() - 2)     # straight down whenever the label sits by its segment
            p.setPen(QPen(QColor(255, 255, 255, 110), 1))
            p.drawLine(QPointF(x + 4, y + (3 if up else -3)), QPointF(foot, r.top() - 3 if up else r.bottom() + 3))
            block = QRectF(x, y - 38 if up else y, w, 38)
            dot = T.ICE if s.key == "free" else s.color
            paint_orb(p, QPointF(block.left() + 4, block.top() + 9), 3.6, dot)
            T.text(p, QRectF(block.left() + 13, block.top(), w, 18), s.name, name_f, T.INK2, elide=False)
            T.text(p, QRectF(block.left() + 13, block.top() + 17, w, 20), T.fmt_bytes(s.value), val_f, T.INK, elide=False)


class RankList(QWidget):
    """The heaviest things right now, whichever system they run in."""

    open_item = Signal(str, str)
    ROW = 38

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items, self.measure, self._hover = [], "mem", -1
        self.setMouseTracking(True)
        self.setMinimumHeight(self.ROW * 5)

    def feed(self, items, metric):
        self.measure = metric
        self.items = sorted(items, key=lambda i: -(i.mem if metric == "mem" else i.cpu))[:12]
        self.update()

    def _rows(self):
        return self.items[:max(1, self.height() // self.ROW)]

    def mouseMoveEvent(self, e):
        n = int(e.position().y() // self.ROW)
        n = n if n < len(self._rows()) else -1
        if n != self._hover:
            self._hover = n
            self.setCursor(Qt.CursorShape.PointingHandCursor if n >= 0 else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, _):
        self._hover = -1
        self.update()

    def mousePressEvent(self, e):
        n = int(e.position().y() // self.ROW)
        if 0 <= n < len(self._rows()):
            self.open_item.emit(self.items[n].kind, self.items[n].key)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(AA)
        rows = self._rows()
        val = (lambda i: i.mem) if self.measure == "mem" else (lambda i: i.cpu)
        top = max(max((val(i) for i in rows), default=1), T.GB if self.measure == "mem" else 5)
        for n, i in enumerate(rows):
            r = QRectF(0, n * self.ROW, self.width(), self.ROW)
            if n == self._hover:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 255, 255, 18))
                T.block(p, r.adjusted(0, 1, 0, -1), 9)
            color = T.KIND_COLOR[i.kind]
            paint_orb(p, QPointF(13, r.top() + 14), 4.2, color)
            label = T.fmt_bytes(i.mem) if self.measure == "mem" else T.fmt_pct(i.cpu)
            vf = T.num(14, 500)
            vw = T.width(vf, label)
            T.text(p, QRectF(r.right() - vw - 8, r.top() + 3, vw + 2, 21), label, vf, T.item_color(i, self.measure), elide=False)
            name_w = r.width() - vw - 44
            T.text(p, QRectF(26, r.top() + 3, name_w, 21), i.name, T.ui(13, 500))
            used = 26 + min(name_w, T.width(T.ui(13, 500), i.name)) + 8
            T.text(p, QRectF(used, r.top() + 3, max(0, name_w + 26 - used), 21), T.KIND_NAME[i.kind], T.ui(11), T.INK3)
            T.bar(p, QRectF(26, r.top() + 27, r.width() - 34, 5), val(i) / top, color)


class CoreWells(Animated):
    """One small glass well per processor thread, filled to its load."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setMinimumHeight(150)

    def feed(self, cores):
        self.setAccessibleName(f"{len(cores)} processor threads, busiest {max(cores, default=0):.0f} percent")
        self.glide(cores, 3)

    def _cells(self):
        n = len(self._shown) or 1
        cols = 8 if n > 8 else n
        rows = -(-n // cols)
        gap = 7
        w = (self.width() - gap * (cols - 1)) / cols
        h = (self.height() - gap * (rows - 1)) / rows
        return [QRectF((i % cols) * (w + gap), (i // cols) * (h + gap), w, h) for i in range(len(self._shown))]

    def mouseMoveEvent(self, e):
        for i, r in enumerate(self._cells()):
            if r.contains(e.position()):
                QToolTip.showText(e.globalPosition().toPoint(), f"Thread {i}: {self._shown[i]:.0f}%", self)
                return
        QToolTip.hideText()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(AA)
        for v, r in zip(self._shown, self._cells()):
            path = T.rounded(r, 7)
            p.fillPath(path, QBrush(T.vgrad(r, (0, QColor(1, 7, 26, 190)), (1, QColor(12, 42, 94, 170)))))
            p.save()
            p.setClipPath(path)
            h = max(2.0, r.height() * min(100, v) / 100)
            fill = QRectF(r.left(), r.bottom() - h, r.width(), h)
            # One full thread is normal work, so it only turns amber. Red is for the whole processor.
            c = T.mix(QColor("#0A5FE0"), QColor("#2BD4FF"), min(1, v / 90)) if v < 90 else T.WARN
            p.fillRect(fill, QBrush(T.vgrad(fill, (0, T.mix(c, QColor("white"), 0.2)), (1, T.mix(c, QColor("black" if v >= 90 else "#0A5FE0"), 0.35 if v >= 90 else 0.75)))))
            p.fillRect(QRectF(fill.left(), fill.top(), fill.width(), 1.5), QColor(255, 255, 255, 170))
            if T.ROBOT:                 # stacked cells, like a battery
                for n in range(1, 7):
                    p.fillRect(QRectF(r.left(), r.bottom() - n * r.height() / 7 - 0.8, r.width(), 1.6), QColor(2, 12, 40, 210))
            p.restore()
            shine = QRectF(r.left() + 3, r.top() + 2.5, r.width() - 6, r.height() * 0.3)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(T.vgrad(shine, (0, QColor(255, 255, 255, 58)), (1, QColor(255, 255, 255, 5)))))
            T.block(p, shine, 5)
            p.setPen(QPen(QColor(255, 255, 255, 46), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            T.block(p, r.adjusted(0.5, 0.5, -0.5, -0.5), 7)


FLAG_TITLE = {"duplicate": "Port conflict", "leftover": "Possibly left over", "growing": "Growing memory use",
              "busy": "Constantly busy", "unhealthy": "Unhealthy"}
FLAG_ICON = {"duplicate": T.Icon.COPY, "leftover": T.Icon.CLOCK, "growing": T.Icon.GROWTH, "busy": T.Icon.BUSY,
             "unhealthy": T.Icon.WARNING}


class AttentionList(QWidget):
    """Flagged items, most urgent first. A click opens the details; Stop asks first, as everywhere."""

    details = Signal(str, str)
    act = Signal(object, str)
    ROW, STOP_W = 54, 62
    ORDER = {"unhealthy": 0, "busy": 1, "growing": 2, "duplicate": 3, "leftover": 4}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows, self._hover, self._on_stop, self.total = [], -1, False, 0
        self.setMouseTracking(True)
        self.setMinimumHeight(self.ROW * 3)

    def feed(self, items):
        rows = []
        for i in items:
            for m in (i.children or [i]):
                rows += [(kind, why, i.name, m) for kind, why in m.flags]
        rows.sort(key=lambda r: (self.ORDER.get(r[0], 9), -r[3].mem))
        self.rows, self.total = rows, len(rows)
        self.update()

    def _visible(self):
        fit = max(1, self.height() // self.ROW)
        return self.rows if len(self.rows) <= fit else self.rows[:max(1, int((self.height() - 20) // self.ROW))]

    def mouseMoveEvent(self, e):
        n = int(e.position().y() // self.ROW)
        vis = self._visible()
        n = n if n < len(vis) else -1
        if n >= 0:
            QToolTip.showText(e.globalPosition().toPoint(), f"{vis[n][2]}, PID {vis[n][3].pid}\n{vis[n][1]}\n{vis[n][3].cmd[:200]}"
                              if vis[n][3].pid else vis[n][1], self)
        on_stop = n >= 0 and self._stop_box(n).contains(e.position())
        if (n, on_stop) != (self._hover, self._on_stop):
            self._hover, self._on_stop = n, on_stop
            self.setCursor(Qt.CursorShape.PointingHandCursor if n >= 0 else Qt.CursorShape.ArrowCursor)
            self.update()

    def _stop_box(self, n):
        return QRectF(self.width() - self.STOP_W - 8, n * self.ROW + 12, self.STOP_W, 30)

    def leaveEvent(self, _):
        self._hover, self._on_stop = -1, False
        self.update()

    def mouseReleaseEvent(self, e):
        n = int(e.position().y() // self.ROW)
        vis = self._visible()
        if e.button() != Qt.MouseButton.LeftButton or not 0 <= n < len(vis):
            return
        if self._stop_box(n).contains(e.position()):
            self.act.emit(vis[n][3], "stop")
        else:
            self.details.emit(vis[n][3].kind, vis[n][3].key)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(AA)
        if not self.rows:
            mid = self.rect().center()
            T.text(p, QRectF(0, mid.y() - 44, self.width(), 34), T.Icon.CHECK, T.icon_font(24), T.GOOD, AL.AlignCenter, elide=False)
            T.text(p, QRectF(0, mid.y() - 6, self.width(), 20), "Nothing needs attention", T.ui(13, 600), T.INK, AL.AlignCenter)
            T.text(p, QRectF(0, mid.y() + 14, self.width(), 20), "No stuck, left-over or growing processes.", T.ui(12), T.INK2,
                   AL.AlignCenter)
            return
        vis = self._visible()
        for n, (kind, why, name, m) in enumerate(vis):
            r = QRectF(0, n * self.ROW, self.width(), self.ROW)
            if n == self._hover:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 255, 255, 18))
                T.block(p, r.adjusted(0, 1, 0, -1), 10)
            tone = T.WARN if kind != "leftover" else T.INK2
            T.text(p, QRectF(10, r.top() + 8, 20, 20), FLAG_ICON[kind], T.icon_font(16), tone, elide=False)
            tail = m.extra.get("label")
            T.text(p, QRectF(38, r.top() + 7, r.width() - self.STOP_W - 60, 20), f"{FLAG_TITLE[kind]}: {tail or name}", T.ui(13, 600))
            T.text(p, QRectF(38, r.top() + 27, r.width() - self.STOP_W - 60, 18), why, T.ui(12), T.INK2)
            box, hot = self._stop_box(n), n == self._hover and self._on_stop
            p.setPen(QPen(QColor(255, 255, 255, 64), 1))
            p.setBrush(T.liquid(box, QColor("#D2383D")) if hot else QBrush(QColor(255, 255, 255, 26)))
            T.block(p, box, 15)
            T.text(p, box, "Stop", T.ui(12, 600), T.INK, AL.AlignCenter, elide=False)
        more = len(self.rows) - len(vis)
        if more:
            T.text(p, QRectF(38, len(vis) * self.ROW, self.width() - 46, 18), f"and {more} more, marked in the tables",
                   T.ui(12), T.INK3)


class OverviewPage(QWidget):
    open_item = Signal(str, str)
    details = Signal(str, str)
    act = Signal(object, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._win = self._wsl = self._docker = self._vms = None
        self.head = Label("Reading memory…", T.title(20, 600))
        self.sub = Label("", T.ui(13), T.INK2)
        self.lens = MemoryLens()
        card = GlassCard()
        card.setLayout(column(column(self.head, self.sub, spacing=1), self.lens, spacing=8, margins=(28, 20, 28, 14)))

        self.measure = Segmented([("mem", "Memory"), ("cpu", "CPU")])
        self.rank = RankList()
        left = GlassCard()
        left.setLayout(column(row(Label("Highest usage right now", T.title(15)), None, self.measure), self.rank, spacing=10,
                              margins=(22, 18, 22, 16)))
        self.cores = CoreWells()
        self.cores_head = Label("Processor", T.title(15))
        self.cores_sub = Label("", T.ui(12), T.INK2)
        mid = GlassCard()
        mid.setLayout(column(row(self.cores_head, None, self.cores_sub), self.cores, spacing=14, margins=(22, 21, 22, 22)))
        self.attention = AttentionList()
        self.att_head = Label("Needs attention", T.title(15))
        right = GlassCard()
        right.setLayout(column(self.att_head, self.attention, spacing=12, margins=(22, 21, 18, 14)))

        lower = QHBoxLayout()
        lower.setSpacing(4)
        for w, s in ((left, 10), (mid, 8), (right, 10)):
            lower.addWidget(w, s)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(card, 11)
        lay.addLayout(lower, 10)
        for w in (self.lens, self.rank):
            w.open_item.connect(self.open_item)
        self.attention.details.connect(self.details)
        self.attention.act.connect(self.act)
        self.measure.changed.connect(lambda _: self.refresh())

    def all_items(self):
        return together(self._win.groups if self._win else [], self._wsl, self._docker, self._vms)

    def set_windows(self, snap):
        self._win = snap
        self.refresh()

    def set_wsl(self, snap):
        self._wsl = snap

    def set_docker(self, snap):
        self._docker = snap

    def set_vms(self, snap):
        self._vms = snap

    def refresh(self):
        s = self._win
        if not s or not self.isVisible():
            return
        self.head.setText(f"{T.fmt_bytes(s.mem_used)} of {T.fmt_bytes(s.mem_total)} in use")
        ub = self._wsl.mem_ubuntu if self._wsl else 0
        dk = self._docker.mem if self._docker else 0
        if s.vmmem > 64 * T.MB and (ub or dk):
            parts = [f"{n} {T.fmt_bytes(v)}" for n, v in ((T.KIND_NAME["wsl"], ub), ("Docker", dk)) if v]
            what = "the machine behind Docker as one line" if MAC else "WSL as one line, vmmemWSL,"
            self.sub.setText(f"{TASKS} shows {what} at {T.fmt_bytes(s.vmmem)}. Inside it: {' and '.join(parts)}.")
        elif MAC and s.asked > s.mem_used:
            self.sub.setText(f"Apps hold {T.fmt_bytes(s.asked)} in total. macOS compresses what they do not need right now or moves it to the "
                             "disk, so more fits.")
        else:
            self.sub.setText("")
        self.lens.feed(s, self._wsl, self._docker, [i for i in self.all_items() if i.kind == "win"])
        self.rank.feed(self.all_items(), self.measure.value)
        self.cores.feed(s.cores)
        self.cores_sub.setText(f"{len(s.cores)} threads, busiest {max(s.cores):.0f}%")
        self.attention.feed(self.all_items())
        n = self.attention.total
        self.att_head.setText(f"Needs attention ({n})" if n else "Needs attention")

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()
