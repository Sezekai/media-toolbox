"""Compare images: look at pictures side by side, split, held or one at a time (like Waifu2x Batch's Compare).

Two tabs:
- Files (the default): empty every time the app opens. Drag pictures in, or click the empty view to choose
  them; they're compared together.
- Folders: add folders (or one top folder); every folder in them with two or more pictures becomes a group.
  The folders you add are remembered between runs; × takes one off the list (nothing on disk changes).

H hides everything but the pictures and F goes full screen."""
import os
from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QFrame, QListWidget, QListWidgetItem, QMenu,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

import dialogs
import icons
import image_viewer as iv
import settings
import theme
import thumbs
from app_pages import Box, splitter
from pages_common import plural
from widgets import Page, Segmented, button, label, tool_row, toolbar

ROLE = Qt.UserRole


def images_in(folder):
    try:
        return sorted((str(p) for p in Path(folder).iterdir()
                       if p.is_file() and p.suffix.lower() in iv.IMAGE_TYPES and not p.name.startswith(".")),
                      key=lambda s: Path(s).name.lower())
    except OSError:
        return []


def groups_under(root):
    """[(folder, [pictures])] for root and every folder below it with two or more pictures."""
    out = []
    for dirpath, dirnames, _files in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        pics = images_in(dirpath)
        if len(pics) >= 2:
            out.append((str(Path(dirpath)), pics))
    return out


class PictureList(QListWidget):
    """The pictures being compared. Click picks one, Ctrl+click picks the reference (Hold and Split), dragging
    changes the order, right-click offers both."""
    picked = Signal(int, bool)          # row, as the reference
    reordered = Signal(list)            # the paths in their new order

    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.NoFrame)
        self.setIconSize(QSize(48, 48))
        self.setTextElideMode(Qt.ElideMiddle)
        self.setSelectionMode(QAbstractItemView.MultiSelection)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self._press = None
        self.menu_items = lambda row: []   # set by the page: [(text, fn)]

    def mousePressEvent(self, e):
        it = self.itemAt(e.position().toPoint())
        self._press = (self.row(it), bool(e.modifiers() & Qt.ControlModifier)) if it and \
            e.button() == Qt.LeftButton else None
        if e.button() == Qt.LeftButton:
            # let Qt start a drag, but the page decides what's selected
            self.setSelectionMode(QAbstractItemView.NoSelection)
            super().mousePressEvent(e)
            self.setSelectionMode(QAbstractItemView.MultiSelection)
        else:
            e.accept()

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        if self._press is not None:
            row, ctrl = self._press
            self._press = None
            self.picked.emit(row, ctrl)

    def dropEvent(self, e):
        super().dropEvent(e)
        self._press = None
        self.reordered.emit([self.item(i).data(ROLE) for i in range(self.count())])

    def _menu(self, pos):
        it = self.itemAt(pos)
        if not it:
            return
        acts = self.menu_items(self.row(it))
        if not acts:
            return
        m = QMenu(self)
        for text, fn in acts:
            m.addAction(text).triggered.connect(fn)
        m.exec(self.viewport().mapToGlobal(pos))


class ClickEmpty(QWidget):
    """The empty Files view: click anywhere to choose pictures."""

    def __init__(self, on_click):
        super().__init__()
        self.on_click = on_click
        self.setCursor(Qt.PointingHandCursor)
        v = QVBoxLayout(self)
        v.addStretch(1)
        icon = label("", "empty")
        icon.setPixmap(icons.pixmap("image", theme.SEC, 48))
        icon.setAlignment(Qt.AlignCenter)
        v.addWidget(icon)
        text = label("Drop pictures here, or click to choose them.\nThey're shown side by side; Q W E R switch "
                     "between Hold, Split, Side by side and Sequence.", "empty", wrap=True)
        text.setAlignment(Qt.AlignCenter)
        v.addWidget(text)
        v.addStretch(1)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.on_click()


class ImageComparePage(Page):
    title = "Compare images"
    subtitle = "Look at pictures side by side, split, held or one at a time. Zoom and pan move them all together."
    key = "imgcmp"
    icon = "compare_img"
    own_keys = ("Compare images", [
        ("Q W E R", "Hold, Split, Side by side, Sequence"), ("Space (hold)", "Show the reference (Hold mode)"),
        ("← →", "Next or previous picture (Hold, Split, Sequence)"), ("↑ ↓", "Split and Hold: change the reference"),
        ("Click in the list", "Show that picture (Split: on the right)"),
        ("Ctrl+click in the list", "Make it the reference (Hold: the held one; Split: on the left)"),
        ("X", "Swap the reference and the other picture"),
        ("Drag in the list", "Change the order"), ("Ctrl+← →", "Move the picture shown earlier or later"),
        ("PgUp PgDn", "Folders tab: previous or next group"), ("Wheel", "Zoom every picture at the pointer"),
        ("Ctrl+wheel", "Zoom just the picture under the pointer"), ("Drag", "Pan every picture"),
        ("Ctrl+drag", "Pan just one"), ("+ / −", "Zoom"), ("0", "Fit"), ("1", "The pictures' own pixels at 100%"),
        ("Double-click", "Fit (Ctrl: just that picture)"), ("H, then F", "Just the pictures, then full screen"),
        ("Delete", "Files tab: take the picture under the pointer off the list")])

    def build(self):
        self.files = []                 # Files tab: pictures, empty every run
        self.roots = [r for r in settings.load().get("imgcmp_folders", []) if r]
        self.groups = []                # Folders tab: [(folder, pictures)]
        self.group_index = -1
        thumbs.shared().ready.connect(self._thumb_ready)

        bar, rows = toolbar()
        row = tool_row()
        self.tab = Segmented([("files", "Files"), ("folders", "Folders")], "files")
        self.tab.changed.connect(self._tab_changed)
        row.addWidget(self.tab)
        self.add_files = button("Add pictures…", icon=icons.icon("image", theme.TEXT, 16))
        self.add_files.clicked.connect(self.choose_files)
        self.clear_files = button("Clear", "ghost", tip="Take every picture off the list (nothing on disk changes)")
        self.clear_files.clicked.connect(self.clear)
        self.add_folder = button("Add folder…", icon=icons.icon("folder", theme.TEXT, 16))
        self.add_folder.clicked.connect(self.choose_folder)
        self.note = label("", "caption")
        for w in (self.add_files, self.clear_files, self.add_folder):
            row.addWidget(w)
        row.addWidget(self.note, 1)
        rows.addLayout(row)
        self.body.addWidget(bar)
        self.panels.append(bar)

        # left: the pictures (Files) or the folders and their groups (Folders)
        self.side = Box("Pictures", min_w=220)
        self.list = PictureList()
        self.list.picked.connect(self._list_picked)
        self.list.reordered.connect(self._reordered)
        self.list.menu_items = self._list_menu
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(2)
        self.tree.setFrameShape(QFrame.NoFrame)
        self.tree.setTextElideMode(Qt.ElideMiddle)
        self.tree.currentItemChanged.connect(self._group_picked)
        self.tree.itemClicked.connect(self._tree_clicked)
        self.tree.hide()
        self.group_label = label("Pictures in this group", "muted")
        lower = QWidget()
        lv = QVBoxLayout(lower)
        lv.setContentsMargins(0, 6, 0, 0)
        lv.setSpacing(4)
        lv.addWidget(self.group_label)
        lv.addWidget(self.list, 1)
        self.side_split = splitter("imgcmp_side", Qt.Vertical, [self.tree, lower], [300, 400])
        self.side.v.addWidget(self.side_split, 1)
        self.side_note = label("", "caption", wrap=True)
        self.side.v.addWidget(self.side_note)
        self.panels.append(self.side)

        # the viewer, or the click-to-add view
        mid = QWidget()
        mv = QVBoxLayout(mid)
        mv.setContentsMargins(0, 0, 0, 0)
        self.viewer = iv.Viewer(extra_head=self._pane_extra, settings_key="imgcmp")
        self.viewer.current_changed.connect(self._viewer_current)
        self.viewer.mode_changed.connect(lambda _m: self._sync_list())
        mv.addWidget(self.viewer, 1)
        self.click_empty = ClickEmpty(self.choose_files)
        mv.addWidget(self.click_empty, 1)
        self.cols = splitter("imgcmp_cols", Qt.Horizontal, [self.side, mid], [250, 1100])
        self.body.addWidget(self.cols, 1)
        self._tab_changed("files")

    # ----- tabs -----
    def _tab_changed(self, tab):
        files = tab == "files"
        for w in (self.add_files, self.clear_files):
            w.setVisible(files)
        self.add_folder.setVisible(not files)
        self.tree.setVisible(not files)
        self.group_label.setVisible(not files)
        self.side.title_label.setText("Pictures" if files else "Folders")
        if files:
            self._show_files()
        else:
            self._load_groups()

    # ----- Files tab -----
    def choose_files(self):
        start = settings.load().get("imgcmp_last_dir", "")
        chosen, _f = QFileDialog.getOpenFileNames(
            self, "Choose pictures to compare", start,
            "Pictures (" + " ".join(f"*{e}" for e in sorted(iv.IMAGE_TYPES)) + ");;All files (*)")
        if chosen:
            settings.save({"imgcmp_last_dir": str(Path(chosen[0]).parent)})
            self.add_paths(chosen)

    def add_paths(self, paths):
        added = 0
        for p in paths:
            p = str(Path(p))
            if Path(p).is_dir():
                for q in images_in(p):
                    if q not in self.files:
                        self.files.append(q)
                        added += 1
            elif Path(p).suffix.lower() in iv.IMAGE_TYPES and p not in self.files:
                self.files.append(p)
                added += 1
        if self.tab.value() != "files":
            self.tab.set_value("files")
            self._tab_changed("files")
        else:
            self._show_files()
        return added

    def clear(self):
        self.files = []
        self._show_files()

    def remove_file(self, path):
        if path in self.files:
            self.files.remove(path)
            self._show_files(keep_view=True)

    def _show_files(self, keep_view=False):
        self._fill_list(self.files)
        has = bool(self.files)
        self.click_empty.setVisible(not has)
        self.viewer.setVisible(has)
        self.clear_files.setEnabled(has)
        self.note.setText(f"{plural(len(self.files), 'picture')}. Drop more in, or Add pictures." if has else
                          "Nothing here yet: these start empty every time.")
        self.side_note.setText(self._list_help() if has else "")
        if has:
            self.viewer.set_items([iv.info(p) for p in self.files], keep_view=keep_view)
        self._sync_list()

    def _list_help(self):
        return ("Click: show it (Split: right side). Ctrl+click: make it the reference (Split: left side). "
                "Drag to change the order. Delete takes it off the list." if self.tab.value() == "files" else
                "Click: show it (Split: right side). Ctrl+click: make it the reference (Split: left side). "
                "Drag to change the order (remembered). × takes a folder off the list.")

    # ----- the picture list (both tabs) -----
    def shown_paths(self):
        if self.tab.value() == "files":
            return self.files
        if 0 <= self.group_index < len(self.groups):
            return self.groups[self.group_index][1]
        return []

    def _fill_list(self, paths):
        self.list.clear()
        for p in paths:
            it = QListWidgetItem(Path(p).name)
            it.setData(ROLE, p)
            it.setToolTip(p)
            self._set_thumb(it, p)
            self.list.addItem(it)

    def _sync_list(self):
        """Mark and select the pictures in use: the reference and the other (Hold, Split) or the one shown."""
        v = self.viewer
        n = self.list.count()
        if n != len(v.infos):
            return
        mode = v.mode
        use = {}
        if mode in ("hold", "split") and n > 1:
            use = {v.ref: "Left · reference" if mode == "split" else "Reference (held)",
                   v.current: "Right" if mode == "split" else "Shown"}
        elif mode == "seq" and n:
            use = {v.current: "Shown"}
        sm = self.list.selectionModel()
        self.list.blockSignals(True)
        sm.clearSelection()
        for i in range(n):
            it = self.list.item(i)
            name = Path(it.data(ROLE)).name
            it.setText(f"{i + 1}. {name}" + (f"\n{use[i]}" if i in use else ""))
            if i in use:
                sm.select(self.list.model().index(i, 0), QItemSelectionModel.Select)
        self.list.blockSignals(False)
        if v.current < n and mode != "side":
            self.list.scrollToItem(self.list.item(v.current))

    def _list_picked(self, row, as_ref):
        v = self.viewer
        if not (0 <= row < len(v.infos)):
            return
        if v.mode == "side":
            v.set_mode("seq" if not as_ref else "hold")
        if as_ref and v.mode in ("hold", "split"):
            v.set_pair(ref=row)
        elif as_ref and v.mode == "seq":
            v.set_mode("hold")
            v.set_pair(ref=row)
        else:
            v.set_pair(current=row)
        self._sync_list()

    def _list_menu(self, row):
        v = self.viewer
        if len(v.infos) < 2:
            return [("Show it", lambda: self._list_picked(row, False))]
        return [("Show on the right (Split) / show it (Hold, Sequence)", lambda: self._show_as(row, False)),
                ("Make it the reference: on the left (Split) / held (Hold)", lambda: self._show_as(row, True)),
                ("Move to the top", lambda: self._move(row, -len(v.infos))),
                ("Move to the bottom", lambda: self._move(row, len(v.infos)))]

    def _show_as(self, row, as_ref):
        if self.viewer.mode in ("side", "seq") and as_ref:
            self.viewer.set_mode("split")
        elif self.viewer.mode == "side":
            self.viewer.set_mode("split")
        self._list_picked(row, as_ref)

    def _reordered(self, paths):
        old = list(self.shown_paths())
        if sorted(paths) != sorted(old):
            return
        self._apply_order(paths)

    def _move(self, row, delta):
        paths = list(self.shown_paths())
        if not (0 <= row < len(paths)):
            return False
        new = max(0, min(len(paths) - 1, row + delta))
        if new == row:
            return False
        p = paths.pop(row)
        paths.insert(new, p)
        self._apply_order(paths)
        return True

    def _apply_order(self, paths):
        """Show the pictures in a new order, keeping the same ones in use and the same zoom."""
        v = self.viewer
        old = [i["path"] for i in v.infos]
        ref_p = old[v.ref] if v.ref < len(old) else None
        cur_p = old[v.current] if v.current < len(old) else None
        if self.tab.value() == "files":
            self.files = list(paths)
        else:
            folder, _pics = self.groups[self.group_index]
            self.groups[self.group_index] = (folder, list(paths))
            orders = settings.load().get("imgcmp_orders", {}) or {}
            orders[folder] = [Path(p).name for p in paths]
            settings.save({"imgcmp_orders": orders})
        infos = {i["path"]: i for i in v.infos}
        new_infos = [infos.get(p) or iv.info(p) for p in paths]
        pair = (paths.index(ref_p) if ref_p in paths else 0, paths.index(cur_p) if cur_p in paths else 0)
        self._fill_list(paths)
        v.set_items(new_infos, keep_view=True, pair=pair)
        self._sync_list()

    # ----- Folders tab -----
    def choose_folder(self):
        chosen = QFileDialog.getExistingDirectory(self, "Add a folder of pictures",
                                                  settings.load().get("imgcmp_last_dir", ""))
        if chosen:
            self.add_roots([chosen])

    def add_roots(self, folders):
        for f in folders:
            f = str(Path(f))
            if Path(f).is_dir() and f not in self.roots:
                self.roots.append(f)
        settings.save({"imgcmp_folders": self.roots})
        if self.tab.value() != "folders":
            self.tab.set_value("folders")
        self._tab_changed("folders")

    def remove_root(self, root):
        self.roots = [r for r in self.roots if r != root]
        settings.save({"imgcmp_folders": self.roots})
        self._load_groups()

    def _load_groups(self):
        self.groups = []
        self.tree.blockSignals(True)
        self.tree.clear()
        bold = self.tree.font()
        bold.setBold(True)
        for root in self.roots:
            top = QTreeWidgetItem([Path(root).name or root, "×"])
            top.setToolTip(0, root)
            top.setToolTip(1, "Take this folder off the list (nothing on disk changes)")
            top.setData(0, ROLE, ("root", root))
            top.setFont(0, bold)
            top.setIcon(0, icons.icon("folder", theme.SEC, 14))
            top.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
            self.tree.addTopLevelItem(top)
            if not Path(root).is_dir():
                miss = QTreeWidgetItem(["The folder isn't there (drive unplugged?)", ""])
                miss.setFlags(Qt.NoItemFlags)
                top.addChild(miss)
                continue
            found = groups_under(root)
            for folder, pics in found:
                rel = Path(folder).relative_to(root)
                it = QTreeWidgetItem([f"{'.' if str(rel) == '.' else rel}  ·  {len(pics)}", ""])
                it.setToolTip(0, folder)
                it.setData(0, ROLE, ("group", len(self.groups)))
                top.addChild(it)
                self.groups.append((folder, pics))
            if not found:
                none = QTreeWidgetItem(["No folder here has two or more pictures", ""])
                none.setFlags(Qt.NoItemFlags)
                top.addChild(none)
            top.setExpanded(True)
        self.tree.header().setStretchLastSection(False)
        self.tree.setColumnWidth(1, 22)
        self.tree.header().setSectionResizeMode(0, self.tree.header().ResizeMode.Stretch)
        self.tree.blockSignals(False)
        self.click_empty.hide()
        self.viewer.show()
        self.note.setText(f"{plural(len(self.roots), 'folder')}, {plural(len(self.groups), 'group')}. "
                          "Remembered between runs." if self.roots else
                          "Add folders: each folder with two or more pictures becomes a group.")
        self.side_note.setText(self._list_help() if self.roots else "")
        if self.groups:
            self._open_group(min(max(self.group_index, 0), len(self.groups) - 1))
        else:
            self.group_index = -1
            self.list.clear()
            self.viewer.set_empty("Add a folder (or drop one here). Every folder in it with two or more pictures "
                                  "becomes a group to compare. Folders you add are remembered.", intro=not self.roots)

    def _tree_clicked(self, item, column):
        data = item.data(0, ROLE)
        if data and data[0] == "root" and column == 1:
            self.remove_root(data[1])

    def _group_picked(self, item, _prev):
        data = item.data(0, ROLE) if item else None
        if data and data[0] == "group" and data[1] != self.group_index:
            self._open_group(data[1])

    def _open_group(self, k):
        self.group_index = k
        folder, pics = self.groups[k]
        pics = [p for p in pics if Path(p).exists()]
        order = (settings.load().get("imgcmp_orders", {}) or {}).get(folder)
        if order:
            rank = {name: i for i, name in enumerate(order)}
            pics.sort(key=lambda p: rank.get(Path(p).name, len(rank)))
        self.groups[k] = (folder, pics)
        self._fill_list(pics)
        self.viewer.set_items([iv.info(p) for p in pics])
        self._sync_list()
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for j in range(top.childCount()):
                ch = top.child(j)
                d = ch.data(0, ROLE)
                if d and d[0] == "group" and d[1] == k and self.tree.currentItem() is not ch:
                    self.tree.blockSignals(True)
                    self.tree.setCurrentItem(ch)
                    self.tree.blockSignals(False)

    # ----- shared -----
    def _pane_extra(self, pane, k):
        pass

    def _viewer_current(self, _k):
        self._sync_list()

    def _set_thumb(self, it, path):
        img = thumbs.shared().get(path)
        if img is not None:
            it.setIcon(QIcon(QPixmap.fromImage(img)))

    def _thumb_ready(self, path):
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(ROLE) == path:
                self._set_thumb(it, path)

    # ----- dropping -----
    def drop_text(self, paths):
        folders = [p for p in paths if Path(p).is_dir()]
        pics = [p for p in paths if Path(p).suffix.lower() in iv.IMAGE_TYPES]
        if self.tab.value() == "folders" and folders:
            return f"Add {plural(len(folders), 'folder')} (each folder with 2+ pictures becomes a group)"
        if pics or folders:
            return f"Compare {plural(len(pics), 'picture')}" + (f" and the pictures in {plural(len(folders), 'folder')}"
                                                                if folders else "")
        return ""

    def dropped(self, paths):
        folders = [p for p in paths if Path(p).is_dir()]
        if self.tab.value() == "folders" and folders:
            self.add_roots(folders)
        else:
            self.add_paths(paths)

    # ----- keys -----
    def key_event(self, key, mods):
        if mods & Qt.ControlModifier and key in (Qt.Key_Left, Qt.Key_Right) and self.viewer.mode != "side":
            self._move(self.viewer.current, -1 if key == Qt.Key_Left else 1)
            return True
        if self.viewer.key(key, mods):
            self._sync_list()
            return True
        if key in (Qt.Key_Up, Qt.Key_Down):
            if self.viewer.step_ref(-1 if key == Qt.Key_Up else 1):
                self._sync_list()
                return True
        if key in (Qt.Key_PageUp, Qt.Key_PageDown) and self.tab.value() == "folders" and self.groups:
            k = max(0, min(len(self.groups) - 1, self.group_index + (-1 if key == Qt.Key_PageUp else 1)))
            self._open_group(k)
            return True
        if key == Qt.Key_Delete and self.tab.value() == "files" and self.files:
            from PySide6.QtGui import QCursor
            for k, pane in enumerate(self.viewer.panes):
                if pane.rect().contains(pane.mapFromGlobal(QCursor.pos())):
                    idx = k if self.viewer.mode == "side" else self.viewer.current
                    self.remove_file(self.viewer.infos[idx]["path"])
                    return True
            row = self.viewer.current
            if 0 <= row < len(self.files):
                self.remove_file(self.files[row])
            return True
        return False

    def space(self):
        if self.viewer.infos:
            self.viewer.set_space(True)
            return True
        return False

    def space_release(self):
        self.viewer.set_space(False)

    def step(self, delta):
        if self.viewer.step(-1 if delta < 0 else 1):
            self._sync_list()
            return True
        if self.tab.value() == "folders" and self.groups and abs(delta) != float("inf"):
            self._open_group(max(0, min(len(self.groups) - 1, self.group_index + int(delta))))
            return True
        return False

    def set_panels_hidden(self, hidden):
        super().set_panels_hidden(hidden)
        self.viewer.set_heads_hidden(hidden)

    def zoom(self, step):
        self.viewer.zoom_at(1.25 if step > 0 else 0.8, None, None)

    def fit(self, actual=False):
        return self.viewer.actual_size() if actual else self.viewer.fit()
