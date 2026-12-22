"""Drives the real window without showing it."""
import json

import pikepdf
import pytest
from conftest import make_pdf, widths
from PySide6.QtCore import QMimeData, QPoint, QPointF, QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox

from pagedesk import main_window
from pagedesk.dialogs import PreviewDialog, SplitDialog
from pagedesk.page_view import PAGES_MIME


@pytest.fixture(scope="session")
def app():
    a = QApplication.instance() or QApplication([])
    a.setStyle("Fusion")
    return a


@pytest.fixture
def win(app, tmp_path, monkeypatch):
    ini = str(tmp_path / "settings.ini")  # never touch the user's real settings
    monkeypatch.setattr(main_window, "QSettings", lambda *a: QSettings(ini, QSettings.Format.IniFormat))
    w = main_window.MainWindow()
    w.resize(900, 700)
    w.show()
    yield w
    w.doc.mark_saved()
    w.close()


def until(cond, ms=8000):
    for _ in range(ms // 10):
        if cond():
            return
        QTest.qWait(10)
    raise AssertionError("timed out")


def shown(w):
    """Page widths in the order the grid displays them."""
    out = []
    for r in range(w.model.rowCount()):
        ref = w.model.page(r)
        s = w.doc.sources[ref.source_id]
        out.append(widths(s.path)[ref.index])
    return out


def drop(w, mime, pos, internal, monkeypatch):
    v = w.view
    e = QDropEvent(QPointF(pos), Qt.DropAction.MoveAction | Qt.DropAction.CopyAction, mime,
                   Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    if internal:
        monkeypatch.setattr(type(v), "_accepts", lambda *a: True)
    v.dropEvent(e)
    QTest.qWait(20)


def left_of(w, row):
    r = w.view.visualRect(w.model.index(row))
    return QPoint(r.left() + 8, r.center().y())


def save_to(w, path, monkeypatch):
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(path), ""))
    assert w.save_as()
    return widths(path)


def test_drop_reorder_matches_saved_file(win, two, tmp_path, monkeypatch):
    win.add_files([str(p) for p in two])
    assert win.view._columns() < 6  # wraps, so the second line is exercised
    m = QMimeData()
    m.setData(PAGES_MIME, json.dumps([0, 2]).encode())
    drop(win, m, left_of(win, 5), True, monkeypatch)
    assert shown(win) == [102, 104, 201, 101, 103, 202]
    assert win.rows() == [3, 4]  # moved pages stay selected
    assert save_to(win, tmp_path / "o.pdf", monkeypatch) == shown(win)
    assert not win.doc.dirty


def test_drop_positions(win, two):
    win.add_files([str(p) for p in two])
    for row in range(6):
        assert win.view.drop_position(left_of(win, row)) == row
    assert win.view.drop_position(QPoint(880, 5000)) == 6


def test_drop_file_between_pages(win, two, monkeypatch):
    win.add_files([str(two[0])])
    assert not win.doc.dirty
    m = QMimeData()
    m.setUrls([QUrl.fromLocalFile(str(two[1]))])
    drop(win, m, left_of(win, 1), False, monkeypatch)
    until(lambda: win.model.rowCount() == 6 and not win.busy)
    assert shown(win) == [101, 201, 202, 102, 103, 104]


def test_thumbnails_are_drawn(win, two):
    win.add_files([str(two[0])])
    until(lambda: len(win.model._cache) == 4)
    pix = win.model.thumbnail(win.doc.pages[0])
    c = pix.toImage().pixelColor(int(50 * 420 / 400), int(70 * 420 / 400))
    assert c.blue() > 180 and c.red() < 80  # colour channels are the right way round


def test_edit_keys_and_undo(win, two):
    win.add_files([str(two[0])])
    win.view.select_rows([1, 2])
    win.a_right.trigger()
    assert [p.rotation for p in win.doc.pages] == [0, 90, 90, 0] and win.rows() == [1, 2]
    win.a_later.trigger()
    assert shown(win) == [101, 104, 102, 103]
    win.a_earlier.trigger()
    assert shown(win) == [101, 102, 103, 104]
    win.a_delete.trigger()
    assert shown(win) == [101, 104] and win.rows() == [1]
    win.a_undo.trigger()
    assert shown(win) == [101, 102, 103, 104]
    win.a_all.trigger()
    win.a_delete.trigger()
    assert win.model.rowCount() == 0 and win.a_undo.isEnabled() and not win.a_save.isEnabled()
    win.a_undo.trigger()
    assert win.model.rowCount() == 4


@pytest.mark.parametrize("rows", [[], [0], [3], [0, 1, 3], [0, 2], [0, 1, 2, 3]])
def test_select_rows(win, two, rows):
    win.add_files([str(two[0])])
    win.view.select_rows(rows)
    assert win.rows() == rows


def test_password_prompt_retries(win, tmp_path, monkeypatch):
    p = make_pdf(tmp_path / "s.pdf", [101], encryption=pikepdf.Encryption(user="u", owner="o"))
    answers = [("bad", True), ("u", True)]
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: answers.pop(0))
    win.add_files([str(p)])
    assert win.model.rowCount() == 1 and not answers
    until(lambda: len(win.model._cache) == 1)
    assert not next(iter(win.model._cache.values())).isNull()


def test_bad_file_does_not_block_good_ones(win, two, tmp_path, monkeypatch):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"nope")
    said = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: said.append(a[2]))
    win.add_files([str(bad), str(two[1])])
    assert win.model.rowCount() == 2 and "bad.pdf" in said[0]


def test_save_failure_keeps_changes(win, two, tmp_path, monkeypatch):
    win.add_files([str(p) for p in two])
    said = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: said.append(a[2]))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(tmp_path / "no" / "x.pdf"), ""))
    assert not win.save_as()
    assert said and win.doc.dirty


def test_split_dialog(win, tmp_path):
    d = SplitDialog(5, tmp_path, "x", win)
    assert d.ok.isEnabled() and len(d.groups) == 5
    d.size.setValue(2)
    assert d.groups == [[0, 1], [2, 3], [4]]
    QTest.keyClicks(d.ranges, "1-2, 9")
    assert not d.ok.isEnabled() and "outside" in d.info.text()
    d.ranges.setText("1-2, 5")
    d._check()
    assert d.groups == [[0, 1], [4]]
    d.name.setText("a/b")
    assert not d.ok.isEnabled()


def test_preview(win, two):
    win.add_files([str(two[0])])
    win.view.select_rows([1])
    win.rotate(90)
    d = PreviewDialog(win.model, 0, win)
    until(lambda: not d.pix.isNull())
    assert d.pix.height() > d.pix.width()
    d.go(1)
    until(lambda: not d.pix.isNull())
    assert d.pix.width() > d.pix.height()  # shows the user's rotation


def test_close_all_then_reopen(win, two):
    win.add_files([str(two[0])])
    win.close_all()
    assert win.stack.currentIndex() == 0
    win.add_files([str(two[1])])
    until(lambda: len(win.model._cache) == 2)


def test_close_prompts_when_unsaved(win, two, monkeypatch):
    win.add_files([str(p) for p in two])
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Cancel)
    assert not win.close()


def test_real_mouse_drag(win, two):
    """Press, drag and release: page 1 goes between pages 3 and 4."""
    win.add_files([str(two[0])])
    vp, handle = win.view.viewport(), win.windowHandle()
    start, end = win.view.visualRect(win.model.index(0)).center(), left_of(win, 3)

    def to_window(p):
        return vp.mapTo(win, p)
    seen = []
    # The drag blocks until released, so the rest is scheduled beforehand.
    QTimer.singleShot(200, lambda: QTest.mouseMove(handle, to_window(end - QPoint(20, 0))))
    QTimer.singleShot(300, lambda: QTest.mouseMove(handle, to_window(end)))
    QTimer.singleShot(400, lambda: seen.append(win.view._drop_at))
    QTimer.singleShot(500, lambda: QTest.mouseRelease(
        handle, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, to_window(end)))
    QTest.mousePress(handle, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, to_window(start))
    QTest.mouseMove(handle, to_window(start + QPoint(30, 0)))
    QTest.mouseMove(handle, to_window(start + QPoint(60, 0)))
    until(lambda: shown(win) == [102, 103, 101, 104], 2000)
    assert seen == [3] and win.view._drop_at is None


def test_closed_previews_are_freed(win, two):
    win.add_files([str(two[0])])
    for _ in range(3):
        QTimer.singleShot(100, lambda: win.findChildren(PreviewDialog)[0].reject())
        win.preview(0)
    QTest.qWait(50)
    assert win.findChildren(PreviewDialog) == []


def test_split_from_the_menu(win, two, tmp_path, monkeypatch):
    win.add_files([str(two[0])])
    monkeypatch.setattr(SplitDialog, "exec", lambda self: True)
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    win.a_split.trigger()
    QTest.qWait(50)
    assert [widths(f) for f in sorted(tmp_path.glob("* - page *.pdf"))] == [[101], [102], [103], [104]]


def test_keyboard_keys(win, two):
    """Real key presses: the grid has its own meaning for some of these."""
    win.add_files([str(two[0])])
    win.activateWindow()
    win.view.setFocus()
    QTest.qWait(50)
    ctrl = Qt.KeyboardModifier.ControlModifier

    def press(key, mod=Qt.KeyboardModifier.NoModifier):
        QTest.keyClick(win.windowHandle(), key, mod)
        QTest.qWait(10)
    win.view.select_rows([1])
    press(Qt.Key.Key_Right, ctrl)
    assert shown(win) == [101, 103, 102, 104]
    press(Qt.Key.Key_Home, ctrl)
    assert shown(win) == [102, 101, 103, 104]
    press(Qt.Key.Key_End, ctrl)
    assert shown(win) == [101, 103, 104, 102]
    press(Qt.Key.Key_Delete)
    assert shown(win) == [101, 103, 104]
    press(Qt.Key.Key_Z, ctrl)
    assert shown(win) == [101, 103, 104, 102]
    press(Qt.Key.Key_A, ctrl)
    assert win.rows() == [0, 1, 2, 3]
