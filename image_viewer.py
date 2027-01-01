"""The image comparison viewer, used by Compare images and Duplicate images (modelled on Waifu2x Batch's Compare).

Modes (Q W E R):
- Hold: one picture; hold the left mouse button or Space to see the reference instead.
- Split: two pictures with a seam to drag between them.
- Side by side: every picture, each in its own pane.
- Sequence: one at a time; ← → step through them, keeping the zoom.
Zoom and pan are shared: the wheel zooms every picture around the same spot (Ctrl+wheel just the one under the
pointer), dragging pans them all (Ctrl+drag just one). 0 fits, 1 shows the pictures' own pixels at 100%.
Pictures are lined up by position within the picture, so copies of different sizes zoom and pan together.

Over each picture: its name, type, resolution, file size, colour and date; the best (by resolution, then
quality, then size) is marked."""
import math
import time
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

import fileops
import icons
import theme
from widgets import EmptyState, button, label, repolish, tag

IMAGE_TYPES = {".jpg", ".jpeg", ".jfif", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".avif"}
LOSSLESS = {"PNG", "BMP", "TIFF", "GIF"}
_cache = {}          # path -> (mtime, QImage) for the last few pictures shown
_CACHE_MAX = 24


# ----- reading pictures and their details -----
def info(path):
    """Name, type, resolution, size, colour mode and date of a picture (reads only the header)."""
    from PIL import Image
    p = Path(path)
    out = {"path": str(p), "name": p.name, "size": 0, "mtime": 0, "width": 0, "height": 0, "format": "",
           "mode": "", "frames": 1, "lossless": False, "error": ""}
    try:
        st = p.stat()
        out["size"], out["mtime"] = st.st_size, st.st_mtime
        with Image.open(p) as im:
            out["width"], out["height"] = im.size
            out["format"] = im.format or p.suffix.lstrip(".").upper()
            out["mode"] = im.mode
            out["frames"] = getattr(im, "n_frames", 1)
            out["lossless"] = out["format"] in LOSSLESS or (out["format"] == "WEBP" and
                                                            im.info.get("lossless", False))
            dpi = im.info.get("dpi")
            if dpi:
                out["dpi"] = round(float(dpi[0]))
    except Exception as exc:
        out["error"] = str(exc)
    return out


def score(i):
    """Bigger is better: resolution first, then lossless over lossy, then file size."""
    return (i.get("width", 0) * i.get("height", 0), 1 if i.get("lossless") else 0, i.get("size", 0))


def best_index(infos):
    good = [k for k, i in enumerate(infos) if not i.get("error")]
    return max(good, key=lambda k: score(infos[k])) if good else None


def describe(i):
    if i.get("error"):
        return [f"Couldn't read it: {i['error'][:80]}"]
    mode = {"RGB": "colour", "RGBA": "colour + transparency", "L": "greyscale", "LA": "greyscale + transparency",
            "P": "palette", "CMYK": "CMYK", "1": "black & white", "I;16": "16-bit greyscale"}.get(i["mode"], i["mode"])
    first = f"{i['width']} × {i['height']} · {i['format']} · {fileops.human_size(i['size'])}"
    second = mode + (f" · {i['frames']} frames" if i.get("frames", 1) > 1 else "") + \
        (f" · {i['dpi']} dpi" if i.get("dpi") else "") + \
        (" · " + time.strftime("%d %b %Y %H:%M", time.localtime(i["mtime"])) if i.get("mtime") else "")
    return [first, second]


def load_image(path):
    """A QImage of the picture (through Pillow, so WebP, TIFF and AVIF work too), cached for a few pictures."""
    p = Path(path)
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return QImage()
    hit = _cache.get(str(p))
    if hit and hit[0] == mtime:
        return hit[1]
    img = QImage(str(p))
    if img.isNull():
        try:
            from PIL import Image
            with Image.open(p) as im:
                im = im.convert("RGBA")
                data = im.tobytes("raw", "RGBA")
                img = QImage(data, im.width, im.height, 4 * im.width, QImage.Format_RGBA8888).copy()
        except Exception:
            img = QImage()
    _cache[str(p)] = (mtime, img)
    while len(_cache) > _CACHE_MAX:
        _cache.pop(next(iter(_cache)))
    return img


def forget(paths):
    for p in paths:
        _cache.pop(str(p), None)


# ----- the shared view: zoom and the spot in the middle, as fractions of each picture -----
class ViewState:
    def __init__(self):
        self.zoom = 1.0      # 1 = fit; per-pane extra zoom for Ctrl
        self.cx = 0.5
        self.cy = 0.5


class Canvas(QWidget):
    """Draws one or two pictures (two for Split and Hold) with the shared zoom and centre."""
    clicked = Signal()

    def __init__(self, viewer):
        super().__init__()
        self.viewer = viewer
        self.images = []     # [QImage] (1, or 2 for split/hold)
        self.own = None      # a ViewState of its own after Ctrl+wheel / Ctrl+drag, else None (shared)
        self.split = 0.5
        self.holding = False
        self._drag = None
        self._seam = False
        self.setMouseTracking(True)
        self.setMinimumSize(60, 60)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setAttribute(Qt.WA_OpaquePaintEvent)

    def state(self):
        return self.own or self.viewer.state

    def _geometry(self, img):
        """(scale, x, y) where the picture is drawn: scale in screen pixels per picture pixel."""
        st = self.state()
        w, h = max(1, self.width()), max(1, self.height())
        iw, ih = max(1, img.width()), max(1, img.height())
        if self.viewer.actual:
            dpr = self.devicePixelRatioF()
            scale = st.zoom / dpr
        else:
            scale = min(w / iw, h / ih) * st.zoom
        x = w / 2 - st.cx * iw * scale
        y = h / 2 - st.cy * ih * scale
        return scale, x, y

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.STAGE))
        if not self.images:
            p.end()
            return
        mode = self.viewer.mode
        smooth = True
        first = self.images[0]
        if not first.isNull():
            s, _x, _y = self._geometry(first)
            smooth = s < 2.5  # big zooms show the real pixels
        p.setRenderHint(QPainter.SmoothPixmapTransform, smooth)
        if mode == "split" and len(self.images) == 2:
            seam = int(self.width() * self.split)
            p.save()
            p.setClipRect(0, 0, seam, self.height())
            self._draw(p, self.images[0])
            p.restore()
            p.save()
            p.setClipRect(seam, 0, self.width() - seam, self.height())
            self._draw(p, self.images[1])
            p.restore()
            p.setPen(QPen(QColor(255, 255, 255, 220), 2))
            p.drawLine(seam, 0, seam, self.height())
            p.setBrush(QColor(255, 255, 255, 230))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(seam, self.height() / 2), 9, 9)
        elif mode == "hold" and len(self.images) == 2:
            self._draw(p, self.images[0] if self.holding or self.viewer.space_down else self.images[1])
        else:
            self._draw(p, self.images[0])
        p.end()

    def _draw(self, p, img):
        if img.isNull():
            p.setPen(QColor(theme.SEC))
            p.drawText(self.rect(), Qt.AlignCenter, "Couldn't show this picture")
            return
        s, x, y = self._geometry(img)
        p.drawImage(QRectF(x, y, img.width() * s, img.height() * s), img)

    # zoom and pan
    def wheelEvent(self, event):
        steps = event.angleDelta().y() / 120
        if steps:
            fx, fy = self._frac(event.position())
            self.viewer.zoom_at(1.25 ** steps, fx, fy, self if event.modifiers() & Qt.ControlModifier else None)
        event.accept()

    def _frac(self, pos):
        """Where pos falls in the picture, as fractions of it."""
        if not self.images or self.images[0].isNull():
            return 0.5, 0.5
        s, x, y = self._geometry(self.images[0])
        img = self.images[0]
        return (pos.x() - x) / (img.width() * s), (pos.y() - y) / (img.height() * s)

    def mousePressEvent(self, event):
        if event.button() in (Qt.LeftButton, Qt.RightButton):
            self._drag = event.position()
            self._moved = False
            near_seam = self.viewer.mode == "split" and abs(event.position().x() - self.width() * self.split) < 12
            self._seam = near_seam and event.button() == Qt.LeftButton
            if self.viewer.mode == "hold" and event.button() == Qt.LeftButton:
                self.holding = True
                self.viewer.holding_changed()
            event.accept()

    def mouseMoveEvent(self, event):
        if self.viewer.mode == "split":
            near = abs(event.position().x() - self.width() * self.split) < 12
            self.setCursor(Qt.SplitHCursor if near or self._seam else Qt.ArrowCursor)
        if self._drag is None:
            return
        d = event.position() - self._drag
        self._drag = event.position()
        if abs(d.x()) + abs(d.y()) > 0:
            self._moved = True
        if self._seam:
            self.split = max(0.0, min(1.0, event.position().x() / max(1, self.width())))
            self.update()
            return
        if not self.images or self.images[0].isNull():
            return
        s, _x, _y = self._geometry(self.images[0])
        img = self.images[0]
        self.viewer.pan(-d.x() / (img.width() * s), -d.y() / (img.height() * s),
                        self if event.modifiers() & Qt.ControlModifier else None)

    def mouseReleaseEvent(self, event):
        if self.holding:
            self.holding = False
            self.viewer.holding_changed()
        if self._drag is not None and not self._moved and not self._seam and event.button() == Qt.LeftButton \
                and self.viewer.mode != "hold":
            self.clicked.emit()
        self._drag = None
        self._seam = False

    def mouseDoubleClickEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            self.own = None
            self.update()
        else:
            self.viewer.fit()


class Pane(QFrame):
    """A header with a picture's details over a Canvas."""

    def __init__(self, viewer):
        super().__init__()
        self.setObjectName("ipane")
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 4, 4, 4)
        v.setSpacing(3)
        self.head = QWidget()
        hv = QVBoxLayout(self.head)
        hv.setContentsMargins(4, 0, 4, 0)
        hv.setSpacing(1)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.num = label("", "value")
        self.num.setObjectName("tilenum")
        top.addWidget(self.num)
        self.name = label("", "heading")
        self.name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        top.addWidget(self.name, 1)
        self.badges = QHBoxLayout()
        self.badges.setSpacing(4)
        top.addLayout(self.badges)
        hv.addLayout(top)
        self.details = label("", "caption")
        self.details.setWordWrap(True)
        hv.addWidget(self.details)
        self.extra = QHBoxLayout()
        self.extra.setSpacing(6)
        hv.addLayout(self.extra)
        v.addWidget(self.head)
        self.canvas = Canvas(viewer)
        v.addWidget(self.canvas, 1)

    def set_badge(self, text):
        """Replace the badges with one (or none)."""
        while self.badges.count():
            w = self.badges.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        if text:
            self.badges.addWidget(tag(text, "acc"))

    def set_info(self, number, i, best=False, note=""):
        self.num.setText(str(number))
        self.name.setText(i["name"])
        self.name.setToolTip(i["path"])
        while self.badges.count():
            w = self.badges.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        if best:
            self.badges.addWidget(tag(best if isinstance(best, str) else "Best", "acc"))
        if note:
            self.badges.addWidget(tag(note, "plain"))
        self.details.setText("\n".join(describe(i)))
        self.setProperty("best", "true" if best else "false")
        repolish(self)


class Viewer(QWidget):
    """The whole comparison: a mode bar, the panes, and keys. set_items([info, ...]) shows a set of pictures."""
    current_changed = Signal(int)    # the picture shown in Hold / Sequence (or the Split right side)
    clicked = Signal(int)
    mode_changed = Signal(str)

    LAYOUTS = [("auto", "Auto"), ("row", "In a row"), ("column", "In a column"), ("grid", "Grid")]

    MODES = [("hold", "Hold", "Q"), ("split", "Split", "W"), ("side", "Side by side", "E"), ("seq", "Sequence", "R")]

    def __init__(self, extra_head=None, settings_key=None):
        super().__init__()
        self.settings_key = settings_key   # remembers the side-by-side layout under this name
        saved = {}
        if settings_key:
            import settings
            saved = settings.load().get(f"{settings_key}_layout", {}) or {}
        self.layout_mode = saved.get("mode", "auto")
        self.grid_cols = int(saved.get("cols", 2))
        self.grid_rows = int(saved.get("rows", 2))
        self.grid_by = saved.get("by", "cols")    # which of the two you set; the other follows
        self.state = ViewState()
        self.mode = "side"
        self.actual = False
        self.space_down = False
        self.infos = []
        self.best = None
        self.notes = {}
        self.current = 0          # shown picture (Sequence / Hold) and the right side of Split
        self.ref = 0              # the reference: what Hold shows while held, and the left side of Split
        self.extra_head = extra_head  # fn(pane, index) -> adds widgets under a pane's details
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        self.bar = QFrame()
        self.bar.setObjectName("panel")
        bh = QHBoxLayout(self.bar)
        bh.setContentsMargins(8, 4, 8, 4)
        bh.setSpacing(6)
        from widgets import Segmented
        self.modes = Segmented([(k, t) for k, t, _ in self.MODES], self.mode)
        for k, t, key in self.MODES:
            self.modes.buttons[k].setToolTip(f"{t} ({key})")
        self.modes.changed.connect(self.set_mode)
        bh.addWidget(self.modes)
        zout = button("−", "ghost", tip="Zoom out (−)")
        zout.setFixedWidth(34)
        zout.setAccessibleName("Zoom out")
        zout.clicked.connect(lambda: self.zoom_at(0.8, None, None))
        self.zlab = label("Fit", "caption")
        self.zlab.setMinimumWidth(96)
        self.zlab.setAlignment(Qt.AlignCenter)
        zin = button("+", "ghost", tip="Zoom in (+)")
        zin.setFixedWidth(34)
        zin.setAccessibleName("Zoom in")
        zin.clicked.connect(lambda: self.zoom_at(1.25, None, None))
        fit = button("Fit", "ghost", tip="Fit (0)")
        fit.clicked.connect(self.fit)
        one = button("1:1", "ghost", tip="The pictures' own pixels at 100% (1)")
        one.clicked.connect(self.actual_size)
        for w in (zout, self.zlab, zin, fit, one):
            bh.addWidget(w)
        # Hold / Split: swap the two sides
        self.swap_btn = button("Swap", "ghost", tip="Swap the reference and the other picture (X)")
        self.swap_btn.clicked.connect(self.swap)
        bh.addWidget(self.swap_btn)
        # Side by side: how the pictures are laid out
        from PySide6.QtWidgets import QComboBox, QSpinBox
        self.layout_box = QWidget()
        lb = QHBoxLayout(self.layout_box)
        lb.setContentsMargins(6, 0, 0, 0)
        lb.setSpacing(4)
        lb.addWidget(label("Layout", "caption"))
        self.layout_combo = QComboBox()
        for k, t in self.LAYOUTS:
            self.layout_combo.addItem(t, k)
        self.layout_combo.setCurrentIndex(max(0, self.layout_combo.findData(self.layout_mode)))
        self.layout_combo.setToolTip("Auto picks the arrangement that shows the pictures biggest")
        self.layout_combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.layout_combo.currentIndexChanged.connect(lambda _i: self.set_layout(self.layout_combo.currentData()))
        lb.addWidget(self.layout_combo)
        self.cols_spin = QSpinBox()
        self.cols_spin.setRange(1, 20)
        self.cols_spin.setPrefix("Columns ")
        self.rows_spin = QSpinBox()
        self.rows_spin.setRange(1, 20)
        self.rows_spin.setPrefix("Rows ")
        self.cols_spin.valueChanged.connect(lambda v: self._grid_set("cols", v))
        self.rows_spin.valueChanged.connect(lambda v: self._grid_set("rows", v))
        lb.addWidget(self.cols_spin)
        lb.addWidget(self.rows_spin)
        bh.addWidget(self.layout_box)
        self.pick = label("", "caption")
        self.pick.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        bh.addWidget(self.pick, 1)
        self.hint = label("", "caption")
        self.hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.hint.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        bh.addWidget(self.hint, 2)
        v.addWidget(self.bar)
        self.area = QWidget()
        self.grid = QGridLayout(self.area)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(theme.GAP - 2)
        v.addWidget(self.area, 1)
        self.panes = []
        self.empty = EmptyState("image", "")
        self.grid.addWidget(self.empty, 0, 0)
        self.heads_hidden = False

    # ----- what to show -----
    def set_items(self, infos, best=None, notes=None, keep_view=False, pair=None):
        """pair: (reference, other) indexes to show in Hold and Split (and other for Sequence)."""
        self.infos = list(infos)
        self.best = best_index(self.infos) if best is None else best
        self.notes = notes or {}
        self.current = min(self.current, max(0, len(self.infos) - 1)) if keep_view else (1 if len(infos) > 1 else 0)
        self.ref = 0 if not keep_view or self.ref >= len(self.infos) else self.ref
        if self.best is not None and not keep_view:
            # the reference is the best; the other side starts on the next one
            self.ref = self.best
            self.current = next((k for k in range(len(self.infos)) if k != self.best), self.best)
        if pair is not None and len(self.infos) > 0:
            self.ref = min(max(pair[0], 0), len(self.infos) - 1)
            self.current = min(max(pair[1], 0), len(self.infos) - 1)
        if not keep_view:
            self.state = ViewState()
            self.actual = False
        self.rebuild()

    def set_pair(self, ref=None, current=None):
        """Choose the reference (Hold's held picture, Split's left) and/or the other picture."""
        n = len(self.infos)
        if not n:
            return
        if ref is not None and 0 <= ref < n:
            if ref == self.current:
                self.current = self.ref
            self.ref = ref
        if current is not None and 0 <= current < n:
            if current == self.ref and n > 1:
                self.ref = self.current
            self.current = current
        if self.mode != "side":
            self._show_single()
        self._labels()

    def swap(self):
        if len(self.infos) > 1 and self.mode in ("hold", "split"):
            self.ref, self.current = self.current, self.ref
            self._show_single()
            self._labels()
            return True
        return False

    def set_empty(self, text, intro=False):
        """Show a sentence where the pictures go; intro: it's the tool's first visit (nothing added yet), so its
        name and what it does show above (Intro)."""
        self.infos = []
        self.rebuild()
        self.empty.show_intro(intro)
        self.empty.set_text(text)

    def rebuild(self):
        for p in self.panes:
            self.grid.removeWidget(p)
            p.hide()
            p.deleteLater()
        self.panes = []
        n = len(self.infos)
        self.empty.setVisible(n == 0)
        self.bar.setVisible(n > 0)
        if not n:
            return
        if self.mode == "side":
            for k in range(n):
                pane = Pane(self)
                self._fill(pane, k)
                pane.canvas.images = [load_image(self.infos[k]["path"])]
                pane.canvas.clicked.connect(lambda k=k: self.clicked.emit(k))
                self.panes.append(pane)
            self._arrange()
        else:
            pane = Pane(self)
            pane.canvas.clicked.connect(lambda: self.clicked.emit(self.current))
            self.panes.append(pane)
            for c in range(max(self.grid.columnCount(), 1) + 1):
                self.grid.setColumnStretch(c, 1 if c == 0 else 0)
            for r in range(max(self.grid.rowCount(), 1) + 1):
                self.grid.setRowStretch(r, 1 if r == 0 else 0)
            self.grid.addWidget(pane, 0, 0)
            self._show_single()
        for p in self.panes:
            p.head.setVisible(not self.heads_hidden)
        self._labels()
        self._layout_controls()

    def _fill(self, pane, k):
        pane.set_info(k + 1, self.infos[k], k == self.best, self.notes.get(k, ""))
        if self.extra_head:
            self.extra_head(pane, k)

    def _show_single(self):
        if not self.panes:
            return
        pane = self.panes[0]
        n = len(self.infos)
        cur = min(self.current, n - 1)
        ref = min(self.ref, n - 1)
        if self.mode in ("split", "hold") and n > 1:
            if cur == ref:
                cur = (ref + 1) % n
                self.current = cur
            pane.canvas.images = [load_image(self.infos[ref]["path"]), load_image(self.infos[cur]["path"])]
            self._fill(pane, cur)
            if self.mode == "hold" and self.best == ref and ref != cur:
                pane.set_badge("The held one is best")
            if self.mode == "split":
                pane.name.setText(f"{self.infos[ref]['name']}  |  {self.infos[cur]['name']}")
                pane.details.setText(f"Left ({ref + 1}): " + "  ".join(describe(self.infos[ref])[:1]) +
                                     f"\nRight ({cur + 1}): " + "  ".join(describe(self.infos[cur])[:1]))
                pane.num.setText(f"{ref + 1}|{cur + 1}")
                side = "Left is best" if self.best == ref else "Right is best" if self.best == cur else ""
                pane.set_badge(side)
        else:
            pane.canvas.images = [load_image(self.infos[cur]["path"])]
            self._fill(pane, cur)
        pane.canvas.update()
        self.current_changed.emit(cur)

    def grid_shape(self, n=None):
        """(columns, rows) for n pictures side by side with the chosen layout (None for Auto)."""
        n = len(self.infos) if n is None else n
        if n <= 0:
            return 1, 1
        if self.layout_mode == "row":
            return n, 1
        if self.layout_mode == "column":
            return 1, n
        if self.layout_mode == "grid":
            if self.grid_by == "rows":
                rows = max(1, min(self.grid_rows, n))
                return math.ceil(n / rows), rows
            cols = max(1, min(self.grid_cols, n))
            return cols, math.ceil(n / cols)
        return None

    def _arrange(self):
        n = len(self.panes)
        if not n:
            return
        shape = self.grid_shape(n)
        if shape:
            best_cols = shape[0]
        else:
            W, H = max(1, self.area.width()), max(1, self.area.height())
            ratio = sum((i.get("width") or 4) / max(1, i.get("height") or 3) for i in self.infos) / n
            head = 0 if self.heads_hidden else 56
            best_cols, best_area = 1, -1
            for cols in range(1, n + 1):
                rows = math.ceil(n / cols)
                cw, ch = W / cols, H / rows - head
                if ch <= 0:
                    continue
                vw = min(cw, ch * ratio)
                if vw * vw / ratio > best_area:
                    best_cols, best_area = cols, vw * vw / ratio
        for k, p in enumerate(self.panes):
            self.grid.addWidget(p, k // best_cols, k % best_cols)
        for c in range(max(n, self.grid.columnCount()) + 1):
            self.grid.setColumnStretch(c, 1 if c < best_cols else 0)
        rows = math.ceil(n / best_cols)
        for r in range(max(n, self.grid.rowCount()) + 1):
            self.grid.setRowStretch(r, 1 if r < rows else 0)
        self._layout_controls()

    def set_layout(self, mode):
        self.layout_mode = mode
        self.layout_combo.blockSignals(True)
        self.layout_combo.setCurrentIndex(max(0, self.layout_combo.findData(mode)))
        self.layout_combo.blockSignals(False)
        self._save_layout()
        if self.mode == "side":
            self.rebuild()
        self._layout_controls()

    def _grid_set(self, which, v):
        if getattr(self, "_syncing", False):
            return
        self.grid_by = which
        if which == "cols":
            self.grid_cols = v
        else:
            self.grid_rows = v
        self._save_layout()
        if self.mode == "side":
            self.rebuild()
        self._layout_controls()

    def _layout_controls(self):
        """Show the layout controls in Side by side, with the grid's other count following the one you set."""
        side = self.mode == "side"
        self.layout_box.setVisible(side)
        self.hint.setVisible(not side)
        self.swap_btn.setVisible(self.mode in ("hold", "split") and len(self.infos) > 1)
        grid = self.layout_mode == "grid"
        self.cols_spin.setVisible(grid)
        self.rows_spin.setVisible(grid)
        if grid:
            cols, rows = self.grid_shape()
            self._syncing = True
            self.cols_spin.setValue(cols)
            self.rows_spin.setValue(rows)
            self._syncing = False

    def _save_layout(self):
        if self.settings_key:
            import settings
            settings.save({f"{self.settings_key}_layout": {"mode": self.layout_mode, "cols": self.grid_cols,
                                                           "rows": self.grid_rows, "by": self.grid_by}})

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.mode == "side" and self.layout_mode == "auto":
            QTimer.singleShot(0, self._arrange)

    def _labels(self):
        z = self.state.zoom
        self.zlab.setText(f"{z * 100:.0f}% of real size" if self.actual else
                          ("fitted" if abs(z - 1) < 1e-3 else f"{z:.2f}× fitted"))
        n = len(self.infos)
        hints = {"hold": "Hold the mouse or Space to see the reference · X swaps",
                 "split": "Drag the seam · ← → change the right side · ↑ ↓ the left · X swaps",
                 "side": "Wheel zooms all (Ctrl: one) · drag pans all (Ctrl: one)",
                 "seq": "← → step through, keeping the zoom"}
        self.hint.setText(hints.get(self.mode, ""))
        if self.mode in ("hold", "split") and n > 1:
            self.pick.setText(f"Reference: {self.ref + 1}. {self.infos[self.ref]['name']}")
        elif self.mode == "seq" and n:
            self.pick.setText(f"{self.current + 1} of {n}")
        else:
            self.pick.setText("")

    # ----- modes and keys -----
    def set_mode(self, mode):
        if mode == self.mode:
            return
        self.mode = mode
        self.modes.set_value(mode)
        self.rebuild()
        self.mode_changed.emit(mode)

    def step(self, delta):
        """Sequence/Hold/Split: the next or previous picture. Returns False when there's nothing to step."""
        n = len(self.infos)
        if n < 2 or self.mode == "side":
            return False
        self.current = (self.current + delta) % n
        if self.mode in ("split", "hold") and self.current == self.ref:
            self.current = (self.current + delta) % n
        self._show_single()
        self._labels()
        return True

    def step_ref(self, delta):
        n = len(self.infos)
        if n < 2 or self.mode not in ("split", "hold"):
            return False
        self.ref = (self.ref + delta) % n
        if self.ref == self.current:
            self.ref = (self.ref + delta) % n
        self._show_single()
        self._labels()
        return True

    def show_index(self, k):
        if 0 <= k < len(self.infos):
            if self.mode == "side":
                return
            if self.mode in ("split", "hold") and k == self.ref:
                self.ref = self.current
            self.current = k
            self._show_single()
            self._labels()

    def holding_changed(self):
        for p in self.panes:
            p.canvas.update()

    def set_space(self, down):
        if self.space_down != down:
            self.space_down = down
            if self.mode == "hold":
                self.holding_changed()

    def zoom_at(self, factor, fx, fy, only=None):
        st = only.state() if only is not None else self.state
        if only is not None and only.own is None:
            only.own = ViewState()
            only.own.zoom, only.own.cx, only.own.cy = self.state.zoom, self.state.cx, self.state.cy
            st = only.own
        new = max(0.05 if self.actual else 1.0, min(64.0, st.zoom * factor))
        if fx is not None:
            # keep the spot under the pointer where it is
            k = 1 - st.zoom / new
            st.cx += (fx - st.cx) * k
            st.cy += (fy - st.cy) * k
        st.zoom = new
        if not self.actual and new <= 1.0 + 1e-6:
            st.cx = st.cy = 0.5
        self._redraw()

    def pan(self, dfx, dfy, only=None):
        st = self.state
        if only is not None:
            if only.own is None:
                only.own = ViewState()
                only.own.zoom, only.own.cx, only.own.cy = self.state.zoom, self.state.cx, self.state.cy
            st = only.own
        st.cx = min(1.0, max(0.0, st.cx + dfx))
        st.cy = min(1.0, max(0.0, st.cy + dfy))
        self._redraw()

    def fit(self):
        self.state = ViewState()
        self.actual = False
        for p in self.panes:
            p.canvas.own = None
        self._redraw()
        return True

    def actual_size(self):
        self.actual = True
        self.state.zoom = 1.0
        for p in self.panes:
            p.canvas.own = None
        self._redraw()
        return True

    def _redraw(self):
        for p in self.panes:
            p.canvas.update()
        self._labels()

    def set_heads_hidden(self, hidden):
        self.heads_hidden = hidden
        self.bar.setVisible(not hidden and bool(self.infos))
        for p in self.panes:
            p.head.setVisible(not hidden)
        if self.mode == "side":
            QTimer.singleShot(0, self._arrange)

    def key(self, key, mods):
        """Keys for the viewer. Returns True when used."""
        if not self.infos:
            return False
        modes = {Qt.Key_Q: "hold", Qt.Key_W: "split", Qt.Key_E: "side", Qt.Key_R: "seq"}
        if key in modes and not mods & Qt.ControlModifier:
            self.set_mode(modes[key])
            return True
        if key in (Qt.Key_Plus, Qt.Key_Equal):
            self.zoom_at(1.25, None, None)
            return True
        if key == Qt.Key_Minus:
            self.zoom_at(0.8, None, None)
            return True
        if key == Qt.Key_X and not mods & Qt.ControlModifier and self.mode in ("hold", "split"):
            return self.swap()
        if key == Qt.Key_0:
            return self.fit()
        if key == Qt.Key_1:
            return self.actual_size()
        if key in (Qt.Key_Left, Qt.Key_Right) and self.mode != "side" and not mods & Qt.ControlModifier:
            return self.step(-1 if key == Qt.Key_Left else 1)
        return False
