"""Starts the application."""
from __future__ import annotations

import sys
import tempfile
import traceback
from pathlib import Path

from PySide6.QtCore import QElapsedTimer, QStandardPaths, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from . import APP_NAME, engine
from .main_window import MainWindow

STYLE = """
QToolBar { border: none; padding: 6px; spacing: 2px; background: palette(window); }
QToolBar::separator { width: 1px; margin: 8px 6px; background: palette(mid); }
QToolButton { padding: 5px 10px; border-radius: 6px; border: 1px solid transparent; }
QToolButton:hover { background: palette(midlight); }
QToolButton:pressed { background: palette(mid); }
QToolButton:focus { border-color: palette(highlight); }
QListView { border: none; background: palette(base); padding: 6px; }
QPushButton#primary { background: palette(highlight); color: palette(highlighted-text);
    border: none; border-radius: 6px; padding: 10px 22px; font-weight: 600; }
"""


def _report_crash(kind, value, tb):
    text = "".join(traceback.format_exception(kind, value, tb))
    folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
                  or tempfile.gettempdir())
    log = folder / "error.log"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as f:
            f.write(text + "\n")
    except OSError:
        pass
    QMessageBox.critical(None, APP_NAME, f"Something went wrong:\n{value}\n\nDetails are in\n{log}")


def _self_test(app, window, source: str, dest: str) -> int:
    """Used after packaging: open, draw, move a page, save. Exit code 0 = works."""
    window.show()
    window.add_files([source])
    timer = QElapsedTimer()
    timer.start()
    while len(window.model._cache) < min(4, len(window.doc.pages)) and timer.elapsed() < 20000:
        app.processEvents()
    drawn = any(not p.isNull() for p in window.model._cache.values())
    window.move_pages([len(window.doc.pages) - 1], 0)
    engine.write_pdf(window.doc.pages, window.doc.sources, dest)
    window.grab().save(dest + ".png")
    window.renderer.stop()
    return 0 if drawn else 3


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    args = sys.argv[1:]
    if len(args) == 3 and args[0] == "--self-test":
        return _self_test(app, MainWindow(), args[1], args[2])
    sys.excepthook = _report_crash
    window = MainWindow()
    window.show()
    if args:
        QTimer.singleShot(0, lambda: window.add_files(args))
    return app.exec()
