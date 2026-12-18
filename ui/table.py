"""The live process table: one tree model, one delegate that paints every cell, one view.

The model keeps rows stable while numbers change every two seconds: vanished rows are removed, new ones are
added, and only then is the order changed. Selection and open groups follow the process, not the position.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import (QAbstractItemModel, QFileInfo, QItemSelectionModel, QModelIndex, QPointF, QRectF, QSize, Qt, QTimer,
                            Signal)
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QFileIconProvider, QHeaderView, QStyle, QStyledItemDelegate, QTreeView)

from monitor import native
from monitor.host import MAC
from monitor.windows import arguments
from . import theme as T
from .widgets import AA, AL, paint_orb


@dataclass
class Column:
    title: str
    width: int
    text: Callable                  # item -> str, also what screen readers get
    sort: Callable                  # item -> comparable
    paint: str = "text"             # name | cpu | mem | num | text | state
    left: bool = False
    ascending: bool = False         # first click on the header sorts this way
    tip: str = ""
    drop: int = 0                   # on a narrow window the highest number is hidden first; 0 always stays


class ItemModel(QAbstractItemModel):
    def __init__(self, columns, parent=None):
        super().__init__(parent)
        self.columns = columns
        self.items = {}             # key -> Item, parents and children
        self.rows = []              # visible top-level keys in order
        self.kids = {}              # top key -> ordered child keys
        self.pos = {}               # top key -> row
        self._ids, self._keys, self._next = {}, {}, 1
        self.sort_col, self.sort_desc = 0, True
        self.max_mem = self.max_cpu = 1.0

    # -- Qt plumbing: a child index stores its parent's id, a top index stores 0 --
    def _id(self, key):
        if key not in self._ids:
            self._ids[key], self._keys[self._next] = self._next, key
            self._next += 1
        return self._ids[key]

    def index(self, row, col, parent=QModelIndex()):
        if col < 0 or col >= len(self.columns) or row < 0:
            return QModelIndex()
        if not parent.isValid():
            return self.createIndex(row, col, 0) if row < len(self.rows) else QModelIndex()
        if parent.internalId() or parent.row() >= len(self.rows):
            return QModelIndex()
        key = self.rows[parent.row()]
        return self.createIndex(row, col, self._id(key)) if row < len(self.kids.get(key, ())) else QModelIndex()

    def parent(self, index):
        if not index.isValid() or not index.internalId():
            return QModelIndex()
        row = self.pos.get(self._keys.get(index.internalId()))
        return QModelIndex() if row is None else self.createIndex(row, 0, 0)

    def rowCount(self, parent=QModelIndex()):
        if not parent.isValid():
            return len(self.rows)
        if parent.column() or parent.internalId() or parent.row() >= len(self.rows):
            return 0
        return len(self.kids.get(self.rows[parent.row()], ()))

    def columnCount(self, parent=QModelIndex()):
        return len(self.columns)

    def key_at(self, index):
        if not index.isValid():
            return None
        if not index.internalId():
            return self.rows[index.row()] if index.row() < len(self.rows) else None
        kids = self.kids.get(self._keys.get(index.internalId()), ())
        return kids[index.row()] if index.row() < len(kids) else None

    def item_at(self, index):
        return self.items.get(self.key_at(index))

    def index_of(self, key, col=0):
        if key in self.pos:
            return self.createIndex(self.pos[key], col, 0)
        for top, kids in self.kids.items():
            if key in kids:
                return self.createIndex(kids.index(key), col, self._id(top))
        return QModelIndex()

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return None
        item = self.item_at(index)
        if not item:
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return self.columns[index.column()].text(item)
        if index.column() == 0:
            lines = [item.path or item.sub, item.cmd if item.cmd != item.path else ""]
            lines += [why for _, why in dict.fromkeys(item.flags)][:4]
            return "\n".join(line[:400] for line in lines if line) or item.name
        if self.columns[index.column()].paint == "cpu":
            return f"{item.cpu:.2f}% of the processor"
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation != Qt.Orientation.Horizontal:
            return None
        c = self.columns[section]
        if role == Qt.ItemDataRole.DisplayRole:
            arrow = ("  ↓" if self.sort_desc else "  ↑") if section == self.sort_col else ""
            return c.title + arrow
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int((AL.AlignLeft if c.left or not section else AL.AlignRight) | AL.AlignVCenter)
        if role == Qt.ItemDataRole.ToolTipRole:
            return c.tip or None
        return None

    # -- updates --
    def sort(self, col, order=Qt.SortOrder.DescendingOrder):
        self.sort_col, self.sort_desc = col, order == Qt.SortOrder.DescendingOrder
        self._reorder()
        self.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, len(self.columns) - 1)

    def _sorted(self, keys):
        fn = self.columns[self.sort_col].sort
        return sorted(sorted(keys, key=lambda k: self.items[k].name.lower()), key=lambda k: fn(self.items[k]),
                      reverse=self.sort_desc)

    def update_items(self, items, hold=False):
        """Show exactly these top-level items. hold keeps the current order (someone is pointing at it)."""
        fresh = {i.key: i for i in items}
        for r in range(len(self.rows) - 1, -1, -1):
            key = self.rows[r]
            if key not in fresh:
                self.beginRemoveRows(QModelIndex(), r, r)
                del self.rows[r]
                self.kids.pop(key, None)
                self.items.pop(key, None)
                self._reindex()
                self.endRemoveRows()
        for key in self.rows:
            self._sync_children(key, fresh[key])
        known = set(self.rows)
        new = [i for i in items if i.key not in known]
        for i in items:
            self.items[i.key] = i
        if new:
            n = len(self.rows)
            self.beginInsertRows(QModelIndex(), n, n + len(new) - 1)
            for i in new:
                self.rows.append(i.key)
                self._id(i.key)
                self.items.update((c.key, c) for c in i.children)
                self.kids[i.key] = [c.key for c in i.children]
            self._reindex()
            self.endInsertRows()
        alive = set(self.rows)
        alive.update(k for kids in self.kids.values() for k in kids)
        for key in [k for k in self.items if k not in alive]:
            del self.items[key]
        self.max_mem = max((self.items[k].mem for k in self.rows), default=1)
        self.max_cpu = max((self.items[k].cpu for k in self.rows), default=1)
        if not hold:
            self._reorder()
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, len(self.columns) - 1))

    def _sync_children(self, key, item):
        kids, fresh = self.kids[key], {c.key: c for c in item.children}
        parent = self.createIndex(self.pos[key], 0, 0)
        for r in range(len(kids) - 1, -1, -1):
            if kids[r] not in fresh:
                self.beginRemoveRows(parent, r, r)
                self.items.pop(kids.pop(r), None)
                self.endRemoveRows()
        have = set(kids)
        self.items.update(fresh)
        new = [k for k in fresh if k not in have]
        if new:
            self.beginInsertRows(parent, len(kids), len(kids) + len(new) - 1)
            kids.extend(new)
            self.endInsertRows()

    def _reindex(self):
        self.pos = {k: r for r, k in enumerate(self.rows)}

    def _reorder(self):
        rows = self._sorted(self.rows)
        kids = {k: self._sorted(v) if len(v) > 1 else v for k, v in self.kids.items()}
        if rows == self.rows and kids == self.kids:
            return
        self.layoutAboutToBeChanged.emit()
        old = self.persistentIndexList()
        keys = [self.key_at(i) for i in old]
        self.rows, self.kids = rows, kids
        self._reindex()
        self.changePersistentIndexList(old, [self.index_of(k, i.column()) if k else QModelIndex()
                                             for k, i in zip(keys, old)])
        self.layoutChanged.emit()


class IconCache:
    """Real program icons, loaded one at a time so a full table never blocks."""

    def __init__(self, view):
        self.view, self.map, self.queue = view, {}, []
        self.provider = None
        self.timer = QTimer(view, interval=12, timeout=self._next)

    def get(self, path):
        path = native.icon_file(path)
        if not path:
            return None
        if path not in self.map:
            self.map[path] = None
            self.queue.append(path)
            self.timer.start()
        return self.map[path]

    def _next(self):
        if not self.queue:
            self.timer.stop()
            self.view.viewport().update()
            return
        self.provider = self.provider or QFileIconProvider()
        path = self.queue.pop()
        icon = self.provider.icon(QFileInfo(path))
        self.map[path] = None if icon.isNull() else icon.pixmap(QSize(20, 20), self.view.devicePixelRatioF())
        if len(self.queue) % 10 == 0:
            self.view.viewport().update()


class Delegate(QStyledItemDelegate):
    ROW = 38

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.icons = IconCache(view)
        self.busy = {}              # key -> "Stopping…"
        self.f_name, self.f_sub, self.f_num, self.f_txt = T.ui(13, 500), T.ui(12), T.num(14), T.ui(12)

    def sizeHint(self, option, index):
        return QSize(80, self.ROW)

    def paint(self, p, option, index):
        model = index.model()
        item = model.item_at(index)
        if not item:
            return
        col = model.columns[index.column()]
        r = QRectF(option.rect)
        child = bool(index.internalId())
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = self.view.hover_key == item.key
        p.save()
        p.setRenderHint(AA)
        self._row(p, r, index.column(), selected, hovered, child, T.KIND_COLOR[item.kind])
        dim = item.extra.get("state", "running") != "running"
        ink, ink2 = (T.INK3, T.INK3) if dim else (T.INK, T.INK2)
        cell = r.adjusted(10, 0, -10, 0)
        kind = col.paint
        if kind == "name":
            self._name(p, r, item, child, ink, dim)
        elif kind in ("cpu", "mem"):
            value, top = (item.cpu, max(5, model.max_cpu)) if kind == "cpu" else (item.mem, max(T.GB, model.max_mem))
            shown = value > (0.05 if kind == "cpu" else 0) and not dim
            T.text(p, cell, col.text(item), self.f_num, T.item_color(item, kind, ink) if shown else T.INK3,
                   AL.AlignRight | AL.AlignVCenter)
            if shown and cell.width() > 88:
                T.bar(p, QRectF(cell.left(), cell.center().y() - 3, cell.width() - 68, 6), value / top,
                      T.KIND_COLOR[item.kind])
        elif kind == "state":
            state = item.extra["state"]
            good = state == "running" and not item.flags
            paint_orb(p, QPointF(cell.left() + 4, r.center().y()), 4.2, T.GOOD if good else T.WARN,
                      lit=state not in ("exited", "created", "dead", "stopped", "saved"))
            T.text(p, cell.adjusted(16, 0, 0, 0), col.text(item), self.f_txt, ink2)
        else:
            value = col.text(item)
            font = self.f_num if kind == "num" else self.f_txt
            T.text(p, cell, value, font, T.INK3 if value == "–" else ink2,
                   (AL.AlignLeft if col.left else AL.AlignRight) | AL.AlignVCenter)
        p.restore()

    def _row(self, p, r, col, selected, hovered, child, color):
        last = r.right() >= self.view.viewport().width() - 2
        box = r.adjusted(6 if not col else 0, 1, -6 if last else 0, -1)
        if selected:
            p.fillRect(box, QBrush(T.vgrad(box, (0, QColor(255, 255, 255, 62)), (0.48, QColor(255, 255, 255, 34)),
                                           (0.5, QColor(255, 255, 255, 24)), (1, QColor(255, 255, 255, 34)))))
            p.fillRect(QRectF(box.left(), box.top(), box.width(), 1), QColor(255, 255, 255, 80))
            if not col:
                p.fillRect(QRectF(box.left(), box.top(), 3, box.height()), color)
        elif hovered:
            p.fillRect(box, QColor(255, 255, 255, 20))
        elif child:
            p.fillRect(box, QColor(1, 7, 26, 70))
        if not child and not selected:
            p.fillRect(QRectF(box.left(), r.bottom() - 1, box.width(), 1), QColor(255, 255, 255, 10))

    def _name(self, p, r, item, child, ink, dim):
        x = r.left() + 14
        mid = r.center().y()
        if item.children and not child:
            opened = self.view.isExpanded(self.view.model().index_of(item.key))
            T.text(p, QRectF(x, r.top(), 14, r.height()), T.Icon.DOWN if opened else T.Icon.RIGHT, T.icon_font(10), T.INK2,
                   elide=False)
        x += 20 + (22 if child else 0)
        pm = self.icons.get(item.path) if item.kind == "win" and not child else None
        if pm:
            p.drawPixmap(QPointF(x, mid - 10), pm)
        elif child:
            p.setPen(QPen(QColor(255, 255, 255, 46), 1))
            p.drawLine(QPointF(x + 2, mid), QPointF(x + 12, mid))
        else:
            paint_orb(p, QPointF(x + 10, mid), 5.5, T.KIND_COLOR[item.kind], lit=not dim)
        x += 30
        end = r.right() - 8
        busy = self.busy.get(item.key)
        chips = []
        if busy:
            chips.append((busy, T.ICE))
        elif not dim:
            for kind in dict.fromkeys(k for k, _ in item.flags):
                label = {"duplicate": "port conflict", "leftover": "left over", "growing": "growing", "busy": "constantly busy",
                         "unhealthy": "unhealthy"}[kind]
                n = sum(k == kind for k, _ in item.flags) if item.children else 1
                chips.append((f"{n} {label}" if n > 1 and kind == "leftover" else label,
                              T.INK2 if kind == "leftover" else T.WARN))
            if item.extra.get("role") in ("nifi", "nifi-registry"):
                chips.append(("data service", T.WSL))
        f = T.ui(11, 600)
        for label, color in reversed(chips):
            w = T.width(f, label) + 16
            if end - w < x + 90:
                break
            box = QRectF(end - w, mid - 9, w, 18)
            p.setPen(QPen(T.alpha(color, 130), 1))
            p.setBrush(T.alpha(color, 34))
            T.block(p, box, 9)
            T.text(p, box, label, f, T.INK, AL.AlignCenter, elide=False)
            end -= w + 6
        name, tail = item.name, item.sub if item.kind != "vm" else ""        # it has a column of its own there
        if child:
            label = item.extra.get("label")
            name, tail = (label, item.sub) if label else (item.sub, arguments(item))
        w = min(end - x, T.width(self.f_name, name) + 2)
        T.text(p, QRectF(x, r.top(), w, r.height()), name, self.f_name, ink)
        if tail and end - x - w > 60:
            T.text(p, QRectF(x + w + 8, r.top(), end - x - w - 10, r.height()), tail, self.f_sub, T.INK3)


class ProcessTable(QTreeView):
    picked = Signal(object)         # key or None
    wants_menu = Signal(object, object)
    wants_stop = Signal()

    def __init__(self, columns, parent=None):
        super().__init__(parent)
        self.hover_key, self._moved = None, 0.0
        self._model = ItemModel(columns, self)
        self.setModel(self._model)
        self.painter_delegate = Delegate(self)
        self.setItemDelegate(self.painter_delegate)
        self.setRootIsDecorated(False)
        self.setIndentation(0)
        self.setUniformRowHeights(True)
        self.setExpandsOnDoubleClick(False)
        self.setMouseTracking(True)
        self.setFrameShape(QTreeView.Shape.NoFrame)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.viewport().setAutoFillBackground(False)
        h = self.header()
        h.setStretchLastSection(False)
        h.setSectionsMovable(False)
        h.setMinimumSectionSize(50)
        h.setSectionsClickable(True)
        for i, c in enumerate(columns):
            h.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch if not i else QHeaderView.ResizeMode.Interactive)
            h.resizeSection(i, c.width)
        h.sectionClicked.connect(self._sort_clicked)
        self.selectionModel().currentChanged.connect(lambda cur, _: self.picked.emit(self._model.key_at(cur)))

    def resizeEvent(self, e):
        """Give the name room: hide the least useful columns while the window is narrow."""
        cols = self._model.columns
        free = self.viewport().width() - cols[0].width - sum(c.width for c in cols[1:])
        hide = set()
        for n in sorted((n for n, c in enumerate(cols) if c.drop), key=lambda n: -cols[n].drop):
            if free >= 0:
                break
            hide.add(n)
            free += cols[n].width
        for n in range(len(cols)):
            self.setColumnHidden(n, n in hide)
        super().resizeEvent(e)

    def model_(self):
        return self._model

    def sort_by(self, col, descending):
        self._model.sort(col, Qt.SortOrder.DescendingOrder if descending else Qt.SortOrder.AscendingOrder)

    def _sort_clicked(self, col):
        m = self._model
        self.sort_by(col, not m.sort_desc if col == m.sort_col else not m.columns[col].ascending)

    def show_items(self, items):
        # Rows must not jump away from a pointer that is about to click.
        hold = self.viewport().underMouse() and time.monotonic() - self._moved < 2.5
        self._model.update_items(items, hold)

    def current_key(self):
        return self._model.key_at(self.currentIndex())

    def select_key(self, key):
        idx = self._model.index_of(key)
        if not idx.isValid():
            return False
        if idx.parent().isValid():
            self.expand(idx.parent())
        self.selectionModel().setCurrentIndex(idx, QItemSelectionModel.SelectionFlag.ClearAndSelect
                                              | QItemSelectionModel.SelectionFlag.Rows)
        self.scrollTo(idx, QAbstractItemView.ScrollHint.PositionAtCenter)
        return True

    def _toggle(self, idx):
        idx = idx.siblingAtColumn(0)
        if self._model.rowCount(idx):
            self.setExpanded(idx, not self.isExpanded(idx))

    def mousePressEvent(self, e):
        idx = self.indexAt(e.position().toPoint())
        super().mousePressEvent(e)
        if idx.isValid() and e.button() == Qt.MouseButton.LeftButton and not idx.column() and e.position().x() < 36:
            self._toggle(idx)

    def mouseDoubleClickEvent(self, e):
        idx = self.indexAt(e.position().toPoint())
        if idx.isValid() and e.position().x() >= 36:
            self._toggle(idx)

    def mouseMoveEvent(self, e):
        self._moved = time.monotonic()
        key = self._model.key_at(self.indexAt(e.position().toPoint()))
        if key != self.hover_key:
            self.hover_key = key
            self.viewport().update()
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        self.hover_key = None
        self.viewport().update()
        super().leaveEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Delete or MAC and e.key() == Qt.Key.Key_Backspace:      # the key called delete on a Mac
            self.wants_stop.emit()
        elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._toggle(self.currentIndex())
        else:
            super().keyPressEvent(e)

    def _menu(self, pos):
        key = self._model.key_at(self.indexAt(pos))
        if key:
            self.wants_menu.emit(key, self.viewport().mapToGlobal(pos))

    def drawBranches(self, painter, rect, index):
        pass
