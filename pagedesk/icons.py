"""Toolbar icons, drawn as simple line art so they follow the theme colour."""
from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_SHAPES = {
    "open": '<path d="M12 5v14M5 12h14"/>',
    "save": '<path d="M12 4v11M7 11l5 5 5-5M5 20h14"/>',
    "split": '<path d="M12 3v3M12 10.500v3M12 18v3M8 8l-4 4 4 4M16 8l4 4-4 4M4 12h5M20 12h-5"/>',
    "extract": '<path d="M13 3H6v18h12v-8M14 10l7-7M16 3h5v5"/>',
    "left": '<path d="M4 4v6h6M4.500 10a8 8 0 1 1-.5 4"/>',
    "right": '<path d="M20 4v6h-6M19.500 10a8 8 0 1 0 .5 4"/>',
    "delete": '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5"/>',
    "close": '<path d="M6 6l12 12M18 6L6 18"/>',
    "undo": '<path d="M8 5L4 9l4 4M4 9h10a5 5 0 0 1 0 10H8"/>',
    "redo": '<path d="M16 5l4 4-4 4M20 9H10a5 5 0 0 0 0 10h6"/>',
}


def icon(name: str, color: QColor) -> QIcon:
    result = QIcon()
    for mode, opacity in ((QIcon.Mode.Normal, 1.0), (QIcon.Mode.Disabled, 0.35)):
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
               f'stroke="{color.name()}" stroke-opacity="{opacity}" stroke-width="1.8" '
               f'stroke-linecap="round" stroke-linejoin="round">{_SHAPES[name]}</svg>')
        pix = QPixmap(72, 72)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        QSvgRenderer(QByteArray(svg.encode())).render(p)
        p.end()
        result.addPixmap(pix, mode)
    return result


def app_icon() -> QIcon:
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
           '<rect width="64" height="64" rx="14" fill="#2f6fde"/>'
           '<rect x="14" y="12" width="26" height="34" rx="3" fill="#a9c6fb"/>'
           '<rect x="24" y="19" width="26" height="34" rx="3" fill="#fff"/>'
           '<path d="M30 29h14M30 36h14M30 43h8" stroke="#2f6fde" stroke-width="3" '
           'stroke-linecap="round"/></svg>')
    pix = QPixmap(256, 256)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    QSvgRenderer(QByteArray(svg.encode())).render(p)
    p.end()
    return QIcon(pix)
