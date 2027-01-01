"""Shared building blocks (DESIGN.md, "Components"): buttons, fields, segmented controls, tags, banners, empty
states, toolbars, panels, tick-aware lists, the page layout, remembered sizes and thread-safe UI calls."""
import os
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPen
from PySide6.QtWidgets import (QButtonGroup, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QLayout,
                               QLineEdit, QPushButton, QSizePolicy, QStackedWidget, QStyle, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem,
                               QTreeWidgetItemIterator, QVBoxLayout, QWidget)

import icons
import settings
import theme


class Bridge(QObject):
    """Background threads hand UI work to the main thread through this, so Qt is only touched there."""
    call = Signal(object)

    def __init__(self):
        super().__init__()
        self.call.connect(lambda fn: fn())


# ----- text -----
def label(text="", role="body", wrap=False):
    w = QLabel(text)
    w.setProperty("role", role)
    w.setWordWrap(wrap)
    return w


def muted(text, wrap=False):
    return label(text, "muted", wrap)


def caption(text, wrap=False):
    return label(text, "caption", wrap)


def tag(text, kind="acc"):
    """A 20 px round status label: kind is acc, ok, warn, danger or plain."""
    w = QLabel(text)
    w.setProperty("tag", kind)
    w.setAlignment(Qt.AlignCenter)
    return w


def set_tag(widget, text, kind):
    widget.setText(text)
    widget.setProperty("tag", kind)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def repolish(widget):
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class ElidedLabel(QLabel):
    """One line of text that shortens with "..." instead of pushing the window wider."""

    def __init__(self, text="", role="muted", mode=Qt.ElideRight):
        super().__init__(text)
        self.setProperty("role", role)
        self._full = text
        self._mode = mode
        self.setToolTip(text)
        self.setMinimumWidth(1)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def setText(self, text):
        self._full = text
        self.setToolTip(text if len(text) > 30 else "")
        self._elide()

    def text_full(self):
        return self._full

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def _elide(self):
        shown = self.fontMetrics().elidedText(self._full, self._mode, max(1, self.contentsRect().width()))
        QLabel.setText(self, shown)


# ----- controls -----
class ClampLabel(QLabel):
    """Text that wraps to at most `lines` lines and ends with "…" when there's more (the full text is the tooltip)."""

    def __init__(self, text="", lines=2, role="muted"):
        super().__init__()
        self.full, self.lines = text, lines
        self.setProperty("role", role)
        self.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setToolTip(text)
        self._fit()

    def setFullText(self, text):
        self.full = text
        self.setToolTip(text)
        self._fit()

    def set_lines(self, lines):
        if lines != self.lines:
            self.lines = lines
            self._fit()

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
        text = "\n".join(x for x in out if x)
        if text != self.text():
            self.setText(text)

    def sizeHint(self):
        fm = QFontMetrics(self.font())
        n = max(1, min(self.lines, self.text().count("\n") + 1))
        return QSize(min(fm.horizontalAdvance(self.full), 600), fm.lineSpacing() * n + 2)

    def minimumSizeHint(self):
        return QSize(40, self.sizeHint().height())


class PageHeader(QWidget):
    """A screen's name (Doto) and what it does, with the screen's toolbar beside them (DESIGN.md, "Header").

    With a toolbar: the name and description share a column on the left, the toolbar takes the rest of the width.
    When the window is too narrow for both, the toolbar goes under them. Without a toolbar, the description sits
    on the same line as the name."""

    def __init__(self, title, subtitle):
        super().__init__()
        from PySide6.QtWidgets import QBoxLayout
        self.toolbar = None
        self.names = QWidget()
        self.names_box = QBoxLayout(QBoxLayout.LeftToRight, self.names)
        self.names_box.setContentsMargins(0, 0, 0, 0)
        self.names_box.setSpacing(14)
        self.title_label = label(title.lower(), "screen")
        self.names_box.addWidget(self.title_label, 0, Qt.AlignBottom)
        self.subtitle_label = ClampLabel(subtitle, 1)
        self.subtitle_label.setVisible(bool(subtitle))
        self.names_box.addWidget(self.subtitle_label, 1, Qt.AlignBottom)
        self.box = QBoxLayout(QBoxLayout.TopToBottom, self)
        self.box.setContentsMargins(0, 0, 0, 2)
        self.box.setSpacing(theme.GAP)
        self.box.addWidget(self.names)
        self.right = QHBoxLayout()   # Page.header_right
        self.right.setSpacing(theme.GAP)
        self.names_box.addLayout(self.right)
        self._side = None

    def dock(self, toolbar):
        """A tool screen: its tab already names it, so the toolbar takes the whole width and the name and what
        the tool does show on its first visit instead (Intro, DESIGN.md "Header")."""
        self.toolbar = toolbar
        self.names.hide()
        self.box.addWidget(toolbar, 1)

    def _title_width(self, px):
        f = QFont(self.title_label.font())
        f.setPixelSize(px)
        return QFontMetrics(f).horizontalAdvance(self.title_label.text()) + 4

    def names_width(self, toolbar_min=0):
        """The name column: about a fifth of the width (240 to 330), wider for a long name when there's room."""
        base = max(240, min(330, int(self.width() * 0.22)))
        spare = self.width() - theme.GAP - toolbar_min
        return max(base, min(self._title_width(theme.screen_px()), 400, spare))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange()

    def _arrange(self):
        if self.toolbar is not None:
            return  # a tool screen: the toolbar alone
        from PySide6.QtWidgets import QBoxLayout
        side = False
        bar = self.toolbar
        bar_min = bar.minimumSizeHint().width() if bar is not None else 0
        width = self.width()
        if bar is not None and bar.isVisibleTo(self) and width >= 240 + theme.GAP + bar_min:
            # beside the name, or under it: whichever leaves the header shorter (the toolbar wraps as needed)
            nw = self.names_width(bar_min)
            fm = QFontMetrics(self.subtitle_label.font())
            title_h = self.title_label.sizeHint().height()
            bar_h = bar.heightForWidth(width - nw - theme.GAP)
            # the description gets two lines, or three when the toolbar is that tall anyway (the rest is "…",
            # with all of it in the tooltip)
            self._lines = max(2, min(3, (bar_h - title_h - 3) // max(1, fm.lineSpacing())))
            lines = min(self._lines, max(1, -(-fm.horizontalAdvance(self.subtitle_label.full) // max(1, nw))))
            names_h = title_h + 3 + fm.lineSpacing() * lines * bool(self.subtitle_label.full)
            side_h = max(names_h, bar_h)
            stacked_h = title_h + theme.GAP + bar.heightForWidth(width)
            side = side_h <= stacked_h + 10
        px = theme.screen_px()
        if side:
            nw = self.names_width(bar_min)
            self.names.setFixedWidth(nw)
            # a name too long for the column gets a smaller size (never below two thirds) instead of being cut
            while px > theme.screen_px() * 2 // 3 and self._title_width(px) > nw:
                px -= 1
        else:
            self.names.setMinimumWidth(0)
            self.names.setMaximumWidth(16777215)
        style = "" if px == theme.screen_px() else f"font-size: {px}px;"
        if self.title_label.styleSheet() != style:
            self.title_label.setStyleSheet(style)
        self.subtitle_label.set_lines(getattr(self, "_lines", 3) if side else 1)
        if side == self._side:
            return
        self._side = side
        self.box.setDirection(QBoxLayout.LeftToRight if side else QBoxLayout.TopToBottom)
        self.box.setAlignment(self.names, Qt.AlignTop if side else Qt.Alignment())
        self.names_box.setDirection(QBoxLayout.TopToBottom if side else QBoxLayout.LeftToRight)
        self.names_box.setSpacing(3 if side else 14)
        self.names_box.setAlignment(self.title_label, Qt.AlignLeft if side else Qt.AlignBottom)
        self.names_box.setAlignment(self.subtitle_label, Qt.AlignLeft | Qt.AlignTop if side else Qt.AlignBottom)


def button(text, kind="secondary", icon=None, tip=""):
    """kind: primary (one per toolbar), secondary, ghost, danger-ghost, danger (only in dialogs)."""
    b = QPushButton(text)
    b.setProperty("kind", kind)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFocusPolicy(Qt.TabFocus)  # the focus ring shows when moving with Tab, not after every click
    if icon is not None:
        b.setIcon(icon)
        b.setIconSize(QSize(theme.ICON, theme.ICON))
    if tip:
        b.setToolTip(tip)
    if kind == "primary":
        theme.set_glow(b)
    return b


def set_kind(b, kind):
    b.setProperty("kind", kind)
    repolish(b)
    theme.set_glow(b) if kind == "primary" else b.setGraphicsEffect(None)


def lead(b, on, icon_name=None):
    """One white button per screen, the next step (DESIGN.md, "Buttons"): make b that button, or an ordinary
    one once another step comes next. Its icon is redrawn in the matching ink."""
    kind = "primary" if on else "secondary"
    if icon_name:
        b.setProperty("icon_name", icon_name)
    if b.property("kind") != kind:
        set_kind(b, kind)
    name = b.property("icon_name")
    if name:
        b.setIcon(icons.icon(name, theme.ON_ACCENT if on else theme.TEXT, 16))


_scaled = []


def scaled(n):
    """A width set for the standard 13 px text, grown in step with a bigger text size (never shrunk)."""
    return max(n, round(n * theme.FONT_SIZE / 13))


def fixed_width(widget, width):
    """setFixedWidth for anything with text in it: the width grows with the text size, now and whenever the
    text size changes, so the text inside is never cut off."""
    import weakref
    widget.setProperty("base_width", width)
    widget.setFixedWidth(scaled(width))
    if not _scaled:
        theme.on_change(_rescale)
    _scaled.append(weakref.ref(widget))
    return widget


def _rescale():
    for ref in list(_scaled):
        w = ref()
        try:
            if w is None:
                raise RuntimeError
            w.setFixedWidth(scaled(int(w.property("base_width"))))
        except RuntimeError:
            _scaled.remove(ref)  # the widget is gone


def line_edit(text="", placeholder="", width=None, mono=False):
    e = QLineEdit(text)
    e.setPlaceholderText(placeholder)
    if width:
        fixed_width(e, width)
    if mono:
        e.setObjectName("mono")
    return e


class Segmented(QFrame):
    """A field-coloured track with buttons; the chosen one is raised. Counts sit faint after the label."""
    changed = Signal(object)

    def __init__(self, options, value=None):
        """options: [(value, label)]."""
        super().__init__()
        self.setObjectName("seg")
        h = QHBoxLayout(self)
        h.setContentsMargins(2, 2, 2, 2)
        h.setSpacing(2)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons = {}
        self.labels = {}
        for key, text in options:
            b = QPushButton(text)
            b.setObjectName("segbtn")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.TabFocus)
            b.clicked.connect(lambda _c=False, k=key: self._pick(k))
            self.group.addButton(b)
            h.addWidget(b)
            self.buttons[key] = b
            self.labels[key] = text
        self._value = None
        self.set_value(value if value is not None else options[0][0], emit=False)

    def _pick(self, key):
        if key != self._value:
            self._value = key
            self.changed.emit(key)

    def value(self):
        return self._value

    def set_value(self, key, emit=False):
        if key in self.buttons:
            self.buttons[key].setChecked(True)
            changed = key != self._value
            self._value = key
            if emit and changed:
                self.changed.emit(key)

    def set_count(self, key, count):
        """"Not done 8": the count shows after the label."""
        if key in self.buttons:
            self.buttons[key].setText(self.labels[key] if count is None else f"{self.labels[key]}  {count}")


def field_label(text):
    w = muted(text)
    fixed_width(w, theme.LABEL_W)
    return w


def divider(height=18):
    """A thin upright line between groups in a toolbar row."""
    line = QFrame()
    line.setObjectName("divider")
    line.setFixedSize(1, height)
    return line


def hline():
    line = QFrame()
    line.setObjectName("divider")
    line.setFixedHeight(1)
    return line


def pick_folder(parent, title, start=""):
    return QFileDialog.getExistingDirectory(parent, title, start or "")


def add_folder(row, text, edit, title, on_change=None, stretch=1):
    """Label, path box and Browse button, added to a toolbar row."""
    if text:
        row.addWidget(field_label(text))
    edit.setMinimumWidth(120)
    row.addWidget(edit, stretch)
    browse = button("Browse")

    def go():
        chosen = pick_folder(edit, title, edit.text().strip())
        if chosen:
            edit.setText(chosen)
            if on_change:
                on_change()

    browse.clicked.connect(go)
    browse.setProperty("glue", True)  # stays with its path box when a toolbar row wraps
    row.addWidget(browse)
    return browse


# ----- panels -----
def panel(name="panel"):
    frame = QFrame()
    frame.setObjectName(name)
    return frame


card = panel


def toolbar():
    """The toolbar panel: row one holds the main input and the main action, row two its settings."""
    frame = panel("toolbar")
    rows = QVBoxLayout(frame)
    rows.setContentsMargins(theme.PAD, theme.PAD - 2, theme.PAD, theme.PAD - 2)
    rows.setSpacing(theme.GAP - 2)
    return frame, rows


def tool_row():
    """A toolbar row: laid out like a QHBoxLayout while it fits, wrapping onto more lines when it doesn't."""
    return FlexRow(spacing=theme.GAP)


class FlexRow(QLayout):
    """A row that works like a QHBoxLayout (stretch factors, addStretch, addSpacing, addLayout) while everything
    fits on one line, and wraps onto further lines when it doesn't, so nothing is squeezed, cut off or needs
    sideways scrolling (DESIGN.md, "Fitting").

    Wrapping keeps a label with the control after it, and a Browse button with its path box (property "glue").
    A divider that would start or end a line is left out."""

    def __init__(self, parent=None, spacing=8, vspacing=None):
        super().__init__(parent)
        self._items = []  # [item, stretch]
        self._spacing = spacing
        self._vspacing = spacing - 2 if vspacing is None else vspacing
        self.setContentsMargins(0, 0, 0, 0)

    # ----- the QBoxLayout calls the pages use -----
    def setSpacing(self, spacing):
        self._spacing = spacing
        self.invalidate()

    def spacing(self):
        return self._spacing

    def addItem(self, item):
        self._items.append([item, 0])
        self.invalidate()

    def addWidget(self, widget, stretch=0, alignment=Qt.Alignment()):
        self.insertWidget(-1, widget, stretch, alignment)

    def insertWidget(self, index, widget, stretch=0, alignment=Qt.Alignment()):
        from PySide6.QtWidgets import QWidgetItem
        self.addChildWidget(widget)
        item = QWidgetItem(widget)
        item.setAlignment(alignment)
        self._insert(index, item, stretch)

    def addLayout(self, layout, stretch=0):
        self.addChildLayout(layout)
        self._insert(-1, layout, stretch)

    def addStretch(self, stretch=0):
        from PySide6.QtWidgets import QSpacerItem
        self._insert(-1, QSpacerItem(0, 0, QSizePolicy.Expanding, QSizePolicy.Minimum), max(1, stretch))

    def insertStretch(self, index, stretch=0):
        from PySide6.QtWidgets import QSpacerItem
        self._insert(index, QSpacerItem(0, 0, QSizePolicy.Expanding, QSizePolicy.Minimum), max(1, stretch))

    def addSpacing(self, size):
        from PySide6.QtWidgets import QSpacerItem
        self._insert(-1, QSpacerItem(size, 0, QSizePolicy.Fixed, QSizePolicy.Minimum), 0)

    def _insert(self, index, item, stretch):
        if index < 0 or index > len(self._items):
            index = len(self._items)
        self._items.insert(index, [item, stretch])
        self.invalidate()

    def setStretchFactor(self, widget, stretch):
        for entry in self._items:
            if entry[0].widget() is widget:
                entry[1] = stretch
                self.invalidate()
                return True
        return False

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index][0] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            item = self._items.pop(index)[0]
            self.invalidate()
            return item
        return None

    def expandingDirections(self):
        return Qt.Horizontal

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do(QRect(0, 0, width, 0), False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do(rect, True)

    def _entries(self):
        out = []
        for item, stretch in self._items:
            w = item.widget()
            if w is not None and w.isHidden():
                continue
            if item.layout() is not None and item.isEmpty():
                continue
            out.append((item, stretch))
        return out

    @staticmethod
    def _spacer(item):
        return item.spacerItem() is not None

    def sizeHint(self):
        m = self.contentsMargins()
        e = self._entries()
        real = [i for i, _s in e if not self._spacer(i)]
        w = sum(i.sizeHint().width() for i, _s in e) + self._spacing * max(0, len(real) - 1)
        h = max([i.sizeHint().height() for i in real] or [0])
        return QSize(w + m.left() + m.right(), h + m.top() + m.bottom())

    def minimumSize(self):
        m = self.contentsMargins()
        e = [i for i, _s in self._entries() if not self._spacer(i)]
        w = max([i.minimumSize().width() for i in e] or [0])
        h = max([i.minimumSize().height() for i in e] or [0])
        return QSize(w + m.left() + m.right(), h + m.top() + m.bottom())

    def _base(self, item, stretch):
        """The width an item takes before spare width is shared out: its own size; a stretching item starts at
        its minimum (it grows from there)."""
        if self._spacer(item):
            return item.sizeHint().width() if stretch == 0 else 0
        if stretch > 0:
            return max(item.minimumSize().width(), min(item.sizeHint().width(), 140))
        return max(item.sizeHint().width(), item.minimumSize().width())

    def _lines(self, entries, avail):
        from PySide6.QtWidgets import QLabel
        lines, line, x = [], [], 0
        for idx, (item, stretch) in enumerate(entries):
            spacer = self._spacer(item)
            if spacer and not line:
                continue  # nothing starts a line with space
            w = self._base(item, stretch)
            gap = self._spacing if (line and not spacer and not self._spacer(line[-1][0])) else 0
            if line and not spacer and x + gap + w > avail:
                # keep a label with what follows it, and a glued item (Browse) with what's before it
                carry = []
                wid = item.widget()
                if wid is not None and wid.property("glue") and len(line) > 1:
                    carry.insert(0, line.pop())
                while len(line) > 1 and line[-1][0].widget() is not None and \
                        isinstance(line[-1][0].widget(), QLabel) and line[-1][1] == 0:
                    carry.insert(0, line.pop())
                while line and self._spacer(line[-1][0]):
                    line.pop()
                lines.append(line)
                line = carry
                x = sum(self._base(i, s) for i, s in line) + self._spacing * max(0, len(line) - 1)
                gap = self._spacing if line else 0
            line.append((item, stretch))
            x += gap + w
        while line and self._spacer(line[-1][0]):
            line.pop()
        if line:
            lines.append(line)
        return lines

    def _do(self, rect, move):
        m = self.contentsMargins()
        r = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        avail = max(1, r.width())
        y = r.y()
        lines = self._lines(self._entries(), avail)
        for n, line in enumerate(lines):
            # dividers at either end of a line are left out
            shown = [(i, s) for k, (i, s) in enumerate(line)
                     if not ((k == 0 or k == len(line) - 1) and i.widget() is not None
                             and i.widget().objectName() == "divider" and len(line) > 1)]
            hidden = [i for i, _s in line if all(i is not j for j, _t in shown)]
            widths = [self._base(i, s) for i, s in shown]
            gaps = sum(self._spacing for k in range(1, len(shown))
                       if not self._spacer(shown[k][0]) and not self._spacer(shown[k - 1][0]))
            spare = avail - sum(widths) - gaps
            if spare > 0:
                growing = [k for k, (i, s) in enumerate(shown) if s > 0]
                while spare > 0 and growing:
                    total = sum(shown[k][1] for k in growing)
                    given, still = 0, []
                    for k in growing:
                        item = shown[k][0]
                        cap = item.maximumSize().width() if not self._spacer(item) else 1 << 24
                        add = spare * shown[k][1] // total
                        new = min(cap, widths[k] + add)
                        given += new - widths[k]
                        widths[k] = new
                        if new < cap:
                            still.append(k)
                    spare -= given
                    if given == 0:
                        break
                    growing = still
            elif spare < 0:
                # one item wider than the line by itself: shrink towards the minimums
                for k, (i, s) in enumerate(shown):
                    if spare >= 0:
                        break
                    can = widths[k] - i.minimumSize().width()
                    take = min(can, -spare)
                    if take > 0:
                        widths[k] -= take
                        spare += take
            heights = [i.heightForWidth(w) if i.hasHeightForWidth() else i.sizeHint().height()
                       for (i, _s), w in zip(shown, widths)]
            line_h = max([h for (i, _s), h in zip(shown, heights) if not self._spacer(i)] or [0])
            if move:
                x = r.x()
                for k, ((item, _s), w, h) in enumerate(zip(shown, widths, heights)):
                    if k and not self._spacer(item) and not self._spacer(shown[k - 1][0]):
                        x += self._spacing
                    h = min(h, line_h) if not self._spacer(item) else 0
                    a = item.alignment()
                    top = y if a & Qt.AlignTop else (y + line_h - h if a & Qt.AlignBottom else y + (line_h - h) // 2)
                    item.setGeometry(QRect(x, top, w, h))
                    x += w
                for item in hidden:
                    item.setGeometry(QRect(r.x(), y, 0, 0))
            y += line_h + (self._vspacing if n < len(lines) - 1 else 0)
        return y - r.y() + m.top() + m.bottom()


def wrap_row():
    """A toolbar row that wraps onto a second line on narrow windows instead of scrolling sideways."""
    host = QWidget()
    flow = FlowLayout(host, spacing=theme.GAP, vspacing=theme.GAP - 2, align_center=True)
    return host, flow


def button_row(left, right=(), spacing=None):
    """A row of buttons under a list or panel: `left` at the left, `right` at the right end. When the panel is
    too narrow for one line the buttons wrap onto the next line, so none is ever cut off."""
    host = QWidget()
    flow = FlowLayout(host, spacing=theme.GAP - 2 if spacing is None else spacing, vspacing=theme.GAP - 2,
                      align_center=True)
    for w in left:
        flow.addWidget(w)
    if right:
        flow.push_right()
        for w in right:
            flow.addWidget(w)
    return host


def results_bar(summary, *widgets):
    """The summary line over a work area: the summary on the left, filters, views and buttons on the right."""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(theme.GAP - 2)
    row.addWidget(summary, 1)
    for w in widgets:
        if w is None:
            row.addSpacing(theme.GAP)
        else:
            row.addWidget(w)
    return row


def results_panel():
    """The panel that holds a work area and fills the rest of the page. Returns (frame, layout)."""
    frame = panel()
    v = QVBoxLayout(frame)
    v.setContentsMargins(theme.PAD, theme.PAD - 2, theme.PAD, theme.PAD)
    v.setSpacing(theme.GAP - 2)
    return frame, v


class Banner(QFrame):
    """One line: an icon, a bold lead, a sentence and one button. For "needs setting up first" states."""

    def __init__(self, lead, sentence, action_text=None, action=None, icon_name="info"):
        super().__init__()
        self.setObjectName("banner")
        h = QHBoxLayout(self)
        h.setContentsMargins(theme.PAD, 6, 6, 6)
        h.setSpacing(theme.GAP)
        self.icon = QLabel()
        self.icon.setPixmap(icons.pixmap(icon_name, theme.ACCENT, 16))
        h.addWidget(self.icon)
        self.lead = label(lead, "heading")
        h.addWidget(self.lead)
        self.text = ElidedLabel(sentence)
        h.addWidget(self.text, 1)
        self.button = None
        if action_text:
            self.button = button(action_text)
            if action:
                self.button.clicked.connect(action)
            h.addWidget(self.button)

    def set(self, lead, sentence, action_text=None):
        self.lead.setText(lead)
        self.text.setText(sentence)
        if self.button is not None and action_text:
            self.button.setText(action_text)


def paint_intro(p, rect, intro, sentence):
    """Intro, painted: for canvases that draw their own empty state (Crop borders, Eraser). intro is
    (icon, title, about, colour) from set_intro."""
    icon_name, title, about, colour = intro
    head = theme.head_font(round(theme.FONT_SIZE * 3))
    body = QFont(p.font())
    body.setPixelSize(theme.FONT_SIZE + 2)
    small = QFont(p.font())
    small.setPixelSize(theme.FONT_SIZE)
    wrap = int(Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap)
    about_w = max(60, min(scaled(460), rect.width() - 40))
    text_w = max(60, min(scaled(420), rect.width() - 40))
    about_h = QFontMetrics(body).boundingRect(QRect(0, 0, about_w, 2000), wrap, about).height() if about else 0
    text_h = QFontMetrics(small).boundingRect(QRect(0, 0, text_w, 2000), wrap, sentence).height() if sentence else 0
    title_h = QFontMetrics(head).height()
    total = 30 + 10 + title_h + 10 + about_h + 14 + text_h
    y = rect.top() + max(0, (rect.height() - total) // 2)
    cx = rect.center().x()
    p.drawPixmap(cx - 15, y, icons.pixmap(icon_name, colour or theme.ACCENT, 30))
    y += 40
    p.setFont(head)
    p.setPen(QColor(theme.TEXT))
    p.drawText(QRect(rect.left(), y, rect.width(), title_h), int(Qt.AlignCenter), title.lower())
    y += title_h + 10
    p.setFont(body)
    p.setPen(QColor(theme.SEC))
    p.drawText(QRect(cx - about_w // 2, y, about_w, about_h), wrap, about)
    y += about_h + 14
    p.setFont(small)
    p.setPen(QColor(theme.FAINT))
    p.drawText(QRect(cx - text_w // 2, y, text_w, text_h), wrap, sentence)


class Intro(QWidget):
    """A tool's first visit (DESIGN.md, "First visit"): its icon in the group's colour, its name in Doto and what
    it does. The tab names the tool from then on, so this shows only while the tool has nothing in it."""

    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 6)
        v.setSpacing(10)
        self.icon = QLabel()
        self.icon.setAlignment(Qt.AlignCenter)
        v.addWidget(self.icon)
        self.title = QLabel()
        self.title.setAlignment(Qt.AlignCenter)
        self.title.setMinimumWidth(10)  # shrinks its font instead of pushing the panel wider (resizeEvent)
        self._title_px = None
        v.addWidget(self.title)
        self.about = label("", "introtext", wrap=True)
        self.about.setAlignment(Qt.AlignCenter)
        v.addWidget(self.about)
        self._icon = self._colour = None
        theme.on_change(self._recolour)

    def set(self, icon_name, title, about, colour):
        self._icon, self._colour = icon_name, colour
        self.title.setText(title.lower())
        self.about.setText(about)
        self.about.setVisible(bool(about))
        self._recolour()

    def _title_font(self, width=None):
        """The name in Doto at three times the text size, smaller when the panel is too narrow for it."""
        px = round(theme.FONT_SIZE * 3)
        width = width if width is not None else self.width()
        if width > 20:
            while px > theme.FONT_SIZE + 4 and \
                    QFontMetrics(theme.head_font(px)).horizontalAdvance(self.title.text()) > width - 8:
                px -= 2
        if px != self._title_px:
            self._title_px = px
            self.title.setStyleSheet(f'font-family: "{theme.HEAD}"; font-size: {px}px; color: {theme.TEXT};')

    def sizeHint(self):
        base = super().sizeHint()
        full = QFontMetrics(theme.head_font(round(theme.FONT_SIZE * 3))).horizontalAdvance(self.title.text()) + 12
        return QSize(max(base.width(), full), base.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._title_font(event.size().width())

    def _recolour(self):
        try:
            if self._icon:
                self.icon.setPixmap(icons.pixmap(self._icon, self._colour or theme.ACCENT, 30))
            self._title_px = None
            self._title_font()
        except RuntimeError:
            pass


class EmptyState(QWidget):
    """A 28 px faint icon, one sentence on what goes here, and the button that fills it. On a tool's first
    visit (nothing added yet) the tool's Intro shows above it instead of the icon, and the button is the
    screen's main one."""

    def __init__(self, icon_name, sentence, action_text=None, action=None):
        super().__init__()
        # a centred column up to 480 px wide: its lines wrap to the column and keep their whole height
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        column = QWidget()
        column.setMaximumWidth(scaled(480))
        row.addWidget(column, 100)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(1)
        v = QVBoxLayout(column)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        self.intro = Intro()
        self.intro.hide()
        v.addWidget(self.intro)
        self._first = self._sentence = sentence
        self._intro_set = False
        self._intro_forced = None
        self.icon = QLabel()
        self.icon.setAlignment(Qt.AlignCenter)
        self._icon_name = icon_name
        self.icon.setPixmap(icons.pixmap(icon_name, theme.FAINT, 28))
        v.addWidget(self.icon)
        self.text = label(sentence, "empty", wrap=True)
        self.text.setAlignment(Qt.AlignCenter)
        v.addWidget(self.text)
        self.button = None
        if action_text:
            self.button = button(action_text)
            if action:
                self.button.clicked.connect(action)
            v.addWidget(self.button, 0, Qt.AlignCenter)
        theme.on_change(self._recolour)

    def _recolour(self):
        try:
            self.icon.setPixmap(icons.pixmap(self._icon_name, theme.FAINT, 28))
        except RuntimeError:
            pass

    def set_text(self, sentence, action_text=None):
        self.text.setText(sentence)
        self._sentence = sentence
        if self.button is not None:
            self.button.setVisible(bool(action_text))
            if action_text:
                self.button.setText(action_text)
        self._show_intro()

    def set_intro(self, icon_name, title, about, colour):
        self.intro.set(icon_name, title, about, colour)
        self._intro_set = True
        self._show_intro()

    def show_intro(self, on):
        """Say whether it's the first visit, for screens where the sentence doesn't tell (None: by the sentence)."""
        self._intro_forced = on
        self._show_intro()

    def _show_intro(self):
        first = self._sentence == self._first if self._intro_forced is None else self._intro_forced
        on = self._intro_set and first
        self.intro.setVisible(on)
        self.icon.setVisible(not on)
        if self.button is not None:
            self.button.setProperty("kind", "primary" if on else "secondary")
            repolish(self.button)


# ----- lists with tick boxes (DESIGN.md, "Selecting and ticking") -----
def make_tree(headers, widths, ticks=False):
    """A table whose first column takes the spare width, so it never scrolls sideways.
    The other columns keep their width and can be dragged wider or narrower."""
    tree = QTreeWidget()
    tree.setItemDelegate(TintDelegate(tree))
    tree.setHeaderLabels(list(headers))
    tree.setRootIsDecorated(False)
    tree.setUniformRowHeights(True)
    tree.setSelectionMode(QTreeWidget.SingleSelection if ticks else QTreeWidget.ExtendedSelection)
    tree.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    tree.setTextElideMode(Qt.ElideMiddle)
    header = tree.header()
    header.setStretchLastSection(False)
    header.setSectionResizeMode(0, QHeaderView.Stretch)
    header.setMinimumSectionSize(48)
    header.setHighlightSections(False)
    for i, width in enumerate(widths):
        tree.setColumnWidth(i, width)
    if ticks:
        Ticking(tree)
    return tree


class CurrentStack(QStackedWidget):
    """A QStackedWidget sized by the page it shows, not by its largest page, so a wide page that isn't showing
    (a gallery, say) doesn't make the window's panels wider than they need to be."""

    def __init__(self):
        super().__init__()
        self.currentChanged.connect(lambda _i: self.updateGeometry())

    def minimumSizeHint(self):
        w = self.currentWidget()
        return w.minimumSizeHint().expandedTo(w.minimumSize()) if w is not None else super().minimumSizeHint()

    def sizeHint(self):
        w = self.currentWidget()
        return w.sizeHint() if w is not None else super().sizeHint()


class FitColumns(QObject):
    """Keeps a table's columns inside its width, so it never scrolls sideways (DESIGN.md, "Fitting").

    One column takes the spare width (the name, usually). When the table gets narrower than the other columns
    need, they shrink in proportion, down to the width of their heading, and grow back to the widths they had
    (or were dragged to) when there's room again. Narrower still, the right-most columns step out until there's
    room for them. Text that doesn't fit ends with "…"."""
    MIN, STRETCH_MIN = 44, 120

    def __init__(self, view, stretch):
        super().__init__(view)
        self.view, self.stretch = view, stretch
        self.header = view.header() if hasattr(view, "header") else view.horizontalHeader()
        self.want = {}
        self.hidden = set()   # columns hidden for now because the table is too narrow for them
        self.busy = False
        self.header.sectionResized.connect(self._resized)
        view.viewport().installEventFilter(self)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        if self.header.sectionResizeMode(stretch) != QHeaderView.Stretch:
            self.header.setStretchLastSection(False)
            self.header.setSectionResizeMode(stretch, QHeaderView.Stretch)
        QTimer.singleShot(0, self.fit)

    def _resized(self, col, _old, new):
        if not self.busy and col != self.stretch:
            self.want[col] = new  # set by the program, restored from last time, or dragged

    def eventFilter(self, obj, event):
        if event.type() == event.Type.Resize:
            self.fit()
        return False

    def fit(self):
        try:
            h = self.header
            avail = self.view.viewport().width()
        except RuntimeError:
            return
        # every column but the stretching one; a column that was hidden to make room counts too
        cols = [c for c in range(h.count()) if c != self.stretch and h.sectionResizeMode(c) != QHeaderView.Stretch
                and (not h.isSectionHidden(c) or c in self.hidden)]
        if not cols or avail <= 0:
            return
        fm = QFontMetrics(theme.label_font())  # the headings' font (see theme: QHeaderView::section)
        model = h.model()

        def least(c):  # never narrower than its heading
            text = str((model.headerData(c, Qt.Horizontal) if model is not None else "") or "")
            if not text or h.isHidden():
                return min(self.MIN, self.want.get(c, self.MIN))  # an icon column keeps its own width
            return max(self.MIN, fm.horizontalAdvance(text) + 26)

        for c in cols:
            if c not in self.want:
                self.want[c] = h.sectionSize(c) if not h.isSectionHidden(c) else h.defaultSectionSize()
        room = avail - max(self.STRETCH_MIN, least(self.stretch))
        # too narrow for every column even at its least: the right-most ones go (their values are still in the
        # item's details) and come back when there's room
        def share(show):
            want = {c: max(least(c), self.want[c]) for c in show}
            total = sum(want.values())
            return want if total <= room else {c: min(w, max(least(c), int(w * max(0, room) / total)))
                                               for c, w in want.items()}

        show = sorted(cols, key=h.visualIndex)
        sizes = share(show)
        while show and sum(sizes.values()) > room:
            show.pop()
            sizes = share(show)
        self.busy = True
        h.setProperty("fitting", True)
        try:
            for c in cols:
                hide = c not in sizes
                if h.isSectionHidden(c) != hide:
                    h.setSectionHidden(c, hide)
                (self.hidden.add if hide else self.hidden.discard)(c)
            for c, w in sizes.items():
                if h.sectionSize(c) != w and h.sectionResizeMode(c) != QHeaderView.ResizeToContents:
                    h.resizeSection(c, w)
        finally:
            h.setProperty("fitting", False)
            self.busy = False


def name_icon_buttons(root):
    """Buttons that show only an icon get their tooltip as the name a screen reader says (WCAG 4.1.2)."""
    from PySide6.QtWidgets import QAbstractButton
    for b in root.findChildren(QAbstractButton):
        if not b.text().strip() and not b.accessibleName():
            name = (b.toolTip() or "").split("\n")[0].split(" (")[0].strip()
            if name:
                b.setAccessibleName(name)


def fit_views(root):
    """Every list and table under root: no sideways scrolling; tables keep their columns inside their width."""
    from PySide6.QtWidgets import QAbstractItemView, QListView, QTableView, QTreeView
    for view in root.findChildren(QAbstractItemView):
        if view.property("fitted"):
            continue
        view.setProperty("fitted", True)
        if isinstance(view, (QTreeView, QTableView)):
            h = view.header() if isinstance(view, QTreeView) else view.horizontalHeader()
            if h.count() <= 1:
                view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
                if isinstance(view, QTableView):
                    h.setStretchLastSection(True)
                continue
            stretch = next((c for c in range(h.count()) if h.sectionResizeMode(c) == QHeaderView.Stretch), 0)
            FitColumns(view, stretch)
        elif isinstance(view, QListView) and view.viewMode() == QListView.ListMode:
            view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            if view.textElideMode() == Qt.ElideNone:
                view.setTextElideMode(Qt.ElideRight)


def fit(source, size, dpr=1.0):
    """source (QPixmap or QImage) scaled to fit size (logical pixels), drawn at the screen's full sharpness."""
    from PySide6.QtCore import QSize as _QSize
    target = _QSize(max(1, int(size.width() * dpr)), max(1, int(size.height() * dpr)))
    out = source.scaled(target, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    out.setDevicePixelRatio(dpr)
    return out


class TintDelegate(QStyledItemDelegate):
    """Paints a row's tick tint under the item and the selected row's accent outline over it, across the
    whole row (the style sheet's item rules would otherwise hide the tint and cut the outline at each cell)."""

    def paint(self, painter, option, index):
        r = option.rect
        left = 0 if index.column() == 0 else r.left()  # include a tree's indent and branch area
        bg = index.data(Qt.BackgroundRole)
        if bg is not None:
            painter.fillRect(QRect(left, r.top(), r.right() - left + 1, r.height()), bg)
        super().paint(painter, option, index)
        view = self.parent()
        if option.state & QStyle.StateFlag.State_Selected and view is not None and view.hasFocus():
            # The selected row is tinted (style sheet); while the list has the keyboard's focus it's outlined too,
            # so you can see where the arrow keys are. Drawn as bands inside the row, so no edge gets cut.
            if hasattr(view, "header"):
                cols = view.header().count()
            elif hasattr(view, "horizontalHeader"):
                cols = view.horizontalHeader().count()
            else:
                cols = 1
            last = index.column() == cols - 1
            right = (view.viewport().width() if last and view is not None else r.right() + 1)
            colour = QColor(theme.outline_of(view))
            ow = theme.OUTLINE_W
            painter.save()
            painter.fillRect(QRect(left, r.top(), right - left, ow), colour)
            painter.fillRect(QRect(left, r.bottom() + 1 - ow, right - left, ow), colour)
            if index.column() == 0:
                painter.fillRect(QRect(0, r.top(), ow, r.height()), colour)
            if last:
                painter.fillRect(QRect(right - ow, r.top(), ow, r.height()), colour)
            painter.restore()


class Ticking(QObject):
    """Adds the suite's ticking to a QTreeWidget: a click selects; Ctrl+click or the tick box ticks;
    Shift with either ticks the range from the last ticked item; ticked rows get a faint accent tint.
    With the "click to tick" option, a plain click ticks instead."""
    ticks_changed = Signal()

    def __init__(self, tree):
        super().__init__(tree)
        self.tree = tree
        self.anchor = None
        tree.ticking = self
        self.delegate = TintDelegate(tree)
        tree.setItemDelegate(self.delegate)
        tree.viewport().installEventFilter(self)
        tree.itemChanged.connect(self._changed)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            item = self.tree.itemAt(event.position().toPoint())
            if item is None or not (item.flags() & Qt.ItemIsUserCheckable):
                return False
            mods = event.modifiers()
            click_ticks = settings.load().get("click_ticks", False)
            if mods & Qt.ShiftModifier and self.anchor is not None:
                self._tick_range(self.anchor, item)
                self.tree.setCurrentItem(item)
                return True
            if mods & Qt.ControlModifier or click_ticks:
                self._toggle(item)
                self.tree.setCurrentItem(item)
                return True
        return False

    def _toggle(self, item):
        item.setCheckState(0, Qt.Unchecked if item.checkState(0) == Qt.Checked else Qt.Checked)
        self.anchor = item

    def _visible_items(self):
        it = QTreeWidgetItemIterator(self.tree)
        out = []
        while it.value():
            item = it.value()
            if not item.isHidden() and item.flags() & Qt.ItemIsUserCheckable:
                out.append(item)
            it += 1
        return out

    def _tick_range(self, a, b):
        items = self._visible_items()
        try:
            i, j = sorted((items.index(a), items.index(b)))
        except ValueError:
            return
        self.tree.blockSignals(True)
        for item in items[i:j + 1]:
            item.setCheckState(0, Qt.Checked)
            self._tint(item)
        self.tree.blockSignals(False)
        self.ticks_changed.emit()

    def _changed(self, item, column):
        if column == 0:
            self.anchor = item
            self._tint(item)
            self.ticks_changed.emit()

    def _tint(self, item):
        """Colour a ticked row. Colouring counts as a change to Qt, so signals are held off while it's done:
        otherwise each tint re-ran every listener (and the whole retint), which froze and then crashed the app
        on big duplicate results."""
        from PySide6.QtGui import QBrush, QColor
        ticked = item.checkState(0) == Qt.Checked
        brush = QBrush(QColor(theme.tint_of(self.tree))) if ticked else QBrush()
        was = self.tree.blockSignals(True)
        try:
            for c in range(self.tree.columnCount()):
                if item.background(c) != brush:
                    item.setBackground(c, brush)
        finally:
            self.tree.blockSignals(was)

    def retint(self):
        was = self.tree.blockSignals(True)
        try:
            for item in self._visible_items():
                self._tint(item)
        finally:
            self.tree.blockSignals(was)

    def tick_all(self, on=True):
        self.tree.blockSignals(True)
        for item in self._visible_items():
            item.setCheckState(0, Qt.Checked if on else Qt.Unchecked)
            self._tint(item)
        self.tree.blockSignals(False)
        self.ticks_changed.emit()

    def ticked(self):
        return [i for i in self._visible_items() if i.checkState(0) == Qt.Checked]


# ----- the page -----
class LeastVBox(QVBoxLayout):
    """A QVBoxLayout for the inside of a scroll area. The height it asks for at a width is the least its
    contents need (wrapped text and wrapping rows at their full height, lists and panels at their minimum), so
    the area fills the space with it and only scrolls when there really isn't room. (A plain QVBoxLayout asks
    for every list's preferred height, which makes the area scroll when it doesn't need to.)"""

    def heightForWidth(self, width):
        m = self.contentsMargins()
        inner = width - m.left() - m.right()
        total, shown = 0, 0
        for i in range(self.count()):
            item = self.itemAt(i)
            if item.isEmpty():
                continue  # hidden widgets and stretches
            least = item.minimumSize().height()
            total += max(least, item.heightForWidth(inner)) if item.hasHeightForWidth() else least
            shown += 1
        return total + self.spacing() * max(0, shown - 1) + m.top() + m.bottom()


_BodyLayout = LeastVBox


class Page(QWidget):
    """A screen: a one-line header (title, then what it does), then the page content.
    The content always fits the window; lists scroll inside themselves, the page never scrolls sideways.
    H hides self.panels (toolbars and side panels) so only the work shows; / focuses self.filter_box."""
    title = ""
    subtitle = ""
    icon = "logo"

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.panels = []
        self.filter_box = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(theme.GAP)
        # The screen's name in Doto (lower case, like a readout) and what it does; the toolbar docks beside them.
        self.header = PageHeader(self.title, self.subtitle)
        self.title_label = self.header.title_label
        self.subtitle_label = self.header.subtitle_label
        self.header_right = self.header.right
        outer.addWidget(self.header)
        self.banners = QVBoxLayout()
        self.banners.setSpacing(theme.GAP)
        outer.addLayout(self.banners)

        self.content = QWidget()
        self.content.setObjectName("page")
        self.body = _BodyLayout(self.content)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(theme.GAP)
        # The content fills the window. Only when the window is too short for what it needs (a small window
        # with big text) does it scroll up and down, instead of squeezing panels over each other.
        from PySide6.QtWidgets import QScrollArea
        self.scroller = QScrollArea()
        self.scroller.setObjectName("pagescroll")
        self.scroller.setWidgetResizable(True)
        self.scroller.setFrameShape(QFrame.NoFrame)
        self.scroller.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroller.setWidget(self.content)
        outer.addWidget(self.scroller, 1)
        self.build()
        first = self.body.itemAt(0).widget() if self.body.count() else None
        if first is not None and first.objectName() == "toolbar":
            self.body.removeWidget(first)
            self.header.dock(first)
            # its name and what it does move to its first visit: every empty state that can show them
            colour = theme.accent_of(self)
            for w in self.findChildren(QWidget):
                if callable(getattr(w, "set_intro", None)):
                    w.set_intro(self.icon, self.title, self.subtitle, colour)
        fit_views(self)
        name_icon_buttons(self)
        # Dragging folders or files in from File Explorer works like choosing them (see dropped()).
        self.setAcceptDrops(True)
        self._drop_hint = QLabel(self)
        self._drop_hint.setObjectName("drophint")
        self._drop_hint.setAlignment(Qt.AlignCenter)
        self._drop_hint.setWordWrap(True)
        self._drop_hint.hide()

    def build(self):
        raise NotImplementedError

    # ----- dragging folders and files in -----
    def drop_text(self, paths):
        """What dropping these would do ("Add 2 folders"), or "" when this screen can't take them."""
        return ""

    def dropped(self, paths):
        """Folders or files dropped on the screen."""

    @staticmethod
    def _paths(event):
        md = event.mimeData()
        if not md.hasUrls():
            return []
        return [u.toLocalFile() for u in md.urls() if u.isLocalFile() and u.toLocalFile()]

    def dragEnterEvent(self, event):
        paths = self._paths(event)
        text = self.drop_text(paths) if paths else ""
        if not text:
            event.ignore()
            return
        event.acceptProposedAction()
        self._drop_hint.setText(text)
        self._drop_hint.setGeometry(self.rect().adjusted(0, 0, 0, 0))
        self._drop_hint.show()
        self._drop_hint.raise_()

    def dragMoveEvent(self, event):
        event.acceptProposedAction() if self._drop_hint.isVisible() else event.ignore()

    def dragLeaveEvent(self, event):
        self._drop_hint.hide()

    def dropEvent(self, event):
        self._drop_hint.hide()
        paths = self._paths(event)
        if paths and self.drop_text(paths):
            event.acceptProposedAction()
            self.dropped(paths)

    def set_panels_hidden(self, hidden):
        self.header.setVisible(not hidden)
        for w in self.panels:
            w.setVisible(not hidden)

    def shown(self):
        """Called when the page comes on screen."""

    def queue_changed(self, busy):
        """Called when a job starts or ends, so main buttons can say "Add ... to the queue"."""

    def zoom(self, step):
        """+ / − and Ctrl+wheel: make whatever is in view bigger or smaller."""

    def tick_all(self):
        """Ctrl+A: tick everything shown."""

    def step(self, delta):
        """← → PgUp PgDn: previous / next item. Home / End: first / last (delta = -inf / inf)."""

    def enter(self):
        """Enter in a list or grid: open the selected item in Gallery."""
        coll = getattr(self, "coll", None)
        return bool(coll is not None and coll.enter())

    def toggle_gallery(self):
        """T: between Gallery and the list or grid you came from."""
        coll = getattr(self, "coll", None)
        return bool(coll is not None and coll.toggle_gallery())


# ----- a layout that wraps -----
class FlowLayout(QLayout):
    """Lays widgets out left to right and wraps onto a new row when the width runs out, so rows of cards and
    toolbar rows never need sideways scrolling."""

    def __init__(self, parent=None, spacing=8, vspacing=None, align_center=False):
        super().__init__(parent)
        self._items = []
        self._spacing = spacing
        self._vspacing = spacing if vspacing is None else vspacing
        self._center = align_center
        self._split = None   # items from here on sit at the right end while everything fits on one line
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def push_right(self):
        """The widgets added after this go to the right end of the row (like a stretch) when the row fits on one
        line; when it has to wrap, they simply follow on."""
        self._split = len(self._items)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._arrange(QRect(0, 0, width, 0), move=False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect, move=True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _arrange(self, rect, move):
        shown = [i for i in self._items if not (i.widget() is not None and i.widget().isHidden())]
        if self._split is not None and shown:
            hints = [i.sizeHint() for i in shown]
            total = sum(h.width() for h in hints) + self._spacing * (len(shown) - 1)
            if total <= rect.width():   # one line: the left group at the left, the rest at the right end
                line_h = max(h.height() for h in hints)
                if move:
                    right_items = [i for i in self._items[self._split:] if i in shown]
                    x = rect.x()
                    rx = rect.right() + 1 - (sum(i.sizeHint().width() for i in right_items)
                                             + self._spacing * max(0, len(right_items) - 1))
                    for item, hint in zip(shown, hints):
                        if right_items and item is right_items[0]:
                            x = max(x, rx)
                        item.setGeometry(QRect(QPoint(x, rect.y() + (line_h - hint.height()) // 2), hint))
                        x += hint.width() + self._spacing
                return line_h
        right_group = self._items[self._split:] if self._split is not None else []

        def finish(line, line_h):
            if self._center:
                self._center_line(line, line_h)
            if line and right_group and all(any(i is r for r in right_group) for i in line):
                shift = rect.right() + 1 - line[-1].geometry().right() - 1  # a line of right-end items stays right
                for i in line:
                    i.setGeometry(i.geometry().translated(shift, 0))

        x, y, line_h = rect.x(), rect.y(), 0
        line = []
        for item in shown:
            hint = item.sizeHint()
            if x > rect.x() and x + hint.width() > rect.right() + 1:
                if move:
                    finish(line, line_h)
                x, y, line_h, line = rect.x(), y + line_h + self._vspacing, 0, []
            if move:
                item.setGeometry(QRect(QPoint(x, y), hint))
                line.append(item)
            x += hint.width() + self._spacing
            line_h = max(line_h, hint.height())
        if move:
            finish(line, line_h)
        return y + line_h - rect.y()

    @staticmethod
    def _center_line(line, line_h):
        for item in line:
            g = item.geometry()
            item.setGeometry(QRect(g.x(), g.y() + (line_h - g.height()) // 2, g.width(), g.height()))


# ----- remembered sizes: splitters and table columns keep the sizes you dragged them to -----
_remembered = {}
_save_timer = None


def reset_remembered():
    _remembered.clear()


def remember(key, widget, header=False):
    """Restore the saved size of a splitter (or of a table's columns when header=True), and save it
    whenever it is dragged."""
    key = "v4:" + key  # sizes saved before version 2 are left behind
    target = widget.header() if header else widget
    _remembered[key] = target
    saved = settings.load().get("layout", {}).get(key)
    if saved:
        target.restoreState(QByteArray.fromBase64(saved.encode()))
    if header:
        # not while FitColumns squeezes them to fit a narrow window: what's kept is what you dragged
        target.sectionResized.connect(lambda *_args: target.property("fitting") or _schedule_save())
    else:
        target.splitterMoved.connect(lambda *_args: _schedule_save())


def remembered(key):
    return ("v4:" + key) in settings.load().get("layout", {})


def _schedule_save():
    global _save_timer
    if _save_timer is None:
        _save_timer = QTimer()
        _save_timer.setSingleShot(True)
        _save_timer.setInterval(400)  # wait until the drag has settled before writing the file
        _save_timer.timeout.connect(_save_now)
    _save_timer.start()


def _save_now():
    layout = dict(settings.load().get("layout", {}))
    for key, target in list(_remembered.items()):
        try:
            layout[key] = bytes(target.saveState().toBase64()).decode()
        except RuntimeError:
            pass  # the widget was replaced since it was remembered
    settings.save({"layout": layout})


# ----- a list of folders with a tick box beside each one (Zip, Copy folder structure) -----
REL_PATH = Qt.UserRole


class FolderChecklist(QWidget):
    """Lists folders with a tick box on each. Everything starts ticked; untick the ones to leave out."""
    changed = Signal()

    def __init__(self, title, recursive, key, empty_text, empty_action=None, empty_button=None):
        super().__init__()
        self.recursive = recursive
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(theme.GAP - 2)
        self.count = ElidedLabel("")
        all_btn = button("Tick all", "ghost")
        all_btn.clicked.connect(lambda: self._set_all(True))
        none_btn = button("Untick all", "ghost")
        none_btn.clicked.connect(lambda: self._set_all(False))
        v.addLayout(results_bar(self.count, all_btn, none_btn))
        self.tree = QTreeWidget()
        self.tree.setItemDelegate(TintDelegate(self.tree))
        self.tree.setHeaderLabels([title])
        self.tree.setRootIsDecorated(recursive)
        self.tree.setSelectionMode(QTreeWidget.NoSelection)
        self.tree.setUniformRowHeights(True)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.tree.itemChanged.connect(self._item_changed)
        if recursive:
            # a second column: "Untick subfolders" beside each folder that has any
            self.tree.setColumnCount(2)
            self.tree.setHeaderLabels([title, ""])
            hdr = self.tree.header()
            hdr.setStretchLastSection(False)
            hdr.setSectionResizeMode(0, QHeaderView.Stretch)
            hdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
            self.tree.itemClicked.connect(self._clicked)
            self.tree.setMouseTracking(True)
            self.tree.itemEntered.connect(lambda item, col: self.tree.viewport().setCursor(
                Qt.PointingHandCursor if col == 1 and item.childCount() else Qt.ArrowCursor))
        v.addWidget(self.tree, 1)
        self.empty = EmptyState("folder", empty_text, empty_button, empty_action)
        v.addWidget(self.empty, 1)
        self.tree.hide()

    def clear(self, message=""):
        self.tree.clear()
        self.count.setText(message)
        self.tree.hide()
        self.empty.show()

    def load(self, root):
        """List the folders in root (and their subfolders, when recursive)."""
        self.tree.blockSignals(True)
        self.tree.clear()
        try:
            if self.recursive:
                self._add_children(self.tree, Path(root), "")
            else:
                for name in self._subdirs(Path(root)):
                    self._add_row(self.tree, name, name)
        except OSError as exc:
            self.tree.blockSignals(False)
            self.clear(f"This folder couldn't be read: {exc}")
            return
        self.tree.blockSignals(False)
        self._sub_labels()
        self.tree.expandToDepth(0)
        has = self.tree.topLevelItemCount() > 0
        self.tree.setVisible(has)
        self.empty.setVisible(not has)
        if not has:
            self.empty.set_text("This folder has no folders inside it.")
        self._update_count()

    def _subdirs(self, folder):
        return sorted(e.name for e in os.scandir(folder) if e.is_dir(follow_symlinks=False))

    def _add_children(self, parent, folder, prefix):
        for name in self._subdirs(folder):
            rel = name if not prefix else f"{prefix}/{name}"
            item = self._add_row(parent, name, rel)
            self._add_children(item, folder / name, rel)

    def _add_row(self, parent, name, rel):
        item = QTreeWidgetItem([name])
        item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
        item.setCheckState(0, Qt.Checked)
        item.setData(0, REL_PATH, rel)
        item.setIcon(0, icons.icon("folder", theme.FAINT, 16))
        if isinstance(parent, QTreeWidget):
            parent.addTopLevelItem(item)
        else:
            parent.addChild(item)
        return item

    def _all_items(self):
        it = QTreeWidgetItemIterator(self.tree)
        while it.value():
            yield it.value()
            it += 1

    # ----- "Untick subfolders" -----
    def _descendants(self, item):
        stack = [item.child(i) for i in range(item.childCount())]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(node.child(i) for i in range(node.childCount()))

    def _sub_labels(self):
        """Each folder with subfolders offers to untick them all (or tick them again when they all are)."""
        if not self.recursive:
            return
        acc = QColor(theme.accent_of(self.tree))
        self.tree.blockSignals(True)
        for item in self._all_items():
            if not item.childCount():
                continue
            any_ticked = any(d.checkState(0) == Qt.Checked for d in self._descendants(item))
            item.setText(1, "Untick subfolders" if any_ticked else "Tick subfolders")
            item.setForeground(1, acc)
            item.setToolTip(1, "Leave out every folder inside this one, but keep this one" if any_ticked else
                            "Tick every folder inside this one again")
        self.tree.blockSignals(False)

    def _clicked(self, item, column):
        if column != 1 or not item.childCount():
            return
        tick = item.text(1) == "Tick subfolders"
        self.tree.blockSignals(True)
        for d in self._descendants(item):
            d.setCheckState(0, Qt.Checked if tick else Qt.Unchecked)
        if tick:
            item.setCheckState(0, Qt.Checked)
        self.tree.blockSignals(False)
        self._sub_labels()
        self._update_count()

    def _item_changed(self, item, _column):
        # Ticking or unticking a folder does the same to everything inside it.
        self.tree.blockSignals(True)
        state = item.checkState(0)
        stack = [item]
        while stack:
            node = stack.pop()
            for i in range(node.childCount()):
                child = node.child(i)
                child.setCheckState(0, state)
                stack.append(child)
        self.tree.blockSignals(False)
        self._sub_labels()
        self._update_count()

    def _set_all(self, checked):
        self.tree.blockSignals(True)
        for item in self._all_items():
            item.setCheckState(0, Qt.Checked if checked else Qt.Unchecked)
        self.tree.blockSignals(False)
        self._sub_labels()
        self._update_count()

    def tick_all(self):
        self._set_all(True)

    def _update_count(self):
        items = list(self._all_items())
        chosen = sum(1 for i in items if i.checkState(0) == Qt.Checked)
        self.count.setText(f"{chosen} of {len(items)} folders ticked" if items else "No folders here")
        self.changed.emit()

    def ticked_count(self):
        return sum(1 for i in self._all_items() if i.checkState(0) == Qt.Checked)

    def checked_names(self):
        """Names (or paths relative to the folder, when recursive) of the ticked folders."""
        return {i.data(0, REL_PATH) for i in self._all_items() if i.checkState(0) == Qt.Checked}

    def unchecked_paths(self):
        return {i.data(0, REL_PATH) for i in self._all_items() if i.checkState(0) != Qt.Checked}
