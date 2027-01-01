"""Eraser: remove logos, text and other things from pictures, and take see-through watermarks off many pictures.

Erase: open pictures, select what to remove (brush, lasso, box, or click a colour; "Find text" selects the
letters of any text), press Erase and it's filled in. Hold Space to see the original; undo and redo as much as you
like; then save.

Watermark on many pictures: add pictures that all have the same see-through watermark, draw a box round it on any
one of them, and Work it out. The watermark's colour and opacity are worked out from all of them and the overlay is
reversed, so what was underneath comes back. Check any picture (Space shows it before), then Save all."""
import threading
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout,
                               QListWidget, QListWidgetItem, QSlider, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

import color_match as cm
import dialogs
import eraser as er
import fileops
import icons
import image_viewer as iv
import jobs
import settings
import theme
from app_pages import Box, splitter
from pages_common import plural
from widgets import FlexRow, Page, lead, paint_intro, Segmented, button, label, tool_row, toolbar

ROLE = Qt.UserRole
SAVE_MODES = [("next", "next to the original, as “… (erased)”"), ("folder", "in a folder…"),
              ("replace", "in place of the original (it goes to the Recycle Bin)")]
TOOLS = [("brush", "Brush"), ("lasso", "Lasso"), ("box", "Box"), ("colour", "Colour")]
HISTORY = 12


def qimage_rgb(arr):
    arr = np.ascontiguousarray(arr)
    h, w = arr.shape[:2]
    return QImage(arr.data, w, h, w * 3, QImage.Format_RGB888).copy()


def overlay_from(mask, colour):
    h, w = mask.shape
    rgba = np.zeros((h, w, 4), np.uint8)
    rgba[mask] = (colour.red(), colour.green(), colour.blue(), 120)
    return QImage(rgba.data, w, h, w * 4, QImage.Format_RGBA8888).convertToFormat(
        QImage.Format_ARGB32_Premultiplied)


class Canvas(QWidget):
    """The picture with what's selected shown over it. Wheel zooms (at the mouse), right or middle drag pans."""
    stroke_done = Signal(object)       # the mask before the change (for undo)
    colour_clicked = Signal(float, float, bool)
    box_drawn = Signal(object)         # (x0, y0, x1, y1) in box-only mode

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(320, 240)
        self.qimg = None
        self.orig = None
        self.mask = None           # QImage Grayscale8, the selection
        self.over = None           # QImage ARGB, how the selection looks
        self.tool = "brush"
        self.size = 30
        self.scale, self.off = 1.0, QPointF(0, 0)
        self.showing_original = False
        self.box_only = False
        self.marks = []            # [(x0, y0, x1, y1, text, found)]: where the watermark is
        self.empty_text = ""
        self.intro = None
        self._drag = None
        self._pts = []
        self._before = None
        self._mouse = None
        self.colour = QColor(theme.accent_of(self))

    # ----- the picture and the selection -----
    def set_picture(self, img, orig, mask=None, keep_view=False):
        if img is None:
            self.qimg = self.orig = self.mask = self.over = None
            self.update()
            return
        same_size = self.qimg is not None and (self.qimg.width(), self.qimg.height()) == (img.shape[1], img.shape[0])
        self.qimg = qimage_rgb(img)
        self.orig = qimage_rgb(orig) if orig is not None else None
        self.set_mask(mask if mask is not None else np.zeros(img.shape[:2], bool))
        if not (keep_view and same_size):
            self.fit()
        self.update()

    def set_mask(self, mask):
        h, w = mask.shape
        g = np.ascontiguousarray(mask.astype(np.uint8) * 255)
        self.mask = QImage(g.data, w, h, w, QImage.Format_Grayscale8).copy()
        self.over = overlay_from(mask, self.colour)
        self.update()

    def mask_array(self):
        if self.mask is None:
            return None
        w, h = self.mask.width(), self.mask.height()
        bits = self.mask.constBits()
        arr = np.frombuffer(bits, np.uint8, count=self.mask.sizeInBytes()).reshape(h, self.mask.bytesPerLine())
        return arr[:, :w] > 127

    # ----- view -----
    def fit(self):
        if self.qimg is None:
            return
        m = 12
        self.scale = min((self.width() - 2 * m) / self.qimg.width(), (self.height() - 2 * m) / self.qimg.height())
        self.scale = max(self.scale, 0.01)
        self.off = QPointF((self.width() - self.qimg.width() * self.scale) / 2,
                           (self.height() - self.qimg.height() * self.scale) / 2)
        self.update()

    def actual(self):
        if self.qimg is None:
            return
        c = QPointF(self.width() / 2, self.height() / 2)
        self._zoom_at(c, 1.0 / self.scale)

    def _zoom_at(self, pos, factor):
        new = min(max(self.scale * factor, 0.02), 32)
        f = new / self.scale
        self.off = pos - (pos - self.off) * f
        self.scale = new
        self.update()

    def to_image(self, pos):
        return QPointF((pos.x() - self.off.x()) / self.scale, (pos.y() - self.off.y()) / self.scale)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.qimg is not None and e.oldSize().width() > 0:
            # keep the same spot in the middle
            c_old = QPointF(e.oldSize().width() / 2, e.oldSize().height() / 2)
            c_new = QPointF(self.width() / 2, self.height() / 2)
            self.off += c_new - c_old

    def wheelEvent(self, e):
        if self.qimg is None:
            return
        self._zoom_at(e.position(), 1.15 if e.angleDelta().y() > 0 else 1 / 1.15)

    def set_intro(self, icon_name, title, about, colour):
        self.intro = (icon_name, title, about, colour)
        self.update()

    # ----- drawing -----
    def paintEvent(self, _e):
        p = QPainter(self)
        if self.qimg is None:
            if self.intro and self.empty_text.startswith("Add "):  # nothing added yet: the first visit
                paint_intro(p, self.rect(), self.intro, self.empty_text)
                return
            p.setPen(QColor(theme.MUTED))
            p.drawText(self.rect().adjusted(40, 0, -40, 0), Qt.AlignCenter | Qt.TextWordWrap, self.empty_text)
            return
        p.setRenderHint(QPainter.SmoothPixmapTransform, self.scale < 2)
        r = QRectF(self.off.x(), self.off.y(), self.qimg.width() * self.scale, self.qimg.height() * self.scale)
        p.drawImage(r, self.orig if (self.showing_original and self.orig is not None) else self.qimg)
        if not self.showing_original and self.over is not None:
            p.drawImage(r, self.over)
        if self.showing_original:
            p.setPen(QColor("white"))
            p.fillRect(QRectF(10, 10, 92, 24), QColor(0, 0, 0, 170))
            p.drawText(QRectF(10, 10, 92, 24), Qt.AlignCenter, "Original")
        p.setRenderHint(QPainter.Antialiasing)
        for x0, y0, x1, y1, text, found in self.marks:
            rr = QRectF(self.off.x() + x0 * self.scale, self.off.y() + y0 * self.scale, (x1 - x0) * self.scale,
                        (y1 - y0) * self.scale)
            pen = QPen(self.colour if found else QColor(255, 200, 80), 1.5)
            if not found:
                pen.setStyle(Qt.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRect(rr)
            if text:
                p.drawText(rr.adjusted(0, -20, 0, 0).topLeft() + QPointF(0, 14), text)
        if self._drag and self._drag[0] == "box":
            a, b = self._drag[1], self._drag[2]
            p.setPen(QPen(self.colour, 1.5, Qt.DashLine))
            p.setBrush(QColor(self.colour.red(), self.colour.green(), self.colour.blue(), 40))
            p.drawRect(QRectF(self._screen(a), self._screen(b)).normalized())
        if self._drag and self._drag[0] == "lasso" and len(self._pts) > 1:
            p.setPen(QPen(self.colour, 1.5, Qt.DashLine))
            p.setBrush(QColor(self.colour.red(), self.colour.green(), self.colour.blue(), 40))
            p.drawPolygon(QPolygonF([self._screen(q) for q in self._pts]))
        if self.tool == "brush" and self._mouse is not None and not self.box_only and not self.showing_original:
            p.setPen(QPen(QColor(255, 255, 255, 200), 1))
            p.setBrush(Qt.NoBrush)
            rad = self.size / 2 * self.scale
            p.drawEllipse(self._mouse, rad, rad)
            p.setPen(QPen(QColor(0, 0, 0, 160), 1))
            p.drawEllipse(self._mouse, rad + 1, rad + 1)

    def _screen(self, q):
        return QPointF(self.off.x() + q.x() * self.scale, self.off.y() + q.y() * self.scale)

    def _paint_mask(self, fn, remove):
        """Draw a shape on the selection (fn(painter) draws it, in picture pixels)."""
        for img, colour in ((self.mask, QColor(0, 0, 0) if remove else QColor(255, 255, 255)),
                            (self.over, None)):
            q = QPainter(img)
            q.setRenderHint(QPainter.Antialiasing, False)
            if img is self.over:
                if remove:
                    q.setCompositionMode(QPainter.CompositionMode_Clear)
                    c = QColor(0, 0, 0, 0)
                else:
                    q.setCompositionMode(QPainter.CompositionMode_Source)
                    c = QColor(self.colour.red(), self.colour.green(), self.colour.blue(), 120)
            else:
                c = colour
            fn(q, c)
            q.end()
        self.update()

    def _dab(self, a, b, remove):
        def draw(q, c):
            pen = QPen(c, self.size, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            q.setPen(pen)
            if a == b:
                q.setBrush(c)
                q.setPen(Qt.NoPen)
                q.drawEllipse(a, self.size / 2, self.size / 2)
            else:
                q.drawLine(a, b)
        self._paint_mask(draw, remove)

    def mousePressEvent(self, e):
        if self.qimg is None:
            return
        self.setFocus()
        pos = e.position()
        if e.button() in (Qt.RightButton, Qt.MiddleButton):
            self._drag = ("pan", pos, QPointF(self.off))
            self.setCursor(Qt.ClosedHandCursor)
            return
        if e.button() != Qt.LeftButton or self.showing_original:
            return
        q = self.to_image(pos)
        remove = bool(e.modifiers() & Qt.ControlModifier)
        if self.box_only or self.tool == "box":
            self._drag = ("box", q, q, remove)
        elif self.tool == "lasso":
            self._before = self.mask_array().copy()
            self._drag = ("lasso", remove)
            self._pts = [q]
        elif self.tool == "colour":
            self.colour_clicked.emit(q.x(), q.y(), remove)
        else:
            self._before = self.mask_array().copy()
            self._drag = ("brush", q, remove)
            self._dab(q, q, remove)

    def mouseMoveEvent(self, e):
        pos = e.position()
        self._mouse = pos
        if not self._drag:
            self.setCursor(Qt.CrossCursor if self.qimg is not None and (self.box_only or self.tool != "brush")
                           else Qt.BlankCursor if self.qimg is not None and self.tool == "brush"
                           and not self.showing_original else Qt.ArrowCursor)
            self.update()
            return
        kind = self._drag[0]
        if kind == "pan":
            self.off = self._drag[2] + (pos - self._drag[1])
            self.update()
        elif kind == "brush":
            q = self.to_image(pos)
            self._dab(self._drag[1], q, self._drag[2])
            self._drag = ("brush", q, self._drag[2])
        elif kind == "box":
            self._drag = ("box", self._drag[1], self.to_image(pos), self._drag[3])
            self.update()
        elif kind == "lasso":
            self._pts.append(self.to_image(pos))
            self.update()

    def mouseReleaseEvent(self, e):
        if not self._drag:
            return
        kind = self._drag[0]
        if kind == "pan":
            self.setCursor(Qt.ArrowCursor)
        elif kind == "brush":
            self.stroke_done.emit(self._before)
        elif kind == "box":
            a, b, remove = self._drag[1], self._drag[2], self._drag[3]
            r = QRectF(a, b).normalized().intersected(QRectF(0, 0, self.qimg.width(), self.qimg.height()))
            if r.width() >= 3 and r.height() >= 3:
                if self.box_only:
                    self._drag = None
                    self.box_drawn.emit((int(r.left()), int(r.top()), int(r.right()), int(r.bottom())))
                    self.update()
                    return
                before = self.mask_array().copy()
                self._paint_mask(lambda q, c: q.fillRect(r, c), remove)
                self.stroke_done.emit(before)
        elif kind == "lasso":
            remove = self._drag[1]
            if len(self._pts) > 2:
                poly = QPolygonF(self._pts)

                def draw(q, c):
                    path = QPainterPath()
                    path.addPolygon(poly)
                    q.fillPath(path, c)
                self._paint_mask(draw, remove)
                self.stroke_done.emit(self._before)
            self._pts = []
        self._drag = None
        self.update()

    def leaveEvent(self, _e):
        self._mouse = None
        self.update()


class EraserPage(Page):
    title = "Eraser"
    subtitle = ("Select a logo, text or anything else and it's filled in seamlessly. See-through watermarks on many "
                "pictures can be taken off, bringing back what was under them.")
    key = "eraser"
    icon = "eraser"
    own_keys = ("Eraser", [
        ("B  L  M  C", "Brush, Lasso, Box, Colour"), ("[ ]", "Smaller or bigger brush"),
        ("Ctrl + drag or click", "Take away from the selection"), ("T", "Find text"),
        ("Enter", "Erase what's selected"), ("Esc", "Clear the selection"), ("Ctrl+Z / Ctrl+Y", "Undo / redo"),
        ("Space (hold)", "Show the original"), ("Wheel / right-drag", "Zoom / move around"), ("0 / 1", "Fit / real pixels"),
        ("↑ ↓", "Previous or next picture"), ("Ctrl+S", "Save")])

    def build(self):
        s = settings.load()
        self.mode = s.get("eraser_mode", "erase")
        self.lists = {"erase": [], "watermark": []}
        self.state = {}            # path -> {"orig", "img", "mask", "undo": [], "redo": []}
        self.wm = None
        self.wm_box = None         # (path, (x0, y0, x1, y1))
        self.wm_cache = {}         # path -> watermark taken off (array)
        self.busy = False
        self.current = None
        self._gen = 0

        bar, rows = toolbar()
        row = tool_row()
        self.seg = Segmented([("erase", "Erase"), ("watermark", "Watermark on many pictures")], self.mode)
        self.seg.changed.connect(self.set_mode)
        row.addWidget(self.seg)
        row.addSpacing(10)
        self.add_btn = add = button("Add pictures…", "primary", icons.icon("image", theme.ON_ACCENT, 16))
        add.clicked.connect(self.choose_files)
        row.addWidget(add)
        addf = button("Add a folder…", icon=icons.icon("folder", theme.TEXT, 16))
        addf.clicked.connect(self.choose_folder)
        row.addWidget(addf)
        row.addStretch(1)
        row.addWidget(label("Save", "muted"))
        self.save_mode = QComboBox()
        for k, t in SAVE_MODES:
            self.save_mode.addItem(t, k)
        self.save_mode.setCurrentIndex(max(0, self.save_mode.findData(s.get("eraser_save", "next"))))
        self.save_mode.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.save_mode.currentIndexChanged.connect(lambda _i: settings.save({"eraser_save": self.save_mode.currentData()}))
        row.addWidget(self.save_mode)
        self.save_btn = button("Save", "primary", icons.icon("save", theme.ON_ACCENT, 16), tip="Ctrl+S")
        self.save_btn.clicked.connect(self.save)
        row.addWidget(self.save_btn)
        rows.addLayout(row)

        # erase tools
        self.tools_erase = QWidget()
        te = FlexRow(self.tools_erase, spacing=8)  # wraps onto another line in a narrow window
        self.tool = Segmented(TOOLS, s.get("eraser_tool", "brush"))
        self.tool.changed.connect(self._tool_changed)
        te.addWidget(self.tool)
        te.addWidget(label("Size", "muted"))
        self.size = QSlider(Qt.Horizontal)
        self.size.setRange(2, 400)
        self.size.setValue(int(s.get("eraser_size", 30)))
        self.size.setFixedWidth(120)
        self.size.valueChanged.connect(self._size_changed)
        te.addWidget(self.size)
        self.size_label = label(f"{self.size.value()} px", "value")
        self.size_label.setMinimumWidth(48)
        te.addWidget(self.size_label)
        te.addWidget(label("Colour range", "muted"))
        self.tol = QSpinBox()
        self.tol.setRange(1, 120)
        self.tol.setValue(int(s.get("eraser_tolerance", 28)))
        self.tol.setToolTip("How different a colour can be and still count as the same when you click with the "
                            "Colour tool")
        self.tol.valueChanged.connect(lambda v: settings.save({"eraser_tolerance": v}))
        te.addWidget(self.tol)
        self.find_btn = button("Find text", "ghost", tip="Select the letters of any text in the picture (T)")
        self.find_btn.clicked.connect(self.find_text)
        te.addWidget(self.find_btn)
        self.clear_btn = button("Clear selection", "ghost", tip="Esc")
        self.clear_btn.clicked.connect(self.clear_selection)
        te.addWidget(self.clear_btn)
        te.addStretch(1)
        self.undo_btn = button("Undo", "ghost", icons.icon("undo", theme.TEXT, 16), tip="Ctrl+Z")
        self.undo_btn.clicked.connect(self.undo)
        self.redo_btn = button("Redo", "ghost", tip="Ctrl+Y")
        self.redo_btn.clicked.connect(self.redo)
        te.addWidget(self.undo_btn)
        te.addWidget(self.redo_btn)
        self.erase_btn = button("Erase", "primary", icons.icon("eraser", theme.ON_ACCENT, 16),
                                tip="Fill in what's selected (Enter)")
        self.erase_btn.clicked.connect(self.erase)
        te.addWidget(self.erase_btn)

        # watermark tools
        self.tools_wm = QWidget()
        tw = FlexRow(self.tools_wm, spacing=8)
        self.wm_note = label("", "muted", wrap=True)
        tw.addWidget(self.wm_note, 1)
        self.fill_solid = QCheckBox("Fill in where it's too solid to see through")
        self.fill_solid.setChecked(s.get("eraser_fill_solid", True))
        self.fill_solid.setToolTip("Parts of a watermark that are (nearly) solid hide what's under them: those "
                                   "pixels are filled in with the AI instead.")
        self.fill_solid.toggled.connect(lambda v: (settings.save({"eraser_fill_solid": v}), self._wm_reset_cache()))
        tw.addWidget(self.fill_solid)
        self.work_btn = button("Work it out", "primary", icons.icon("eraser", theme.ON_ACCENT, 16),
                               tip="Find the watermark in every picture and work out its colour and opacity")
        self.work_btn.clicked.connect(self.work_out)
        tw.addWidget(self.work_btn)

        self.tool_stack = QStackedWidget()
        self.tool_stack.addWidget(self.tools_erase)
        self.tool_stack.addWidget(self.tools_wm)
        rows.addWidget(self.tool_stack)
        self.body.addWidget(bar)
        self.panels.append(bar)

        self.side = Box("Pictures", min_w=220)
        self.list = QListWidget()
        self.list.setIconSize(QSize(44, 44))
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.setTextElideMode(Qt.ElideMiddle)
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.currentRowChanged.connect(self._picked)
        self.side.v.addWidget(self.list, 1)
        r3 = QHBoxLayout()
        self.remove_btn = button("Remove", "ghost", tip="Take it off the list (nothing on disk changes)")
        self.remove_btn.clicked.connect(self.remove)
        self.clear_list = button("Clear", "ghost", tip="Take them all off the list")
        self.clear_list.clicked.connect(self.clear_all)
        r3.addWidget(self.remove_btn)
        r3.addWidget(self.clear_list)
        r3.addStretch(1)
        self.side.v.addLayout(r3)
        self.side_note = label("", "caption", wrap=True)
        self.side.v.addWidget(self.side_note)
        self.panels.append(self.side)

        mid = QWidget()
        mv = QVBoxLayout(mid)
        mv.setContentsMargins(0, 0, 0, 0)
        self.canvas = Canvas()
        self.canvas.tool = self.tool.value()
        self.canvas.size = self.size.value()
        self.canvas.stroke_done.connect(self._stroke_done)
        self.canvas.colour_clicked.connect(self._colour_clicked)
        self.canvas.box_drawn.connect(self._wm_box_drawn)
        mv.addWidget(self.canvas, 1)
        self.status = label("", "caption")
        mv.addWidget(self.status)
        self.cols = splitter("eraser_cols", Qt.Horizontal, [self.side, mid], [250, 1100])
        self.body.addWidget(self.cols, 1)
        self.set_mode(self.mode, first=True)

    # ----- modes and lists -----
    def set_mode(self, mode, first=False):
        self.mode = mode
        settings.save({"eraser_mode": mode})
        self.seg.set_value(mode)
        self.tool_stack.setCurrentIndex(0 if mode == "erase" else 1)
        self.canvas.box_only = mode == "watermark"
        self.save_mode.setItemText(0, "next to the original, as “… (erased)”" if mode == "erase"
                                   else "next to the original, as “… (no watermark)”")
        self.refresh()

    def paths(self):
        return self.lists[self.mode]

    def choose_files(self):
        start = settings.load().get("eraser_last_dir", "")
        filt = "Pictures (" + " ".join(f"*{e}" for e in sorted(iv.IMAGE_TYPES)) + ")"
        chosen, _f = QFileDialog.getOpenFileNames(self, "Choose pictures", start, filt)
        if chosen:
            settings.save({"eraser_last_dir": str(Path(chosen[0]).parent)})
            self.add([str(Path(c)) for c in chosen])

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder of pictures",
                                                  settings.load().get("eraser_last_dir", ""))
        if folder:
            settings.save({"eraser_last_dir": folder})
            self.add([folder])

    def add(self, items):
        new = []
        for p in items:
            P = Path(p)
            if P.is_dir():
                new += sorted(str(f) for f in P.rglob("*") if f.suffix.lower() in iv.IMAGE_TYPES and f.is_file()
                              and not f.name.startswith("."))
            elif P.suffix.lower() in iv.IMAGE_TYPES:
                new.append(str(P))
        lst = self.paths()
        new = [p for p in new if p not in lst]
        if not new:
            return
        lst += new
        if self.mode == "watermark":
            self._wm_forget()
        self.refresh(select=lst.index(new[0]))

    def remove(self):
        row = self.list.currentRow()
        lst = self.paths()
        if 0 <= row < len(lst):
            p = lst.pop(row)
            if self.mode == "erase":
                self.state.pop(p, None)
            else:
                self._wm_forget()
            self.refresh(select=min(row, len(lst) - 1))

    def clear_all(self):
        if self.mode == "erase" and any(self._edited(p) for p in self.paths()) and not dialogs.ask(
                "Clear the list?", "Erasing you haven't saved will be lost.", "Clear", kind="danger"):
            return
        for p in self.paths():
            self.state.pop(p, None) if self.mode == "erase" else None
        self.lists[self.mode] = []
        if self.mode == "watermark":
            self._wm_forget()
        self.refresh()

    def refresh(self, select=None):
        lst = self.paths()
        self.list.blockSignals(True)
        self.list.clear()
        for p in lst:
            it = QListWidgetItem(self._item_text(p))
            it.setToolTip(p)
            it.setData(ROLE, p)
            self.list.addItem(it)
        self.list.blockSignals(False)
        n = len(lst)
        self.remove_btn.setEnabled(bool(n))
        self.clear_list.setEnabled(bool(n))
        if self.mode == "erase":
            self.side_note.setText("Select what to remove, then Erase. Hold Space to compare with the original."
                                   if n else "")
            self.canvas.empty_text = ("Add pictures (or drop them here), select what to remove, and press Erase. It's "
                                      "filled in to match what's round it.")
        else:
            self.side_note.setText("Pictures with the same see-through watermark. The more, the better: 10 or more "
                                   "is good." if n else "")
            self.canvas.empty_text = ("Add pictures that all have the same see-through watermark (or drop them here), "
                                      "then draw a box round it on any one of them.")
        if n:
            row = select if select is not None and 0 <= select < n else max(0, min(self.list.currentRow(), n - 1))
            self.list.setCurrentRow(row)
            self._picked(row)
        else:
            self.current = None
            self.canvas.marks = []
            self.canvas.set_picture(None, None)
            self.status.setText("")
        self._update_buttons()

    def _item_text(self, p):
        name = Path(p).name
        if self.mode == "erase":
            return name + ("  •" if self._edited(p) else "")
        if self.wm is not None:
            if p in getattr(self.wm, "found", set()):
                return name
            if p in self.wm.places:
                return name + "  (place guessed)"
        return name

    def _update_buttons(self):
        if self.mode == "erase":
            edited = [p for p in self.paths() if self._edited(p)]
            st = self.state.get(self.current) if self.current else None
            self.undo_btn.setEnabled(bool(st and st["undo"]))
            self.redo_btn.setEnabled(bool(st and st["redo"]))
            has_sel = bool(self.canvas.mask is not None and self.canvas.mask_array().any())
            self.erase_btn.setEnabled(has_sel and not self.busy)
            self.find_btn.setEnabled(self.current is not None and not self.busy)
            self.save_btn.setEnabled(bool(edited) and not self.busy)
            self.save_btn.setText(f"Save {len(edited)}" if len(edited) > 1 else "Save")
            # the one white button is the next step: add pictures, erase what's selected, then save
            n = len(self.paths())
            lead(self.add_btn, not n, "image")
            lead(self.erase_btn, bool(n) and (has_sel or not edited), "eraser")
            lead(self.save_btn, bool(edited) and not has_sel, "save")
        else:
            n = len(self.paths())
            self.work_btn.setEnabled(self.wm_box is not None and n >= 3 and not self.busy)
            self.save_btn.setEnabled(self.wm is not None and not self.busy)
            self.save_btn.setText(f"Save all {n}" if self.wm is not None else "Save all")
            lead(self.add_btn, n < 3, "image")
            lead(self.work_btn, n >= 3 and self.wm is None, "eraser")
            lead(self.save_btn, self.wm is not None, "save")
            if n < 3:
                self.wm_note.setText("Add at least 3 pictures with the same watermark (10 or more works best).")
            elif self.wm_box is None:
                self.wm_note.setText("Draw a box round the watermark on any picture.")
            elif self.wm is None:
                self.wm_note.setText(f"Box drawn on {Path(self.wm_box[0]).name}. Now Work it out.")
            else:
                found = len(getattr(self.wm, "found", ()))
                self.wm_note.setText(f"Found in {found} of {n} pictures · up to "
                                     f"{self.wm.strength().max() * 100:.0f}% opaque. Hold Space to see a picture "
                                     "before.")

    # ----- showing a picture -----
    def _load(self, path):
        img, _alpha, _keep = cm.open_picture(path)
        return np.ascontiguousarray(np.asarray(img.convert("RGB")))

    def _picked(self, row):
        lst = self.paths()
        if not (0 <= row < len(lst)):
            return
        path = lst[row]
        self.current = path
        if self.mode == "erase":
            st = self.state.get(path)
            if st is None:
                try:
                    arr = self._load(path)
                except Exception as exc:
                    self.canvas.set_picture(None, None)
                    self.status.setText(f"Couldn't open it: {exc}")
                    return
                st = self.state[path] = {"orig": arr, "img": arr, "mask": None, "undo": [], "redo": []}
            self.canvas.marks = []
            self.canvas.set_picture(st["img"], st["orig"], st["mask"])
            h, w = st["img"].shape[:2]
            self.status.setText(f"{Path(path).name} · {w} × {h}" + (" · erased (not saved yet)"
                                                                     if self._edited(path) else ""))
        else:
            self._wm_show(path)
        self._update_buttons()

    def _edited(self, p):
        st = self.state.get(p)
        return bool(st) and st["img"] is not st["orig"]

    # ----- selecting -----
    def _tool_changed(self, t):
        self.canvas.tool = t
        settings.save({"eraser_tool": t})

    def _size_changed(self, v):
        self.canvas.size = v
        self.size_label.setText(f"{v} px")
        settings.save({"eraser_size": v})
        self.canvas.update()

    def _stroke_done(self, before):
        st = self.state.get(self.current)
        if st is None:
            return
        self._push(st, ("mask", before))
        st["mask"] = self.canvas.mask_array().copy()
        self._update_buttons()

    def _push(self, st, entry):
        st["undo"].append(entry)
        del st["undo"][:-HISTORY * 4]
        st["redo"].clear()

    def _colour_clicked(self, x, y, remove):
        st = self.state.get(self.current)
        if st is None:
            return
        h, w = st["img"].shape[:2]
        if not (0 <= x < w and 0 <= y < h):
            return
        before = self.canvas.mask_array().copy()
        area = er.similar_colour(st["img"], x, y, self.tol.value())
        new = (before & ~area) if remove else (before | area)
        self._push(st, ("mask", before))
        st["mask"] = new
        self.canvas.set_mask(new)
        self._update_buttons()

    def clear_selection(self):
        st = self.state.get(self.current)
        if st is None or self.canvas.mask is None:
            return
        before = self.canvas.mask_array().copy()
        if not before.any():
            return
        self._push(st, ("mask", before))
        st["mask"] = np.zeros_like(before)
        self.canvas.set_mask(st["mask"])
        self._update_buttons()

    def undo(self):
        self._step_history("undo", "redo")

    def redo(self):
        self._step_history("redo", "undo")

    def _step_history(self, take, give):
        st = self.state.get(self.current)
        if not st or not st[take]:
            return
        kind, *data = st[take].pop()
        cur_mask = self.canvas.mask_array().copy()
        if kind == "mask":
            st[give].append(("mask", cur_mask))
            st["mask"] = data[0]
            self.canvas.set_mask(data[0])
        else:
            st[give].append(("image", st["img"], cur_mask))
            st["img"], st["mask"] = data[0], data[1]
            self.canvas.set_picture(st["img"], st["orig"], st["mask"], keep_view=True)
        self._refresh_item(self.current)
        self._update_buttons()

    def _refresh_item(self, path):
        for i in range(self.list.count()):
            if self.list.item(i).data(ROLE) == path:
                self.list.item(i).setText(self._item_text(path))

    # ----- the AI models -----
    def need_models(self, then):
        """Run then() once the models are here, asking before downloading them."""
        missing = er.missing()
        if not missing:
            then()
            return
        size = fileops.human_size(er.download_size(missing))
        names = " and ".join(er.MODELS[k]["name"] for k in missing)
        if not dialogs.ask("Download the Eraser's AI models?",
                           f"The {names} ({size} in all) are downloaded from Hugging Face (OpenCV's copies, "
                           "Apache-2.0 licence) into the folder below, once. After that everything runs on this "
                           "computer, without the internet.", f"Download {size}",
                           items=[(str(er.model_path(missing[0]).parent), "destination")], icon_name="eraser"):
            return
        self.app.start(jobs.Job("Downloading the Eraser's AI models", er.install, missing, short="Downloading models",
                                done=lambda j: then() if j.finished == "done" else None,
                                failed=lambda j: dialogs.error("Couldn't download the models", str(j.error))))

    # ----- erasing -----
    def erase(self):
        st = self.state.get(self.current)
        if st is None or self.busy:
            return True
        mask = self.canvas.mask_array().copy()
        if not mask.any():
            return True
        self.need_models(lambda: self._erase(self.current, mask))
        return True

    def _erase(self, path, mask):
        st = self.state.get(path)
        if st is None:
            return
        self.busy = True
        self._update_buttons()
        img = st["img"]

        def work(log, progress):
            progress(0, 1, "Starting the AI")
            where = er.device()
            log(f"Filling in on the {where}.")
            out = er.fill(img, mask, progress=lambda d, t: progress(d, max(t, 1), f"Filling in ({where})"))
            return {"summary": "Erased", "out": out}

        def done(job):
            self.busy = False
            res = job.result if isinstance(job.result, dict) else {}
            if job.finished == "done" and "out" in res and path in self.state:
                s2 = self.state[path]
                self._push(s2, ("image", s2["img"], mask))
                s2["img"], s2["mask"] = res["out"], None
                if self.current == path:
                    self.canvas.set_picture(s2["img"], s2["orig"], None, keep_view=True)
                    self._picked(self.list.currentRow())
                self._refresh_item(path)
            self._update_buttons()
        self.app.start(jobs.Job(f"Erasing from {Path(path).name}", work, short="Erasing", done=done,
                                failed=lambda j: (setattr(self, "busy", False), self._update_buttons(),
                                                  dialogs.error("Couldn't erase it", str(j.error)))))

    def find_text(self):
        st = self.state.get(self.current)
        if st is None or self.busy:
            return True
        self.need_models(lambda: self._find_text(self.current))
        return True

    def _find_text(self, path):
        st = self.state.get(path)
        if st is None:
            return
        img = st["img"]

        def work(log, progress):
            progress(0, 2, "Looking for text")
            boxes = er.find_text(img)
            progress(1, 2, "Picking out the letters")
            letters = er.text_strokes(img, boxes) if boxes.any() else boxes
            progress(2, 2, "Done")
            return {"summary": "Text found" if letters.any() else "No text found", "mask": letters}

        def done(job):
            res = job.result if isinstance(job.result, dict) else {}
            if "mask" not in res or path not in self.state:
                return
            if not res["mask"].any():
                self.app.toast("No text was found in this picture.", "info")
                return
            s2 = self.state[path]
            before = self.canvas.mask_array().copy() if self.current == path else (
                s2["mask"] if s2["mask"] is not None else np.zeros(img.shape[:2], bool))
            self._push(s2, ("mask", before))
            s2["mask"] = before | res["mask"]
            if self.current == path:
                self.canvas.set_mask(s2["mask"])
            self._update_buttons()
        self.app.start(jobs.Job(f"Finding text in {Path(path).name}", work, short="Finding text", done=done,
                                failed=lambda j: dialogs.error("Couldn't look for text", str(j.error))))

    # ----- watermarks -----
    def _wm_forget(self):
        self.wm = None
        self.wm_cache = {}
        if self.wm_box and self.wm_box[0] not in self.lists["watermark"]:
            self.wm_box = None

    def _wm_reset_cache(self):
        self.wm_cache = {}
        if self.mode == "watermark" and self.current:
            self._wm_show(self.current)

    def _wm_box_drawn(self, box):
        if self.mode != "watermark" or not self.current:
            return
        self.wm_box = (self.current, box)
        self.wm = None
        self.wm_cache = {}
        self._wm_show(self.current)
        self.refresh(select=self.list.currentRow())

    def _wm_show(self, path):
        try:
            arr = self._load(path)
        except Exception as exc:
            self.canvas.set_picture(None, None)
            self.status.setText(f"Couldn't open it: {exc}")
            return
        marks = []
        if self.wm is not None and path in self.wm.places:
            x, y, sc, _score = self.wm.places[path]
            found = path in getattr(self.wm, "found", set())
            marks.append((x, y, x + self.wm.size[0] * sc, y + self.wm.size[1] * sc,
                          "" if found else "guessed", found))
        elif self.wm_box and self.wm_box[0] == path:
            x0, y0, x1, y1 = self.wm_box[1]
            marks.append((x0, y0, x1, y1, "watermark", True))
        self.canvas.marks = marks
        if self.wm is None:
            self.canvas.set_picture(arr, None, keep_view=True)
            self.status.setText(f"{Path(path).name} · {arr.shape[1]} × {arr.shape[0]}")
            return
        if path in self.wm_cache:
            self.canvas.set_picture(self.wm_cache[path], arr, keep_view=True)
            self.status.setText(f"{Path(path).name} · watermark taken off (hold Space to see it before)")
            return
        self.canvas.set_picture(arr, None, keep_view=True)
        self.status.setText("Taking the watermark off…")
        self._gen += 1
        gen, wm, fill_solid = self._gen, self.wm, self.fill_solid.isChecked()

        def work():
            try:
                out = er.remove_watermark(arr, wm, wm.places[path], fill_solid=fill_solid and not er.missing_lama())
            except Exception as exc:
                out = exc
            self.app.on_main(lambda: self._wm_done(gen, path, arr, out))
        threading.Thread(target=work, daemon=True).start()

    def _wm_done(self, gen, path, arr, out):
        if isinstance(out, Exception):
            self.status.setText(f"Couldn't take it off: {out}")
            return
        self.wm_cache[path] = out
        if gen == self._gen and self.current == path and self.mode == "watermark":
            self.canvas.set_picture(out, arr, keep_view=True)
            self.status.setText(f"{Path(path).name} · watermark taken off (hold Space to see it before)")

    def work_out(self):
        if self.busy or not self.wm_box:
            return
        if self.fill_solid.isChecked() and er.missing_lama():
            self.need_models(self._work_out)
        else:
            self._work_out()

    def _work_out(self):
        lst = list(self.lists["watermark"])
        ref_path, box = self.wm_box
        if ref_path not in lst:
            return
        self.busy = True
        self._update_buttons()

        def work(log, progress):
            wm = er.estimate(lst, self._load, lst.index(ref_path), box, log=log, progress=progress)
            return {"summary": f"Watermark found in {len(wm.found)} of {len(lst)} pictures", "wm": wm}

        def done(job):
            self.busy = False
            res = job.result if isinstance(job.result, dict) else {}
            if "wm" in res:
                self.wm = res["wm"]
                self.wm_cache = {}
            self.refresh(select=self.list.currentRow())

        def failed(job):
            self.busy = False
            self._update_buttons()
            dialogs.error("Couldn't work out the watermark", str(job.error))
        self.app.start(jobs.Job(f"Working out the watermark on {plural(len(lst), 'picture')}", work,
                                short="Watermark", done=done, failed=failed))

    # ----- saving -----
    def save(self):
        if self.busy:
            return True
        if self.mode == "erase":
            todo = [p for p in self.paths() if self._edited(p)]
        else:
            todo = list(self.paths()) if self.wm is not None else []
        if not todo:
            return True
        mode = self.save_mode.currentData()
        folder = None
        if mode == "folder":
            folder = QFileDialog.getExistingDirectory(self, "Save the pictures in",
                                                      settings.load().get("eraser_folder", ""))
            if not folder:
                return True
            settings.save({"eraser_folder": folder})
        if mode == "replace" and not dialogs.ask(
                f"Replace {plural(len(todo), 'picture')}?", "Each original goes to the Recycle Bin and the new "
                "picture takes its name and place.", "Replace", kind="danger", icon_name="eraser"):
            return True
        if self.mode == "erase":
            results = {p: self.state[p]["img"] for p in todo}
            make = None
        else:
            results = dict(self.wm_cache)
            wm, fill_solid = self.wm, self.fill_solid.isChecked() and not er.missing_lama()

            def make(path, arr):
                return er.remove_watermark(arr, wm, wm.places[path], fill_solid=fill_solid)
        tag = "erased" if self.mode == "erase" else "no watermark"
        self.busy = True
        self._update_buttons()
        self.app.start(jobs.Job(f"Saving {plural(len(todo), 'picture')}", self._save_job, todo, results, make, mode,
                                folder, tag, short="Saving", done=self._saved,
                                failed=lambda j: (setattr(self, "busy", False), self._update_buttons(),
                                                  dialogs.error("Couldn't save", str(j.error)))))
        return True

    def _save_job(self, todo, results, make, mode, folder, tag, log, progress):
        from PIL import Image
        saved, errors, done_paths = [], [], []
        for n, src in enumerate(todo):
            jobs.check_stop()
            p = Path(src)
            progress(n, len(todo), f"Saving {p.name}")
            try:
                orig, alpha, keep = cm.open_picture(src)
                if src in results:
                    arr = results[src]
                elif make is not None:
                    progress(n, len(todo), f"Taking the watermark off {p.name}")
                    arr = make(src, np.ascontiguousarray(np.asarray(orig.convert("RGB"))))
                else:
                    continue
                if (arr.shape[1], arr.shape[0]) != orig.size:
                    raise RuntimeError("the picture changed since it was opened")
                out = Image.fromarray(arr)
                if mode == "replace":
                    tmp = p.with_name(f".{p.stem}.{tag.replace(' ', '-')}{p.suffix}")
                    cm.save(out, alpha, keep, tmp)
                    try:
                        fileops.recycle(p)
                    except Exception:
                        tmp.unlink(missing_ok=True)
                        raise
                    tmp.replace(p)
                    dest = p
                else:
                    where = Path(folder) if mode == "folder" else p.parent
                    name = f"{p.stem} ({tag}){p.suffix}" if mode == "next" else p.name
                    dest = fileops.unique_path(where, name)
                    cm.save(out, alpha, keep, dest)
                saved.append(str(dest))
                done_paths.append(src)
                log(f"{p.name} → {dest}")
            except jobs.JobStopped:
                raise
            except Exception as exc:
                errors.append(f"{p.name}: {exc}")
                log(f"Couldn't save {p.name}: {exc}")
        progress(len(todo), len(todo), "Done")
        return {"summary": f"{plural(len(saved), 'picture')} saved" + (f", {len(errors)} skipped" if errors else ""),
                "saved": saved, "errors": errors, "done": done_paths}

    def _saved(self, job):
        self.busy = False
        res = job.result if isinstance(job.result, dict) else {}
        if res.get("errors"):
            dialogs.error("Some pictures were skipped", "\n".join(res["errors"][:8]))
        done = set(res.get("done", []))
        if self.mode == "erase":
            # saved pictures stay open: what was saved is now the starting point
            for p in done:
                st = self.state.get(p)
                if st:
                    st["orig"] = st["img"]
                    st["undo"].clear()
                    st["redo"].clear()
            if self.save_mode.currentData() == "replace":
                iv.forget(list(done))
        self.refresh(select=self.list.currentRow())

    # ----- dropping and keys -----
    def drop_text(self, paths_):
        n = len([p for p in paths_ if Path(p).is_dir() or Path(p).suffix.lower() in iv.IMAGE_TYPES])
        return (f"Add {plural(n, 'item')} to erase from" if self.mode == "erase" else
                f"Add {plural(n, 'item')} with the watermark") if n else ""

    def dropped(self, paths_):
        self.add(paths_)

    def key_event(self, key, mods):
        ctrl = bool(mods & Qt.ControlModifier)
        if ctrl and key == Qt.Key_S:
            return self.save()
        if ctrl and key == Qt.Key_Z and self.mode == "erase":
            self.undo()
            return True
        if ctrl and key == Qt.Key_Y and self.mode == "erase":
            self.redo()
            return True
        if ctrl or mods & Qt.AltModifier:
            return False
        if key in (Qt.Key_Up, Qt.Key_Down) and self.paths():
            row = self.list.currentRow() + (-1 if key == Qt.Key_Up else 1)
            self.list.setCurrentRow(max(0, min(len(self.paths()) - 1, row)))
            return True
        if key == Qt.Key_0:
            self.canvas.fit()
            return True
        if key == Qt.Key_1:
            self.canvas.actual()
            return True
        if self.mode != "erase":
            return False
        tools = {Qt.Key_B: "brush", Qt.Key_L: "lasso", Qt.Key_M: "box", Qt.Key_C: "colour"}
        if key in tools:
            self.tool.set_value(tools[key])
            self._tool_changed(tools[key])
            return True
        if key in (Qt.Key_BracketLeft, Qt.Key_BracketRight):
            v = self.size.value()
            self.size.setValue(max(2, int(v / 1.25)) if key == Qt.Key_BracketLeft else min(400, int(v * 1.25) + 1))
            return True
        if key in (Qt.Key_Return, Qt.Key_Enter):
            return self.erase()
        if key == Qt.Key_Escape and self.canvas.mask is not None and self.canvas.mask_array().any():
            self.clear_selection()
            return True
        if key == Qt.Key_T:
            return self.find_text()
        return False

    def space(self):
        if self.canvas.orig is not None:
            self.canvas.showing_original = True
            self.canvas.update()
            return True
        return False

    def space_release(self):
        self.canvas.showing_original = False
        self.canvas.update()

    def fit(self, actual=False):
        return self.canvas.actual() if actual else self.canvas.fit()

    def shown(self):
        QTimer.singleShot(0, self.canvas.fit)
