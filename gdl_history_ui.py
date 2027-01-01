"""The History log window: every run the Downloads tool has done, newest first, with everything it logged.

Search looks through every run's lines (any case); matches are highlighted in the run shown. The files themselves
are plain text, a file per month, and can be opened in Notepad."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor, QTextDocument
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem, QPlainTextEdit, QSplitter, QTextEdit

import dialogs
import gdl_log
import theme
from media_utils import open_path
from widgets import FlexRow, button, label, line_edit

ROLE = Qt.UserRole


def _when(stamp):
    """"2026-12-11 14:03:12" as "11 Dec 2026, 14:03"."""
    import time
    try:
        t = time.strptime(stamp, "%Y-%m-%d %H:%M:%S")
        return time.strftime("%d %b %Y, %H:%M", t).lstrip("0")
    except ValueError:
        return stamp


def show(parent=None):
    host = dialogs.host()
    width = max(760, min(1280, host.width() - 80))
    overlay = dialogs._Overlay(host, width)
    head = FlexRow(spacing=theme.GAP)
    head.addWidget(label("Download history log", "heading"))
    head.addStretch(1)
    search = line_edit("", "Search every run (a file name, a tweet number, an error…)")
    search.setMinimumWidth(340)
    head.addWidget(search)
    overlay.v.addLayout(head)
    note = label("", "muted", wrap=True)
    overlay.v.addWidget(note)

    split = QSplitter(Qt.Horizontal)
    runs_list = QListWidget()
    runs_list.setMinimumWidth(260)
    runs_list.setWordWrap(True)
    runs_list.setSpacing(5)
    runs_list.setTextElideMode(Qt.ElideRight)
    text = QPlainTextEdit()
    text.setReadOnly(True)
    text.setObjectName("mono")
    text.setLineWrapMode(QPlainTextEdit.WidgetWidth)  # long lines wrap: nothing to scroll sideways for
    split.addWidget(runs_list)
    split.addWidget(text)
    split.setSizes([320, width - 360])
    split.setFixedHeight(max(360, host.height() - 260))
    overlay.v.addWidget(split, 1)

    row = FlexRow(spacing=theme.GAP)
    open_file = button("Open in Notepad", "ghost", tip="Open this run's month file in your text editor")
    open_folder = button("Open the folder", "ghost", tip="All the history log files, a file per month")
    row.addWidget(open_file)
    row.addWidget(open_folder)
    row.addStretch(1)
    close = button("Close", "secondary")
    close.clicked.connect(lambda: overlay.finish(None))
    row.addWidget(close)
    overlay.v.addLayout(row)

    state = {"all": gdl_log.runs(), "shown": []}

    def fill(rs):
        state["shown"] = rs
        runs_list.clear()
        for r in rs:
            outcome = r.outcome or "Didn't finish (still running, or the app was closed)"
            it = QListWidgetItem(f"{_when(r.when)}\n{r.title}\n{outcome}")
            it.setToolTip(f"{r.title}\n{outcome}\n{r.lines:,} lines · {r.path.name}")
            it.setData(ROLE, r)
            if outcome.startswith(("Didn't", "Stopped")):
                it.setForeground(QColor(theme.MUTED))
            runs_list.addItem(it)
        total = len(state["all"])
        q = search.text().strip()
        if not total:
            note.setText("Nothing yet. Every download from now on is written here, line by line, and kept for good.")
        elif q:
            note.setText(f"{len(rs):,} of {total:,} runs mention “{q}”.")
        else:
            note.setText(f"{total:,} runs, newest first. Kept for good in {gdl_log.folder()}.")
        if rs:
            runs_list.setCurrentRow(0)
        else:
            text.setPlainText("")

    def picked(row):
        if not (0 <= row < len(state["shown"])):
            return
        r = state["shown"][row]
        text.setPlainText(gdl_log.text_of(r))
        highlight()

    def highlight():
        q = search.text().strip()
        sels = []
        if q:
            fmt = QTextCharFormat()
            fmt.setBackground(QColor(theme.ACCENT))
            fmt.setForeground(QColor(theme.ON_ACCENT))
            doc = text.document()
            cur = QTextCursor(doc)
            first = None
            while len(sels) < 2000:
                cur = doc.find(q, cur, QTextDocument.FindFlags())
                if cur.isNull():
                    break
                sel = QTextEdit.ExtraSelection()
                sel.cursor = cur
                sel.format = fmt
                sels.append(sel)
                if first is None:
                    first = QTextCursor(cur)
            if first is not None:
                text.setTextCursor(first)
                text.centerCursor()
        text.setExtraSelections(sels)

    timer = QTimer(overlay)
    timer.setSingleShot(True)
    timer.setInterval(300)

    def do_search():
        q = search.text().strip()
        fill(gdl_log.search(state["all"], q) if q else state["all"])

    timer.timeout.connect(do_search)
    search.textChanged.connect(lambda _t: timer.start())
    runs_list.currentRowChanged.connect(picked)

    def open_current():
        it = runs_list.currentItem()
        r = it.data(ROLE) if it else None
        open_path(str(r.path if r else gdl_log.month_file()))

    open_file.clicked.connect(open_current)
    open_folder.clicked.connect(lambda: open_path(str(gdl_log.folder())))
    fill(state["all"])
    overlay.card.setFixedHeight(split.height() + 140)
    overlay.fit = lambda: None
    search.setFocus()
    return overlay.run()
