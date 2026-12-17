"""History: CPU, memory, and the five heaviest items over time."""
from __future__ import annotations

import time
from bisect import bisect_left
from datetime import datetime

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from . import theme as T
from .widgets import AA, AL, GlassCard, Label, Segmented, column, row


def nice_top(v):
    """A round axis maximum at or above v."""
    if v <= 0:
        return 1.0
    mag = 1.0
    while mag * 10 <= v:
        mag *= 10
    while mag > v:
        mag /= 10
    return next(m * mag for m in (1, 2, 3, 4, 6, 8, 10) if m * mag >= v)


class TimeChart(QWidget):
    """Lines over time with a crosshair. series: [(name, colour, [(ts, value or None)])]"""

    def __init__(self, unit, fixed_top=None, area=False, parent=None):
        super().__init__(parent)
        self.unit, self.fixed_top, self.area = unit, fixed_top, area
        self.series, self.hours, self.now, self._x = [], 1.0, time.time(), None
        self.setMouseTracking(True)
        self.setMinimumHeight(110)

    def feed(self, series, hours):
        self.series, self.hours, self.now = series, hours, time.time()
        self.update()

    def fmt(self, v):
        return T.fmt_pct(v) if self.unit == "%" else T.fmt_bytes(v)

    def mouseMoveEvent(self, e):
        self._x = e.position().x()
        self.update()

    def leaveEvent(self, _):
        self._x = None
        self.update()

    def _ticks(self):
        span = self.hours * 3600
        step = next(s for s in (30, 60, 120, 300, 600, 900, 3600, 4 * 3600, 6 * 3600, 86400) if span / s <= 8)
        t = (int(self.now - span) // step + 1) * step
        if step >= 86400:
            t -= datetime.fromtimestamp(t).astimezone().utcoffset().total_seconds()
        while t < self.now:
            if t > self.now - span:
                yield t, f"{datetime.fromtimestamp(t):%a %d}" if step >= 86400 else f"{datetime.fromtimestamp(t):%H:%M}"
            t += step

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(AA)
        plot = QRectF(58, 8, self.width() - 70, self.height() - 34)
        peak = max((v for _, _, pts in self.series for _, v in pts if v is not None), default=0)
        if self.fixed_top:
            top = self.fixed_top
        elif self.unit == "%":
            top = nice_top(max(peak, 1))
        else:
            unit = T.GB if peak >= T.GB else T.MB
            top = nice_top(max(peak, T.MB) / unit) * unit
        span = self.hours * 3600
        start = self.now - span

        def at(ts, v):
            return QPointF(plot.left() + (ts - start) / span * plot.width(), plot.bottom() - min(v / top, 1) * plot.height())

        f = T.num(12)
        for i in range(3):
            y = plot.bottom() - plot.height() * i / 2
            p.setPen(QPen(QColor(255, 255, 255, 34 if not i else 18), 1))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            v = top * i / 2
            label = f"{v:g}%" if self.unit == "%" else (T.fmt_bytes(v) if v else "0")
            T.text(p, QRectF(0, y - 9, plot.left() - 10, 18), label, f, T.INK2, AL.AlignRight | AL.AlignVCenter, elide=False)
        for ts, label in self._ticks():
            x = at(ts, 0).x()
            if plot.left() + 10 < x < plot.right() - 16:
                T.text(p, QRectF(x - 40, plot.bottom() + 6, 80, 18), label, f, T.INK2, AL.AlignCenter, elide=False)
        if not any(len(pts) > 1 for _, _, pts in self.series):
            T.text(p, plot, "Collecting. The line appears after a few samples.", T.ui(13), T.INK2, AL.AlignCenter)
            return
        p.save()
        p.setClipRect(plot.adjusted(-2, -4, 2, 2))
        for name, color, pts in self.series:
            for run in self._runs(pts):
                poly = QPolygonF([at(ts, v) for ts, v in run])
                if self.area and len(run) > 1:
                    path = QPainterPath()
                    path.addPolygon(poly)
                    path.lineTo(poly[-1].x(), plot.bottom())
                    path.lineTo(poly[0].x(), plot.bottom())
                    path.closeSubpath()
                    p.fillPath(path, T.vgrad(plot, (0, T.alpha(color, 120)), (1, T.alpha(color, 8))))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(color, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                p.drawPolyline(poly)
        p.restore()
        if self._x is not None and plot.left() <= self._x <= plot.right():
            self._crosshair(p, plot, at, start + (self._x - plot.left()) / plot.width() * span)

    def _runs(self, pts):
        """Split where data is missing, and thin out to about one point per pixel."""
        gap = max(45, self.hours * 3600 / 60)
        stride = max(1, len(pts) // max(200, self.width()))
        run, last = [], None
        for ts, v in pts[::stride]:
            if v is None or (last and ts - last > gap):
                if run:
                    yield run
                run = []
            if v is not None:
                run.append((ts, v))
            last = ts
        if run:
            yield run

    def _crosshair(self, p, plot, at, ts):
        hits, when = [], None
        for name, color, pts in self.series:
            if not pts:
                continue
            n = min(bisect_left(pts, ts, key=lambda q: q[0]), len(pts) - 1)
            if n and abs(pts[n - 1][0] - ts) < abs(pts[n][0] - ts):
                n -= 1
            if pts[n][1] is not None and abs(pts[n][0] - ts) < max(15, self.hours * 60):
                hits.append((name, color, pts[n][1], at(*pts[n])))
                when = pts[n][0]
        if not hits:
            return
        x = hits[0][3].x()
        p.setPen(QPen(QColor(255, 255, 255, 110), 1))
        p.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
        for _, color, _, pt in hits:
            p.setPen(QPen(T.SURFACE, 2))
            p.setBrush(color)
            p.drawEllipse(pt, 5, 5)
        hits.sort(key=lambda h: -h[2])
        f, fv = T.ui(12), T.num(13, 500)
        w = max(T.width(f, h[0]) + T.width(fv, self.fmt(h[2])) for h in hits) + 52
        w = min(max(w, 120), 320)
        h = 30 + 20 * len(hits)
        bx = x + 14 if x + 14 + w < self.width() else x - 14 - w
        box = QRectF(bx, max(2, min(plot.top() + 4, self.height() - h - 2)), w, h)
        p.setPen(QPen(QColor(255, 255, 255, 70), 1))
        p.setBrush(QColor(8, 32, 78, 240))
        T.block(p, box, 10)
        stamp = datetime.fromtimestamp(when)
        T.text(p, QRectF(box.left() + 12, box.top() + 5, w, 18), f"{stamp:%a %H:%M}" if self.hours > 1 else f"{stamp:%H:%M:%S}",
               T.num(12), T.INK2, elide=False)
        for n, (name, color, v, _) in enumerate(hits):
            line = QRectF(box.left() + 12, box.top() + 24 + n * 20, w - 24, 20)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            T.block(p, QRectF(line.left(), line.center().y() - 1.5, 10, 3), 1.5)
            vw = T.width(fv, self.fmt(v))
            T.text(p, line.adjusted(17, 0, -vw - 6, 0), name, f, T.INK)
            T.text(p, line, self.fmt(v), fv, T.INK, AL.AlignRight | AL.AlignVCenter)


class LegendTable(QWidget):
    """Legend and table view in one: which line is which, with now, average and peak."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.series, self.fmt = [], str
        self.setFixedWidth(370)

    def feed(self, series, fmt):
        self.series, self.fmt = series, fmt
        self.setAccessibleName("; ".join(f"{n}: now {fmt(self._stats(p)[0])}" for n, _, _, p in series if p))
        self.update()

    @staticmethod
    def _stats(pts):
        vals = [v for _, v in pts if v is not None]
        return (pts[-1][1] or 0, sum(vals) / len(vals), max(vals)) if vals else (0, 0, 0)

    def paintEvent(self, _):
        if not self.series:
            return
        p = QPainter(self)
        p.setRenderHint(AA)
        cols = [self.width() - 150, self.width() - 75, self.width()]
        for x, label in zip(cols, ("Now", "Average", "Peak")):
            T.text(p, QRectF(x - 74, 4, 72, 18), label, T.ui(12), T.INK2, AL.AlignRight | AL.AlignVCenter)
        for n, (name, kind, color, pts) in enumerate(self.series):
            y = 28 + n * 36
            p.fillRect(QRectF(0, y, self.width(), 1), QColor(255, 255, 255, 18))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            T.block(p, QRectF(2, y + 16, 14, 4), 2)
            T.text(p, QRectF(24, y + 2, cols[0] - 94, 19), name, T.ui(13, 500))
            T.text(p, QRectF(24, y + 18, cols[0] - 94, 15), T.KIND_NAME[kind], T.ui(11), T.INK3)
            for x, v in zip(cols, self._stats(pts)):
                T.text(p, QRectF(x - 78, y, 76, 36), self.fmt(v), T.num(13), T.INK, AL.AlignRight | AL.AlignVCenter, elide=False)


class HistoryPage(QWidget):
    def __init__(self, history, parent=None):
        super().__init__(parent)
        self.history, self.archive = history, None
        self.colors = {}                # item key -> colour, kept so a line never changes colour
        self.range = Segmented([("1", "Last hour"), ("24", "24 hours"), ("168", "7 days")])
        self.measure = Segmented([("mem", "Memory"), ("cpu", "CPU")])
        self.hint = Label("", T.ui(13), T.INK2)
        head = row(column(Label("History", T.title(20, 600)), self.hint, spacing=1), None, self.range, margins=(8, 4, 6, 2))
        self.cpu, self.mem = TimeChart("%", 100, area=True), TimeChart("%", 100, area=True)
        pair = QHBoxLayout()
        pair.setSpacing(4)
        for name, chart in (("Total CPU", self.cpu), ("Total memory", self.mem)):
            card = GlassCard()
            card.setLayout(column(Label(name, T.title(15)), chart, spacing=8, margins=(22, 18, 18, 14)))
            pair.addWidget(card)
        self.top = TimeChart("B")
        self.legend = LegendTable()
        body = QHBoxLayout()
        body.setSpacing(22)
        body.addWidget(self.top, 1)
        body.addWidget(self.legend)
        low = GlassCard()
        low.setLayout(column(row(Label("Five heaviest", T.title(15)), None, self.measure), body, spacing=10, margins=(22, 18, 24, 16)))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addLayout(head)
        lay.addLayout(pair, 4)
        lay.addWidget(low, 6)
        self.range.changed.connect(lambda _: self.refresh())
        self.measure.changed.connect(lambda _: self.refresh())

    def _color(self, key, kind, taken):
        c = self.colors.get(key)
        if c is None or c.name() in taken:
            own = T.KIND_COLOR[kind]
            c = own if own.name() not in taken else next(x for x in T.EXTRA_SERIES if x.name() not in taken)
        self.colors[key] = c
        taken.add(c.name())
        return c

    def refresh(self):
        if not self.isVisible():
            return
        hours, metric = float(self.range.value), self.measure.value
        self.range.setVisible(self.archive is not None)
        if hours > 1 and self.archive:      # saved data
            totals, top = self.archive.load(hours, metric)
            self.hint.setText("Minute averages, saved on this computer for 7 days")
        else:
            hours = 1.0
            totals, top = list(self.history.totals), self.history.top(metric)
            if totals:          # start zoomed in, and widen until a full hour is there
                hours = min(1.0, max(2 / 60, (time.time() - totals[0][0]) / 3600 * 1.02))
            self.hint.setText("Kept in memory since the app started" if self.archive is None
                              else "Live samples since the app started")
        self.cpu.feed([("CPU", T.ICE, [(t, c) for t, c, _ in totals])], hours)
        self.mem.feed([("Memory", T.ICE, [(t, m) for t, _, m in totals])], hours)
        self.top.unit = "%" if metric == "cpu" else "B"
        # Items that already have a colour choose first, so newcomers never take it.
        taken, colors = set(), {}
        for key, _, kind, _ in sorted(top, key=lambda s: s[0] not in self.colors):
            colors[key] = self._color(key, kind, taken)
        self.top.feed([(name, colors[key], pts) for key, name, kind, pts in top], hours)
        self.legend.feed([(name, kind, colors[key], pts) for key, name, kind, pts in top], self.top.fmt)

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()
