"""Draws page previews on one background thread.

PDFium is not thread-safe, so every pdfium call in the app must happen here.
"""
from __future__ import annotations

import threading

import pypdfium2 as pdfium
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

from .engine import Source


def render(doc: pdfium.PdfDocument, index: int, longest_side: int) -> QImage:
    page = doc[index]
    try:
        w, h = page.get_size()
        # The cap keeps a tiny page from producing an absurd zoom factor.
        scale = min(longest_side / max(w, h, 1), 20)
        bmp = page.render(scale=scale)
        try:
            fmt = {"BGR": QImage.Format.Format_BGR888, "BGRX": QImage.Format.Format_RGB32,
                   "BGRA": QImage.Format.Format_ARGB32, "L": QImage.Format.Format_Grayscale8}[bmp.mode]
            # copy() because pdfium's buffer is freed right after this.
            return QImage(bytes(bmp.buffer), bmp.width, bmp.height, bmp.stride, fmt).copy()
        finally:
            bmp.close()
    finally:
        page.close()


class Renderer(QThread):
    ready = Signal(int, int, int, QImage)  # source id, page index, size, image (null = failed)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cond = threading.Condition()
        self._jobs: dict[tuple[int, int, int], Source] = {}
        self._stop = False
        self._forget = False

    def request(self, source: Source, index: int, size: int) -> None:
        with self._cond:
            key = (source.id, index, size)
            self._jobs.pop(key, None)
            self._jobs[key] = source  # newest is drawn first
            self._cond.notify()

    def forget_all(self) -> None:
        """Drop queued work and close every open file."""
        with self._cond:
            self._jobs.clear()
            self._forget = True
            self._cond.notify()

    def stop(self) -> None:
        with self._cond:
            self._stop = True
            self._cond.notify()
        self.wait()

    def run(self) -> None:
        docs: dict[int, pdfium.PdfDocument | None] = {}

        def close_docs():
            for d in docs.values():
                if d is not None:
                    d.close()
            docs.clear()

        while True:
            with self._cond:
                while not (self._jobs or self._stop or self._forget):
                    self._cond.wait()
                stop, forget = self._stop, self._forget
                self._forget = False
                job = self._jobs.popitem() if self._jobs and not stop else None
            if stop or forget:
                close_docs()
            if stop:
                return
            if job is None:
                continue
            (sid, index, size), source = job
            image = QImage()
            try:
                if sid not in docs:
                    docs[sid] = None  # stays None if opening fails
                    doc = pdfium.PdfDocument(source.data)
                    doc.init_forms()
                    docs[sid] = doc
                if docs[sid] is not None:
                    image = render(docs[sid], index, size)
            except Exception:
                pass  # one unreadable page must not stop the others
            self.ready.emit(sid, index, size, image)
