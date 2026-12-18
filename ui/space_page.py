"""The Disk space screen: what fills a drive, as blocks whose area is the size. It only looks, and only after a click on Scan."""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QMenu, QScrollArea, QSizePolicy, QWidget

from monitor import space
from monitor.host import MAC
from . import theme as T
from .blocks import COLORS, BlockMap, Crumbs, Legend, SizeList, Systems, drive_name, files, real, size, title_of
from .widgets import GlassButton, GlassCard, Label, Segmented, column, row

REVEAL = "Show in Finder" if MAC else "Show in File Explorer"
HELLO = "Find out what takes up the space on a drive."


def split(path):
    at = max(path.rfind("/"), path.rfind("\\"))
    return path[:at] or "/", path[at + 1:]


class _Wire(QObject):
    """Carries news from the background threads. The number says which scan it belongs to."""
    progress = Signal(int, object, object)              # sizes do not fit into a Signal(int)
    done = Signal(int, object)
    failed = Signal(int, str)
    inside = Signal(str, object)
    drives = Signal(object)


class SpacePage(QWidget):
    said = Signal(str, str, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.drives, self.results, self.insides, self.root = [], {}, {}, ""
        self.search, self._number, self._trail, self._items, self._looking, self._target = None, 0, (), [], False, None
        self.running = lambda: ((), False)              # (Linux systems that run, whether Docker runs), set by the main window
        self.sub = Label(HELLO, T.ui(13), T.INK2)
        self.choice = Segmented([("", "…")])
        self.choice.changed.connect(self._choose)
        self.scan = GlassButton("Scan", T.Icon.SEARCH, "primary")
        self.scan.clicked.connect(self._scan_or_stop)
        head = row(column(Label("Disk space", T.title(20, 600)), self.sub, spacing=1), None, self.choice, self.scan, margins=(8, 4, 6, 2))

        self.crumbs, self.map, self.legend = Crumbs(), BlockMap(), Legend()
        self.crumbs.enter.connect(self.go)
        self.map.enter.connect(self.go)
        self.map.picked.connect(self._describe)
        self.map.menu.connect(self._menu)
        self.name, self.about = Label("", T.ui(14, 600)), Label("", T.ui(12), T.INK2)
        for label in (self.name, self.about):           # a long path is cut off instead of widening the window
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.show_button = GlassButton(REVEAL, T.Icon.FOLDER)
        self.show_button.clicked.connect(lambda: self._reveal(self._target))
        self.foot = QWidget()
        info = row(column(self.name, self.about, spacing=1), self.show_button, spacing=14)
        info.setStretch(0, 1)
        self.foot.setLayout(info)
        left = GlassCard()
        box = column(self.crumbs, self.map, self.legend, self.foot, spacing=8, margins=(22, 14, 22, 20))
        box.setStretch(1, 1)
        left.setLayout(box)

        self.which = Segmented([("folder", "This folder"), ("files", "Largest files")])
        self.which.changed.connect(lambda _: self._fill())
        self.list = SizeList()
        self.list.chosen.connect(lambda n: self._describe(self._items[n]))
        self.list.opened.connect(lambda n: self.go(self._items[n]))
        self.list.menu.connect(lambda n, at: self._menu(self._items[n], at))
        self.list.back.connect(lambda: len(self._trail) > 1 and self.go(self._trail[:-1]))
        self.area = QScrollArea()
        self.area.setWidget(self.list)
        self.area.setWidgetResizable(True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        lists = GlassCard()
        box = column(row(self.which, None), self.area, spacing=10, margins=(20, 18, 16, 20))
        box.setStretch(1, 1)
        lists.setLayout(box)
        self.systems, self.system_card = Systems(), GlassCard()
        note = Label("These files grow when needed. They do not shrink by themselves when something inside is deleted.", T.ui(11), T.INK2, wrap=True)
        self.system_card.setLayout(column(Label("Systems on this drive", T.title(14, 600)), self.systems, note, spacing=8,
                                          margins=(22, 16, 22, 20)))
        self.right = QWidget()
        side = column(lists, self.system_card, spacing=4)
        side.setStretch(0, 1)
        self.right.setLayout(side)
        self.right.setFixedWidth(330)
        body = row(left, self.right, spacing=4)
        body.setStretch(0, 1)
        lay = column(head, body, spacing=8)
        lay.setStretch(1, 1)
        self.setLayout(lay)

        self.wire = _Wire(self)
        self.wire.progress.connect(self._progress)
        self.wire.done.connect(self._done)
        self.wire.failed.connect(self._failed)
        self.wire.inside.connect(self._inside)
        self.wire.drives.connect(self.set_drives)
        self._watch = QTimer(self, interval=4000, timeout=self._look)      # a USB drive can come and go
        self._show()

    # ------------------------------------------------------------ drives
    def showEvent(self, e):
        super().showEvent(e)
        self._look()
        self._watch.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._watch.stop()

    def _look(self):
        if self._looking:                               # a sleeping hard disk can take seconds to answer
            return
        self._looking = True

        def work():
            try:
                found = space.drives()
            except OSError:
                found = []
            self.wire.drives.emit(found)
        threading.Thread(target=work, daemon=True).start()

    def set_drives(self, drives):
        self._looking = False
        before, self.drives = [(d.root, d.label) for d in self.drives], drives
        there = [(d.root, d.label) for d in drives]
        for root in [r for r in self.results if r not in dict(there)]:
            del self.results[root]
        if there != before:
            self.choice.options = there or [("", "No drives")]
            self.choice.setAccessibleName("Drive: " + " or ".join(label for _, label in there))
            if self.root not in dict(there):
                self.root = there[0][0] if there else ""
            self.choice.value = self.root
            self.choice.updateGeometry()
            self.choice.update()
            if not self._trail or self.root not in self.results:
                self._show()
        elif not self._trail and not self.search:
            self.map.idle(self._drive(), None, self.map.message)

    def _drive(self):
        return next((d for d in self.drives if d.root == self.root), None)

    def _choose(self, root):
        self.root = root
        self._show()

    # ------------------------------------------------------------ the scan
    def _scan_or_stop(self):
        if self.search:
            self.stop()
            self._show()
        elif self._drive():
            self.start(self._drive())

    def start(self, drive):
        self._number += 1
        number, (linux, docker) = self._number, self.running()
        self.results.pop(drive.root, None)
        try:
            self.search = search = space.Search(drive)
        except OSError as e:
            return self._failed(number, str(e))
        self._show()

        def work():
            try:
                result = search.read(lambda done, count: self.wire.progress.emit(number, done, count))
            except (RuntimeError, ValueError, OSError) as e:
                return self.wire.failed.emit(number, str(e))
            if result is None:
                return
            self.wire.done.emit(number, result)
            for kind, label, _, _ in result.disks:      # only what runs is asked: asking would start the others
                if kind == space.WSL and label in linux:
                    self.wire.inside.emit(label, space.linux_used(label))
            if docker and any(d[0] == space.DOCKER for d in result.disks):
                self.wire.inside.emit("Docker", space.docker_parts())
        threading.Thread(target=work, daemon=True).start()

    def stop(self):
        self._number += 1
        if self.search:
            self.search.stop()
            self.search = None

    def _progress(self, number, done, count):
        if number == self._number and self.search and self.search.drive.root == self.root:
            self.map.idle(self.search.drive, (done, count))

    def _done(self, number, result):
        if number != self._number:
            return
        self.search, self.results[result.root] = None, result
        self._show()
        if not self.isVisible():
            self.said.emit("Disk space", "The scan is finished.", True)

    def _failed(self, number, why):
        if number == self._number:
            self.search = None
            self._show("The scan did not finish. " + why[:120])

    def _inside(self, name, value):
        self.insides[name] = value
        self._fill_systems()

    # ------------------------------------------------------------ what is shown
    def _show(self, message=""):
        """The drive that is chosen, with its scan if there is one."""
        result, drive = self.results.get(self.root), self._drive()
        there = result is not None
        for w in (self.crumbs, self.legend, self.foot, self.right):
            w.setVisible(there)
        self.scan.set_label("Cancel" if self.search else "Scan again" if there else "Scan", T.Icon.CLOSE if self.search else T.Icon.SEARCH)
        self.scan.tone = "plain" if self.search or there else "primary"
        self.scan.setEnabled(bool(self.search or drive))
        if there:
            return self.go((result.tree,))
        self._trail, self._target = (), None
        here = bool(self.search) and self.search.drive.root == self.root
        self.map.idle(drive, (0, 0) if here else None, message)
        self.sub.setText(f"{drive_name(self.search.drive.label)} is being scanned." if self.search and not here else HELLO)

    @staticmethod
    def _path(trail):
        sep = "/" if MAC else "\\"
        return trail[0].name.rstrip(sep) + sep + sep.join(n.name for n in trail[1:])

    def go(self, trail):
        """Show this folder on the map."""
        result, drive = self.results.get(self.root), self._drive()
        if not result:
            return
        self._trail = trail
        self.crumbs.set(trail, drive.label if drive else self.root)
        self.map.show_folder(trail)
        self.legend.feed(self._kinds())
        when = time.strftime("%H:%M", time.localtime(result.when))
        self.sub.setText(f"{size(result.used)} of {size(result.total)} in use, {files(result.files)}. Scanned at {when}.")
        self.which.value = "folder"
        self.which.update()
        self._fill()
        self._fill_systems()
        self._describe(trail)

    def _kinds(self):
        """The colors that are on the map."""
        return sorted({trail[-1].kind for _, trail, framed, _ in self.map.cells if not framed})

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._trail:
            QTimer.singleShot(0, lambda: self.legend.feed(self._kinds()))

    def _fill(self):
        result = self.results.get(self.root)
        if not result:
            return
        if self.which.value == "folder":
            node = self._trail[-1]
            self._items = [(*self._trail, k) for k in node.kids]
            self.list.feed([(title_of(k), f"{k.size / max(1, node.size) * 100:.1f}%" + (f", {files(k.count)}" if k.count > 1 else ""), k.size,
                             COLORS[k.kind], bool(k.folder and k.kids)) for k in node.kids])
        else:
            self._items = [path for _, path in result.largest]
            kinds = {where: kind for kind, _, where, _ in result.disks}
            self.list.feed([(split(path)[1], space.shown_path(split(path)[0]), amount, COLORS[kinds.get(path, space.FILES)], False)
                            for amount, path in result.largest])
        self.area.verticalScrollBar().setValue(0)

    def _fill_systems(self):
        result, rows = self.results.get(self.root), []
        sums = {}
        for kind, label, _, amount in result.disks if result else ():
            sums[kind, label] = sums.get((kind, label), 0) + amount
        for (kind, label), amount in sorted(sums.items(), key=lambda d: -d[1]):
            detail = ""
            if kind == space.WSL and self.insides.get(label):
                detail = f"{size(self.insides[label])} in use inside"
            elif kind == space.DOCKER and self.insides.get("Docker"):
                detail = ", ".join(f"{name if not n else name.lower()} {size(v)}" for n, (name, v, _) in enumerate(
                    [p for p in self.insides["Docker"] if p[1] > 0.02 * amount]))
            rows.append((label, amount, detail, COLORS[kind]))
        self.systems.feed(rows[:4])
        self.system_card.setVisible(bool(rows))

    def _describe(self, what):
        """The line under the map: a place on the map (nodes), or one of the largest files (its path)."""
        result = self.results.get(self.root)
        if not result:
            return
        self._target = what
        if isinstance(what, str):
            name, can, path = split(what)[1], True, space.shown_path(what)
            amount, about = next(s for s, p in result.largest if p == what), space.about(name)
        else:
            node = what[-1]
            name, amount, about, can = title_of(node), node.size, space.about(node.name), real(node)
            path = space.shown_path(self._path(what)) if can else ""
            if len(what) == 1:
                name, about = drive_name(self.crumbs.label), "Click a block to look inside."
            elif not node.name:
                about = "Files and folders that are too small to show one by one."
        share = f", {amount / max(1, result.tree.size) * 100:.1f}% of the space in use"
        self.name.setText(f"{name}   {size(amount)}" + (share if isinstance(what, str) or len(what) > 1 else ""))
        self.about.setText(about or path)
        self.about.setToolTip(path)
        self.show_button.setEnabled(can)

    def _menu(self, what, at):
        menu = QMenu(self)
        if isinstance(what, tuple) and what[-1].folder and what[-1].kids:
            menu.addAction("Look inside", lambda: self.go(what))
        if isinstance(what, str) or real(what[-1]):
            path = space.shown_path(what if isinstance(what, str) else self._path(what))
            menu.addAction(REVEAL, lambda: self._reveal(what))
            menu.addAction("Copy path", lambda: QApplication.clipboard().setText(path))
        if not menu.isEmpty():
            menu.exec(at)
        menu.deleteLater()

    def _reveal(self, what):
        if what is not None and not space.reveal(what if isinstance(what, str) else self._path(what)):
            self.said.emit("Not found", "It may have been moved or deleted since the scan.", False)
