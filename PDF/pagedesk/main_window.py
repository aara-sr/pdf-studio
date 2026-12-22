"""The main window: toolbar, page grid, and every user action."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings, QSize, Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (QFileDialog, QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu,
                               QMessageBox, QPushButton, QSizePolicy, QSlider, QStackedWidget,
                               QToolBar, QVBoxLayout, QWidget)

from . import APP_NAME, engine
from .dialogs import PreviewDialog, SplitDialog, run_busy
from .icons import app_icon, icon
from .page_view import PageModel, PageView, pdf_paths
from .renderer import Renderer


class Welcome(QWidget):
    """Shown when nothing is open."""

    def __init__(self, on_open, on_files):
        super().__init__()
        self.on_files = on_files
        self.setAcceptDrops(True)
        title = QLabel("Drop PDF files here")
        title.setStyleSheet("font-size: 22px; font-weight: 600;")
        text = QLabel("Drag pages to reorder them. Add several files to merge them.\n"
                      "Your original files stay as they are unless you save over them.")
        button = QPushButton("Open PDF files…")
        button.setObjectName("primary")
        button.clicked.connect(on_open)
        box = QVBoxLayout(self)
        box.setSpacing(14)
        box.addStretch()
        for w in (title, text, button):
            if isinstance(w, QLabel):
                w.setAlignment(Qt.AlignmentFlag.AlignCenter)
            box.addWidget(w, alignment=Qt.AlignmentFlag.AlignCenter)
        box.addStretch()

    def dragEnterEvent(self, e):
        if pdf_paths(e.mimeData()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        e.acceptProposedAction()
        self.on_files(pdf_paths(e.mimeData()))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.busy = False
        self.settings = QSettings(APP_NAME, APP_NAME)
        self.doc = engine.Document()
        self.save_path: Path | None = None
        self.renderer = Renderer(self)
        self.renderer.start()
        self.model = PageModel(self.doc, self.renderer, self)
        self.view = PageView(self.model)
        self.view.pages_moved.connect(self.move_pages)
        self.view.files_dropped.connect(self.add_files)
        self.view.doubleClicked.connect(lambda i: self.preview(i.row()))
        self.view.selectionModel().selectionChanged.connect(self.update_state)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._context_menu)
        self.stack = QStackedWidget()
        self.stack.addWidget(Welcome(self.open_files, lambda paths: self.add_files(paths)))
        self.stack.addWidget(self.view)
        self.setCentralWidget(self.stack)

        self._build_actions()
        self._build_status_bar()
        self.setWindowIcon(app_icon())
        self.resize(1180, 780)
        if geometry := self.settings.value("geometry"):
            self.restoreGeometry(geometry)
        self.update_state()

    # --- construction ---
    def _action(self, text, slot, shortcut=None, icon_name=None, tip=None):
        a = QAction(text, self)
        a.triggered.connect(lambda *_: None if self.busy else slot())
        if shortcut:
            keys = shortcut if isinstance(shortcut, list) else [shortcut]
            a.setShortcuts([QKeySequence(k) for k in keys])
            tip = f"{tip or text} ({QKeySequence(keys[0]).toString()})"
        a.setToolTip(tip or text)
        if icon_name:
            a.setIcon(icon(icon_name, self.palette().text().color()))
            a.setProperty("icon_name", icon_name)
        self.addAction(a)
        return a

    def _build_actions(self):
        A = self._action
        self.a_open = A("Add files", self.open_files, "Ctrl+O", "open", "Open PDFs, or add more to merge")
        self.a_save = A("Save as", self.save_as, ["Ctrl+S", "Ctrl+Shift+S"], "save",
                        "Save all pages as one PDF")
        self.a_split = A("Split", self.split, "Ctrl+Shift+E", "split", "Split into separate files")
        self.a_extract = A("Extract", self.extract, "Ctrl+E", "extract", "Save only the selected pages")
        self.a_left = A("Rotate left", lambda: self.rotate(-90), "Ctrl+Shift+R", "left")
        self.a_right = A("Rotate right", lambda: self.rotate(90), "Ctrl+R", "right")
        self.a_delete = A("Delete", self.delete, "Del", "delete", "Remove the selected pages")
        self.a_undo = A("Undo", self.undo, "Ctrl+Z", "undo")
        self.a_redo = A("Redo", self.redo, ["Ctrl+Y", "Ctrl+Shift+Z"], "redo")
        self.a_all = A("Select all", self.view.selectAll, "Ctrl+A")
        self.a_earlier = A("Move earlier", lambda: self.nudge(-1), "Ctrl+Left")
        self.a_later = A("Move later", lambda: self.nudge(1), "Ctrl+Right")
        self.a_first = A("Move to start", lambda: self.move_pages(self.rows(), 0), "Ctrl+Home")
        self.a_last = A("Move to end", lambda: self.move_pages(self.rows(), len(self.doc.pages)), "Ctrl+End")
        self.a_close = A("Close all", self.close_all, "Ctrl+W", "close", tip="Close these files and start again")

        bar = QToolBar("Main")
        bar.setMovable(False)
        bar.setIconSize(QSize(22, 22))
        bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        bar.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        for a in (self.a_open, None, self.a_undo, self.a_redo, None, self.a_left, self.a_right,
                  self.a_delete, None, self.a_extract, self.a_split):
            bar.addSeparator() if a is None else bar.addAction(a)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        bar.addWidget(spacer)
        bar.addAction(self.a_close)
        bar.addAction(self.a_save)
        self.addToolBar(bar)

    def _build_status_bar(self):
        self.status = QLabel()
        self.statusBar().addWidget(self.status, 1)
        self.zoom = QSlider(Qt.Orientation.Horizontal, minimum=130, maximum=380)
        self.zoom.setFixedWidth(150)
        self.zoom.setToolTip("Thumbnail size")
        self.zoom.setAccessibleName("Thumbnail size")
        self.zoom.valueChanged.connect(self.view.set_thumb_size)
        self.zoom.setValue(int(self.settings.value("zoom", 190)))
        self.statusBar().addPermanentWidget(QLabel("Size"))
        self.statusBar().addPermanentWidget(self.zoom)

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == e.Type.PaletteChange:  # Windows switched light/dark
            for a in self.actions():
                if name := a.property("icon_name"):
                    a.setIcon(icon(name, self.palette().text().color()))

    # --- state ---
    def rows(self) -> list[int]:
        return self.view.selected_rows()

    def update_state(self, *_):
        n, picked = len(self.doc.pages), len(self.rows())
        self.stack.setCurrentIndex(1 if n or self.doc.can_undo else 0)
        for a in (self.a_save, self.a_split, self.a_all):
            a.setEnabled(n > 0)
        for a in (self.a_left, self.a_right, self.a_delete, self.a_extract, self.a_earlier,
                  self.a_later, self.a_first, self.a_last):
            a.setEnabled(picked > 0)
        self.a_undo.setEnabled(self.doc.can_undo)
        self.a_redo.setEnabled(self.doc.can_redo)
        self.a_close.setEnabled(bool(self.doc.sources))
        files = len({p.source_id for p in self.doc.pages})
        text = f"{n} page{'s' * (n != 1)}"
        if files > 1:
            text += f" from {files} files"
        if picked:
            text += f"  ·  {picked} selected"
        self.status.setText(text if self.doc.sources else "")
        name = self.save_path.name if self.save_path else (self._first_source().name if self.doc.sources else "")
        self.setWindowTitle(f"{name}{'*' if self.doc.dirty else ''} — {APP_NAME}" if name else APP_NAME)

    def _first_source(self) -> engine.Source:
        sid = self.doc.pages[0].source_id if self.doc.pages else next(iter(self.doc.sources))
        return self.doc.sources[sid]

    def _edit(self, fn, select=None):
        """Apply a change to the document and keep the right pages selected."""
        uids = [self.doc.pages[r].uid for r in self.rows()] if select is None else select
        fn()
        self.view.refresh(uids)
        self.update_state()

    def error(self, title: str, text: str):
        QMessageBox.warning(self, title, text)

    # --- opening ---
    def open_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Open PDF files", self.settings.value("open_dir", ""),
                                                "PDF files (*.pdf)")
        if paths:
            self.settings.setValue("open_dir", str(Path(paths[0]).parent))
            self.add_files(paths)

    def add_files(self, paths, at=None):
        if self.busy:
            return
        loaded, problems = [], []
        for path in paths:
            password, name = "", Path(path).name
            prompt = f"{name} is protected. Enter its password:"
            while True:
                try:
                    loaded.append(run_busy(self, f"Opening {name}…",
                                           lambda: engine.load_source(path, password)))
                except engine.PasswordNeeded:
                    password, ok = QInputDialog.getText(self, "Password needed", prompt,
                                                        QLineEdit.EchoMode.Password)
                    if ok:
                        prompt = f"That password did not work. Enter the password for {name}:"
                        continue
                except engine.PdfLoadError as e:
                    problems.append(f"{name}: {e}")
                break
        if loaded:
            # Leave the new pages unselected: otherwise dragging one drags them all.
            row = len(self.doc.pages) if at is None else at
            self._edit(lambda: self.doc.add_sources(loaded, at), [])
            self.view.scrollTo(self.model.index(row))
            self.view.setFocus()
        if problems:
            self.error("Some files were not opened", "\n".join(problems))

    # --- editing ---
    def move_pages(self, rows, before):
        if not self.busy:
            uids = [self.doc.pages[r].uid for r in rows]
            self._edit(lambda: self.doc.move(rows, before), uids)

    def nudge(self, step):
        rows = self.rows()
        if rows:
            target = rows[0] - 1 if step < 0 else rows[-1] + 2
            self.move_pages(rows, max(0, min(target, len(self.doc.pages))))

    def rotate(self, degrees):
        rows = self.rows()
        self._edit(lambda: self.doc.rotate(rows, degrees))

    def delete(self):
        rows = self.rows()
        if not rows:
            return
        left = [p.uid for i, p in enumerate(self.doc.pages) if i not in set(rows)]
        after = left[min(rows[0], len(left) - 1)] if left else None
        self._edit(lambda: self.doc.delete(rows), [after])
        self.statusBar().showMessage(f"Removed {len(rows)} page(s). Ctrl+Z brings them back.", 5000)

    def undo(self):
        self._edit(self.doc.undo)

    def redo(self):
        self._edit(self.doc.redo)

    def preview(self, row):
        dlg = PreviewDialog(self.model, row, self)
        dlg.exec()
        dlg.deleteLater()  # frees its large page image

    def _context_menu(self, pos):
        index = self.view.indexAt(pos)
        menu = QMenu(self)
        if index.isValid():
            row = index.row()
            sid = self.doc.pages[row].source_id
            menu.addAction("View larger", lambda: self.preview(row))
            menu.addAction("Select all pages from this file", lambda: self.view.select_rows(
                i for i, p in enumerate(self.doc.pages) if p.source_id == sid))
            menu.addSeparator()
            menu.addActions([self.a_left, self.a_right, self.a_delete])
            menu.addSeparator()
            menu.addActions([self.a_first, self.a_earlier, self.a_later, self.a_last])
            menu.addSeparator()
            menu.addAction(self.a_extract)
        else:
            menu.addActions([self.a_open, self.a_all])
        menu.exec(self.view.viewport().mapToGlobal(pos))
        menu.deleteLater()

    # --- saving ---
    def _out_dir(self) -> Path:
        saved = Path(self.settings.value("save_dir", "") or self._first_source().path.parent)
        return saved if saved.is_dir() else self._first_source().path.parent

    def _write(self, text, fn):
        """Run a save; returns its result, or None after telling the user why it failed."""
        try:
            return run_busy(self, text, fn)
        except PermissionError:
            self.error("Could not save", "Windows refused access. The file may be open in another "
                                         "program, or the folder may be read-only.")
        except Exception as e:
            self.error("Could not save", str(e) or type(e).__name__)
        return None

    def _ask_and_save(self, title, name, pages) -> Path | None:
        path, _ = QFileDialog.getSaveFileName(self, title, str(self._out_dir() / name), "PDF files (*.pdf)")
        if not path:
            return None
        dest = Path(path)
        self.settings.setValue("save_dir", str(dest.parent))
        sources = dict(self.doc.sources)
        done = self._write("Saving…", lambda: engine.write_pdf(pages, sources, dest) or dest)
        if done:
            note = ""
            if any(sources[p.source_id].was_encrypted for p in pages):
                note = " The new file has no password."
            self.statusBar().showMessage(f"Saved {dest.name}.{note}", 8000)
        return done

    def save_as(self) -> bool:
        if not self.doc.pages:
            return False
        name = self.save_path.name if self.save_path else (
            "merged.pdf" if len({p.source_id for p in self.doc.pages}) > 1
            else f"{self._first_source().path.stem} - edited.pdf")
        done = self._ask_and_save("Save as one PDF", name, self.doc.pages)
        if done:
            self.save_path = done
            self.doc.mark_saved()
            self.update_state()
        return bool(done)

    def extract(self):
        pages = [self.doc.pages[r] for r in self.rows()]
        if pages:
            self._ask_and_save("Save the selected pages",
                               f"{self._first_source().path.stem} - selected pages.pdf", pages)

    def split(self):
        dlg = SplitDialog(len(self.doc.pages), self._out_dir(), self._first_source().path.stem, self)
        accepted = dlg.exec()
        dlg.deleteLater()
        if not accepted:
            return
        folder, base, groups = Path(dlg.folder.text()), dlg.name.text().strip(), dlg.groups
        self.settings.setValue("save_dir", str(folder))
        pages, sources = self.doc.pages, dict(self.doc.sources)
        files = self._write("Splitting…",
                            lambda: engine.split_pdf(pages, sources, groups, folder, base))
        if files:
            box = QMessageBox(QMessageBox.Icon.Information, "Split finished",
                              f"Created {len(files)} file(s) in\n{folder}", parent=self)
            show = box.addButton("Open folder", QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Ok)
            box.exec()
            box.deleteLater()
            if box.clickedButton() is show:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # --- closing ---
    def _ok_to_discard(self) -> bool:
        if not (self.doc.dirty and self.doc.pages):
            return True
        B = QMessageBox.StandardButton
        answer = QMessageBox.question(self, APP_NAME, "Save your changes first?",
                                      B.Save | B.Discard | B.Cancel, B.Save)
        return self.save_as() if answer == B.Save else answer == B.Discard

    def close_all(self):
        if self._ok_to_discard():
            self.doc = engine.Document()
            self.save_path = None
            self.model.set_document(self.doc)
            self.update_state()

    def closeEvent(self, e):
        if self.busy or not self._ok_to_discard():
            e.ignore()
            return
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("zoom", self.zoom.value())
        self.renderer.stop()
        e.accept()
