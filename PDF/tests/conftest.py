import os
import sys
from pathlib import Path

# "minimal" shows no window and, unlike "offscreen", simulates drag and drop.
os.environ.setdefault("QT_QPA_PLATFORM", "minimal")
sys.path.insert(0, str(Path(__file__).parent.parent))

import pikepdf
import pytest


def make_pdf(path, widths, **save):
    """Each page is identified by its width, and draws a filled block."""
    pdf = pikepdf.new()
    for w in widths:
        pdf.add_blank_page(page_size=(w, 400))
        pdf.pages[-1].Contents = pdf.make_stream(b"0.2 0.4 0.8 rg 20 300 60 60 re f")
    pdf.save(path, **save)
    pdf.close()
    return path


def widths(path):
    with pikepdf.open(path) as pdf:
        return [int(p.mediabox[2]) for p in pdf.pages]


@pytest.fixture
def two(tmp_path):
    return (make_pdf(tmp_path / "ä file one.pdf", [101, 102, 103, 104]),
            make_pdf(tmp_path / "b.pdf", [201, 202]))
