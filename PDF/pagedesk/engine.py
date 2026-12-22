"""PDF logic. No user-interface code belongs in this file.

A Document is an ordered list of PageRef records pointing into source files
that are held in memory. Editing changes only that list, so undo is a stack of
old lists and the original files are never touched until something is written.
"""
from __future__ import annotations

import io
import itertools
import os
import tempfile
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterable, Sequence

import pikepdf

_ids = itertools.count(1)


class PdfLoadError(Exception):
    """The file could not be read as a PDF."""


class PasswordNeeded(Exception):
    """The file is encrypted and the password was missing or wrong."""


@dataclass(frozen=True)
class Source:
    id: int
    path: Path
    data: bytes  # always unencrypted
    page_count: int
    was_encrypted: bool

    @property
    def name(self) -> str:
        return self.path.name


@dataclass(frozen=True)
class PageRef:
    uid: int  # stable identity, survives moves and rotation
    source_id: int
    index: int  # 0-based page number in the source
    rotation: int = 0  # degrees clockwise added by the user


def load_source(path: str | os.PathLike, password: str = "") -> Source:
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError as e:
        raise PdfLoadError(f"Could not read the file: {e.strerror or e}") from e
    try:
        with pikepdf.open(io.BytesIO(data), password=password) as pdf:
            encrypted = pdf.is_encrypted
            count = len(pdf.pages)
            if encrypted:
                # Decrypt once here so nothing downstream deals with passwords.
                out = io.BytesIO()
                pdf.save(out, encryption=False)
                data = out.getvalue()
    except pikepdf.PasswordError as e:
        raise PasswordNeeded(path.name) from e
    except Exception as e:  # damaged files raise many different types
        raise PdfLoadError("This file is damaged or is not a PDF.") from e
    if count == 0:
        raise PdfLoadError("This PDF has no pages.")
    return Source(next(_ids), path, data, count, encrypted)


class Document:
    def __init__(self) -> None:
        self.sources: dict[int, Source] = {}
        self.pages: tuple[PageRef, ...] = ()
        self._undo: list[tuple[PageRef, ...]] = []
        self._redo: list[tuple[PageRef, ...]] = []
        self._saved: tuple[PageRef, ...] = ()

    # --- state ---
    @property
    def dirty(self) -> bool:
        return self.pages != self._saved

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def mark_saved(self) -> None:
        self._saved = self.pages

    def _change(self, pages: Iterable[PageRef]) -> None:
        pages = tuple(pages)
        if pages != self.pages:
            self._undo.append(self.pages)
            self._redo.clear()
            self.pages = pages

    def undo(self) -> None:
        if self._undo:
            self._redo.append(self.pages)
            self.pages = self._undo.pop()

    def redo(self) -> None:
        if self._redo:
            self._undo.append(self.pages)
            self.pages = self._redo.pop()

    # --- edits ---
    def add_sources(self, sources: Sequence[Source], at: int | None = None) -> list[int]:
        """Insert all pages of the sources as one undoable step; returns page uids."""
        was_empty = not self.pages and not self._undo
        new = []
        for s in sources:
            self.sources[s.id] = s
            new += [PageRef(next(_ids), s.id, i) for i in range(s.page_count)]
        at = len(self.pages) if at is None else at
        self._change(self.pages[:at] + tuple(new) + self.pages[at:])
        if was_empty and len(sources) == 1:
            # Just viewing one file: nothing to save, nothing to undo.
            self._undo.clear()
            self.mark_saved()
        return [p.uid for p in new]

    def move(self, rows: Iterable[int], before: int) -> None:
        """Move rows so they sit, in order, before the page now at `before`."""
        picked = set(rows)
        moving = [p for i, p in enumerate(self.pages) if i in picked]
        head = [p for i, p in enumerate(self.pages[:before]) if i not in picked]
        tail = [p for i, p in enumerate(self.pages) if i >= before and i not in picked]
        self._change(head + moving + tail)

    def delete(self, rows: Iterable[int]) -> None:
        gone = set(rows)
        self._change(p for i, p in enumerate(self.pages) if i not in gone)

    def rotate(self, rows: Iterable[int], degrees: int) -> None:
        turn = set(rows)
        self._change(
            replace(p, rotation=(p.rotation + degrees) % 360) if i in turn else p
            for i, p in enumerate(self.pages)
        )


# --- output ---------------------------------------------------------------

def write_pdf(pages: Sequence[PageRef], sources: dict[int, Source], dest: str | os.PathLike) -> None:
    """Write pages to dest. dest is replaced only once the new file is complete."""
    if not pages:
        raise ValueError("There are no pages to save.")
    dest = Path(dest)
    order = list(dict.fromkeys(p.source_id for p in pages))
    used = Counter((p.source_id, p.index) for p in pages)

    # If some source is used completely, build on top of it so its document
    # properties survive too. Never do so when pages were removed, because
    # leftovers could still contain the removed content.
    base_id = next(
        (s for s in order if all(used[(s, i)] == 1 for i in range(sources[s].page_count))), None
    )
    opened: dict[int, pikepdf.Pdf] = {}
    out = None
    tmp = None
    try:
        for s in order:
            opened[s] = pikepdf.open(io.BytesIO(sources[s].data))
        version = max((opened[s].pdf_version for s in order),
                      key=lambda v: tuple(int(n) for n in v.split(".")))
        out = pikepdf.new() if base_id is None else opened[base_id]
        # Where each (source, page) currently sits in `out`.
        layout = [] if base_id is None else [
            (base_id, i) for i in range(sources[base_id].page_count)]
        for s in order:
            if s != base_id:
                indices = [p.index for p in pages if p.source_id == s]
                # Also carries form fields, bookmarks, links and layers.
                out.add_pages_from(opened[s], indices)
                layout += [(s, i) for i in indices]
        wanted = [(p.source_id, p.index) for p in pages]
        if len(order) > 1 or wanted != layout:
            if "/PageLabels" in out.Root:
                del out.Root.PageLabels  # numbering no longer matches
        if wanted != layout:
            placed = dict(zip(layout, list(out.pages)))
            del out.pages[:]
            for key in wanted:
                out.pages.append(placed[key])
        for page, ref in zip(out.pages, pages):
            if ref.rotation:
                page.rotate(ref.rotation, relative=True)

        fd, tmp = tempfile.mkstemp(prefix=".pagedesk-", suffix=".tmp", dir=dest.parent)
        with os.fdopen(fd, "wb") as f:
            out.save(f, min_version=version, encryption=False)
        os.replace(tmp, dest)
        tmp = None
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)
        if out is not None:
            out.close()
        for pdf in opened.values():
            pdf.close()


def parse_ranges(text: str, total: int) -> list[list[int]]:
    """'1-3, 5, 8-' -> one list of 0-based page positions per comma part."""
    groups = []
    for part in text.replace("–", "-").split(","):
        part = part.strip()
        if not part:
            continue
        first, dash, last = (s.strip() for s in part.partition("-"))
        if not (first.isdecimal() and (last.isdecimal() or (dash and not last) or not dash)):
            raise ValueError(f'"{part}" is not a page or range. Use for example 1-3, 5, 8-')
        a = int(first)
        b = (int(last) if last else total) if dash else a
        if a < 1 or max(a, b) > total:
            raise ValueError(f'"{part}" is outside pages 1 to {total}.')
        if b < a:
            raise ValueError(f'"{part}" runs backwards. Write {b}-{a}.')
        groups.append(list(range(a - 1, b)))
    if not groups:
        raise ValueError("Enter at least one page or range.")
    return groups


def chunk(total: int, size: int) -> list[list[int]]:
    if size < 1:
        raise ValueError("Pages per file must be at least 1.")
    return [list(range(i, min(i + size, total))) for i in range(0, total, size)]


def free_path(path: Path) -> Path:
    """path, or 'name (2).pdf' and so on if it is taken."""
    candidate = path
    for n in itertools.count(2):
        if not candidate.exists():
            return candidate
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
    raise AssertionError


def split_pdf(pages: Sequence[PageRef], sources: dict[int, Source], groups: Sequence[Sequence[int]],
              folder: str | os.PathLike, base_name: str) -> list[Path]:
    """Write one file per group. Existing files are never overwritten."""
    written = []
    for g in groups:
        label = f"page {g[0] + 1}" if len(g) == 1 else f"pages {g[0] + 1}-{g[-1] + 1}"
        dest = free_path(Path(folder) / f"{base_name} - {label}.pdf")
        write_pdf([pages[i] for i in g], sources, dest)
        written.append(dest)
    return written
