"""Duplicate images: find exact copies, resized or re-saved copies, crops and similar pictures, compare them in a
big viewer, tick the ones to go, then recycle them, move them, or move each group into its own folder.

Folders: add any number. Each shows its subfolders with ticks: untick a subfolder to leave it (and what's inside)
out. Search anywhere, only inside each added folder, or only between different added folders. The folders, the
left-out subfolders and the last results are remembered between runs.

Nothing is ever deleted for good: recycling uses the Recycle Bin, and moves go in the Moves log (Ctrl+Z)."""
import os
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QHeaderView,
                               QSlider, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

import dialogs
import fileops
import icons
import image_dupes as idp
import image_viewer as iv
import jobs
import paths
import settings
import theme
from app_pages import Box, splitter
from pages_common import plural
from widgets import FlexRow, Page, button, label, lead, tool_row, toolbar

ROLE = Qt.UserRole


def short_note(note):
    """"Smaller (960 × 540)" → "Smaller": the size has its own column."""
    import re
    return re.sub(r"\s*\(\d+\s*×\s*\d+\)", "", note or "")
KIND_LABELS = [("exact", "Exact copies"), ("resized", "Resized / re-saved"), ("cropped", "Cropped"),
               ("similar", "Similar")]


class NoWheelSlider(QSlider):
    def wheelEvent(self, event):
        event.ignore()


def _results_file():
    return paths.ensure(paths.place("data")) / "image_duplicates.json"


class ImageDupesPage(Page):
    title = "Duplicate images"
    subtitle = ("Find exact copies, resized or re-saved copies, crops and similar pictures. Compare them, tick the "
                "ones to go, then recycle or move them.")
    key = "imgdup"
    icon = "dupe_img"
    own_keys = ("Duplicate images", [
        ("PgUp PgDn", "Previous or next group"), ("X", "Tick or untick the picture shown (Hold, Sequence)"),
        ("Ctrl+1–9", "Tick or untick picture 1–9 of the group"), ("Q W E R", "Hold, Split, Side by side, Sequence"),
        ("← →", "Next or previous picture (Hold, Split, Sequence)"), ("Space (hold)", "Show the reference (Hold)"),
        ("Wheel / Ctrl+wheel", "Zoom every picture / just one"), ("Drag / Ctrl+drag", "Pan every picture / just one"),
        ("0 / 1", "Fit / own pixels at 100%"), ("H, then F", "Just the pictures, then full screen"),
        ("Ctrl+A", "Tick every picture but the best in each group")])

    def build(self):
        s = settings.load()
        self.roots = [r for r in s.get("imgdup_roots", []) if r]
        self.omit = set(s.get("imgdup_omit", []))
        self.groups = []
        self.ticked = set()
        self.group_index = -1
        saved = fileops.read_json(_results_file(), {})
        if isinstance(saved, dict):
            self.groups = [g for g in saved.get("groups", []) if isinstance(g, dict)]
            self.ticked = set(saved.get("ticked", []))
            self._drop_missing()

        # toolbar
        bar, rows = toolbar()
        row = tool_row()
        self.add_btn = add = button("Add folder…", icon=icons.icon("folder", theme.TEXT, 16))
        add.clicked.connect(self.choose_folder)
        row.addWidget(add)
        row.addWidget(label("Look", "muted"))
        self.scope = QComboBox()
        for k, t in (("all", "anywhere (within and across folders)"), ("within", "only inside each folder"),
                     ("between", "only between different folders")):
            self.scope.addItem(t, k)
        self.scope.setCurrentIndex(max(0, self.scope.findData(s.get("imgdup_scope", "all"))))
        self.scope.currentIndexChanged.connect(lambda _i: settings.save({"imgdup_scope": self.scope.currentData()}))
        row.addWidget(self.scope)
        row.addStretch(1)
        self.find_btn = button("Find duplicates", "primary", icons.icon("search", theme.ON_ACCENT, 16))
        self.find_btn.clicked.connect(self.find)
        row.addWidget(self.find_btn)
        rows.addLayout(row)
        row2 = tool_row()
        row2.addWidget(label("Find", "muted"))
        self.kinds = {}
        on = set(s.get("imgdup_kinds", ["exact", "resized", "cropped", "similar"]))
        for k, t in KIND_LABELS:
            cb = QCheckBox(t)
            cb.setChecked(k in on)
            cb.toggled.connect(self._kinds_changed)
            self.kinds[k] = cb
            row2.addWidget(cb)
        row2.addSpacing(12)
        row2.addWidget(label("At least", "muted"))
        self.sim = NoWheelSlider(Qt.Horizontal)
        self.sim.setRange(50, 100)
        self.sim.setValue(int(s.get("imgdup_min", 90)))
        self.sim.setFixedWidth(180)
        self.sim.valueChanged.connect(self._sim_changed)
        row2.addWidget(self.sim)
        self.sim_label = label("", "value")
        self.sim_label.setMinimumWidth(80)
        row2.addWidget(self.sim_label)
        self.sim_note = label("", "caption")
        row2.addWidget(self.sim_note, 1)
        rows.addLayout(row2)
        self.body.addWidget(bar)
        self.panels.append(bar)
        self._sim_changed(self.sim.value())

        # left: folders with subfolder ticks
        self.folders_box = Box("Folders", "untick to leave out", min_w=220, scroll=False)  # as tall as its folders
        self.ftree = QTreeWidget()
        self.ftree.setHeaderHidden(True)
        self.ftree.setColumnCount(2)
        self.ftree.setFrameShape(QFrame.NoFrame)
        self.ftree.setTextElideMode(Qt.ElideMiddle)
        self.ftree.itemChanged.connect(self._folder_ticked)
        self.ftree.itemExpanded.connect(self._expand)
        self.ftree.itemExpanded.connect(lambda _i: QTimer.singleShot(0, self._fit_folders))
        self.ftree.itemCollapsed.connect(lambda _i: QTimer.singleShot(0, self._fit_folders))
        self.ftree.itemClicked.connect(self._folder_clicked)
        self.ftree.header().setStretchLastSection(False)
        self.ftree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.ftree.setColumnWidth(1, 22)
        self.folders_box.v.addWidget(self.ftree)
        self.folders_note = label("", "caption", wrap=True)
        self.folders_box.v.addWidget(self.folders_note)

        # middle: groups
        self.groups_box = Box("Duplicates", min_w=300)
        self.gtree = QTreeWidget()
        self.gtree.setColumnCount(4)
        self.gtree.setHeaderLabels(["Picture", "What it is", "Size", "Folder"])
        self.gtree.setFrameShape(QFrame.NoFrame)
        self.gtree.setRootIsDecorated(True)
        self.gtree.setUniformRowHeights(True)
        self.gtree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.gtree.setTextElideMode(Qt.ElideMiddle)
        self.gtree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        for c, w in ((1, 128), (2, 138), (3, 70)):
            self.gtree.header().setSectionResizeMode(c, QHeaderView.Interactive)
            self.gtree.setColumnWidth(c, w)
        self.gtree.header().setStretchLastSection(False)
        self.gtree.header().setMinimumSectionSize(50)
        self.gtree.currentItemChanged.connect(self._group_picked)
        self.gtree.itemChanged.connect(self._item_ticked)
        self.groups_box.v.addWidget(self.gtree, 1)
        picks = FlexRow(spacing=theme.GAP - 2)
        picks.setSpacing(6)
        worse = button("Tick the worse ones", tip="In every group, tick all but the best (Ctrl+A)")
        worse.clicked.connect(lambda: self.auto_tick("worse"))
        better = button("Tick the best ones", "ghost", tip="In every group, tick only the best")
        better.clicked.connect(lambda: self.auto_tick("best"))
        none = button("Untick all", "ghost")
        none.clicked.connect(lambda: self.auto_tick("none"))
        for w in (worse, better, none):
            picks.addWidget(w)
        picks.addStretch(1)
        self.groups_box.v.addLayout(picks)
        acts = FlexRow(spacing=theme.GAP - 2)
        acts.setSpacing(6)
        self.recycle_btn = button("Recycle ticked", "danger", icons.icon("trash", theme.ON_ACCENT, 16))
        self.recycle_btn.clicked.connect(self.recycle)
        self.move_btn = button("Move ticked to…")
        self.move_btn.clicked.connect(self.move)
        self.groups_btn = button("Move groups to folders…", "ghost",
                                 tip="Each group (every picture in it) goes into its own folder inside the one you choose")
        self.groups_btn.clicked.connect(self.move_groups)
        for w in (self.recycle_btn, self.move_btn, self.groups_btn):
            acts.addWidget(w)
        acts.addStretch(1)
        self.groups_box.v.addLayout(acts)
        self.summary = label("", "caption", wrap=True)
        self.groups_box.v.addWidget(self.summary)

        # right: the big viewer
        self.viewer = iv.Viewer(extra_head=self._pane_extra)
        # the folders take the height they need (up to about seven rows); the groups get the rest
        self.left = QWidget()
        lv = QVBoxLayout(self.left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(theme.GAP)
        lv.addWidget(self.folders_box)
        lv.addWidget(self.groups_box, 1)
        self.cols = splitter("imgdup_cols", Qt.Horizontal, [self.left, self.viewer], [600, 900])
        self.body.addWidget(self.cols, 1)
        self.panels.append(self.left)
        self.fill_folders()
        self.fill_groups()

    # ----- settings -----
    def _kinds_changed(self, *_a):
        settings.save({"imgdup_kinds": [k for k, cb in self.kinds.items() if cb.isChecked()]})
        self._sim_changed(self.sim.value())

    def _sim_changed(self, v):
        self.sim_label.setText(f"{v}% alike")
        notes = {100: "only pixel-perfect matches", 95: "near-identical: re-saves and resizes",
                 90: "the same picture, lightly edited", 80: "clearly the same picture",
                 70: "close variations", 60: "loosely alike", 50: "very loose: expect false matches"}
        self.sim_note.setText(next(t for k, t in sorted(notes.items(), reverse=True) if v >= k))
        settings.save({"imgdup_min": v})

    # ----- folders -----
    def choose_folder(self):
        chosen = QFileDialog.getExistingDirectory(self, "Add a folder of pictures",
                                                  settings.load().get("imgdup_last_dir", ""))
        if chosen:
            settings.save({"imgdup_last_dir": str(Path(chosen).parent)})
            self.add_roots([chosen])

    def add_roots(self, folders):
        for f in folders:
            f = str(Path(f))
            if Path(f).is_dir() and f not in self.roots:
                self.roots.append(f)
        self._save_folders()
        self.fill_folders()

    def _save_folders(self):
        settings.save({"imgdup_roots": self.roots, "imgdup_omit": sorted(self.omit)})

    def fill_folders(self):
        self.ftree.blockSignals(True)
        self.ftree.clear()
        bold = self.ftree.font()
        bold.setBold(True)
        for root in self.roots:
            it = QTreeWidgetItem([Path(root).name or root, "×"])
            it.setToolTip(0, root)
            it.setToolTip(1, "Take this folder off the list (nothing on disk changes)")
            it.setData(0, ROLE, root)
            it.setFont(0, bold)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(0, Qt.Unchecked if root in self.omit else Qt.Checked)
            it.setIcon(0, icons.icon("folder", theme.SEC, 14))
            self.ftree.addTopLevelItem(it)
            self._add_children(it, root)
            it.setExpanded(True)
        self.ftree.blockSignals(False)
        left = sum(1 for o in self.omit if any(o.startswith(r) for r in self.roots))
        self.folders_note.setText(
            (f"{plural(len(self.roots), 'folder')}" + (f", {plural(left, 'subfolder')} left out" if left else "") +
             ". Untick a folder to leave it out; × takes it off the list.") if self.roots else
            "Add folders (or drop them here). Their subfolders are included unless you untick them.")
        QTimer.singleShot(0, self._fit_folders)
        self._summary()

    def _fit_folders(self):
        """The folders list is as tall as its rows, up to seven (then it scrolls)."""
        from PySide6.QtWidgets import QTreeWidgetItemIterator
        rows = 0
        it = QTreeWidgetItemIterator(self.ftree, QTreeWidgetItemIterator.NotHidden)
        while it.value() is not None:
            item = it.value()
            parent = item.parent()
            if parent is None or parent.isExpanded():
                rows += 1
            it += 1
        self.ftree.setVisible(rows > 0)
        if rows:
            rh = max(self.ftree.sizeHintForRow(0), theme.ROW_H)
            self.ftree.setFixedHeight(min(rows, 7) * rh + 4)

    def _add_children(self, parent, folder):
        try:
            subs = sorted((p for p in Path(folder).iterdir() if p.is_dir() and not p.name.startswith(".")),
                          key=lambda p: p.name.lower())
        except OSError:
            subs = []
        for sub in subs:
            ch = QTreeWidgetItem([sub.name, ""])
            ch.setData(0, ROLE, str(sub))
            ch.setToolTip(0, str(sub))
            ch.setFlags(ch.flags() | Qt.ItemIsUserCheckable)
            ch.setCheckState(0, Qt.Unchecked if str(sub) in self.omit else Qt.Checked)
            if self._omitted_above(str(sub)):
                ch.setDisabled(True)
            parent.addChild(ch)
            try:
                if any(p.is_dir() for p in sub.iterdir()):
                    ch.addChild(QTreeWidgetItem(["…", ""]))  # filled in when opened
            except OSError:
                pass

    def _omitted_above(self, path):
        p = Path(path).parent
        while True:
            if str(p) in self.omit:
                return True
            if p.parent == p:
                return False
            p = p.parent

    def _expand(self, item):
        if item.childCount() == 1 and item.child(0).data(0, ROLE) is None:
            self.ftree.blockSignals(True)
            item.takeChild(0)
            self._add_children(item, item.data(0, ROLE))
            self.ftree.blockSignals(False)

    def _folder_ticked(self, item, column):
        path = item.data(0, ROLE)
        if not path or column != 0:
            return
        if item.checkState(0) == Qt.Checked:
            self.omit.discard(path)
        else:
            self.omit.add(path)
        self._save_folders()
        self.ftree.blockSignals(True)

        def walk(it, disabled):
            for k in range(it.childCount()):
                ch = it.child(k)
                if ch.data(0, ROLE):
                    ch.setDisabled(disabled)
                    walk(ch, disabled or ch.checkState(0) != Qt.Checked)
        walk(item, item.checkState(0) != Qt.Checked)
        self.ftree.blockSignals(False)

    def _folder_clicked(self, item, column):
        if column == 1 and item.parent() is None:
            root = item.data(0, ROLE)
            self.roots = [r for r in self.roots if r != root]
            self.omit = {o for o in self.omit if not o.startswith(root)}
            self._save_folders()
            self.fill_folders()

    # ----- finding -----
    def find(self):
        roots = [r for r in self.roots if r not in self.omit and Path(r).is_dir()]
        if not roots:
            dialogs.info("Add a folder first", "Add the folders to look through (and leave them ticked).",
                         icon_name="folder")
            return
        kinds = {k for k, cb in self.kinds.items() if cb.isChecked()}
        if not kinds:
            dialogs.info("Choose what to find", "Tick at least one of Exact copies, Resized, Cropped or Similar.",
                         icon_name="info")
            return
        scope = self.scope.currentData()
        if scope == "between" and len(roots) < 2:
            dialogs.info("Add another folder", "Only between different folders needs two or more folders.",
                         icon_name="folder")
            return
        omit = sorted(self.omit)
        self.app.start(jobs.Job("Finding duplicate images", self._find_job, roots, omit, kinds, self.sim.value(),
                                scope, short="Finding duplicates", own_log=True, done=self._found,
                                failed=lambda j: dialogs.error("Couldn't finish", str(j.error))))

    def _find_job(self, roots, omit, kinds, min_sim, scope, log, progress):
        groups = idp.find(roots, omit, kinds, min_sim, scope, log, progress)
        return {"summary": f"{plural(len(groups), 'group')} of duplicates", "groups": groups}

    def _found(self, job):
        if job.finished != "done":
            return
        self.groups = job.result["groups"]
        self.ticked = set()
        self.group_index = -1
        self._save_results()
        self.fill_groups()
        if not self.groups:
            self.app.toast("No duplicates found.", "info")

    def _save_results(self):
        try:
            fileops.write_json(_results_file(), {"groups": self.groups, "ticked": sorted(self.ticked)})
        except OSError:
            pass

    def _drop_missing(self):
        out = []
        for g in self.groups:
            items = [i for i in g.get("items", []) if Path(i["path"]).exists()]
            if len(items) >= 2:
                g = dict(g, items=items, best=0)
                out.append(g)
        self.groups = out
        alive = {i["path"] for g in self.groups for i in g["items"]}
        self.ticked &= alive

    # ----- the groups list -----
    def fill_groups(self, keep=None):
        self.gtree.blockSignals(True)
        self.gtree.clear()
        for n, g in enumerate(self.groups):
            kinds = ", ".join({"exact": "exact", "resized": "resized", "cropped": "cropped",
                               "similar": "similar"}[k] for k in g.get("kinds", []))
            top = QTreeWidgetItem([f"Group {n + 1} · {len(g['items'])} pictures", kinds, "", ""])
            top.setData(0, ROLE, ("group", n))
            f = top.font(0)
            f.setBold(True)
            top.setFont(0, f)
            self.gtree.addTopLevelItem(top)
            top.setText(0, f"Group {n + 1} · {len(g['items'])} pictures · {kinds}")
            top.setText(1, "")
            top.setFirstColumnSpanned(True)
            for k, it in enumerate(g["items"]):
                row = QTreeWidgetItem([Path(it["path"]).name,
                                       short_note(it["note"]) + (f" · {it['similarity']:.0f}%" if it["relation"] not in
                                                     ("best", "exact") else ""),
                                       f"{it['w']}×{it['h']}  {fileops.human_size(it['size'])}",
                                       str(Path(it["path"]).parent)])
                row.setData(0, ROLE, ("item", n, k))
                row.setToolTip(0, it["path"])
                row.setFlags(row.flags() | Qt.ItemIsUserCheckable)
                row.setCheckState(0, Qt.Checked if it["path"] in self.ticked else Qt.Unchecked)
                if k == 0:
                    from PySide6.QtGui import QColor
                    row.setForeground(1, QColor(theme.accent_of(self)))
                top.addChild(row)
            top.setExpanded(True)
        self.gtree.blockSignals(False)
        self._summary()
        if self.groups:
            k = keep if keep is not None else max(0, self.group_index)
            self.open_group(min(k, len(self.groups) - 1))
        else:
            self.group_index = -1
            self.viewer.set_empty("Add folders and press Find duplicates. Groups show here, each with its best "
                                  "picture marked; pick one to compare its pictures." if not self.roots else
                                  "No duplicates to show. Press Find duplicates to look.", intro=not self.roots)

    def _summary(self):
        n = len(self.ticked)
        size = sum(i["size"] for g in self.groups for i in g["items"] if i["path"] in self.ticked)
        self.summary.setText(f"{plural(len(self.groups), 'group')}, {sum(len(g['items']) for g in self.groups):,} "
                             f"pictures. {n:,} ticked ({fileops.human_size(size)})." if self.groups else "")
        for b in (self.recycle_btn, self.move_btn):
            b.setEnabled(n > 0)
        # the next step: add folders, then Find, then recycle the ticked (the danger button)
        lead(self.add_btn, not self.roots, "folder")
        lead(self.find_btn, bool(self.roots) and not self.groups, "search")
        self.find_btn.setEnabled(bool(self.roots))
        self.find_btn.setText("Find again" if self.groups else "Find duplicates")
        self.recycle_btn.setText(f"Recycle {n:,} ticked" if n else "Recycle ticked")
        self.move_btn.setText(f"Move {n:,} ticked to…" if n else "Move ticked to…")
        self.groups_btn.setEnabled(bool(self.groups))

    def _group_picked(self, item, _prev):
        data = item.data(0, ROLE) if item else None
        if not data:
            return
        if data[1] != self.group_index:
            self.open_group(data[1], select=False)
        if data[0] == "item":
            self.viewer.show_index(data[2])

    def open_group(self, n, select=True):
        self.group_index = n
        g = self.groups[n]
        infos = [iv.info(i["path"]) for i in g["items"]]
        notes = {k: (i["note"] if i["relation"] == "best" else
                     short_note(i["note"]) + (f" · {i['similarity']:.0f}%" if i["relation"] not in ("exact",)
                                              else ""))
                 for k, i in enumerate(g["items"]) if k}
        self.viewer.set_items(infos, best=0, notes=notes)
        if select:
            top = self.gtree.topLevelItem(n)
            if top is not None and self.gtree.currentItem() is not top:
                self.gtree.blockSignals(True)
                self.gtree.setCurrentItem(top)
                self.gtree.scrollToItem(top, QAbstractItemView.PositionAtTop)
                self.gtree.blockSignals(False)

    def _pane_extra(self, pane, k):
        """A tick box under each picture's details, in step with the list."""
        if not (0 <= self.group_index < len(self.groups)):
            return
        path = self.groups[self.group_index]["items"][k]["path"]
        cb = QCheckBox("Ticked to go" if path in self.ticked else "Keep")
        cb.setChecked(path in self.ticked)
        cb.setToolTip(f"Tick to recycle or move it (Ctrl+{k + 1})")
        cb.toggled.connect(lambda on, p=path: self.set_tick(p, on))
        pane.extra.addWidget(cb)
        pane.extra.addStretch(1)

    def _item_ticked(self, item, column):
        data = item.data(0, ROLE)
        if not data or data[0] != "item" or column != 0:
            return
        path = self.groups[data[1]]["items"][data[2]]["path"]
        self.set_tick(path, item.checkState(0) == Qt.Checked, from_list=True)

    def set_tick(self, path, on, from_list=False):
        (self.ticked.add if on else self.ticked.discard)(path)
        if not from_list:
            self.gtree.blockSignals(True)
            for n, g in enumerate(self.groups):
                for k, it in enumerate(g["items"]):
                    if it["path"] == path:
                        top = self.gtree.topLevelItem(n)
                        if top is not None:
                            top.child(k).setCheckState(0, Qt.Checked if on else Qt.Unchecked)
            self.gtree.blockSignals(False)
        if 0 <= self.group_index < len(self.groups):
            for k, pane in enumerate(self.viewer.panes):
                idx = k if self.viewer.mode == "side" else self.viewer.current
                if idx < len(self.groups[self.group_index]["items"]) and \
                        self.groups[self.group_index]["items"][idx]["path"] == path:
                    for i in range(pane.extra.count()):
                        w = pane.extra.itemAt(i).widget()
                        if isinstance(w, QCheckBox):
                            w.blockSignals(True)
                            w.setChecked(on)
                            w.setText("Ticked to go" if on else "Keep")
                            w.blockSignals(False)
        self._summary()
        self._save_results()

    def auto_tick(self, how):
        self.ticked = set()
        for g in self.groups:
            for k, it in enumerate(g["items"]):
                if (how == "worse" and k > 0) or (how == "best" and k == 0):
                    self.ticked.add(it["path"])
        self.fill_groups(keep=self.group_index)
        self._save_results()

    def tick_all(self):
        self.auto_tick("worse")

    # ----- acting -----
    def _ticked_list(self):
        return [i["path"] for g in self.groups for i in g["items"] if i["path"] in self.ticked]

    def recycle(self):
        items = self._ticked_list()
        if not items:
            return
        whole = [n for n, g in enumerate(self.groups) if all(i["path"] in self.ticked for i in g["items"])]
        warn = (f" Every picture of {plural(len(whole), 'group')} is ticked, so nothing of those would be left."
                if whole else "")
        if not dialogs.ask(f"Recycle {plural(len(items), 'picture')}?",
                           f"They go to the Recycle Bin ({fileops.human_size(self._ticked_size())}). Nothing is "
                           f"deleted for good.{warn}", "Recycle", kind="danger", icon_name="trash",
                           items=[(Path(p).name, str(Path(p).parent)) for p in items[:200]]):
            return
        self._run("Recycling duplicate images", lambda log, progress: self._after(*idp.recycle(items, log, progress)))

    def move(self):
        items = self._ticked_list()
        if not items:
            return
        dest = QFileDialog.getExistingDirectory(self, f"Move {plural(len(items), 'picture')} to",
                                                settings.load().get("imgdup_move_to", ""))
        if not dest:
            return
        settings.save({"imgdup_move_to": dest})
        def job(log, progress):
            moved, errors = idp.move(items, dest, log, progress)
            return self._after([s for s, _t in moved], errors)
        self._run("Moving duplicate images", job)

    def move_groups(self):
        if not self.groups:
            return
        dest = QFileDialog.getExistingDirectory(self, "Put each group in its own folder inside",
                                                settings.load().get("imgdup_groups_to", ""))
        if not dest:
            return
        settings.save({"imgdup_groups_to": dest})
        groups = [[i["path"] for i in g["items"] if Path(i["path"]).exists()] for g in self.groups]
        groups = [g for g in groups if len(g) >= 1]
        if not dialogs.ask(f"Move {plural(len(groups), 'group')} into folders?",
                           f"Each group's pictures go into their own folder ('Group 1 - name', …) inside {dest}. "
                           "Moves can be undone (Ctrl+Z).", "Move", icon_name="folder"):
            return

        def job(log, progress):
            moved, errors = idp.move_groups(groups, dest, log, progress)
            return self._after([s for s, _t in moved], errors)
        self._run("Moving duplicate groups", job)

    def _ticked_size(self):
        return sum(i["size"] for g in self.groups for i in g["items"] if i["path"] in self.ticked)

    def _after(self, gone, errors):
        return {"summary": f"{plural(len(gone), 'picture')} done" + (f", {len(errors)} skipped" if errors else ""),
                "gone": gone, "errors": errors}

    def _run(self, title, fn):
        iv.forget(self._ticked_list())

        def done(job):
            if job.finished != "done":
                return
            res = job.result
            gone = set(res.get("gone", []))
            self.ticked -= gone
            self._drop_missing()
            self._save_results()
            self.fill_groups(keep=self.group_index)
            if res.get("errors"):
                dialogs.error("Some pictures were skipped", "\n".join(res["errors"][:8]))
        self.app.start(jobs.Job(title, fn, short=title.split()[0], done=done))

    # ----- dropping folders -----
    def drop_text(self, paths):
        folders = [p for p in paths if Path(p).is_dir()]
        return f"Add {plural(len(folders), 'folder')} to look through" if folders else ""

    def dropped(self, paths):
        self.add_roots([p for p in paths if Path(p).is_dir()])

    # ----- keys -----
    def key_event(self, key, mods):
        if not (0 <= self.group_index < len(self.groups)):
            return False
        items = self.groups[self.group_index]["items"]
        if mods & Qt.ControlModifier:
            digits = {getattr(Qt, f"Key_{n}"): n for n in range(1, 10)}
            if key in digits and digits[key] <= len(items):
                p = items[digits[key] - 1]["path"]
                self.set_tick(p, p not in self.ticked)
                return True
            return False
        if key == Qt.Key_X and self.viewer.mode != "side":
            p = items[self.viewer.current]["path"]
            self.set_tick(p, p not in self.ticked)
            return True
        if self.viewer.key(key, mods):
            return True
        if key in (Qt.Key_Up, Qt.Key_Down) and self.viewer.step_ref(-1 if key == Qt.Key_Up else 1):
            return True
        if key in (Qt.Key_PageUp, Qt.Key_PageDown):
            self.open_group(max(0, min(len(self.groups) - 1, self.group_index + (-1 if key == Qt.Key_PageUp else 1))))
            return True
        return False

    def step(self, delta):
        if self.viewer.step(-1 if delta < 0 else 1):
            return True
        if self.groups and abs(delta) != float("inf"):
            self.open_group(max(0, min(len(self.groups) - 1, self.group_index + int(delta))))
            return True
        return False

    def space(self):
        if self.viewer.infos:
            self.viewer.set_space(True)
            return True
        return False

    def space_release(self):
        self.viewer.set_space(False)

    def set_panels_hidden(self, hidden):
        super().set_panels_hidden(hidden)
        self.viewer.set_heads_hidden(hidden)

    def zoom(self, step):
        self.viewer.zoom_at(1.25 if step > 0 else 0.8, None, None)

    def fit(self, actual=False):
        return self.viewer.actual_size() if actual else self.viewer.fit()
