"""Home: every tool on one screen, grouped, with what it does. Click a card (or Tab to it and press Enter) to open it."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

import icons
import theme
from widgets import Page, label

# Which tools go under which heading, in the rail's order within each.
GROUPS = [
    ("Videos", ["silent", "gif", "cover", "stills", "dup", "compare"]),
    ("Pictures", ["imgcmp", "imgdup", "colours", "borders", "eraser", "webp"]),
    ("Folders", ["zip", "copy"]),
    ("Downloads", ["gdl"]),
]
CARD_MIN_W = 300


def _first_sentences(text, limit=150):
    """The subtitle, cut at a sentence end so a card shows two or three lines."""
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    cut = text.rfind(". ", 0, limit)
    return text[:cut + 1] if cut > 40 else text[:limit].rsplit(" ", 1)[0] + "…"


class ToolCard(QFrame):
    """One tool: its icon, name and what it does. The whole card is the button."""
    open_requested = Signal(str)

    def __init__(self, key, name, icon_name, text):
        super().__init__()
        self.key = key
        self.icon_name = icon_name
        self.setObjectName("homecard")
        self.setAttribute(Qt.WA_Hover, True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(name)
        self.setAccessibleDescription(text)
        self.setToolTip(f"Open {name}")
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 12, 14, 12)
        h.setSpacing(12)
        self.badge = QLabel()
        self.badge.setObjectName("homebadge")
        self.badge.setFixedSize(36, 36)
        self.badge.setAlignment(Qt.AlignCenter)
        h.addWidget(self.badge, 0, Qt.AlignTop)
        v = QVBoxLayout()
        v.setSpacing(3)
        v.addWidget(label(name, "heading"))
        desc = label(text, "muted", wrap=True)
        desc.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        v.addWidget(desc, 1)
        h.addLayout(v, 1)
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.refresh_icon()

    def refresh_icon(self):
        self.badge.setPixmap(icons.pixmap(self.icon_name, theme.ACCENT, 20))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.open_requested.emit(self.key)
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.open_requested.emit(self.key)
            return
        super().keyPressEvent(event)


class CardGrid(QWidget):
    """Cards in equal columns: as many as fit, never sideways scrolling."""

    def __init__(self, cards):
        super().__init__()
        self.cards = cards
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(theme.GAP)
        self.grid.setVerticalSpacing(theme.GAP)
        self.cols = 0
        self._arrange(3)

    def _arrange(self, cols):
        if cols == self.cols:
            return
        self.cols = cols
        for c in self.cards + getattr(self, "fillers", []):
            self.grid.removeWidget(c)
        for f in getattr(self, "fillers", []):
            f.deleteLater()
        self.fillers = []
        for i, c in enumerate(self.cards):
            self.grid.addWidget(c, i // cols, i % cols)
        if len(self.cards) < cols:  # empty places keep a short row's cards the same width as the rest
            for i in range(len(self.cards), cols):
                f = QWidget()
                self.fillers.append(f)
                self.grid.addWidget(f, 0, i)
        for col in range(6):
            self.grid.setColumnStretch(col, 1 if col < cols else 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange(max(1, min(4, (self.width() + theme.GAP) // (CARD_MIN_W + theme.GAP))))


class HomePage(Page):
    title = "Home"
    subtitle = "Every tool in one place. Click one to open it."
    key = "home"
    icon = "home"

    def build(self):
        names = {k: (n, i, cls) for k, n, _s, i, cls in getattr(self.app, "tool_list", [])}
        self.cards = []
        host = QWidget()
        host.setObjectName("page")
        v = QVBoxLayout(host)
        v.setContentsMargins(0, 0, 6, 0)
        v.setSpacing(theme.GAP)
        listed = set()
        groups = [(title, [k for k in keys if k in names]) for title, keys in GROUPS]
        others = [k for k in names if k != "home" and not any(k in keys for _t, keys in GROUPS)]
        if others:
            groups.append(("More", others))
        for gi, (title, keys) in enumerate(groups):
            if not keys:
                continue
            if gi:
                v.addSpacing(6)
            v.addWidget(label(title, "heading"))
            cards = []
            for key in keys:
                name, icon_name, cls = names[key]
                card = ToolCard(key, name, icon_name, _first_sentences(getattr(cls, "subtitle", "")))
                card.open_requested.connect(self.app.show_page)
                cards.append(card)
                listed.add(key)
            self.cards += cards
            v.addWidget(CardGrid(cards))
        v.addStretch(1)
        scroll = QScrollArea()
        scroll.setObjectName("homescroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(host)
        self.body.addWidget(scroll, 1)

    def shown(self):
        for c in self.cards:
            c.refresh_icon()  # the accent may have changed on the Look screen
