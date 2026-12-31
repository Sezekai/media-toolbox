"""Home and the group pages (DESIGN.md, "Home"): every tool under its group's heading, in the group's colour.
Click a tile (or Tab to it and press Enter) to open the tool."""
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPixmap
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

import icons
import theme
import tool_groups
from widgets import Page, label

TILE_H = 84


def _first_sentences(text, limit=150):
    """The subtitle, cut at a sentence end (the tile then shows at most two lines of it)."""
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    cut = text.rfind(". ", 0, limit)
    return text[:cut + 1] if cut > 40 else text[:limit].rsplit(" ", 1)[0] + "…"


class Clamp(QLabel):
    """Text that wraps to at most two lines and ends with "…" when there's more (the full text is the tooltip)."""

    def __init__(self, text, lines=2):
        super().__init__()
        self.full, self.lines = text, lines
        self.setProperty("role", "muted")
        self.setStyleSheet(f"font-size: {theme.text_px('caption')}px;")
        self.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.setToolTip(text)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        fm, width = QFontMetrics(self.font()), max(40, self.width())
        words, out, line = self.full.split(), [], ""
        while words and len(out) < self.lines - 1:
            trial = (line + " " + words[0]).strip()
            if fm.horizontalAdvance(trial) <= width:
                line = trial
                words.pop(0)
            else:
                out.append(line or words.pop(0))
                line = ""
        rest = " ".join(([line] if line else []) + words)
        out.append(fm.elidedText(rest, Qt.ElideRight, width))
        self.setText("\n".join(x for x in out if x))


class Chip(QLabel):
    """The tool's icon, dark on a rounded square of the group's colour."""

    def __init__(self, icon_name, colour, size=32):
        super().__init__()
        self.icon_name, self.colour, self.size_ = icon_name, colour, size
        self.setFixedSize(size, size)
        self.redraw()

    def redraw(self):
        dpr = self.devicePixelRatioF() or 1.0
        pm = QPixmap(int(self.size_ * dpr), int(self.size_ * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.colour))
        p.drawRoundedRect(QRectF(0, 0, self.size_, self.size_), 10, 10)
        icon = round(self.size_ * 0.56)
        off = (self.size_ - icon) / 2
        p.drawPixmap(int(off), int(off), icons.pixmap(self.icon_name, "#111111", icon))
        p.end()
        self.setPixmap(pm)


class ToolTile(QFrame):
    """One tool: its chip, name and what it does. The whole tile is the button."""
    open_requested = Signal(str)

    def __init__(self, key, name, icon_name, text, colour, group_id):
        super().__init__()
        self.key = key
        self.setObjectName("hometile")
        self.setProperty("group", group_id)
        self.setAttribute(Qt.WA_Hover, True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(name)
        self.setAccessibleDescription(text)
        self.setToolTip(f"Open {name}")
        self.setFixedHeight(TILE_H)
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 12, 14, 10)
        h.setSpacing(12)
        self.chip = Chip(icon_name, colour)
        h.addWidget(self.chip, 0, Qt.AlignTop)
        v = QVBoxLayout()
        v.setSpacing(2)
        v.addWidget(label(name, "heading"))
        v.addWidget(Clamp(text), 1)
        h.addLayout(v, 1)
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.open_requested.emit(self.key)
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.open_requested.emit(self.key)
            return
        super().keyPressEvent(event)


def _tiles(app, keys, colour, group_id):
    names = {k: (n, i, cls) for k, n, _s, i, cls in getattr(app, "tool_list", [])}
    out = []
    for k in keys:
        if k not in names:
            continue
        n, i, cls = names[k]
        tile = ToolTile(k, n, i, _first_sentences(getattr(cls, "subtitle", "")), colour, group_id)
        tile.open_requested.connect(app.show_page)
        out.append(tile)
    return out


def _grid(tiles, cols):
    host = QWidget()
    g = QGridLayout(host)
    g.setContentsMargins(0, 0, 0, 0)
    g.setHorizontalSpacing(10)
    g.setVerticalSpacing(10)
    for i, t in enumerate(tiles):
        g.addWidget(t, i // cols, i % cols)
    for c in range(cols):
        g.setColumnStretch(c, 1)
    return host


def _section(app, group, cols):
    """A group's heading (its dot, its name in Doto in its colour, how many tools) over its tiles."""
    gid, _name, heading, colour, keys = group
    box = QWidget()
    v = QVBoxLayout(box)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(8)
    row = QHBoxLayout()
    row.setSpacing(10)
    dot = QLabel()
    dot.setFixedSize(10, 10)
    dot.setStyleSheet(f"background: {colour}; border-radius: 5px;")
    row.addWidget(dot, 0, Qt.AlignVCenter)
    title = label(heading, "hhead")
    title.setStyleSheet(f"color: {theme.ink(colour)};")
    row.addWidget(title)
    row.addWidget(label(str(len(keys)), "label"), 0, Qt.AlignBottom)
    row.addStretch(1)
    v.addLayout(row)
    tiles = _tiles(app, keys, colour, gid)
    v.addWidget(_grid(tiles, cols))
    return box, tiles


def _scroller(inner):
    scroll = QScrollArea()
    scroll.setObjectName("homescroll")
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    scroll.setWidget(inner)
    return scroll


class HomePage(Page):
    title = "Toolbox"
    subtitle = ""
    key = "home"
    icon = "home"

    def build(self):
        host = QWidget()
        host.setObjectName("page")
        v = QVBoxLayout(host)
        v.setContentsMargins(0, 4, 6, 0)
        v.setSpacing(20)
        self.cards = []
        by_id = tool_groups.BY_ID
        for gid in ("videos", "pictures"):
            box, tiles = _section(self.app, by_id[gid], 3)
            v.addWidget(box)
            self.cards += tiles
        # folders and downloads share a row, lined up with the three columns above
        row = QHBoxLayout()
        row.setSpacing(10)
        for gid, cols, stretch in (("folders", 2, 2), ("downloads", 1, 1)):
            box, tiles = _section(self.app, by_id[gid], cols)
            row.addWidget(box, stretch)
            self.cards += tiles
        v.addLayout(row)
        v.addStretch(1)
        self.body.addWidget(_scroller(host), 1)

    def shown(self):
        for c in self.cards:
            c.chip.redraw()


class GroupPage(Page):
    """A group's own page (clicking Videos, Pictures, Folders or Downloads): its tools as tiles."""
    title = ""

    def __init__(self, app, group_id):
        self.group = tool_groups.BY_ID[group_id]
        self.title = self.group[1]
        n = len(self.group[4])
        self.subtitle = f"{n} {'tool' if n == 1 else 'tools'}. Pick one, here or in the row above."
        super().__init__(app)

    def build(self):
        gid, _name, _head, colour, keys = self.group
        host = QWidget()
        host.setObjectName("page")
        v = QVBoxLayout(host)
        v.setContentsMargins(0, 4, 6, 0)
        v.setSpacing(0)
        self.cards = _tiles(self.app, keys, colour, gid)
        v.addWidget(_grid(self.cards, 3))
        v.addStretch(1)
        self.body.addWidget(_scroller(host), 1)

    def shown(self):
        for c in self.cards:
            c.chip.redraw()
