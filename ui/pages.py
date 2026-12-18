"""The pages for this computer, Linux, Docker and virtual machines: a live table with an inspector beside it."""
from __future__ import annotations

from collections import deque

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QApplication, QHBoxLayout, QMenu, QSizePolicy, QVBoxLayout, QWidget

from monitor import actions
from monitor.host import MAC, NAME
from . import theme as T
from .dialogs import GlassDialog
from .overview import FLAG_TITLE
from .table import Column, ProcessTable
from .widgets import AA, AL, Chip, GlassButton, GlassCard, Label, SearchBox, column, paint_orb, paint_spark, row

PRIORITY_WORDS = {4: "Lowest", 6: "Below normal", 8: "Normal", 10: "Above normal", 13: "High", 24: "Real time"}

cpu_col = Column("CPU", 118, lambda i: T.fmt_pct(i.cpu), lambda i: i.cpu, "cpu", tip="Share of the whole computer" + ("" if MAC else ", like Task Manager"))
mem_col = Column("Memory", 138, lambda i: T.fmt_bytes(i.mem), lambda i: i.mem, "mem",
                 tip="Memory this program uses, like Activity Monitor" if MAC else
                 "Private working set: memory only this program uses, like Task Manager")
_io_tip = "Disk. Only available for your own programs." if MAC else "Everything the program reads and writes, including network and pipes"

WIN_COLUMNS = [
    Column("App", 250, lambda i: i.name, lambda i: i.name.lower(), "name", ascending=True),
    Column("Count", 66, lambda i: str(i.count) if i.count > 1 else "–", lambda i: i.count, "num", tip="Number of processes"),
    cpu_col, mem_col,
    Column("Read", 86, lambda i: T.fmt_rate(i.rd), lambda i: i.rd, "num", tip=_io_tip, drop=1),
    Column("Write", 86, lambda i: T.fmt_rate(i.wr), lambda i: i.wr, "num", tip=_io_tip, drop=1),
    Column("Running for", 104, lambda i: T.fmt_age(i.started), lambda i: -i.started, "num", tip="Since the oldest process started", drop=2),
    Column("User", 84, lambda i: i.user or "–", lambda i: i.user.lower(), left=True, ascending=True, drop=3),
]
WSL_COLUMNS = [
    Column("Process", 240, lambda i: i.name, lambda i: i.name.lower(), "name", ascending=True),
    Column("PID", 76, lambda i: str(i.pid), lambda i: i.pid, "num", ascending=True, drop=1),
    cpu_col,
    Column("Memory", 138, lambda i: T.fmt_bytes(i.mem), lambda i: i.mem, "mem", tip="Resident memory (RSS)"),
    Column("Read", 86, lambda i: T.fmt_rate(i.rd), lambda i: i.rd, "num", tip="Disk. Only available for your own processes.", drop=2),
    Column("Write", 86, lambda i: T.fmt_rate(i.wr), lambda i: i.wr, "num", tip="Disk. Only available for your own processes.", drop=2),
    Column("Running for", 104, lambda i: T.fmt_age(i.started), lambda i: -i.started, "num"),
    Column("User", 110, lambda i: i.user, lambda i: i.user.lower(), left=True, ascending=True, drop=3),
]


def _total(v):
    return T.fmt_bytes(v) if v else "–"


DOCKER_COLUMNS = [
    Column("Container", 225, lambda i: i.name, lambda i: i.name.lower(), "name", ascending=True),
    Column("Status", 146, lambda i: i.extra["status"] or i.extra["state"], lambda i: (i.extra["state"] != "running", i.extra["status"]),
           "state", left=True, ascending=True),
    cpu_col,
    Column("Memory", 138, lambda i: T.fmt_bytes(i.mem) if i.mem else "–",
           lambda i: (i.extra["state"] == "running", i.mem), "mem"),
    Column("Net in", 80, lambda i: _total(i.extra["net_in"]), lambda i: i.extra["net_in"], "num", tip="Since the container started", drop=1),
    Column("Net out", 80, lambda i: _total(i.extra["net_out"]), lambda i: i.extra["net_out"], "num", tip="Since the container started", drop=1),
    Column("Disk read", 86, lambda i: _total(i.rd), lambda i: i.rd, "num", tip="Since the container started", drop=1),
    Column("Disk write", 88, lambda i: _total(i.wr), lambda i: i.wr, "num", tip="Since the container started", drop=1),
]


VM_COLUMNS = [
    Column("Virtual machine", 225, lambda i: i.name, lambda i: i.name.lower(), "name", ascending=True),
    Column("Software", 88, lambda i: i.extra["tool"], lambda i: i.extra["tool"], left=True, ascending=True),
    Column("Status", 98, lambda i: i.extra["status"], lambda i: (i.extra["state"] != "running", i.extra["status"]), "state", left=True,
           ascending=True),
    cpu_col,
    Column("Memory", 138, lambda i: T.fmt_bytes(i.mem) if i.mem else "–", lambda i: (i.extra["state"] == "running", i.mem), "mem",
           tip="Memory it currently uses on this computer"),
    Column("Assigned", 90, lambda i: _total(i.extra["given"]), lambda i: i.extra["given"], "num", tip="Memory assigned to it in its settings", drop=1),
    Column("Cores", 66, lambda i: str(i.extra["cores"] or "–"), lambda i: i.extra["cores"], "num", tip="Processor cores assigned to it", drop=2),
    Column("Running for", 104, lambda i: T.fmt_age(i.started) if i.started else "–", lambda i: -i.started, "num", drop=1),
]


class _Head(QWidget):
    """Top of the inspector: name, CPU and memory with their last minutes."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.item, self.trail, self.pixmap = None, (), None
        self.setFixedHeight(214)

    def feed(self, item, trail, pixmap):
        self.item, self.trail, self.pixmap = item, trail, pixmap
        self.update()

    def paintEvent(self, _):
        i = self.item
        if not i:
            return
        p = QPainter(self)
        p.setRenderHint(AA)
        w = self.width()
        if self.pixmap:
            p.drawPixmap(QPointF(0, 5), self.pixmap)
        else:
            paint_orb(p, QPointF(11, 15), 8, T.KIND_COLOR[i.kind], lit=i.extra.get("state", "running") == "running")
        T.text(p, QRectF(32, 0, w - 32, 24), i.extra.get("label") or i.name, T.title(17, 600))
        T.text(p, QRectF(32, 24, w - 32, 18), (i.name if i.extra.get("label") else i.sub) or T.KIND_NAME[i.kind], T.ui(12), T.INK2)
        color = T.KIND_COLOR[i.kind]
        half = (w - 16) / 2
        for n, (label, parts, col) in enumerate((("CPU", (f"{i.cpu:.1f}", "%"), 0), ("Memory", T.split_bytes(i.mem), 1))):
            x = n * (half + 16)
            T.text(p, QRectF(x, 58, half, 18), label, T.ui(12), T.INK2)
            T.number(p, x, 106, *parts, 30)
            values = [t[col] for t in self.trail]
            box = QRectF(x, 126, half, 70)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.QColor(1, 7, 26, 110))
            T.block(p, box, 9)
            paint_spark(p, box.adjusted(5, 8, -5, -4), values, color, max(max(values, default=1) * 1.25, 1), capacity=60)


class Facts(QWidget):
    """Label and value lines. Long values wrap to three lines."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = []
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def feed(self, rows):
        self.rows = rows
        self._layout(None)
        self.update()

    def resizeEvent(self, _):
        self._layout(None)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(AA)
        self._layout(p)

    def _layout(self, p):
        y, f = 0.0, T.ui(12)
        fm = T.QFontMetricsF(f)
        flags = int(AL.AlignLeft | AL.AlignTop) | int(Qt.TextFlag.TextWrapAnywhere)
        for label, value in self.rows:
            box = QRectF(88, y, max(40, self.width() - 88), 1000)
            h = min(fm.boundingRect(box, flags, value).height(), fm.lineSpacing() * 3)
            if p:
                T.text(p, QRectF(0, y, 86, fm.lineSpacing()), label, f, T.INK3)
                p.setPen(T.INK)
                p.setFont(f)
                p.drawText(QRectF(box.left(), y, box.width(), h + 1), flags, value)
            y += h + 7
        if not p and int(y) != self.height():
            self.setFixedHeight(int(y))


class Inspector(GlassCard):
    """Everything about the selected row, and what you can do to it."""

    act = Signal(object, str)

    def __init__(self, kind, parent=None):
        super().__init__(parent, T.KIND_COLOR[kind])
        self.kind, self.item, self._sig = kind, None, None
        self.setFixedWidth(320)
        self.empty = Label({"win": "Select an app to see its details, slow it down or stop it.",
                            "wsl": "Select a process to see its details, slow it down or stop it.",
                            "docker": "Select a container to see its details, or to stop, start or restart it.",
                            "vm": "Select a virtual machine to see its details, or to start, save or shut it down."}[kind],
                           T.ui(13), T.INK2, wrap=True)
        self.empty.setAlignment(AL.AlignCenter)
        self.head, self.facts = _Head(), Facts()
        self.why = Label("", T.ui(12), T.INK2, wrap=True)
        self.flags = Label("", T.ui(12), T.INK, wrap=True)
        self.buttons = {}
        I = T.Icon
        if kind == "docker":
            specs = [("stop", "Stop", I.STOP, "danger"), ("restart", "Restart", I.RESTART, "plain"),
                     ("start", "Start", I.PLAY, "primary")]
        elif kind == "vm":
            specs = [("stop", "Shut down", I.POWER, "danger"), ("suspend", "Save", I.PAUSE, "plain"), ("start", "Start", I.PLAY, "primary")]
        else:
            specs = [("stop", "Stop", I.STOP, "danger"), ("slow", "Slow down", I.SLOW, "plain"),
                     ("normal", "Restore priority", I.NORMAL, "plain")]
        for name, label, icon, tone in specs:
            b = GlassButton(label, icon, tone, height=38)
            b.clicked.connect(lambda _=False, a=name: self.act.emit(self.item, a))
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self.buttons[name] = b
        self.body = QWidget()
        self.body.setLayout(column(self.head, self.flags, self.facts, None, self.why, row(*self.buttons.values(), spacing=8),
                                   spacing=12))
        self.setLayout(column(self.empty, self.body, margins=(24, 22, 24, 24)))
        self.body.hide()

    def feed(self, item, trail, pixmap, busy):
        self.item = item
        self.empty.setVisible(item is None)
        self.body.setVisible(item is not None)
        if item is None:
            self._sig = None
            return
        self.head.feed(item, trail, pixmap)
        self.facts.feed(facts(item))
        notes = list(dict.fromkeys(f"{FLAG_TITLE[k]}. {why}" for k, why in item.flags))
        more = len(notes) - 3
        self.flags.setText("\n".join(notes[:3] + ([f"and {more} more"] if more > 0 else [])))
        self.flags.setVisible(bool(notes))
        state = item.extra.get("state", "")
        sig = (item.key, item.count, item.priority, state, busy)
        if sig == self._sig:
            return                                  # permission checks are only repeated when something changed
        self._sig = sig
        locked = actions.protected_reason(item)
        why = locked or actions.denied_reason(item)
        b = self.buttons
        if item.kind == "docker":
            on = state in ("running", "restarting", "paused")
            b["stop"].setVisible(on)
            b["restart"].setVisible(on)
            b["start"].setVisible(not on)
        elif item.kind == "vm":
            b["stop"].setVisible(state == "running")
            b["suspend"].setVisible(state == "running")
            b["start"].setVisible(state != "running")
        else:
            slowed = item.priority < 8 if item.kind == "win" and not MAC else item.priority >= 10
            b["slow"].setVisible(not slowed)
            b["normal"].setVisible(slowed and item.kind == "win" and not MAC)
            b["stop"].set_label("Stop" if item.count == 1 else f"Stop all {item.count}")
            if (item.kind == "wsl" or MAC) and slowed and not why:
                why = "Already running at low priority."
        for x in b.values():
            x.setEnabled(not locked and not busy and not actions.denied_reason(item))
        self.why.setText(busy or why)
        self.why.setVisible(bool(busy or why))


class _Bare(Inspector):
    def paintEvent(self, _):
        """The dialog around it already is the pane of glass."""


class DetailDialog(GlassDialog):
    """One flagged item on its own: what it is, how long it has run, and the buttons to deal with it."""

    WIDTH = 560

    def __init__(self, parent, kind):
        super().__init__(parent, T.KIND_COLOR[kind])
        self.setWindowTitle("Details")
        self.choice = None                  # the action picked, or "table"
        self.view = _Bare(kind)
        self.view.setFixedWidth(self.WIDTH - 40)
        self.view.empty.setText("This item has already stopped.")
        self.view.act.connect(lambda _, action: self._pick(action))
        self.box.setContentsMargins(20, 18, 20, 36)
        self.box.setSpacing(0)
        self.box.addWidget(self.view)
        self.table, close = GlassButton("Show in table", height=38), GlassButton("Close", height=38)
        self.table.clicked.connect(lambda: self._pick("table"))
        close.clicked.connect(self.reject)
        self.box.addLayout(row(None, self.table, close, margins=(24, 0, 24, 0)))
        self._close = close

    def _pick(self, choice):
        self.choice = choice
        self.accept()

    def feed(self, item, trail, pixmap):
        self.view.feed(item, trail, pixmap, "")
        self.table.setEnabled(item is not None)

    def showEvent(self, e):
        super().showEvent(e)
        self._close.setFocus()              # Enter closes, it never stops anything
        self.adjustSize()


def facts(i):
    out, e = [], i.extra
    if i.kind == "vm":
        out += [("Status", e["status"]), ("Software", e["tool"])]
        out += [(label, value) for label, value in (("System", e["os"]), ("Assigned", T.fmt_bytes(e["given"]) if e["given"] else ""),
                                                    ("Cores", str(e["cores"] or "")), ("Running for", T.fmt_age(i.started) if i.started else ""),
                                                    ("PID", str(i.pid or "")), ("File", i.path)) if value]
        return out
    if i.kind == "docker":
        out += [("Status", e["status"]), ("Image", i.sub)]
        if e["project"]:
            out.append(("Project", e["project"]))
        if e["limit"]:
            out.append(("Memory limit", T.fmt_bytes(e["limit"])))
        if i.threads:
            out.append(("Threads", str(i.threads)))
        if e["ports"]:
            out.append(("Ports", ", ".join(dict.fromkeys(p.split("->")[0].rsplit(":", 1)[-1] + " to " + p.split("->")[1]
                                                         if "->" in p else p for p in e["ports"].split(", ")))))
        out += [("Created", e["created"]), ("Command", i.cmd)]
        return out
    if i.count > 1:
        out.append(("Processes", str(i.count)))
    else:
        out.append(("PID", str(i.pid)))
    if i.kind == "win" and i.count == 1 and "parent" in i.extra:
        out.append(("Started by", i.extra["parent"] or "A program that is no longer running"))
    out += [("User", i.user or "Unknown"), ("Running for", T.fmt_age(i.started)), ("Threads", f"{i.threads:,}")]
    if i.kind == "wsl":
        out.insert(0, ("Inside", e.get("distro", "Linux")))
    if i.kind == "win" and not MAC:
        out.append(("Priority", PRIORITY_WORDS.get(i.priority, str(i.priority))))
    elif i.priority:
        out.append(("Nice value", f"{i.priority:+d}"))
    if i.extra.get("heap"):
        out.append(("Java heap", f"{i.extra['heap'].upper()} at most"))
    if i.path:
        out.append(("Program", i.path))
    if i.cmd and i.cmd != i.path:
        out.append(("Command", i.cmd))
    return out


class ProcessPage(QWidget):
    act = Signal(object, str)

    SETUP = {"win": (NAME, WIN_COLUMNS, "Search name, PID or command"),
             "vm": ("Virtual machines", VM_COLUMNS, "Search machines"),
             "wsl": ("Linux in WSL", WSL_COLUMNS, "Search name, PID or command"),
             "docker": ("Docker", DOCKER_COLUMNS, "Search name, image or project")}

    def __init__(self, kind, settings, parent=None):
        super().__init__(parent)
        title, columns, hint = self.SETUP[kind]
        self.kind, self.settings, self.items, self.trails = kind, settings, [], {}
        self.wanted, self.frozen, self.message = None, False, "Reading…"
        self.title = Label(title, T.title(20, 600))
        self.sub = Label("", T.ui(13), T.INK2)
        self.chips = row(spacing=8)
        self.search = SearchBox(hint)
        self.heavy = GlassButton("Heavy only", height=34)
        self.flagged = GlassButton("Flagged", height=34)
        self.stopped = GlassButton("Show stopped", height=34)
        for b in (self.heavy, self.flagged, self.stopped):
            b.setCheckable(True)
            b.toggled.connect(lambda _: self.refresh(True))
        self.heavy.setToolTip("More than the limits in Settings")
        # Hide only. Showing a widget that has no parent yet would flash it as a window of its own.
        if kind != "win":
            self.flagged.hide()
        if kind != "docker":
            self.stopped.hide()
        self.search.textChanged.connect(lambda _: self.refresh(True))
        self.extra = row(spacing=8)
        self.head = row(column(self.title, self.sub, spacing=1), None, spacing=10, margins=(8, 4, 6, 2))
        for layout in (self.chips, self.extra):
            self.head.addLayout(layout)
        for w in (self.search, self.heavy, self.flagged, self.stopped):
            self.head.addWidget(w)

        self.table = ProcessTable(columns)
        self.table.sort_by(next(n for n, c in enumerate(columns) if c.title == "Memory"), True)
        self.table.setAccessibleName(f"{title} table")
        self.note = Label("", T.ui(14), T.INK2, wrap=True)
        self.note.setAlignment(AL.AlignCenter)
        card = GlassCard()
        card.setLayout(column(self.table, self.note, margins=(10, 10, 10, 14)))
        self.inspector = Inspector(kind)
        mid = QHBoxLayout()
        mid.setSpacing(4)
        mid.addWidget(card, 1)
        mid.addWidget(self.inspector)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addLayout(self.head)
        lay.addLayout(mid, 1)
        self.table.picked.connect(lambda _: self._inspect())
        self.table.wants_menu.connect(self._menu)
        self.table.wants_stop.connect(self._stop_key)
        self.inspector.act.connect(self.act)

    # -- data --
    def feed(self, items, message=""):
        self.items, self.message = items, message
        seen = set()
        for i in items:
            for m in (i, *i.children):
                seen.add(m.key)
                self.trails.setdefault(m.key, deque(maxlen=60)).append((m.cpu, m.mem))
        for k in [k for k in self.trails if k not in seen]:
            del self.trails[k]
        self.refresh()

    def _visible_items(self):
        q = self.search.text().strip().lower()
        out = []
        for i in self.items:
            if self.kind == "docker" and not self.stopped.isChecked() and i.extra["state"] != "running" and not q:
                continue
            if self.flagged.isChecked() and not i.flags:
                continue
            if self.heavy.isChecked() and i.mem < self.settings["heavy_mem_gb"] * T.GB and i.cpu < self.settings["heavy_cpu"]:
                continue
            if q and not any(q in f"{m.name} {m.sub} {m.pid} {m.cmd} {m.extra.get('project', '')} {m.extra.get('exe', '')} {m.extra.get('distro', '')}".lower()
                             for m in (i, *i.children)):
                continue
            out.append(i)
        return out

    def refresh(self, force=False):
        if (self.frozen and not force) or not self.isVisible():
            return
        items = self._visible_items()
        self.table.show_items(items)
        empty = not items
        self.note.setVisible(empty)
        self.table.setVisible(not empty)
        if empty:
            searching = self.search.text() or self.heavy.isChecked() or self.flagged.isChecked()
            self.note.setText("No matches. Clear the search or the filters to see everything."
                              if self.items and searching else self.message or "Nothing is running here.")
        if self.wanted and self.table.select_key(self.wanted):
            self.wanted = None
        self._inspect()

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh(True)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.search.setFixedWidth(250 if self.width() > 1180 else 190)
        self.fit_chips()

    def fit_chips(self):
        """On a narrow window only the first chip (NiFi) stays; the rest are facts the table repeats."""
        for n in range(self.chips.count()):
            self.chips.itemAt(n).widget().setVisible(not n or self.width() > 1180)

    def open_key(self, key):
        """Come here from the overview: clear filters that could hide the row, then select it."""
        for b in (self.heavy, self.flagged):
            b.setChecked(False)
        self.search.clear()
        self.wanted = key
        self.refresh(True)

    # -- acting --
    def _find(self, key):
        return self.table.model_().items.get(key)

    def _inspect(self):
        item = self._find(self.table.current_key())
        pm = self.table.painter_delegate.icons.get(item.path) if item and item.kind == "win" else None
        self.inspector.feed(item, self.trails.get(item.key, ()) if item else (), pm,
                            self.table.painter_delegate.busy.get(item.key, "") if item else "")

    def set_busy(self, key, text):
        busy = self.table.painter_delegate.busy
        busy.pop(key, None)
        if text:
            busy[key] = text
        self.table.viewport().update()
        self._inspect()

    def _stop_key(self):
        stop = self.inspector.buttons["stop"]
        if self.inspector.item and stop.isVisible() and stop.isEnabled():
            self.act.emit(self.inspector.item, "stop")

    def _menu(self, key, pos):
        self.table.select_key(key)
        item = self._find(key)
        if not item:
            return
        menu = QMenu(self)
        for name, b in self.inspector.buttons.items():
            if not b.isHidden():
                a = menu.addAction(b.text())
                a.setEnabled(b.isEnabled())
                a.triggered.connect(lambda _=False, n=name: self.act.emit(item, n))
        if item.kind == "win":
            a = menu.addAction("Slow down to the lowest priority")
            a.setEnabled(self.inspector.buttons["stop"].isEnabled())
            a.triggered.connect(lambda: self.act.emit(item, "slowest"))
        if item.kind == "vm" and item.extra["state"] in ("running", "paused"):
            a = menu.addAction("Turn off without shutting down")
            a.setEnabled(self.inspector.buttons["stop"].isEnabled())
            a.triggered.connect(lambda: self.act.emit(item, "poweroff"))
        menu.addSeparator()
        menu.addAction("Copy name").triggered.connect(lambda: QApplication.clipboard().setText(item.extra.get("exe") or item.name))
        if item.cmd:
            menu.addAction("Copy command line").triggered.connect(lambda: QApplication.clipboard().setText(item.cmd))
        menu.exec(pos)


def set_chips(layout, specs):
    """Reuse the chips already there; specs is [(text, colour)]."""
    while layout.count() > len(specs):
        layout.takeAt(layout.count() - 1).widget().deleteLater()
    while layout.count() < len(specs):
        layout.addWidget(Chip())
    for n, (text, color) in enumerate(specs):
        layout.itemAt(n).widget().set(text, color)
