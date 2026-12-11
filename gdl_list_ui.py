"""The Bookmarks list: every file in an account's bookmarks, newest first, green when you have it and red when you
don't, to mark as downloaded or download from.

Scanning goes through all the bookmarks without downloading (it takes a few minutes for thousands) and the list is
kept, so it can be opened again later; Scan again refreshes it. What you have is worked out from everything the
app knows (gdl_known): the download history, the download folder, and your folders. It's shown again after every
change. Files found in folders are added to the history as the scan meets them.

Pick a row, then:
- Mark this and everything older as downloaded: everything from that row down is remembered (it won't download);
- Download everything newer, up to here: every red row from the top to that row downloads.
Several rows can be selected (Ctrl/Shift+click) to download or mark just those, or to take them out of the
history again."""
import json
import threading
import time

from PySide6.QtCore import QAbstractTableModel, QItemSelectionModel, QModelIndex, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QSizePolicy, QStyledItemDelegate,
                               QTableView, QVBoxLayout, QWidget)

import dialogs
import gdl_engine as ge
import gdl_log
import gdl_store as gs
import jobs
import paths
from pages_common import plural
from widgets import Segmented, button, label, line_edit

COLUMNS = ["#", "Status", "Found in", "File", "Author", "Tweet date"]
WHERE_TEXT = {"history": "Download history", "download folder": "Download folder", "your folders": "Your folders"}
TWITTER_EPOCH_MS = 1288834974657


def tweet_time(tweet):
    try:
        return ((int(tweet) >> 22) + TWITTER_EPOCH_MS) / 1000
    except (TypeError, ValueError):
        return None


def list_file(src):
    return paths.ensure(paths.place("data") / "Downloads" / "lists") / f"{src['id']}.json"


def load_list(src):
    try:
        d = json.loads(list_file(src).read_text(encoding="utf-8"))
        return d.get("when"), [tuple(r) for r in d.get("rows", [])]
    except (OSError, ValueError):
        return None, []


def save_list(src, rows):
    f = list_file(src)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({"when": time.time(), "url": (src.get("urls") or [""])[0], "rows": rows}),
                   encoding="utf-8")
    tmp.replace(f)


class ListModel(QAbstractTableModel):
    def __init__(self):
        super().__init__()
        self.rows = []          # (tweet, num, name, author)
        self.where = []         # per row: where it's known from, or None
        self.view = []          # the rows shown (indexes into rows), after the filter and search
        self.green = QColor(46, 160, 67, 55)
        self.red = QColor(218, 54, 51, 55)

    def set_rows(self, rows, where):
        self.beginResetModel()
        self.rows, self.where = rows, where
        self.view = list(range(len(rows)))
        self.endResetModel()

    def set_view(self, view):
        self.beginResetModel()
        self.view = view
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.view)

    def columnCount(self, parent=QModelIndex()):
        return len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return COLUMNS[section]
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        i = self.view[index.row()]
        tweet, num, name, author = self.rows[i]
        where = self.where[i] if i < len(self.where) else None
        c = index.column()
        if role == Qt.DisplayRole:
            if c == 0:
                return f"{i + 1:,}"
            if c == 1:
                return "✓ Have it" if where else "✗ Missing"
            if c == 2:
                return WHERE_TEXT.get(where, "")
            if c == 3:
                return name + (f"  (picture {num})" if num and num != "1" else "")
            if c == 4:
                return f"@{author}" if author else ""
            if c == 5:
                t = tweet_time(tweet)
                return time.strftime("%d %b %Y", time.localtime(t)).lstrip("0") if t else ""
        if role == Qt.BackgroundRole:
            return self.green if where else self.red
        if role == Qt.ForegroundRole and c == 1:
            return QColor(70, 200, 100) if where else QColor(240, 90, 90)
        if role == Qt.ToolTipRole:
            return f"Tweet {tweet}" + (f", picture {num}" if num else "") + ("\nDouble-click to open the tweet")
        if role == Qt.TextAlignmentRole and c == 0:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        return None


class Tint(QStyledItemDelegate):
    """Paints each row's green or red behind it (the theme's item style would cover the model's background)."""

    def paint(self, painter, option, index):
        colour = index.data(Qt.BackgroundRole)
        if colour is not None:
            painter.fillRect(option.rect, colour)
        super().paint(painter, option, index)


class BookmarksList(QWidget):
    """Shown in place of the Downloads options while open."""
    closed = Signal()

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.src = None
        self.known = None
        self.scanning = False
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        head = QHBoxLayout()
        self.title = label("Bookmarks list", "heading")
        head.addWidget(self.title)
        self.info = label("", "muted")
        self.info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        head.addWidget(self.info, 1)
        self.scan_btn = button("Scan the whole list", "primary", tip="Go through all the bookmarks without "
                               "downloading anything (a few minutes for thousands)")
        self.scan_btn.clicked.connect(self.scan)
        head.addWidget(self.scan_btn)
        back = button("Back to options", "ghost")
        back.clicked.connect(self.closed.emit)
        head.addWidget(back)
        v.addLayout(head)

        bar = QHBoxLayout()
        self.filter = Segmented([("all", "All"), ("missing", "Missing"), ("have", "Have")], "all")
        self.filter.changed.connect(lambda _v: self.apply_filter())
        bar.addWidget(self.filter)
        self.search = line_edit("", "Search names and authors")
        self.search.setMinimumWidth(220)
        self.search.setMaximumWidth(300)
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        bar.addWidget(self.search)
        self.next_btn = button("Next missing ↓", "ghost", tip="Jump to the next red row below (N; Shift+N goes up)")
        self.next_btn.clicked.connect(lambda: self.jump(1))
        bar.addWidget(self.next_btn)
        bar.addStretch(1)
        self.counts = label("", "caption")
        bar.addWidget(self.counts)
        v.addLayout(bar)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(250)
        self._search_timer.timeout.connect(self.apply_filter)

        self.model = ListModel()
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(24)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        hh = self.table.horizontalHeader()
        for c, w in enumerate((70, 90, 130, 300, 170, 110)):
            self.table.setColumnWidth(c, w)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setItemDelegate(Tint(self.table))
        self.table.doubleClicked.connect(self._open_tweet)
        self.table.selectionModel().selectionChanged.connect(lambda *_a: self._selection_changed())
        v.addWidget(self.table, 1)

        acts = QHBoxLayout()
        self.sel_info = label("Pick a row.", "muted", wrap=True)
        self.sel_info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        acts.addWidget(self.sel_info, 1)
        self.mark_older = button("Mark this and everything older as downloaded",
                                 tip="Everything from the picked row down is remembered as downloaded")
        self.mark_older.clicked.connect(self.mark_from_here)
        self.dl_newer = button("Download everything newer, up to here", "primary",
                               tip="Every red row from the top down to the picked row downloads")
        self.dl_newer.clicked.connect(self.download_to_here)
        acts.addWidget(self.mark_older)
        acts.addWidget(self.dl_newer)
        v.addLayout(acts)
        acts2 = QHBoxLayout()
        acts2.addStretch(1)
        self.dl_sel = button("Download selected", "ghost")
        self.dl_sel.clicked.connect(self.download_selected)
        self.mark_sel = button("Mark selected as downloaded", "ghost")
        self.mark_sel.clicked.connect(self.mark_selected)
        self.forget_sel = button("Mark selected as not downloaded", "ghost",
                                 tip="Take them out of the download history. Files that are in your folders still "
                                     "count as downloaded.")
        self.forget_sel.clicked.connect(self.forget_selected)
        for b in (self.dl_sel, self.mark_sel, self.forget_sel):
            acts2.addWidget(b)
        v.addLayout(acts2)
        self._selection_changed()

    # ----- opening -----
    def open(self, src):
        self.src = src
        self.title.setText(f"Bookmarks list · {gs.title(src)}")
        when, rows = load_list(src)
        self.when = when
        self.model.set_rows(rows, [None] * len(rows))
        self.scan_btn.setText("Scan again" if rows else "Scan the whole list")
        self._update_info()
        self.recheck()

    def recheck(self, reread_folders=True):
        """Work out again what you have (in the background: listing folders can take a moment)."""
        if self.src is None:
            return
        src = self.src
        hist = gs.history_file(src) if ge.options(src)["history"] else None
        self.counts.setText("Checking what you have…")

        def work():
            try:
                if reread_folders or self.known is None:
                    known = ge.knowledge(src, hist)
                else:
                    known = self.known
                    import gdl_known as gk
                    known.keys = gk.history_keys(hist)
            except Exception as exc:
                known = exc
            self.page.app.on_main(lambda: self._known_ready(src, known))
        threading.Thread(target=work, daemon=True).start()

    def _known_ready(self, src, known):
        if src is not self.src:
            return
        if isinstance(known, Exception):
            self.counts.setText(f"Couldn't check what you have: {known}")
            return
        self.known = known
        self._recolour()

    def _recolour(self):
        if self.known is None:
            return
        k = self.known
        where = [k.where(name, tweet, num) for tweet, num, name, _a in self.model.rows]
        sel = self._selected_rows()
        top = self.table.rowAt(0)
        self.model.where = where
        self.apply_filter(keep=(sel, top))
        self._update_info()

    def _update_info(self):
        rows = self.model.rows
        if not rows:
            self.info.setText("Not scanned yet: Scan the whole list goes through all the bookmarks without "
                              "downloading anything.")
            self.counts.setText("")
            return
        tweets = len({r[0] for r in rows})
        when = time.strftime("%d %b %Y, %H:%M", time.localtime(self.when)).lstrip("0") if self.when else "now"
        self.info.setText(f"{len(rows):,} files in {tweets:,} tweets · scanned {when}")
        have = sum(1 for w in self.model.where if w)
        if self.known is not None:
            self.counts.setText(f"{have:,} you have · {len(rows) - have:,} missing")

    def apply_filter(self, keep=None):
        mode = self.filter.value()
        q = self.search.text().strip().lower()
        rows, where = self.model.rows, self.model.where
        view = []
        for i, (tweet, _n, name, author) in enumerate(rows):
            w = where[i] if i < len(where) else None
            if mode == "missing" and w:
                continue
            if mode == "have" and not w:
                continue
            if q and q not in name.lower() and q not in (author or "").lower() and q != tweet:
                continue
            view.append(i)
        self.model.set_view(view)
        if keep:
            sel, _top = keep
            pos = {r: k for k, r in enumerate(view)}
            sm = self.table.selectionModel()
            first = None
            for r in sel:
                if r in pos:
                    idx = self.model.index(pos[r], 0)
                    sm.select(idx, QItemSelectionModel.Select | QItemSelectionModel.Rows)
                    first = idx if first is None else first
            if first is not None:
                self.table.scrollTo(first, QAbstractItemView.PositionAtCenter)
        self._selection_changed()

    # ----- selection -----
    def _selected_rows(self):
        """Selected rows as indexes into the whole list, top to bottom."""
        rs = {self.model.view[i.row()] for i in self.table.selectionModel().selectedRows()
              if i.row() < len(self.model.view)}
        return sorted(rs)

    def _picked(self):
        """The row actions start from: the current row (or the first selected)."""
        cur = self.table.currentIndex()
        if cur.isValid() and cur.row() < len(self.model.view):
            return self.model.view[cur.row()]
        sel = self._selected_rows()
        return sel[0] if sel else None

    def _missing(self, idxs):
        return [i for i in idxs if not self.model.where[i]]

    def _selection_changed(self):
        sel = self._selected_rows()
        p = self._picked()
        ready = self.known is not None and not self.scanning and bool(self.model.rows)
        for b in (self.mark_older, self.dl_newer):
            b.setEnabled(ready and p is not None)
        for b in (self.dl_sel, self.mark_sel, self.forget_sel):
            b.setEnabled(ready and bool(sel))
        if p is None:
            self.sel_info.setText("Pick a row, or select several.")
            return
        n = len(self.model.rows)
        older = self._missing(range(p, n))
        newer = self._missing(range(0, p + 1))
        tweet, _num, name, author = self.model.rows[p]
        t = tweet_time(tweet)
        date = time.strftime("%d %b %Y", time.localtime(t)).lstrip("0") if t else ""
        txt = (f"Row {p + 1:,}: {name}" + (f" by @{author}" if author else "") + (f", {date}" if date else "") +
               f". From here down: {len(older):,} missing. From the top to here: {len(newer):,} missing.")
        if len(sel) > 1:
            txt += f" {len(sel):,} selected ({len(self._missing(sel)):,} missing)."
        self.sel_info.setText(txt)

    def jump(self, step):
        view, where = self.model.view, self.model.where
        cur = self.table.currentIndex().row()
        k = cur + step
        while 0 <= k < len(view):
            if not where[view[k]]:
                idx = self.model.index(k, 0)
                self.table.setCurrentIndex(idx)
                self.table.selectRow(k)
                self.table.scrollTo(idx, QAbstractItemView.PositionAtCenter)
                return True
            k += step
        self.page.app.toast("No more missing files " + ("below." if step > 0 else "above."), "info")
        return True

    def _open_tweet(self, index):
        i = self.model.view[index.row()]
        QDesktopServices.openUrl(QUrl(f"https://x.com/i/status/{self.model.rows[i][0]}"))

    # ----- scanning -----
    def scan(self):
        if self.scanning or self.src is None:
            return
        if ge.find_exe() is None:
            import gdl_ui
            gdl_ui.setup(self.page.app)
            return
        src = json.loads(json.dumps(self.src))
        hist = gs.history_file(src) if ge.options(src)["history"] else None
        self.scanning = True
        self._selection_changed()
        self.model.set_rows([], [])
        self.known = None
        buf, rows, where = [], [], []
        lock = threading.Lock()
        page = self.page

        def flush():
            with lock:
                batch = buf[:]
                buf.clear()
            if not batch or self.src is None or self.src.get("id") != src.get("id"):
                return
            self.model.beginInsertRows(QModelIndex(), len(self.model.rows), len(self.model.rows) + len(batch) - 1)
            for r, w in batch:
                self.model.rows.append(r)
                self.model.where.append(w)
                self.model.view.append(len(self.model.rows) - 1)
            self.model.endInsertRows()
            self.info.setText(f"Scanning… {len(self.model.rows):,} files so far")

        timer = QTimer(self)
        timer.setInterval(500)
        timer.timeout.connect(flush)
        timer.start()

        def job(log, progress):
            page._account(src, log, progress)
            log(f"{gs.title(src)}: scanning the whole list (nothing downloads).")
            known = ge.knowledge(src, hist, progress, log)

            def on_line(line, w):
                r = (line.tweet, line.num, line.name, line.author)
                with lock:
                    rows.append(r)
                    where.append(w)
                    buf.append((r, w))
            rep, _order = ge.scan(src, hist, known, log, progress, on_line=on_line, full=True)
            save_list(src, rows)
            missing = sum(1 for w in where if not w)
            return {"summary": f"{len(rows):,} files in the list, {missing:,} missing", "known": known}

        def done(j):
            timer.stop()
            flush()
            self.scanning = False
            res = j.result if isinstance(j.result, dict) else {}
            if self.src is not None and self.src.get("id") == src.get("id"):
                self.known = res.get("known") or self.known
                self.when = time.time()
                self.scan_btn.setText("Scan again")
                self._recolour()

        def failed(j):
            timer.stop()
            flush()
            self.scanning = False
            self._selection_changed()
            if not isinstance(j.error, jobs.JobStopped):
                dialogs.error("Couldn't scan the list", str(j.error))
        t = f"Scanning the bookmarks list of {gs.title(src)}"
        page.app.start(jobs.Job(t, gdl_log.recorded(t, job), short="Scanning list", own_log=True, done=done,
                                failed=failed))

    # ----- marking -----
    def _keys(self, idxs):
        return [ge.twitter_entry(self.model.rows[i][0], self.model.rows[i][1] or "1") for i in idxs
                if self.model.rows[i][0]]

    def _mark(self, idxs, what):
        idxs = self._missing(idxs)
        if not idxs:
            self.page.app.toast("Those are all downloaded already.", "info")
            return
        if len(idxs) > 20 and not dialogs.ask(f"Mark {plural(len(idxs), 'file')} as downloaded?",
                                              f"{what} They're remembered in the download history and won't "
                                              "download. (You can take them out again with Mark selected as not "
                                              "downloaded.)", "Mark as downloaded", icon_name="download"):
            return
        n = self.known.remember(self._keys(idxs))
        gdl_log.note(f"Marked as downloaded in the Bookmarks list of {gs.title(self.src)}",
                     f"{what} {plural(n, 'file')}: " + ", ".join(self.model.rows[i][2] for i in idxs[:200]) +
                     ("…" if len(idxs) > 200 else ""))
        self._recolour()
        self.page.refresh_history()

    def mark_from_here(self):
        p = self._picked()
        if p is not None:
            self._mark(list(range(p, len(self.model.rows))), f"From row {p + 1:,} down.")

    def mark_selected(self):
        self._mark(self._selected_rows(), "Selected rows.")

    def forget_selected(self):
        idxs = [i for i in self._selected_rows() if self.model.where[i] == "history"]
        if not idxs:
            self.page.app.toast("None of those are in the download history (files found in your folders still "
                                "count as downloaded).", "info")
            return
        if not dialogs.ask(f"Mark {plural(len(idxs), 'file')} as not downloaded?",
                           "They're taken out of the download history, so they download next time they're "
                           "reached.", "Mark as not downloaded", kind="danger", icon_name="download"):
            return
        n = self.known.forget(self._keys(idxs))
        gdl_log.note(f"Marked as not downloaded in the Bookmarks list of {gs.title(self.src)}",
                     f"{plural(n, 'file')}: " + ", ".join(self.model.rows[i][2] for i in idxs[:200]))
        self.recheck(reread_folders=False)
        self.page.refresh_history()

    # ----- downloading -----
    def download_to_here(self):
        p = self._picked()
        if p is not None:
            self._download(list(range(0, p + 1)), f"from the top down to row {p + 1:,}")

    def download_selected(self):
        self._download(self._selected_rows(), "selected")

    def _download(self, idxs, what):
        idxs = self._missing(idxs)
        if not idxs:
            self.page.app.toast("Those are all downloaded already.", "info")
            return
        if len(idxs) > 20 and not dialogs.ask(f"Download {plural(len(idxs), 'file')}?",
                                              f"Every missing file {what}. Anything you have is skipped.",
                                              f"Download {len(idxs):,}", icon_name="download"):
            return
        src = json.loads(json.dumps(self.src))
        hist = gs.history_file(src) if ge.options(src)["history"] else None
        rows = self.model.rows
        lines = [ge.Line("N", rows[i][2], rows[i][0], rows[i][1], "twitter", rows[i][3]) for i in idxs]
        order = []
        for tweet, *_r in rows:
            if tweet and (not order or order[-1] != tweet):
                order.append(tweet)
        page = self.page

        class Events:
            def started(self, name):
                pass

            def finished(self, path):
                page.app.on_main(lambda: page._file_arrived(path))

            def status(self, text):
                pass

        def job(log, progress):
            page._account(src, log, progress)
            log(f"{gs.title(src)}: downloading {plural(len(lines), 'file')} {what} from the Bookmarks list.")
            rep = ge.download(src, hist, lines, order, log, progress, Events())
            return {"summary": f"{plural(len(rep.done), 'file')} downloaded" +
                    (f", {len(rep.failed)} failed" if rep.failed else ""), "folder": ge.options(src)["folder"]}

        def done(_j):
            self.recheck(reread_folders=False)
            page.refresh_history()

        t = f"Downloading {plural(len(lines), 'file')} from the Bookmarks list of {gs.title(src)}"
        page.files.clear()
        page.run_files = []
        page.run_folder = ge.options(src)["folder"]
        page.app.start(jobs.Job(t, gdl_log.recorded(t, job), short="Downloading", own_log=True, done=done,
                                failed=lambda j: (done(j), None if isinstance(j.error, jobs.JobStopped) else
                                                  dialogs.error("Couldn't download", str(j.error)))))

    # ----- keys -----
    def key_event(self, key, mods):
        if key == Qt.Key_N:
            return self.jump(-1 if mods & Qt.ShiftModifier else 1)
        if key == Qt.Key_Escape:
            self.closed.emit()
            return True
        return False
