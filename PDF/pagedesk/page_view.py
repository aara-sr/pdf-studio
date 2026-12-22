"""The grid of page thumbnails: data model, drawing, and drag and drop."""
from __future__ import annotations

import json
from collections import OrderedDict

from PySide6.QtCore import (QAbstractListModel, QItemSelection, QItemSelectionModel, QMimeData,
                            QModelIndex, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal)
from PySide6.QtGui import QColor, QDrag, QPainter, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QAbstractItemView, QListView, QStyle, QStyledItemDelegate

from .engine import Document, PageRef
from .renderer import Renderer

PAGES_MIME = "application/x-pagedesk-pages"
THUMB = 420  # longest side, pixels
CACHE = 400  # thumbnails kept in memory
FILE_COLORS = ["#2f6fde", "#d9822b", "#2e9e6b", "#b14fc5", "#d64550", "#1b9aaa", "#8a7a1f", "#6b6f7a"]


class PageModel(QAbstractListModel):
    def __init__(self, doc: Document, renderer: Renderer, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.renderer = renderer
        self._cache: OrderedDict[tuple[int, int], QPixmap] = OrderedDict()
        self._pending: set[tuple[int, int]] = set()
        renderer.ready.connect(self._on_ready)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.doc.pages)

    def page(self, row: int) -> PageRef:
        return self.doc.pages[row]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.doc.pages):
            return None
        ref = self.page(index.row())
        source = self.doc.sources[ref.source_id]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            return f"Page {index.row() + 1}, from {source.name}"
        if role == Qt.ItemDataRole.ToolTipRole:
            return f"{source.name}\nOriginal page {ref.index + 1} of {source.page_count}"
        return None

    def flags(self, index):
        f = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        return f | Qt.ItemFlag.ItemIsDragEnabled if index.isValid() else Qt.ItemFlag.NoItemFlags

    def thumbnail(self, ref: PageRef) -> QPixmap | None:
        """The picture if ready (null if the page cannot be drawn), else None and it is queued."""
        key = (ref.source_id, ref.index)
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        if key not in self._pending:
            self._pending.add(key)
            self.renderer.request(self.doc.sources[ref.source_id], ref.index, THUMB)
        return None

    def _on_ready(self, sid, index, size, image):
        if size != THUMB or (sid, index) not in self._pending:
            return
        self._pending.discard((sid, index))
        self._cache[(sid, index)] = QPixmap.fromImage(image)
        while len(self._cache) > CACHE:
            self._cache.popitem(last=False)
        for row, p in enumerate(self.doc.pages):
            if p.source_id == sid and p.index == index:
                i = self.index(row)
                self.dataChanged.emit(i, i)

    def refresh(self) -> None:
        self.beginResetModel()
        self.endResetModel()

    def set_document(self, doc: Document) -> None:
        self.beginResetModel()
        self.doc = doc
        self._cache.clear()
        self._pending.clear()
        self.renderer.forget_all()
        self.endResetModel()


class PageDelegate(QStyledItemDelegate):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.cell = QSize(190, 250)

    def sizeHint(self, option, index):
        return self.cell

    def paint(self, p: QPainter, option, index):
        model: PageModel = index.model()
        ref = model.page(index.row())
        source = model.doc.sources[ref.source_id]
        pal = option.palette
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        focus = bool(option.state & QStyle.StateFlag.State_HasFocus)
        accent = pal.highlight().color()
        r = option.rect.adjusted(5, 5, -5, -5)

        p.save()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        if selected or hover:
            fill = QColor(accent)
            fill.setAlpha(55 if selected else 22)
            p.setBrush(fill)
            p.setPen(QPen(accent, 2) if selected else Qt.PenStyle.NoPen)
            p.drawRoundedRect(r, 8, 8)
        elif focus:
            p.setPen(QPen(accent, 1, Qt.PenStyle.DotLine))
            p.drawRoundedRect(r, 8, 8)

        area = QRectF(r.adjusted(10, 10, -10, -48))
        pix = model.thumbnail(ref)
        if pix is not None and not pix.isNull():
            if ref.rotation:
                pix = pix.transformed(QTransform().rotate(ref.rotation))
            size = pix.size().scaled(area.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio)
            box = QRectF(area.center().x() - size.width() / 2, area.center().y() - size.height() / 2,
                         size.width(), size.height())
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 40))
            p.drawRoundedRect(box.translated(1.5, 2.5), 2, 2)
            p.drawPixmap(box, pix, QRectF(pix.rect()))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(0, 0, 0, 60), 1))
            p.drawRect(box)
        else:
            p.setPen(pal.placeholderText().color())
            p.drawText(area, Qt.AlignmentFlag.AlignCenter, "…" if pix is None else "No preview")

        p.setPen(pal.text().color())
        font = option.font
        font.setBold(True)
        p.setFont(font)
        text = QRect(r.left() + 8, r.bottom() - 42, r.width() - 16, 20)
        p.drawText(text, Qt.AlignmentFlag.AlignCenter, str(index.row() + 1))

        # Coloured dot + file name tells pages from different files apart.
        font.setBold(False)
        p.setFont(font)
        fm = p.fontMetrics()
        name = fm.elidedText(source.name, Qt.TextElideMode.ElideMiddle, text.width() - 16)
        x = text.center().x() - (fm.horizontalAdvance(name) + 14) / 2
        y = text.bottom() + 1
        order = list(model.doc.sources).index(ref.source_id)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(FILE_COLORS[order % len(FILE_COLORS)]))
        p.drawEllipse(QPointF(x + 4, y + 10), 4, 4)
        muted = QColor(pal.text().color())
        muted.setAlpha(170)
        p.setPen(muted)
        p.drawText(QRectF(x + 14, y, text.width(), 20), Qt.AlignmentFlag.AlignVCenter, name)
        p.restore()


class PageView(QListView):
    files_dropped = Signal(list, int)  # paths, position
    pages_moved = Signal(list, int)  # rows, position

    def __init__(self, model: PageModel, parent=None):
        super().__init__(parent)
        self.setModel(model)
        self.delegate = PageDelegate(self)
        self.setItemDelegate(self.delegate)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setSelectionRectVisible(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self._drop_at: int | None = None
        self._scroll_step = 0
        self._scroll_timer = QTimer(self, interval=25)
        self._scroll_timer.timeout.connect(self._auto_scroll)
        self.set_thumb_size(190)

    def set_thumb_size(self, width: int) -> None:
        self.delegate.cell = QSize(width, int((width - 30) * 1.35) + 68)
        self.setGridSize(self.delegate.cell)
        self.verticalScrollBar().setSingleStep(40)

    # --- selection ---
    def selected_rows(self) -> list[int]:
        return sorted(i.row() for i in self.selectionModel().selectedIndexes())

    def select_rows(self, rows) -> None:
        rows = sorted(rows)
        model = self.model()
        sel = QItemSelection()
        start = prev = None
        for r in rows + [None]:  # merge neighbours so big selections stay fast
            if prev is not None and r != prev + 1 if r is not None else prev is not None:
                sel.select(model.index(start), model.index(prev))
                start = r
            elif start is None:
                start = r
            prev = r
        sm = self.selectionModel()
        if rows:
            sm.setCurrentIndex(model.index(rows[0]), QItemSelectionModel.SelectionFlag.NoUpdate)
        sm.select(sel, QItemSelectionModel.SelectionFlag.ClearAndSelect)

    def refresh(self, select_uids=()) -> None:
        """Redraw after the document changed, keeping scroll position and selection."""
        bar = self.verticalScrollBar()
        pos = bar.value()
        self.model().refresh()
        self.doItemsLayout()
        bar.setValue(pos)
        uids = set(select_uids)
        self.select_rows(i for i, p in enumerate(self.model().doc.pages) if p.uid in uids)

    # --- drag and drop ---
    def startDrag(self, actions):
        rows = self.selected_rows()
        if not rows:
            return
        mime = QMimeData()
        mime.setData(PAGES_MIME, json.dumps(rows).encode())
        drag = QDrag(self)
        drag.setMimeData(mime)
        label = "1 page" if len(rows) == 1 else f"{len(rows)} pages"
        fm = self.fontMetrics()
        pix = QPixmap(fm.horizontalAdvance(label) + 24, fm.height() + 12)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(self.palette().highlight())
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(pix.rect(), 8, 8)
        p.setPen(self.palette().highlightedText().color())
        p.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, label)
        p.end()
        drag.setPixmap(pix)
        drag.setHotSpot(QPoint(-12, -8))
        drag.exec(Qt.DropAction.MoveAction)

    def _columns(self) -> int:
        top = self.visualRect(self.model().index(0)).top()
        n = self.model().rowCount()
        cols = 1
        while cols < n and self.visualRect(self.model().index(cols)).top() == top:
            cols += 1
        return cols

    def drop_position(self, pos: QPoint) -> int:
        """Which gap between pages the point is closest to (0..page count)."""
        n = self.model().rowCount()
        if not n:
            return 0
        first = self.visualRect(self.model().index(0))
        grid = self.gridSize()
        cols = self._columns()
        line = max(0, (pos.y() - first.top()) // grid.height())
        col = min(cols, max(0, round((pos.x() - first.left()) / grid.width())))
        return min(n, line * cols + col)

    def _accepts(self, e) -> bool:
        md = e.mimeData()
        return (md.hasFormat(PAGES_MIME) and e.source() is self) or bool(pdf_paths(md))

    def dragEnterEvent(self, e):
        if self._accepts(e):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if not self._accepts(e):
            e.ignore()
            return
        pos = e.position().toPoint()
        self._drop_at = self.drop_position(pos)
        edge, h = 50, self.viewport().height()
        self._scroll_step = -18 if pos.y() < edge else 18 if pos.y() > h - edge else 0
        if self._scroll_step and not self._scroll_timer.isActive():
            self._scroll_timer.start()
        e.acceptProposedAction()
        self.viewport().update()

    def _auto_scroll(self):
        if self._drop_at is None or not self._scroll_step:
            self._scroll_timer.stop()
            return
        bar = self.verticalScrollBar()
        bar.setValue(bar.value() + self._scroll_step)

    def _end_drag(self):
        self._drop_at = None
        self._scroll_timer.stop()
        self.viewport().update()

    def dragLeaveEvent(self, e):
        self._end_drag()

    def dropEvent(self, e):
        if not self._accepts(e):
            e.ignore()
            return
        at = self.drop_position(e.position().toPoint())
        md = e.mimeData()
        self._end_drag()
        e.acceptProposedAction()
        # Handled after the drag has fully finished, since it may open dialogs.
        if md.hasFormat(PAGES_MIME):
            rows = json.loads(bytes(md.data(PAGES_MIME)))
            QTimer.singleShot(0, lambda: self.pages_moved.emit(rows, at))
        else:
            paths = pdf_paths(md)
            QTimer.singleShot(0, lambda: self.files_dropped.emit(paths, at))

    def paintEvent(self, e):
        super().paintEvent(e)
        n = self.model().rowCount()
        if self._drop_at is None or not n:
            return
        at = self._drop_at
        # Draw at the left of the next page, or the right of the last one.
        rect = self.visualRect(self.model().index(min(at, n - 1)))
        x = rect.left() if at < n else rect.right()
        p = QPainter(self.viewport())
        p.setPen(QPen(self.palette().highlight().color(), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        x = max(3, x)
        p.drawLine(x, rect.top() + 10, x, rect.bottom() - 10)


def pdf_paths(mime: QMimeData) -> list[str]:
    return [u.toLocalFile() for u in mime.urls()
            if u.isLocalFile() and u.toLocalFile().lower().endswith(".pdf")]
