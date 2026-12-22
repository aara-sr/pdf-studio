"""Split dialog, large page preview, and the 'please wait' helper."""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QEventLoop, Qt, QThread
from PySide6.QtGui import QKeySequence, QPixmap, QShortcut, QTransform
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QProgressDialog, QPushButton, QRadioButton, QScrollArea,
                               QSpinBox, QVBoxLayout, QWidget)

from . import engine

PREVIEW = 1600


class _Job(QThread):
    def __init__(self, fn):
        super().__init__()
        self.fn, self.result, self.error = fn, None, None

    def run(self):
        try:
            self.result = self.fn()
        except BaseException as e:
            self.error = e


def run_busy(parent: QWidget, text: str, fn):
    """Run fn off the interface thread and wait, so the window never freezes."""
    dlg = QProgressDialog(text, "", 0, 0, parent)
    dlg.setCancelButton(None)
    dlg.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
    dlg.setWindowModality(Qt.WindowModality.WindowModal)
    dlg.setMinimumDuration(400)
    focus = parent.focusWidget()
    job, loop = _Job(fn), QEventLoop()
    job.finished.connect(loop.quit)
    parent.busy = True
    parent.centralWidget().setEnabled(False)
    try:
        job.start()
        loop.exec()
        job.wait()
    finally:
        parent.busy = False
        parent.centralWidget().setEnabled(True)
        dlg.reset()
        dlg.deleteLater()
        if focus:
            focus.setFocus()
    if job.error:
        raise job.error
    return job.result


class SplitDialog(QDialog):
    def __init__(self, total: int, folder: Path, base_name: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Split into separate files")
        self.setMinimumWidth(480)
        self.total = total
        self.groups: list[list[int]] = []

        self.by_size = QRadioButton("Every")
        self.by_size.setChecked(True)
        self.size = QSpinBox(minimum=1, maximum=max(1, total), value=1)
        self.size.setAccessibleName("Pages per file")
        size_row = QHBoxLayout()
        size_row.addWidget(self.by_size)
        size_row.addWidget(self.size)
        size_row.addWidget(QLabel("page(s) becomes a new file"))
        size_row.addStretch()

        self.by_range = QRadioButton("These ranges, one file each")
        self.ranges = QLineEdit(placeholderText=f"For example: 1-3, 4-{max(4, total)}")
        self.ranges.setAccessibleName("Page ranges")
        self.folder = QLineEdit(str(folder))
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        folder_row = QHBoxLayout()
        folder_row.addWidget(self.folder)
        folder_row.addWidget(browse)
        self.name = QLineEdit(base_name)
        form = QFormLayout()
        form.addRow("Save in", folder_row)
        form.addRow("File name starts with", self.name)

        self.info = QLabel()
        self.info.setWordWrap(True)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.ok = self.buttons.addButton("Split", QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok.setDefault(True)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        box = QVBoxLayout(self)
        box.setSpacing(12)
        box.addWidget(QLabel(f"The document has {total} page(s), in the order shown."))
        box.addLayout(size_row)
        box.addWidget(self.by_range)
        box.addWidget(self.ranges)
        box.addLayout(form)
        box.addWidget(self.info)
        box.addWidget(self.buttons)

        self.by_size.toggled.connect(self._check)
        self.size.valueChanged.connect(lambda: (self.by_size.setChecked(True), self._check()))
        self.ranges.textEdited.connect(lambda: (self.by_range.setChecked(True), self._check()))
        self.folder.textChanged.connect(self._check)
        self.name.textChanged.connect(self._check)
        self._check()

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Choose a folder", self.folder.text())
        if d:
            self.folder.setText(d)

    def _check(self):
        try:
            self.groups = (engine.chunk(self.total, self.size.value()) if self.by_size.isChecked()
                           else engine.parse_ranges(self.ranges.text(), self.total))
            if not self.folder.text().strip() or not Path(self.folder.text()).is_dir():
                raise ValueError("Choose a folder that exists.")
            if not self.name.text().strip() or re.search(r'[<>:"/\\|?*]', self.name.text()):
                raise ValueError('Enter a file name without < > : " / \\ | ? *')
            self.info.setText(f"This will create {len(self.groups)} file(s).")
            self.ok.setEnabled(True)
        except ValueError as e:
            self.info.setText(str(e))
            self.ok.setEnabled(False)


class PreviewDialog(QDialog):
    """Large view of one page, with previous / next."""

    def __init__(self, model, row: int, parent=None):
        super().__init__(parent)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint)
        self.model, self.row = model, row
        self.pix = QPixmap()
        self.label = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.scroll = QScrollArea(widgetResizable=True)
        self.scroll.setWidget(self.label)
        self.prev = QPushButton("◀  Previous")
        self.next = QPushButton("Next  ▶")
        self.fit = QPushButton("Fit to window", checkable=True, checked=True)
        self.prev.clicked.connect(lambda: self.go(-1))
        self.next.clicked.connect(lambda: self.go(1))
        self.fit.toggled.connect(self._show)
        for key, step in ((Qt.Key.Key_Left, -1), (Qt.Key.Key_Right, 1)):
            QShortcut(QKeySequence(key), self, activated=lambda s=step: self.go(s))
        bar = QHBoxLayout()
        bar.addWidget(self.prev)
        bar.addStretch()
        bar.addWidget(self.fit)
        bar.addStretch()
        bar.addWidget(self.next)
        box = QVBoxLayout(self)
        box.addWidget(self.scroll)
        box.addLayout(bar)
        model.renderer.ready.connect(self._on_ready)
        self.resize(820, 900)
        self.go(0)

    def go(self, step: int):
        self.row = min(max(self.row + step, 0), self.model.rowCount() - 1)
        self.ref = self.model.page(self.row)
        source = self.model.doc.sources[self.ref.source_id]
        self.setWindowTitle(f"Page {self.row + 1} of {self.model.rowCount()} — {source.name}")
        self.prev.setEnabled(self.row > 0)
        self.next.setEnabled(self.row < self.model.rowCount() - 1)
        self.pix = QPixmap()
        self.label.setText("Loading…")
        self.model.renderer.request(source, self.ref.index, PREVIEW)

    def _on_ready(self, sid, index, size, image):
        if size != PREVIEW or (sid, index) != (self.ref.source_id, self.ref.index):
            return
        self.pix = QPixmap.fromImage(image).transformed(QTransform().rotate(self.ref.rotation))
        if self.pix.isNull():
            self.label.setText("This page cannot be previewed.")
        self._show()

    def _show(self):
        if self.pix.isNull():
            return
        dpr = self.devicePixelRatioF()
        pix = self.pix
        if self.fit.isChecked():
            pix = pix.scaled(self.scroll.viewport().size() * dpr, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        pix.setDevicePixelRatio(dpr)
        self.label.setPixmap(pix)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._show()
