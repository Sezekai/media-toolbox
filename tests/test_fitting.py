"""Fitting (DESIGN.md): rows wrap instead of being cut off, tables keep their columns inside their width,
setting cards keep each control next to its name, and the smallest text stays readable."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QCheckBox, QPushButton, QTreeWidget, QWidget  # noqa: E402

import theme  # noqa: E402
import widgets  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _show(w, width, height=400):
    w.resize(width, height)
    w.show()
    for _ in range(5):
        _app.processEvents()


def test_flex_row_wraps_instead_of_squeezing():
    host = QWidget()
    row = widgets.FlexRow(host, spacing=8)
    buttons = [QPushButton(f"Button {n}") for n in range(5)]
    for b in buttons:
        b.setFixedSize(130, 26)   # fixed sizes: the same lines whatever fonts the computer has
    label = widgets.label("Move to", "muted")
    label.setFixedSize(50, 16)
    for b in buttons[:3]:
        row.addWidget(b)
    row.addStretch(1)
    row.addWidget(label)
    row.addWidget(buttons[3])
    row.addWidget(buttons[4])
    wide = row.heightForWidth(2000)
    narrow = row.heightForWidth(300)
    assert narrow > wide                        # more lines, not narrower buttons
    _show(host, 300, narrow)
    from PySide6.QtCore import QRect
    row.setGeometry(QRect(0, 0, 300, narrow))   # lay out at exactly 300 px, whatever the window manager did
    for b in buttons:
        assert b.width() >= b.minimumSizeHint().width() - 1
        assert b.geometry().right() <= 300
    # a label never ends a line away from the control it names
    lines = {b.geometry().top() for b in buttons}
    assert len(lines) >= 3, [b.geometry() for b in buttons]
    assert abs(label.geometry().center().y() - buttons[3].geometry().center().y()) <= 2, \
        (label.geometry(), [b.geometry() for b in buttons])
    assert row.minimumSize().width() <= 130   # as narrow as its widest item, not the whole row


def test_flex_row_pushes_right_while_it_fits():
    host = QWidget()
    row = widgets.FlexRow(host, spacing=8)
    left, right = QPushButton("Left"), QPushButton("Right")
    row.addWidget(left)
    row.addStretch(1)
    row.addWidget(right)
    _show(host, 600, 40)
    assert left.geometry().left() == 0 and right.geometry().right() == 599


def test_button_row_keeps_the_right_group_right_when_it_wraps():
    a, b, c = QPushButton("New download"), QPushButton("Rename"), QPushButton("Delete")
    host = widgets.button_row([a], [b, c])
    _show(host, 180, host.layout().heightForWidth(180))
    assert c.geometry().right() >= 170              # the right-hand group ends at the right edge
    assert b.geometry().top() > a.geometry().top()   # on its own line


def test_tables_never_scroll_sideways():
    tree = widgets.make_tree(["Name", "Folder", "Why", "Length", "Size", "Status"], [240, 180, 150, 64, 84, 84])
    fitter = widgets.FitColumns(tree, 0)
    _show(tree, 420, 200)
    fitter.fit()
    h = tree.header()
    shown = [c for c in range(h.count()) if not h.isSectionHidden(c)]
    assert sum(h.sectionSize(c) for c in shown) <= tree.viewport().width() + 1
    assert h.sectionSize(0) >= widgets.FitColumns.STRETCH_MIN - 1   # the name keeps room
    assert len(shown) < 6                                              # the right-most stepped out
    _show(tree, 1400, 200)
    fitter.fit()
    assert all(not h.isSectionHidden(c) for c in range(h.count()))    # and come back with room


def test_setting_card_keeps_controls_beside_the_name():
    from app_pages import SettingRow
    from PySide6.QtWidgets import QVBoxLayout
    box = QCheckBox("On")
    row = SettingRow("Remember what's downloaded", "Run it again and only new files download.", [box])
    panel = QWidget()
    QVBoxLayout(panel).addWidget(row)
    _show(panel, 900, 80)
    # the control starts right after the text column, not at the far right of the card
    assert box.mapTo(row, box.rect().topLeft()).x() <= SettingRow.TEXT_MAX + 60
    _show(panel, 260, 140)
    assert row.box.direction().name == "TopToBottom"   # narrow: the control goes under the text


def test_smallest_text_is_readable():
    for size in (13, 14, 18):
        theme.FONT_SIZE = size
        assert theme.text_px("caption") >= 13 and theme.label_px() >= 13
        assert widgets.scaled(88) >= 88
    theme.FONT_SIZE = 18
    assert widgets.scaled(88) > 88          # fixed widths grow with the text
    theme.FONT_SIZE = 13
