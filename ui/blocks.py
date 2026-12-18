"""What the Disk space screen is made of: the map of blocks, the way back, the list by size, and the systems on the drive."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from monitor import space
from monitor.host import SYSTEM
from . import pictures, theme as T
from .widgets import AA, AL, paint_orb

COLORS = [T.WIN, T.SYSTEM, T.WSL, T.DOCKER, T.VM]       # in the order of space.KINDS
WORDS = ["Programs and files", SYSTEM, "Linux", "Docker", "Virtual machines"]


def size(b):
    return f"{b / (1 << 40):.2f} TB" if b >= 1000 * T.GB else T.fmt_bytes(b)


def drive_name(label):
    return "Drive " + label if len(label) == 2 and label[1] == ":" else label


def title_of(node):
    if node.name == space.HIDDEN:
        return "Other space in use"
    return {"": "Smaller items", "$recycle.bin": "Recycle Bin", ".trash": "Trash"}.get(node.name.lower(), node.name)


def real(node):
    """False for the two kinds of blocks that stand for something without a place of its own."""
    return node.name not in ("", space.HIDDEN)


def files(n):
    return f"{n:,} file" + ("" if n == 1 else "s")


def squarify(sizes, rect):
    """A rectangle for every size, largest first, as square as possible."""
    out, total = [], sum(sizes)
    x, y, w, h = rect.left(), rect.top(), rect.width(), rect.height()
    if total <= 0 or w <= 0 or h <= 0:
        return [QRectF() for _ in sizes]
    areas = [s * w * h / total for s in sizes]
    at = 0
    while at < len(areas):
        side, line, best, end = min(w, h), 0.0, float("inf"), at
        if side <= 1e-6:
            out += [QRectF() for _ in areas[at:]]
            break
        while end < len(areas):                         # add blocks to this row as long as the shapes get better
            new = line + areas[end]
            worst = max(side * side * areas[at] / (new * new), new * new / (side * side * max(areas[end], 1e-9)))
            if end > at and worst > best:
                break
            line, best, end = new, worst, end + 1
        thick, along = line / side, 0.0
        for a in areas[at:end]:
            part = a / thick if thick else 0
            out.append(QRectF(x, y + along, thick, part) if w >= h else QRectF(x + along, y, part, thick))
            along += part
        if w >= h:
            x, w = x + thick, w - thick
        else:
            y, h = y + thick, h - thick
        at = end
    return out


class BlockMap(QWidget):
    """Folders inside folders, as blocks. Before the scan: the drive, and how far the scan is."""

    enter = Signal(object)              # a tuple of nodes, from the drive down to the folder
    picked = Signal(object)
    menu = Signal(object, QPoint)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.trail, self.cells, self.hover, self.chosen, self.picture = (), [], None, None, None
        self.drive, self.progress, self.message, self._robot = None, None, "", T.ROBOT
        self.setMouseTracking(True)
        self.setMinimumSize(420, 260)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Map of the used space. The list beside it has the same items.")

    def show_folder(self, trail):
        self.trail, self.chosen = trail, None
        self.relayout()

    def idle(self, drive, progress=None, message=""):
        self.trail, self.cells, self.picture, self.hover, self.chosen = (), [], None, None, None
        self.drive, self.progress, self.message = drive, progress, message
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    def relayout(self):
        self.cells, self.picture, self.hover = [], None, None
        if self.trail:
            self._place(self.trail, QRectF(self.rect()).adjusted(1, 1, -1, -1), 0)
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.relayout()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.picture = None                             # several megabytes, quickly painted again

    def _place(self, trail, rect, depth):
        node = first = trail[-1]
        while depth and len(node.kids) == 1 and node.kids[0].folder and node.kids[0].kids:     # a folder in a folder and nothing else
            trail = (*trail, node.kids[0])
            node = trail[-1]
        framed = bool(node.kids) and (depth == 0 or (depth < 7 and rect.width() > 92 and rect.height() > 62))
        if depth:
            self.cells.append((rect, trail, framed, first))
        if not framed:
            return
        inner = rect if not depth else rect.adjusted(4, 23, -4, -4)
        scale = inner.width() * inner.height() / max(1, node.size)
        kids = [k for k in node.kids if k.name and k.size * scale >= 130]
        rest = node.size - sum(k.size for k in kids)
        if rest * scale >= 130 or not kids:
            kids.append(space.Node("", rest, max(0, node.count - sum(k.count for k in kids)), node.kind))
            kids.sort(key=lambda k: -k.size)
        for kid, r in zip(kids, squarify([k.size for k in kids], inner)):
            r = r.adjusted(1, 1, -1, -1)
            if r.width() > 2 and r.height() > 2:
                self._place((*trail, kid), r, depth + 1)

    # -- drawing --
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(AA)
        if not self.trail:
            return self._welcome(p)
        dpr = self.devicePixelRatioF()
        if self.picture is None or self.picture.devicePixelRatio() != dpr or self._robot != T.ROBOT:
            self._robot = T.ROBOT
            self.picture = QPixmap(self.size() * dpr)
            self.picture.setDevicePixelRatio(dpr)
            self.picture.fill(Qt.GlobalColor.transparent)
            q = QPainter(self.picture)
            q.setRenderHint(AA)
            for cell in self.cells:
                self._block(q, *cell)
            q.end()
        p.drawPixmap(0, 0, self.picture)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for trail, color, w in ((self.hover, QColor(255, 255, 255, 170), 1.5), (self.chosen, QColor("#A5EBFF"), 2.4)):
            rect = next((c[0] for c in self.cells if c[1] is trail), None) if trail else None
            if rect:
                p.setPen(QPen(color, w))
                T.block(p, rect, 6)

    @staticmethod
    def _block(p, rect, trail, framed, first):
        node, color = trail[-1], COLORS[trail[-1].kind]
        w, h, name = rect.width(), rect.height(), title_of(first)
        if framed:
            p.setPen(QPen(T.alpha(color, 150), 1))
            p.setBrush(T.alpha(T.mix(color, T.BG_BOTTOM, 0.72), 235))
            T.block(p, rect, 7)
            number = size(node.size)
            nw = T.width(T.num(12, 500), number)
            both = w > nw + 80
            T.text(p, QRectF(rect.left() + 9, rect.top() + 2, w - 18 - (nw + 8 if both else 0), 20), name, T.ui(12, 600))
            if both:
                T.text(p, QRectF(rect.left(), rect.top() + 2, w - 9, 20), number, T.num(12, 500), T.INK2, AL.AlignRight | AL.AlignVCenter,
                       elide=False)
            return
        base = T.mix(color, T.BG_BOTTOM, 0.30 if real(node) else 0.62)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.vgrad(rect, (0, T.mix(base, QColor("white"), 0.16)), (0.5, base), (1, T.mix(base, QColor("black"), 0.28))))
        T.block(p, rect, min(6, w / 4, h / 4))
        if w > 24 and h > 16:                           # the light on the glass
            shine = QRectF(rect.left() + 3, rect.top() + 2, w - 6, min(h * 0.4, 26))
            p.setBrush(T.vgrad(shine, (0, QColor(255, 255, 255, 46)), (1, QColor(255, 255, 255, 0))))
            T.block(p, shine, 4)
        if w > 46 and h > 19:
            two = h > 40
            top = rect.top() + (5 if two else (h - 18) / 2)
            T.text(p, QRectF(rect.left() + 8, top, w - 13, 18), name, T.ui(12, 600))
            if two:
                T.text(p, QRectF(rect.left() + 8, top + 17, w - 13, 18), size(node.size), T.num(12, 400), QColor("#DCE8FB"))

    def _welcome(self, p):
        d, w, h = self.drive, self.width(), self.height()
        if not d:
            T.text(p, QRectF(self.rect()), self.message or "Looking for drives…", T.ui(14), T.INK2, AL.AlignCenter)
            return
        bw = min(520.0, w - 60.0)
        x, y, used = (w - bw) / 2, h / 2 - 118, d.used / max(1, d.total)
        pictures.ssd(p, QRectF(w / 2 - 90, y - 8, 180, 66))
        T.text(p, QRectF(x, y + 70, bw, 28), drive_name(d.label), T.title(22, 600), T.INK, AL.AlignCenter)
        T.text(p, QRectF(x, y + 98, bw, 20), f"{size(d.used)} of {size(d.total)} in use, {size(d.free)} free", T.ui(14), T.INK2, AL.AlignCenter)
        tube = QRectF(x, y + 134, bw, 20)
        T.tube_shell(p, tube)
        if self.progress is None:
            frac, color, text = used, T.level_color(used * 100), self.message or "Scan this drive to see what takes up the space."
            under = "" if self.message else "A scan only reads names and sizes. Nothing is changed, moved or deleted."
        else:
            done, count = self.progress
            frac, color = min(1.0, done / max(1, d.used)), T.CALM
            text, under = f"Scanning: {size(done)} of {size(d.used)}", files(count) + " so far. You can keep using the other screens."
        if frac > 0:
            fill = QRectF(tube.left(), tube.top(), max(tube.height(), tube.width() * frac), tube.height())
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.liquid(fill, color))
            T.block(p, fill, tube.height() / 2)
        T.tube_gloss(p, tube)
        T.text(p, QRectF(0, y + 168, w, 22), text, T.ui(14, 600), T.INK, AL.AlignCenter)
        T.text(p, QRectF(0, y + 190, w, 20), under, T.ui(13), T.INK2, AL.AlignCenter)

    # -- the mouse --
    def _at(self, pos):
        return next((c[1] for c in reversed(self.cells) if c[0].contains(QPointF(pos))), None)

    def mouseMoveEvent(self, e):
        hit = self._at(e.position())
        if hit is not self.hover:
            self.hover = hit
            self.setCursor(Qt.CursorShape.PointingHandCursor if hit and real(hit[-1]) else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, _):
        self.hover = None
        self.update()

    def mousePressEvent(self, e):
        hit = self._at(e.position())
        if not hit:
            return
        if e.button() == Qt.MouseButton.RightButton:
            self.menu.emit(hit, e.globalPosition().toPoint())
        elif e.button() == Qt.MouseButton.LeftButton:
            if hit[-1].folder and hit[-1].kids:
                self.enter.emit(hit)
            else:
                self.chosen = hit
                self.picked.emit(hit)
                self.update()

    def event(self, e):
        if e.type() == QEvent.Type.ToolTip:
            hit = self._at(e.pos())
            if hit:
                node = hit[-1]
                more = "\nClick to look inside" if node.folder and node.kids else ""
                count = f", {files(node.count)}" if node.count > 1 else ""
                QToolTip.showText(e.globalPos(), f"{title_of(node)}\n{size(node.size)}{count}{more}", self)
            else:
                QToolTip.hideText()
            return True
        return super().event(e)


class Crumbs(QWidget):
    """Where the map is: the drive, then folder by folder. Every part is a way back."""

    enter = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.trail, self.label, self._spots = (), "", []
        self.setFixedHeight(28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set(self, trail, label):
        self.trail, self.label = trail, label
        self.setAccessibleName("Folder: " + ", ".join(title_of(n) if i else label for i, n in enumerate(trail)))
        self.update()

    def paintEvent(self, _):
        p, font = QPainter(self), T.ui(13, 600)
        names = [(n, self.label if not n else title_of(node)) for n, node in enumerate(self.trail)]
        while len(names) > 2 and sum(min(180, T.width(font, s)) + 26 for _, s in names) > self.width():
            del names[1]                                # the drive and the last folders are the useful ones
        x, self._spots = 0.0, []
        for n, name in names:
            w, last = min(180.0, T.width(font, name) + 2), n == len(self.trail) - 1
            T.text(p, QRectF(x, 0, w, 28), name, font, T.INK if last else T.CALM)
            self._spots.append((x, x + w, n))
            x += w
            if not last:
                T.text(p, QRectF(x + 4, 0, 16, 28), T.Icon.RIGHT, T.icon_font(10), T.INK3, AL.AlignCenter, elide=False)
                x += 24

    def mousePressEvent(self, e):
        for a, b, n in self._spots:
            if a <= e.position().x() <= b and n < len(self.trail) - 1:
                self.enter.emit(self.trail[:n + 1])


class SizeList(QWidget):
    """The same items as rows: the folder on the map, or the largest files of the drive."""

    ROW = 44
    chosen = Signal(int)
    opened = Signal(int)
    menu = Signal(int, QPoint)
    back = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows, self.at, self._hover = [], -1, -1    # (name, detail, size, colour, can be opened)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Items by size")

    def feed(self, rows):
        self.rows, self.at, self._hover = rows, -1, -1
        self.setFixedHeight(max(1, len(rows)) * self.ROW)
        self.update()

    def select(self, n):
        self.at = n
        if 0 <= n < len(self.rows):
            self.setAccessibleDescription(f"{self.rows[n][0]}, {size(self.rows[n][2])}")
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(AA)
        w, most = self.width() - 6, max((r[2] for r in self.rows), default=1) or 1
        for n in range(max(0, e.rect().top() // self.ROW), min(len(self.rows), e.rect().bottom() // self.ROW + 1)):
            name, detail, amount, color, inside = self.rows[n]
            y = n * self.ROW
            if n in (self.at, self._hover):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(T.alpha(T.WIN, 90) if n == self.at else QColor(255, 255, 255, 18))
                T.block(p, QRectF(0, y + 1, w, self.ROW - 3), 9)
            number = size(amount)
            nw = T.width(T.num(13, 500), number) + 4
            T.text(p, QRectF(10, y + 5, w - 28 - nw, 18), name, T.ui(13, 600 if inside else 400))
            T.text(p, QRectF(10, y + 5, w - 18, 18), number, T.num(13, 500), T.INK, AL.AlignRight | AL.AlignVCenter, elide=False)
            T.bar(p, QRectF(10, y + 29, 64, 5), amount / most, color)
            T.text(p, QRectF(82, y + 23, w - 92, 16), detail, T.ui(11), T.INK2)

    def _row(self, e):
        n = int(e.position().y() // self.ROW)
        return n if n < len(self.rows) else -1

    def mouseMoveEvent(self, e):
        if self._row(e) != self._hover:
            self._hover = self._row(e)
            self.setCursor(Qt.CursorShape.PointingHandCursor if self._hover >= 0 else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, _):
        self._hover = -1
        self.update()

    def mousePressEvent(self, e):
        n = self._row(e)
        if n < 0:
            return
        if e.button() == Qt.MouseButton.RightButton:
            self.menu.emit(n, e.globalPosition().toPoint())
        elif self.rows[n][4]:
            self.opened.emit(n)
        else:
            self.select(n)
            self.chosen.emit(n)

    def keyPressEvent(self, e):
        step = {Qt.Key.Key_Down: 1, Qt.Key.Key_Up: -1}.get(e.key())
        if step and self.rows:
            self.select(min(len(self.rows) - 1, max(0, self.at + step)))
            self.chosen.emit(self.at)
        elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and 0 <= self.at < len(self.rows) and self.rows[self.at][4]:
            self.opened.emit(self.at)
        elif e.key() == Qt.Key.Key_Backspace:
            self.back.emit()
        else:
            super().keyPressEvent(e)


class Systems(QWidget):
    """The files that hold a whole system: Linux, Docker, virtual machines. With what is in use inside, if they say."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = []

    def feed(self, rows):
        self.rows = rows
        self.setFixedHeight(sum(40 if r[2] else 24 for r in rows) or 1)
        self.setAccessibleName(". ".join(f"{name} {size(amount)} {detail}" for name, amount, detail, _ in rows))
        self.update()

    def paintEvent(self, _):
        p, y, w = QPainter(self), 0, self.width()
        for name, amount, detail, color in self.rows:
            paint_orb(p, QPointF(8, y + 10), 5, color)
            number = size(amount)
            nw = T.width(T.num(13, 500), number) + 8
            T.text(p, QRectF(22, y, w - 22 - nw, 20), name, T.ui(13, 600))
            T.text(p, QRectF(0, y, w, 20), number, T.num(13, 500), T.INK, AL.AlignRight | AL.AlignVCenter, elide=False)
            if detail:
                T.text(p, QRectF(22, y + 18, w - 22, 16), detail, T.ui(11), T.INK2)
            y += 40 if detail else 24


class Legend(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.kinds = []
        self.setFixedHeight(20)

    def feed(self, kinds):
        self.kinds = kinds
        self.update()

    def paintEvent(self, _):
        p, x = QPainter(self), 0.0
        p.setRenderHint(AA)
        for k in self.kinds:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(COLORS[k])
            T.block(p, QRectF(x, 5, 10, 10), 3)
            w = T.width(T.ui(12), WORDS[k]) + 2
            T.text(p, QRectF(x + 16, 0, w, 20), WORDS[k], T.ui(12), T.INK2, elide=False)
            x += w + 34
