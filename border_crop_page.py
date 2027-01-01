"""Crop borders: find the picture inside its border and crop to it, for whole folders at a time.

Add pictures or a folder; every picture is looked at (in the background, with progress) and shown in the grid
with its crop drawn on. Click one to check it big on the right: drag any edge or corner to adjust, Delete removes
a picture from a split page, "Add a picture" draws a new box, "Find again" starts over and "Whole picture" leaves it
uncropped. When they all look right, Save all."""
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap, QTransform
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFrame,
                               QHBoxLayout, QListView, QListWidget, QListWidgetItem, QSpinBox, QVBoxLayout, QWidget)

import border_crop as bc
import color_match as cm
import dialogs
import fileops
import icons
import image_viewer as iv
import jobs
import settings
import theme
from app_pages import Box, splitter
from pages_common import plural
from widgets import FlexRow, Page, lead, paint_intro, button, label, tool_row, toolbar

FIRST_TEXT = ("Add pictures or a folder. Each one is looked at and its crop drawn on, ready for you to check here "
              "before saving.")
ROLE = Qt.UserRole
TILE = 190
SAVE_MODES = [("next", "next to the original, as “… (cropped)”"), ("folder", "in a folder…"),
              ("replace", "in place of the original (it goes to the Recycle Bin)")]


def to_qimage(pil):
    pil = pil.convert("RGBA")
    data = pil.tobytes("raw", "RGBA")
    return QImage(data, pil.width, pil.height, pil.width * 4, QImage.Format_RGBA8888).copy()


def rotated(qimg, angle):
    """The image turned like border_crop.rotate (counter-clockwise by angle, canvas grown, centred)."""
    if not angle:
        return qimg
    out = qimg.transformed(QTransform().rotate(-angle), Qt.SmoothTransformation)
    return out


class CropEditor(QWidget):
    """Shows one picture (already turned) with its boxes; edges and corners can be dragged."""
    changed = Signal()
    GRAB = 9

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setMinimumSize(320, 240)
        self.setFocusPolicy(Qt.StrongFocus)
        self.image = None          # QImage, turned
        self.crop = None
        self.selected = 0
        self.drag = None           # (box index, edges "lrtb" subset, start pos, start box) or ("new", start)
        self.adding = False
        self.drag_new_index = None
        self.empty_text = ""
        self.intro = None

    def set_intro(self, icon_name, title, about, colour):
        self.intro = (icon_name, title, about, colour)
        self.update()

    def show_crop(self, image, crop):
        self.image, self.crop = image, crop
        self.selected = min(self.selected, max(0, len(crop.boxes) - 1)) if crop else 0
        self.update()

    # geometry
    def _frame(self):
        if self.image is None:
            return QRectF(), 1.0
        iw, ih = self.crop.rotated_size
        m = 14
        s = min((self.width() - 2 * m) / iw, (self.height() - 2 * m) / ih)
        w, h = iw * s, ih * s
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h), s

    def _to_screen(self, b):
        f, s = self._frame()
        return QRectF(f.x() + b[0] * s, f.y() + b[1] * s, (b[2] - b[0]) * s, (b[3] - b[1]) * s)

    def _to_image(self, p):
        f, s = self._frame()
        iw, ih = self.crop.rotated_size
        return (min(max((p.x() - f.x()) / s, 0), iw), min(max((p.y() - f.y()) / s, 0), ih))

    def _hit(self, p):
        """(box index, edges) under the mouse."""
        for i in [self.selected] + [j for j in range(len(self.crop.boxes)) if j != self.selected]:
            if i >= len(self.crop.boxes):
                continue
            r = self._to_screen(self.crop.boxes[i])
            g = self.GRAB
            if not r.adjusted(-g, -g, g, g).contains(p):
                continue
            edges = ""
            if abs(p.x() - r.left()) <= g:
                edges += "l"
            elif abs(p.x() - r.right()) <= g:
                edges += "r"
            if abs(p.y() - r.top()) <= g:
                edges += "t"
            elif abs(p.y() - r.bottom()) <= g:
                edges += "b"
            if edges or r.contains(p):
                return i, edges
        return None, ""

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        if self.image is None or self.crop is None:
            if self.intro and self.empty_text.startswith("Add "):  # nothing added yet: the first visit
                paint_intro(p, self.rect(), self.intro, self.empty_text)
                return
            p.setPen(QColor(theme.MUTED))
            p.drawText(self.rect().adjusted(30, 0, -30, 0), Qt.AlignCenter | Qt.TextWordWrap, self.empty_text)
            return
        f, _s = self._frame()
        p.drawImage(f, self.image)
        # dim everything that's cut away
        dim = QColor(0, 0, 0, 150)
        from PySide6.QtGui import QPainterPath
        path = QPainterPath()
        path.addRect(f)
        for b in self.crop.boxes:
            inner = QPainterPath()
            inner.addRect(self._to_screen(b))
            path = path.subtracted(inner)
        p.fillPath(path, dim)
        acc = QColor(theme.accent_of(self))
        for i, b in enumerate(self.crop.boxes):
            r = self._to_screen(b)
            p.setPen(QPen(acc if i == self.selected else QColor(255, 255, 255, 200), 2 if i == self.selected else 1.5))
            p.setBrush(Qt.NoBrush)
            p.drawRect(r)
            if i == self.selected:
                p.setBrush(acc)
                for c in (r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight(),
                          QPointF(r.center().x(), r.top()), QPointF(r.center().x(), r.bottom()),
                          QPointF(r.left(), r.center().y()), QPointF(r.right(), r.center().y())):
                    p.drawEllipse(c, 4.5, 4.5)
            if len(self.crop.boxes) > 1:
                p.setPen(Qt.NoPen)
                p.setBrush(acc if i == self.selected else QColor(0, 0, 0, 170))
                tag = QRectF(r.left() + 6, r.top() + 6, 22, 20)
                p.drawRoundedRect(tag, 5, 5)
                p.setPen(QColor(theme.ON_ACCENT) if i == self.selected else QColor("white"))
                p.drawText(tag, Qt.AlignCenter, str(i + 1))

    def mousePressEvent(self, e):
        if self.crop is None or e.button() != Qt.LeftButton:
            return
        self.setFocus()
        pos = e.position()
        if self.adding:
            self.drag = ("new", self._to_image(pos))
            return
        i, edges = self._hit(pos)
        if i is None:
            return
        self.selected = i
        self.drag = (i, edges or "move", self._to_image(pos), tuple(self.crop.boxes[i]))
        self.update()

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self.crop is None:
            return
        if not self.drag:
            i, edges = self._hit(pos)
            cur = {"l": Qt.SizeHorCursor, "r": Qt.SizeHorCursor, "t": Qt.SizeVerCursor, "b": Qt.SizeVerCursor,
                   "lt": Qt.SizeFDiagCursor, "rb": Qt.SizeFDiagCursor, "rt": Qt.SizeBDiagCursor,
                   "lb": Qt.SizeBDiagCursor}.get(edges, Qt.SizeAllCursor if i is not None else
                                                 (Qt.CrossCursor if self.adding else Qt.ArrowCursor))
            self.setCursor(cur)
            return
        x, y = self._to_image(pos)
        iw, ih = self.crop.rotated_size
        if self.drag[0] == "new":
            sx, sy = self.drag[1]
            box = (int(min(sx, x)), int(min(sy, y)), int(max(sx, x)), int(max(sy, y)))
            if self.drag_new_index is None:
                if box[2] - box[0] > 4 and box[3] - box[1] > 4:
                    self.crop.boxes.append(box)
                    self.drag_new_index = self.selected = len(self.crop.boxes) - 1
            else:
                self.crop.boxes[self.drag_new_index] = box
            self.update()
            return
        i, edges, (sx, sy), (x0, y0, x1, y1) = self.drag
        dx, dy = x - sx, y - sy
        if edges == "move":
            dx = min(max(dx, -x0), iw - x1)
            dy = min(max(dy, -y0), ih - y1)
            x0, x1, y0, y1 = x0 + dx, x1 + dx, y0 + dy, y1 + dy
        else:
            if "l" in edges:
                x0 = min(max(0, x0 + dx), x1 - 8)
            if "r" in edges:
                x1 = max(min(iw, x1 + dx), x0 + 8)
            if "t" in edges:
                y0 = min(max(0, y0 + dy), y1 - 8)
            if "b" in edges:
                y1 = max(min(ih, y1 + dy), y0 + 8)
        self.crop.boxes[i] = (int(round(x0)), int(round(y0)), int(round(x1)), int(round(y1)))
        self.update()

    def mouseReleaseEvent(self, _e):
        if self.drag:
            self.drag = None
            self.drag_new_index = None
            self.adding = False
            self.setCursor(Qt.ArrowCursor)
            self.changed.emit()

    def start_adding(self):
        self.adding = True
        self.drag_new_index = None
        self.setCursor(Qt.CrossCursor)

    def remove_selected(self):
        if self.crop and self.crop.boxes and len(self.crop.boxes) > 1:
            del self.crop.boxes[self.selected]
            self.selected = max(0, self.selected - 1)
            self.update()
            self.changed.emit()
            return True
        return False


class CropBordersPage(Page):
    title = "Crop borders"
    subtitle = ("Crop pictures to the art inside their border (any colour, even with text in it). Tilted scans are "
                "straightened and pages with several pictures are split.")
    key = "borders"
    icon = "crop"
    own_keys = ("Crop borders", [
        ("← → ↑ ↓", "Previous or next picture"), ("Drag an edge or corner", "Adjust the crop"),
        ("Delete", "Remove the selected picture from a split page"), ("A", "Draw another picture's box"),
        ("F", "Find the border again"), ("W", "Use the whole picture (no crop)"), ("Ctrl+S", "Save all")])

    def build(self):
        s = settings.load()
        self.paths = []
        self.crops = {}           # path -> Crop (as found or as adjusted)
        self.found = {}           # path -> Crop as found (for "Find again" without waiting)
        self.thumbs = {}          # path -> small PIL image
        self.big = {}             # path -> QImage of the picture (turned), the current one only
        self.analysing = False

        bar, rows = toolbar()
        row = tool_row()
        self.add_btn = add = button("Add pictures…", "primary", icons.icon("image", theme.ON_ACCENT, 16))
        add.clicked.connect(self.choose_files)
        row.addWidget(add)
        addf = button("Add a folder…", icon=icons.icon("folder", theme.TEXT, 16))
        addf.clicked.connect(self.choose_folder)
        row.addWidget(addf)
        self.clear_btn = button("Clear", "ghost", tip="Take every picture off the list (nothing on disk changes)")
        self.clear_btn.clicked.connect(self.clear)
        row.addWidget(self.clear_btn)
        row.addSpacing(12)
        self.straighten = QCheckBox("Straighten tilted scans")
        self.straighten.setChecked(s.get("borders_straighten", True))
        self.split = QCheckBox("Split pages with several pictures")
        self.split.setChecked(s.get("borders_split", True))
        for cb, k in ((self.straighten, "borders_straighten"), (self.split, "borders_split")):
            cb.toggled.connect(lambda v, k=k: (settings.save({k: v}), self.analyse_all(redo=True)))
            row.addWidget(cb)
        row.addSpacing(8)
        row.addWidget(label("Trim the edge", "muted"))
        self.trim = QSpinBox()
        self.trim.setRange(0, 20)
        self.trim.setSuffix(" px")
        self.trim.setValue(int(s.get("borders_trim", 2)))
        self.trim.setToolTip("Scans often have a soft or grey line where the art meets the border: this many pixels "
                             "are trimmed off each side that had a border.")
        self.trim.valueChanged.connect(lambda v: (settings.save({"borders_trim": v}), self.analyse_all(redo=True)))
        row.addWidget(self.trim)
        row.addStretch(1)
        rows.addLayout(row)
        row2 = tool_row()
        row2.addWidget(label("Save", "muted"))
        self.save_mode = QComboBox()
        for k, t in SAVE_MODES:
            self.save_mode.addItem(t, k)
        self.save_mode.setCurrentIndex(max(0, self.save_mode.findData(s.get("borders_save", "next"))))
        self.save_mode.currentIndexChanged.connect(lambda _i: settings.save({"borders_save": self.save_mode.currentData()}))
        row2.addWidget(self.save_mode)
        row2.addStretch(1)
        self.summary = label("", "caption")
        row2.addWidget(self.summary)
        self.save_btn = button("Save all", "primary", icons.icon("save", theme.ON_ACCENT, 16), tip="Ctrl+S")
        self.save_btn.clicked.connect(self.save)
        row2.addWidget(self.save_btn)
        rows.addLayout(row2)
        self.body.addWidget(bar)
        self.panels.append(bar)

        self.grid_box = Box("Pictures", min_w=260)
        self.grid = QListWidget()
        self.grid.setViewMode(QListView.IconMode)
        self.grid.setIconSize(QSize(TILE, TILE))
        self.grid.setGridSize(QSize(TILE + 16, TILE + 44))
        self.grid.setResizeMode(QListView.Adjust)
        self.grid.setMovement(QListView.Static)
        self.grid.setWordWrap(True)
        self.grid.setUniformItemSizes(True)
        self.grid.setFrameShape(QFrame.NoFrame)
        self.grid.setSelectionMode(QAbstractItemView.SingleSelection)
        self.grid.setTextElideMode(Qt.ElideMiddle)
        self.grid.currentRowChanged.connect(self._picked)
        self.grid_box.v.addWidget(self.grid, 1)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(8)
        tools = FlexRow(spacing=theme.GAP)
        tools.setSpacing(6)
        self.name = label("", "value")
        tools.addWidget(self.name, 1)
        tools.addWidget(label("Turn", "muted"))
        self.angle = QDoubleSpinBox()
        self.angle.setRange(-45, 45)
        self.angle.setDecimals(2)
        self.angle.setSingleStep(0.1)
        self.angle.setSuffix("°")
        self.angle.setToolTip("How much the picture is turned to straighten it (counter-clockwise). Changing it "
                              "finds the crop again at the new angle.")
        self.angle.editingFinished.connect(self._angle_set)
        tools.addWidget(self.angle)
        self.add_box = button("Add a picture", "ghost", tip="Draw a box round another picture on this page (A)")
        self.add_box.clicked.connect(lambda: self.editor.start_adding())
        self.del_box = button("Remove", "ghost", tip="Remove the selected picture from this page (Delete)")
        self.del_box.clicked.connect(lambda: self.editor.remove_selected())
        self.again = button("Find again", "ghost", tip="Forget your changes and find the border again (F)")
        self.again.clicked.connect(self.find_again)
        self.whole = button("Whole picture", "ghost", tip="Don't crop this one (W)")
        self.whole.clicked.connect(self.use_whole)
        for b in (self.add_box, self.del_box, self.again, self.whole):
            tools.addWidget(b)
        rv.addLayout(tools)
        self.editor = CropEditor()
        self.editor.changed.connect(self._edited)
        self.editor.empty_text = FIRST_TEXT
        rv.addWidget(self.editor, 1)
        self.note = label("", "caption", wrap=True)
        rv.addWidget(self.note)
        self.cols = splitter("borders_cols", Qt.Horizontal, [self.grid_box, right], [520, 900])
        self.body.addWidget(self.cols, 1)
        self.refresh()

    # ----- adding -----
    def choose_files(self):
        start = settings.load().get("borders_last_dir", "")
        filt = "Pictures (" + " ".join(f"*{e}" for e in sorted(iv.IMAGE_TYPES)) + ")"
        chosen, _f = QFileDialog.getOpenFileNames(self, "Choose pictures to crop", start, filt)
        if chosen:
            settings.save({"borders_last_dir": str(Path(chosen[0]).parent)})
            self.add([str(Path(c)) for c in chosen])

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder of pictures to crop",
                                                  settings.load().get("borders_last_dir", ""))
        if folder:
            settings.save({"borders_last_dir": folder})
            self.add([folder])

    def _expand(self, items):
        out = []
        for p in items:
            P = Path(p)
            if P.is_dir():
                out += sorted(str(f) for f in P.rglob("*") if f.suffix.lower() in iv.IMAGE_TYPES
                              and not f.name.startswith(".") and f.is_file())
            elif P.suffix.lower() in iv.IMAGE_TYPES:
                out.append(str(P))
        return out

    def add(self, items):
        new = [p for p in self._expand(items) if p not in self.paths]
        if not new:
            return
        self.paths += new
        self.refresh()
        self.analyse_all()

    def clear(self):
        if self.analysing:
            return
        self.paths, self.crops, self.found, self.thumbs, self.big = [], {}, {}, {}, {}
        self.refresh()

    # ----- finding the borders (in the background) -----
    def analyse_all(self, redo=False):
        if self.analysing:
            self._redo = True
            return
        todo = [p for p in self.paths if redo or p not in self.found]
        if not todo:
            return
        if redo:
            for p in todo:
                self.found.pop(p, None)
                self.crops.pop(p, None)
            self.refresh(keep_row=True)
        self.analysing = True
        self._redo = False
        opts = dict(straighten=self.straighten.isChecked(), split=self.split.isChecked(), trim=self.trim.value())
        self.app.start(jobs.Job(f"Finding the borders of {plural(len(todo), 'picture')}", self._analyse_job, todo,
                                opts, short="Finding borders", done=self._analysed, failed=self._analysed))

    def _analyse_job(self, todo, opts, log, progress):
        from PIL import Image
        lock = threading.Lock()
        done = [0]
        found = {}

        def one(path):
            jobs.check_stop()
            try:
                img, _alpha, _keep = cm.open_picture(path)
                crop = bc.analyse(img, **opts)
                th = img.copy()
                th.thumbnail((TILE * 2, TILE * 2), Image.BILINEAR)
                result = (crop, th, None)
            except Exception as exc:
                result = (None, None, str(exc))
            with lock:
                found[path] = result
                done[0] += 1
                progress(done[0], len(todo), f"Looked at {Path(path).name}")
            self.app.on_main(lambda p=path, r=result: self._one_found(p, r))
            if result[2]:
                log(f"Couldn't read {path}: {result[2]}")
        progress(0, len(todo), "Looking at the pictures")
        with ThreadPoolExecutor(max_workers=4) as ex:
            list(ex.map(one, todo))
        bad = sum(1 for r in found.values() if r[2])
        cropped = sum(1 for r in found.values() if r[0] and r[0].changes_anything())
        return {"summary": f"{plural(cropped, 'picture')} to crop" + (f", {bad} couldn't be read" if bad else "")}

    def _one_found(self, path, result):
        crop, th, error = result
        if path not in self.paths:
            return
        if error:
            crop = None
        self.found[path] = crop
        if crop is not None:
            self.crops[path] = crop.copy()
            self.thumbs[path] = th
        self._update_tile(path, error)
        if self.current() == path:
            self._show(path)
        self._update_summary()

    def _analysed(self, _job):
        self.analysing = False
        self._update_summary()
        if getattr(self, "_redo", False):
            self.analyse_all(redo=True)

    # ----- the grid -----
    def refresh(self, keep_row=False):
        row = self.grid.currentRow()
        self.grid.blockSignals(True)
        self.grid.clear()
        for p in self.paths:
            it = QListWidgetItem(Path(p).name)
            it.setToolTip(p)
            it.setData(ROLE, p)
            it.setSizeHint(QSize(TILE + 16, TILE + 44))
            self.grid.addItem(it)
            self._update_tile(p)
        self.grid.blockSignals(False)
        if self.paths:
            self.grid.setCurrentRow(min(max(0, row if keep_row else row), len(self.paths) - 1))
            self._picked(self.grid.currentRow())
        else:
            self.editor.empty_text = FIRST_TEXT
            self.editor.show_crop(None, None)
            self.name.setText("")
            self.note.setText("")
        self._update_summary()
        has = bool(self.paths)
        for b in (self.add_box, self.del_box, self.again, self.whole, self.angle):
            b.setEnabled(has)

    def _update_summary(self):
        n = len(self.paths)
        ready = [p for p in self.paths if self.crops.get(p) and self.crops[p].changes_anything()]
        pieces = sum(len(self.crops[p].boxes) for p in ready)
        waiting = sum(1 for p in self.paths if p not in self.found)
        self.save_btn.setEnabled(bool(ready) and not self.analysing)
        lead(self.add_btn, not n, "image")  # with pictures in, Save all is the next step
        lead(self.save_btn, bool(n), "save")
        self.save_btn.setText(f"Save all {pieces}" if pieces > 1 else "Save all")
        bits = []
        if n:
            bits.append(f"{plural(len(ready), 'picture')} to crop" + (f" into {pieces}" if pieces > len(ready) else ""))
            if waiting:
                bits.append(f"{waiting} still to look at")
            unchanged = n - len(ready) - waiting
            if unchanged:
                bits.append(f"{unchanged} left as they are")
        self.summary.setText(" · ".join(bits))

    def _tile_icon(self, path):
        th = self.thumbs.get(path)
        crop = self.crops.get(path)
        pm = QPixmap(TILE, TILE)
        pm.fill(Qt.transparent)
        if th is None or crop is None:
            return QIcon(pm)
        img = rotated(to_qimage(th), crop.angle)
        iw, ih = crop.rotated_size
        s = min(TILE / iw, TILE / ih)
        w, h = iw * s, ih * s
        r = QRectF((TILE - w) / 2, (TILE - h) / 2, w, h)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(r, img)
        from PySide6.QtGui import QPainterPath
        path_ = QPainterPath()
        path_.addRect(r)
        for b in crop.boxes:
            inner = QPainterPath()
            inner.addRect(QRectF(r.x() + b[0] * s, r.y() + b[1] * s, (b[2] - b[0]) * s, (b[3] - b[1]) * s))
            path_ = path_.subtracted(inner)
        p.fillPath(path_, QColor(0, 0, 0, 150))
        p.setPen(QPen(QColor(theme.accent_of(self)), 1.5))
        for b in crop.boxes:
            p.drawRect(QRectF(r.x() + b[0] * s, r.y() + b[1] * s, (b[2] - b[0]) * s, (b[3] - b[1]) * s))
        p.end()
        return QIcon(pm)

    def _update_tile(self, path, error=None):
        for i in range(self.grid.count()):
            it = self.grid.item(i)
            if it.data(ROLE) != path:
                continue
            crop = self.crops.get(path)
            name = Path(path).name
            if error:
                state = "Couldn't read it"
            elif path not in self.found:
                state = "Looking…"
            elif crop is None:
                state = "Couldn't read it"
            else:
                state = bc.summary(crop) if crop.changes_anything() else (crop.note or "Left as it is")
            it.setText(f"{name}\n{state}")
            it.setIcon(self._tile_icon(path))

    def current(self):
        it = self.grid.currentItem()
        return it.data(ROLE) if it else None

    def _picked(self, _row):
        p = self.current()
        if p:
            self._show(p)

    def _show(self, path):
        crop = self.crops.get(path)
        self.name.setText(Path(path).name)
        if crop is None:
            self.editor.empty_text = "Still looking at this picture…" if path not in self.found else \
                "This picture couldn't be read."
            self.editor.show_crop(None, None)
            self.note.setText("")
            return
        key = (path, crop.angle)
        if self.big.get("key") != key:
            try:
                img, _a, _k = cm.open_picture(path)
                img.thumbnail((2400, 2400))
                # turned like the saved picture; drawn over the crop's own size, so its boxes line up
                self.big = {"key": key, "img": rotated(to_qimage(img), crop.angle)}
            except Exception:
                self.big = {"key": key, "img": None}
        self.editor.show_crop(self.big["img"], crop)
        self.angle.blockSignals(True)
        self.angle.setValue(crop.angle)
        self.angle.blockSignals(False)
        self.del_box.setEnabled(len(crop.boxes) > 1)
        found = self.found.get(path)
        bits = [bc.summary(crop) if crop.changes_anything() else (crop.note or "Left as it is")]
        if found is not None and found.boxes != crop.boxes:
            bits.append("adjusted by you")
        if crop.border:
            bits.append("border colour " + "#%02x%02x%02x" % tuple(crop.border))
        self.note.setText(" · ".join(bits))

    # ----- adjusting -----
    def _edited(self):
        p = self.current()
        if p:
            self._update_tile(p)
            self._show(p)
            self._update_summary()

    def find_again(self):
        p = self.current()
        if p and self.found.get(p) is not None:
            self.crops[p] = self.found[p].copy()
            self._edited()

    def use_whole(self):
        p = self.current()
        crop = self.crops.get(p) if p else None
        if crop is not None:
            w, h = crop.size
            self.crops[p] = bc.Crop((w, h), 0.0, [(0, 0, w, h)], crop.border, "Left as it is")
            self._edited()

    def _angle_set(self):
        p = self.current()
        crop = self.crops.get(p) if p else None
        if crop is None or abs(self.angle.value() - crop.angle) < 1e-6:
            return
        angle = self.angle.value()
        try:
            img, _a, _k = cm.open_picture(p)
            new = bc.analyse(img, straighten=False, split=self.split.isChecked(), trim=self.trim.value()) \
                if not angle else self._analyse_at(img, angle)
            self.crops[p] = new
        except Exception as exc:
            dialogs.error("Couldn't turn it", str(exc))
        self._edited()

    def _analyse_at(self, img, angle):
        """The crop found after turning the picture by a chosen angle."""
        import numpy as np
        from PIL import Image
        colour = self.crops[self.current()].border or (255, 255, 255)
        turned = Image.fromarray(bc.rotate(np.asarray(img.convert("RGB")), angle, colour))
        c = bc.analyse(turned, straighten=False, split=self.split.isChecked(), trim=self.trim.value())
        return bc.Crop(img.size, angle, c.boxes, c.border or tuple(colour))

    # ----- saving -----
    def save(self):
        ready = [p for p in self.paths if self.crops.get(p) and self.crops[p].changes_anything()]
        if not ready or self.analysing:
            return True
        mode = self.save_mode.currentData()
        folder = None
        if mode == "folder":
            folder = QFileDialog.getExistingDirectory(self, "Save the cropped pictures in",
                                                      settings.load().get("borders_folder", ""))
            if not folder:
                return True
            settings.save({"borders_folder": folder})
        if mode == "replace" and not dialogs.ask(
                f"Replace {plural(len(ready), 'picture')}?", "Each original goes to the Recycle Bin and the cropped "
                "picture takes its name and place (pages split into several pictures are saved as “… (1)”, "
                "“… (2)” next to it).", "Replace", kind="danger", icon_name="crop"):
            return True
        plan = [(p, self.crops[p].copy()) for p in ready]
        self.app.start(jobs.Job(f"Cropping {plural(len(plan), 'picture')}", self._save_job, plan, mode, folder,
                                short="Cropping", done=self._saved,
                                failed=lambda j: dialogs.error("Couldn't save", str(j.error))))
        return True

    def _save_job(self, plan, mode, folder, log, progress):
        saved, errors, done_paths = [], [], []
        for n, (src, crop) in enumerate(plan):
            jobs.check_stop()
            p = Path(src)
            progress(n, len(plan), f"Cropping {p.name}")
            try:
                img, alpha, keep = cm.open_picture(src)
                if tuple(img.size) != tuple(crop.size):
                    raise RuntimeError("the picture changed since it was looked at")
                parts = bc.apply(img, crop)
                alphas = bc.apply(alpha, crop) if alpha is not None else [None] * len(parts)
                where = Path(folder) if mode == "folder" else p.parent
                outs = []
                if mode == "replace" and len(parts) == 1:
                    tmp = p.with_name(f".{p.stem}.cropped{p.suffix}")
                    cm.save(parts[0], alphas[0], keep, tmp)
                    try:
                        fileops.recycle(p)
                    except Exception:
                        tmp.unlink(missing_ok=True)
                        raise
                    tmp.replace(p)
                    outs.append(p)
                else:
                    for k, (part, a) in enumerate(zip(parts, alphas), 1):
                        if len(parts) == 1:
                            name = f"{p.stem} (cropped){p.suffix}" if mode == "next" else p.name
                        else:
                            name = f"{p.stem} ({k}){p.suffix}"
                        dest = fileops.unique_path(where, name)
                        cm.save(part, a, keep, dest)
                        outs.append(dest)
                    if mode == "replace":
                        fileops.recycle(p)      # the pieces are saved; the original goes to the Recycle Bin
                saved += [str(o) for o in outs]
                done_paths.append(src)
                log(f"{p.name}: {bc.summary(crop)} → " + ", ".join(Path(o).name for o in outs))
            except jobs.JobStopped:
                raise
            except Exception as exc:
                errors.append(f"{p.name}: {exc}")
                log(f"Couldn't crop {p.name}: {exc}")
        progress(len(plan), len(plan), "Done")
        return {"summary": f"{plural(len(done_paths), 'picture')} cropped into {plural(len(saved), 'file')}"
                + (f", {len(errors)} skipped" if errors else ""), "saved": saved, "errors": errors,
                "done": done_paths, "mode": mode}

    def _saved(self, job):
        res = job.result if isinstance(job.result, dict) else {}
        if res.get("errors"):
            dialogs.error("Some pictures were skipped", "\n".join(res["errors"][:8]))
        # finished pictures leave the list; anything skipped stays for another try
        done = set(res.get("done", []))
        self.paths = [p for p in self.paths if p not in done]
        for d in (self.crops, self.found, self.thumbs):
            for p in done:
                d.pop(p, None)
        self.big = {}
        iv.forget(list(done))
        self.refresh()

    # ----- dropping and keys -----
    def drop_text(self, paths_):
        n = len([p for p in paths_ if Path(p).is_dir() or Path(p).suffix.lower() in iv.IMAGE_TYPES])
        return f"Crop the borders of {plural(n, 'item')}" if n else ""

    def dropped(self, paths_):
        self.add(paths_)

    def key_event(self, key, mods):
        if mods & Qt.ControlModifier and key == Qt.Key_S:
            return self.save()
        if mods & (Qt.ControlModifier | Qt.AltModifier):
            return False
        if key in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down) and self.paths:
            step = -1 if key in (Qt.Key_Left, Qt.Key_Up) else 1
            self.grid.setCurrentRow(max(0, min(len(self.paths) - 1, self.grid.currentRow() + step)))
            return True
        if key == Qt.Key_Delete:
            return self.editor.remove_selected()
        if key == Qt.Key_A and self.paths:
            self.editor.start_adding()
            return True
        if key == Qt.Key_F and self.paths:
            self.find_again()
            return True
        if key == Qt.Key_W and self.paths:
            self.use_whole()
            return True
        return False
