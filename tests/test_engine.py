import pikepdf
import pytest
from conftest import make_pdf, widths

from pagedesk import engine as e


def load(*paths):
    d = e.Document()
    d.add_sources([e.load_source(p) for p in paths])
    return d


def save(d, path):
    e.write_pdf(d.pages, d.sources, path)
    return widths(path)


def test_merge_reorder_delete(two, tmp_path):
    d = load(*two)
    out = tmp_path / "out.pdf"
    assert save(d, out) == [101, 102, 103, 104, 201, 202]
    d.move([4, 1], 0)
    assert save(d, out) == [102, 201, 101, 103, 104, 202]
    d.delete([0, 5])
    assert save(d, out) == [201, 101, 103, 104]
    assert save(d, out) == [201, 101, 103, 104]  # saving twice is stable
    assert not list(tmp_path.glob(".pagedesk-*"))


@pytest.mark.parametrize("rows,before,want", [
    ([0], 4, [2, 3, 4, 1]), ([3], 0, [4, 1, 2, 3]), ([1, 2], 2, [1, 2, 3, 4]),
    ([0, 2], 2, [2, 1, 3, 4]), ([0, 3], 1, [1, 4, 2, 3]),
])
def test_move(two, rows, before, want):
    d = load(two[0])
    d.move(rows, before)
    assert [p.index + 1 for p in d.pages] == want


def test_undo_redo_and_dirty(two):
    d = load(two[0])
    assert not d.dirty and not d.can_undo
    d.delete([0])
    d.rotate([0], 90)
    assert d.dirty
    d.undo(), d.undo()
    assert not d.dirty and len(d.pages) == 4
    d.redo()
    assert len(d.pages) == 3
    d.move([0], 0)  # no change keeps redo available
    assert d.can_redo
    d.delete([0])
    assert not d.can_redo


def test_merge_is_dirty(two):
    assert load(*two).dirty


def test_rotation_adds_to_existing(tmp_path):
    src = make_pdf(tmp_path / "r.pdf", [101, 102])
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        pdf.pages[0].Rotate = 90
        pdf.save(src)
    d = load(src)
    d.rotate([0, 1], 90)
    for pages in (d.pages, d.pages[:1]):  # whole-file and partial output
        out = tmp_path / "o.pdf"
        e.write_pdf(pages, d.sources, out)
        with pikepdf.open(out) as pdf:
            assert [int(p.get("/Rotate", 0)) for p in pdf.pages] == [180, 90][:len(pages)]


def test_save_over_input(two):
    d = load(*two)
    d.move([5], 0)
    assert save(d, two[0]) == [202, 101, 102, 103, 104, 201]


def test_encrypted(tmp_path):
    p = make_pdf(tmp_path / "s.pdf", [101, 102],
                 encryption=pikepdf.Encryption(user="u", owner="o"))
    for bad in ("", "x"):
        with pytest.raises(e.PasswordNeeded):
            e.load_source(p, bad)
    d = e.Document()
    d.add_sources([e.load_source(p, "u")])
    assert save(d, tmp_path / "o.pdf") == [101, 102]


def test_bad_files(tmp_path):
    (tmp_path / "x.pdf").write_bytes(b"hello")
    for name in ("x.pdf", "missing.pdf"):
        with pytest.raises(e.PdfLoadError):
            e.load_source(tmp_path / name)


def rich_pdf(path):
    """3 pages, inherited size, bookmarks, a form field, a link from 1 to 3."""
    make_pdf(path, [150, 150, 150])
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        for i, p in enumerate(pdf.pages):
            p.Contents = pdf.make_stream(b"% SECRET" + str(i + 1).encode())
            del p.obj["/MediaBox"]
        pdf.Root.Pages.MediaBox = [0, 0, 150, 400]
        field = pdf.make_indirect(pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Widget, FT=pikepdf.Name.Tx,
            T="f", Rect=[1, 1, 50, 20], P=pdf.pages[0].obj))
        link = pdf.make_indirect(pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Link, Rect=[1, 30, 50, 60],
            Dest=[pdf.pages[2].obj, pikepdf.Name.Fit]))
        goto = pdf.make_indirect(pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Link, Rect=[1, 70, 50, 90],
            A=pikepdf.Dictionary(S=pikepdf.Name.GoTo, D=[pdf.pages[2].obj, pikepdf.Name.Fit])))
        named = pdf.make_indirect(pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Link, Rect=[1, 100, 50, 120],
            Dest=pikepdf.String("three")))
        pdf.Root.Names = pikepdf.Dictionary(Dests=pikepdf.Dictionary(
            Names=[pikepdf.String("three"), [pdf.pages[2].obj, pikepdf.Name.Fit]]))
        pdf.pages[0].Annots = [field, link, goto, named]
        pdf.Root.AcroForm = pikepdf.Dictionary(Fields=[field])
        with pdf.open_outline() as o:
            o.root.append(pikepdf.OutlineItem("Three", 2))
        pdf.save(path)
    return path


def test_reorder_keeps_bookmarks_and_forms(two, tmp_path):
    d = load(rich_pdf(tmp_path / "rich.pdf"), two[1])
    d.move([2], 0)
    out = tmp_path / "o.pdf"
    assert save(d, out) == [150, 150, 150, 201, 202]
    with pikepdf.open(out) as pdf:
        assert pdf.pages[0].Contents.read_bytes() == b"% SECRET3"
        assert len(pdf.Root.AcroForm.Fields) == 1
        with pdf.open_outline() as o:
            assert o.root[0].destination[0].objgen == pdf.pages[0].obj.objgen


def test_deleted_page_content_is_really_gone(tmp_path):
    d = load(rich_pdf(tmp_path / "rich.pdf"))
    d.delete([2])
    out = tmp_path / "o.pdf"
    assert save(d, out) == [150, 150]
    with pikepdf.open(out) as pdf:
        streams = [o.read_bytes() for o in pdf.objects if isinstance(o, pikepdf.Stream)]
    assert b"% SECRET1" in streams and b"% SECRET3" not in streams


def test_merge_and_split_keep_forms_and_bookmarks(two, tmp_path):
    a, b = rich_pdf(tmp_path / "r1.pdf"), rich_pdf(tmp_path / "r2.pdf")
    d = load(a, b)
    d.move([3], 1)  # interleave the two files
    out = tmp_path / "o.pdf"
    save(d, out)
    with pikepdf.open(out) as pdf:
        assert [p.Contents.read_bytes()[-1:] for p in pdf.pages] == [b"1", b"1", b"2", b"3", b"2", b"3"]
        assert len(pdf.Root.AcroForm.Fields) == 2
        with pdf.open_outline() as o:
            assert len(o.root) == 2
    [part] = e.split_pdf(d.pages, d.sources, [[0]], tmp_path, "part")
    with pikepdf.open(part) as pdf:
        assert len(pdf.Root.AcroForm.Fields) == 1


def test_failed_save_leaves_existing_file(two, tmp_path, monkeypatch):
    d = load(two[0])
    before = two[1].read_bytes()

    def boom(*a):
        raise PermissionError
    monkeypatch.setattr(e.os, "replace", boom)
    with pytest.raises(PermissionError):
        e.write_pdf(d.pages, d.sources, two[1])
    assert two[1].read_bytes() == before
    assert not list(tmp_path.glob(".pagedesk-*"))


def test_ranges():
    assert e.parse_ranges("1-3, 5,8-", 9) == [[0, 1, 2], [4], [7, 8]]
    for bad in ("", " , ", "0", "10", "3-1", "a", "1-2-3", "-3", "1-x"):
        with pytest.raises(ValueError):
            e.parse_ranges(bad, 9)
    assert e.chunk(5, 2) == [[0, 1], [2, 3], [4]]


def test_split_never_overwrites(two, tmp_path):
    d = load(two[0])
    first = e.split_pdf(d.pages, d.sources, e.chunk(4, 3), tmp_path, "x")
    assert [f.name for f in first] == ["x - pages 1-3.pdf", "x - page 4.pdf"]
    assert [widths(f) for f in first] == [[101, 102, 103], [104]]
    second = e.split_pdf(d.pages, d.sources, e.chunk(4, 3), tmp_path, "x")
    assert second[0].name == "x - pages 1-3 (2).pdf"
