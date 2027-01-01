"""Navigation (DESIGN.md, "Navigation"): one row of tabs, reachable from the keyboard, with More for the tools
that don't fit; each tool's name and what it does show on its first visit; one white button per screen."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_AUDIO_BACKEND", "null")
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _pump(n=6):
    for _ in range(n):
        _app.processEvents()


def _key(win, key, mods=Qt.NoModifier):
    target = QApplication.focusWidget() or win
    QApplication.sendEvent(target, QKeyEvent(QEvent.KeyPress, key, mods))
    _pump()


def _window(width=1440, height=900):
    import appearance
    import main
    import theme
    theme.use(appearance.load_store()["current"])
    theme.apply(_app)
    win = main.build_window(False, [])
    win.resize(width, height)
    win.show()
    _pump(10)
    return win


def test_one_row_of_tabs_and_keys_move_round_the_tools():
    import tool_groups
    win = _window()
    try:
        nav = win.nav
        win.show_page("silent")
        _pump()
        videos = tool_groups.BY_ID["videos"][4]
        assert [t.key for t in nav.tabs] == [k for k in videos if k in win.pages]
        assert nav.pills["videos"].isChecked() and not nav.pills["home"].isChecked()
        _key(win, Qt.Key_Tab, Qt.ControlModifier)
        assert win.current_key == "gif"
        _key(win, Qt.Key_Backtab, Qt.ControlModifier | Qt.ShiftModifier)
        assert win.current_key == "silent"
        _key(win, Qt.Key_2, Qt.ControlModifier)
        assert win.current_key == "group:pictures"
        _key(win, Qt.Key_0, Qt.ControlModifier)
        assert win.current_key == "home"
        # on the row: Left and Right move along it, Enter opens what has the focus
        nav.pills["videos"].setFocus(Qt.TabFocusReason)
        _pump()
        _key(win, Qt.Key_Right)
        assert QApplication.focusWidget() is nav.pills["pictures"]
        _key(win, Qt.Key_Return)
        assert win.current_key == "group:pictures"
    finally:
        win.close()


def test_more_holds_the_tools_that_dont_fit_and_the_open_one_always_shows():
    win = _window(900, 640)
    try:
        nav = win.nav
        win.show_page("eraser")
        _pump()
        hidden = nav.hidden_tabs()
        assert hidden and nav.more.isVisible()
        shown = [t for t in nav.tabs if t.isVisible()]
        assert any(t.key == "eraser" for t in shown)
        right = max(t.geometry().right() for t in shown)
        assert right < nav.more.geometry().left() <= nav.width()
    finally:
        win.close()


def test_first_visit_shows_the_tool_and_one_white_button():
    from PySide6.QtWidgets import QPushButton
    win = _window()
    try:
        win.show_page("silent")
        _pump()
        page = win.pages["silent"]
        empty = page.coll.empty
        assert empty.intro.isVisible() and empty.intro.title.text() == "silent videos"
        assert not page.header.title_label.isVisible()   # the tab names it: no title over the toolbar
        white = [b for b in page.findChildren(QPushButton)
                 if b.isVisible() and b.isEnabled() and b.property("kind") == "primary"]
        assert white == [empty.button]                  # Add folder… is the next step
    finally:
        win.close()
