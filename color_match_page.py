"""Match colours: make pictures take on the colours of a target picture.

Pick the target (the colours to copy) and one or more pictures to change. Each picture is matched on its own:
the parts it shares with the target are lined up and compared, and the colour change between them (balance,
temperature, tint or cast, brightness, contrast, curves, saturation, filters) is learnt and undone; areas that
really are different don't pull it off. When the pictures don't line up, the overall colours are matched.

The preview shows Target, Before and After in the same viewer as Compare images (Q W E R for Hold, Split, Side
by side, Sequence). Save next to the original (with "(matched)" in the name), into a folder, or in place of the
original (which goes to the Recycle Bin)."""
import threading
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QFrame, QHBoxLayout, QListWidget,
                               QListWidgetItem, QSlider, QVBoxLayout, QWidget)

import color_match as cm
import dialogs
import fileops
import icons
import image_viewer as iv
import jobs
import paths
import settings
import theme
import thumbs
from app_pages import Box, splitter
from pages_common import plural
from widgets import FlexRow, Page, button, label, lead, tool_row, toolbar

ROLE = Qt.UserRole
METHODS = [("auto", "Automatic"), ("global", "One change for the whole picture"),
           ("overall", "Overall colours only")]
SAVE_MODES = [("next", "next to the original, as “… (matched)”"), ("folder", "in a folder…"),
              ("replace", "in place of the original (it goes to the Recycle Bin)")]


class MatchColoursPage(Page):
    title = "Match colours"
    subtitle = ("Give pictures the colours of a target picture: balance, temperature, casts, brightness, contrast "
                "and filters are matched.")
    key = "colours"
    icon = "match_colour"
    own_keys = ("Match colours", [
        ("↑ ↓", "Previous or next picture to change"), ("Q W E R", "Hold, Split, Side by side, Sequence"),
        ("← →", "Step through Target, Before and After (Hold, Split, Sequence)"),
        ("Space (hold)", "Show the reference (Hold)"), ("Wheel / drag", "Zoom / pan all (Ctrl: just one)"),
        ("0 / 1", "Fit / real pixels"), ("Ctrl+S", "Save"), ("H, then F", "Just the pictures, then full screen")])

    def build(self):
        s = settings.load()
        self.target = None
        self.sources = []
        self.models = {}          # (source, target, method) -> (colour model, report)
        self.previews = {}        # (source, target, method, strength) -> preview file
        self.current = None
        self._gen = 0
        thumbs.shared().ready.connect(self._thumb_ready)
        self.temp = paths.ensure(paths.place("temp") / "match-colours")

        bar, rows = toolbar()
        row = tool_row()
        self.target_btn = button("Choose the target…", "primary", icons.icon("match_colour", theme.ON_ACCENT, 16),
                                 tip="The picture whose colours the others will take on")
        self.target_btn.clicked.connect(self.choose_target)
        row.addWidget(self.target_btn)
        self.add_btn = add = button("Add pictures to change…", icon=icons.icon("image", theme.TEXT, 16))
        add.clicked.connect(self.choose_sources)
        row.addWidget(add)
        row.addSpacing(10)
        row.addWidget(label("Match", "muted"))
        self.method = QComboBox()
        for k, t in METHODS:
            self.method.addItem(t, k)
        self.method.setCurrentIndex(max(0, self.method.findData(s.get("colours_method", "auto"))))
        self.method.setToolTip(
            "Automatic: lines the pictures up (even when one is cropped, resized, shifted or partly different), learns "
            "the colour change from the parts they share, including parts that changed differently from the rest. "
            "When nothing lines up, it matches the overall colours.\n"
            "One change for the whole picture: the same, without the local differences.\n"
            "Overall colours only: for different pictures; matches brightness and colour overall.")
        self.method.currentIndexChanged.connect(self._options_changed)
        row.addWidget(self.method)
        row.addWidget(label("Strength", "muted"))
        self.strength = QSlider(Qt.Horizontal)
        self.strength.setRange(0, 100)
        self.strength.setValue(int(s.get("colours_strength", 100)))
        self.strength.setFixedWidth(140)
        self.strength.valueChanged.connect(self._strength_changed)
        row.addWidget(self.strength)
        self.strength_label = label(f"{self.strength.value()}%", "value")
        self.strength_label.setMinimumWidth(40)
        row.addWidget(self.strength_label)
        row.addStretch(1)
        rows.addLayout(row)
        row2 = tool_row()
        row2.addWidget(label("Save", "muted"))
        self.save_mode = QComboBox()
        for k, t in SAVE_MODES:
            self.save_mode.addItem(t, k)
        self.save_mode.setCurrentIndex(max(0, self.save_mode.findData(s.get("colours_save", "next"))))
        self.save_mode.currentIndexChanged.connect(lambda _i: settings.save({"colours_save": self.save_mode.currentData()}))
        row2.addWidget(self.save_mode)
        row2.addStretch(1)
        self.result = label("", "caption")
        row2.addWidget(self.result)
        self.save_btn = button("Save", "primary", icons.icon("save", theme.ON_ACCENT, 16), tip="Ctrl+S")
        self.save_btn.clicked.connect(self.save)
        row2.addWidget(self.save_btn)
        rows.addLayout(row2)
        self.body.addWidget(bar)
        self.panels.append(bar)

        # left: the target and the pictures to change
        self.side = Box("Pictures", min_w=230)
        self.side.v.addWidget(label("Target: the colours to copy", "muted"))
        self.target_view = QListWidget()
        self.target_view.setIconSize(QSize(56, 56))
        self.target_view.setFixedHeight(76)
        self.target_view.setFrameShape(QFrame.NoFrame)
        self.target_view.setTextElideMode(Qt.ElideMiddle)
        self.target_view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.target_view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.target_view.itemClicked.connect(lambda _it: self.viewer.show_index(0))
        self.side.v.addWidget(self.target_view)
        self.side.v.addWidget(label("To change", "muted"))
        self.list = QListWidget()
        self.list.setIconSize(QSize(48, 48))
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.setTextElideMode(Qt.ElideMiddle)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.currentRowChanged.connect(self._picked)
        self.side.v.addWidget(self.list, 1)
        row3 = FlexRow(spacing=theme.GAP)
        row3.setSpacing(6)
        self.make_target = button("Use as target", "ghost", tip="Make the selected picture the target")
        self.make_target.clicked.connect(self.use_as_target)
        self.remove_btn = button("Remove", "ghost", tip="Take it off the list (nothing on disk changes)")
        self.remove_btn.clicked.connect(self.remove)
        row3.addWidget(self.make_target)
        row3.addWidget(self.remove_btn)
        row3.addStretch(1)
        self.side.v.addLayout(row3)
        self.side_note = label("", "caption", wrap=True)
        self.side.v.addWidget(self.side_note)
        self.panels.append(self.side)

        mid = QWidget()
        mv = QVBoxLayout(mid)
        mv.setContentsMargins(0, 0, 0, 0)
        self.viewer = iv.Viewer()
        mv.addWidget(self.viewer, 1)
        self.cols = splitter("colours_cols", Qt.Horizontal, [self.side, mid], [260, 1100])
        self.body.addWidget(self.cols, 1)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.preview)
        self.refresh()

    # ----- choosing pictures -----
    def _pick_files(self, title, many):
        start = settings.load().get("colours_last_dir", "")
        filt = "Pictures (" + " ".join(f"*{e}" for e in sorted(iv.IMAGE_TYPES)) + ")"
        if many:
            chosen, _f = QFileDialog.getOpenFileNames(self, title, start, filt)
        else:
            one, _f = QFileDialog.getOpenFileName(self, title, start, filt)
            chosen = [one] if one else []
        if chosen:
            settings.save({"colours_last_dir": str(Path(chosen[0]).parent)})
        return [str(Path(c)) for c in chosen]

    def choose_target(self):
        chosen = self._pick_files("Choose the target: the colours to copy", False)
        if chosen:
            self.set_target(chosen[0])

    def choose_sources(self):
        self.add_sources(self._pick_files("Choose pictures to change", True))

    def set_target(self, path):
        self.target = path
        self.sources = [p for p in self.sources if p != path]
        self.refresh()

    def add_sources(self, paths_):
        for p in paths_:
            if Path(p).suffix.lower() in iv.IMAGE_TYPES and p != self.target and p not in self.sources:
                self.sources.append(p)
        self.refresh(select=self.sources.index(paths_[0]) if paths_ and paths_[0] in self.sources else None)

    def use_as_target(self):
        row = self.list.currentRow()
        if 0 <= row < len(self.sources):
            old = self.target
            self.target = self.sources.pop(row)
            if old:
                self.sources.insert(row, old)
            self.refresh(select=row)

    def remove(self):
        row = self.list.currentRow()
        if 0 <= row < len(self.sources):
            self.sources.pop(row)
            self.refresh(select=min(row, len(self.sources) - 1))

    def refresh(self, select=None):
        self.target_view.clear()
        if self.target:
            it = QListWidgetItem(Path(self.target).name)
            it.setToolTip(self.target)
            it.setData(ROLE, self.target)
            self._thumb(it, self.target)
            self.target_view.addItem(it)
        else:
            it = QListWidgetItem("None yet")
            it.setFlags(Qt.NoItemFlags)
            self.target_view.addItem(it)
        self.list.blockSignals(True)
        self.list.clear()
        for p in self.sources:
            it = QListWidgetItem(Path(p).name)
            it.setToolTip(p)
            it.setData(ROLE, p)
            self._thumb(it, p)
            self.list.addItem(it)
        self.list.blockSignals(False)
        self.target_btn.setText("Change the target…" if self.target else "Choose the target…")
        n = len(self.sources)
        # the one white button is the next step: the target, then the pictures to change, then Save
        lead(self.target_btn, not self.target, "match_colour")
        lead(self.add_btn, bool(self.target) and not n, "image")
        lead(self.save_btn, bool(self.target and n), "save")
        self.save_btn.setEnabled(bool(self.target and n))
        self.save_btn.setText(f"Save {n} matched" if n > 1 else "Save the matched picture" if n else "Save")
        self.make_target.setEnabled(bool(n))
        self.remove_btn.setEnabled(bool(n))
        self.side_note.setText("Drop pictures anywhere here: the first becomes the target when there isn't one."
                               if not (self.target and n) else "Each picture is matched to the target on its own.")
        if n:
            row = select if select is not None and 0 <= select < n else max(0, self.list.currentRow())
            self.list.setCurrentRow(min(row, n - 1))
            self._picked(self.list.currentRow())
        else:
            self.current = None
            self.result.setText("")
            self.viewer.set_empty("Choose the target (the colours to copy) and the pictures to change, or drop them "
                                  "here. The first picture dropped becomes the target." if not self.target else
                                  "Now add the pictures to change.", intro=not self.target and not self.sources)

    def _thumb(self, it, path):
        img = thumbs.shared().get(path)
        if img is not None:
            it.setIcon(QIcon(QPixmap.fromImage(img)))

    def _thumb_ready(self, path):
        for w in (self.list, self.target_view):
            for i in range(w.count()):
                if w.item(i).data(ROLE) == path:
                    self._thumb(w.item(i), path)

    # ----- previews -----
    def _picked(self, row):
        if 0 <= row < len(self.sources):
            self.current = self.sources[row]
            self.timer.start(0)

    def _options_changed(self, *_a):
        settings.save({"colours_method": self.method.currentData()})
        self.timer.start()

    def _strength_changed(self, v):
        self.strength_label.setText(f"{v}%")
        settings.save({"colours_strength": v})
        self.timer.start()

    def preview(self):
        if not (self.target and self.current):
            return
        src, tgt, method, strength = self.current, self.target, self.method.currentData(), self.strength.value()
        key = (src, tgt, method, strength)
        if key in self.previews and Path(self.previews[key][0]).exists():
            self._show(src, tgt, *self.previews[key])
            return
        self._gen += 1
        gen = self._gen
        self.result.setText("Matching…")

        def work():
            try:
                lk = (src, tgt, method)
                if lk not in self.models:
                    a, _al, _k = cm.open_picture(src)
                    b, _bl, _kk = cm.open_picture(tgt)
                    self.models[lk] = cm.learn(a, b, method)
                model, report = self.models[lk]
                from PIL import Image
                import numpy as np
                img, alpha, _keep = cm.open_picture(src)
                img.thumbnail((1800, 1800), Image.LANCZOS)
                out = Image.fromarray(cm.apply(model, np.asarray(img), strength / 100))
                dest = self.temp / f"{Path(src).stem} (after, preview {gen}).png"
                out.save(dest)
                result = (str(dest), report, None)
            except Exception as exc:
                result = (None, None, str(exc))
            self.app.on_main(lambda: self._done(gen, key, src, tgt, result))
        threading.Thread(target=work, daemon=True).start()

    def _done(self, gen, key, src, tgt, result):
        dest, report, error = result
        if error:
            self.result.setText(f"Couldn't match it: {error}")
            return
        self.previews[key] = (dest, report)
        if gen == self._gen and self.current == src and self.target == tgt:
            self._show(src, tgt, dest, report)

    def _show(self, src, tgt, after, report):
        infos = [iv.info(tgt), iv.info(src), iv.info(after)]
        infos[2]["name"] = f"After: {Path(src).name}"
        keep = bool(self.viewer.infos) and len(self.viewer.infos) == 3
        self.viewer.set_items(infos, best=0, notes={0: "Target", 1: "Before", 2: "After (preview)"},
                              keep_view=keep)
        self.viewer.best = None               # nothing here is "best": the target is marked as the target
        if not keep:
            self.viewer.ref, self.viewer.current = 1, 2   # Split and Hold: Before against After
        self.viewer.rebuild()
        self.result.setText(cm.short(report))
        self.result.setToolTip(cm.describe(report) + "\nThe difference is the average ΔE colour difference over the "
                               "parts the pictures share; under 2 is hard to see. The figures are for 100% strength.")

    # ----- saving -----
    def save(self):
        if not (self.target and self.sources):
            return True
        mode = self.save_mode.currentData()
        folder = None
        if mode == "folder":
            folder = QFileDialog.getExistingDirectory(self, "Save the matched pictures in",
                                                      settings.load().get("colours_folder", ""))
            if not folder:
                return True
            settings.save({"colours_folder": folder})
        if mode == "replace" and not dialogs.ask(
                f"Replace {plural(len(self.sources), 'picture')}?", "Each original goes to the Recycle Bin and the "
                "matched picture takes its name and place.", "Replace", kind="danger", icon_name="match_colour"):
            return True
        jobs_data = (list(self.sources), self.target, self.method.currentData(), self.strength.value() / 100,
                     mode, folder)
        self.app.start(jobs.Job(f"Matching colours of {plural(len(self.sources), 'picture')}", self._save_job,
                                *jobs_data, short="Matching colours", done=self._saved,
                                failed=lambda j: dialogs.error("Couldn't save", str(j.error))))
        return True

    def _save_job(self, sources, target, method, strength, mode, folder, log, progress):
        saved, errors = [], []
        tgt, _a, _k = cm.open_picture(target)
        for n, src in enumerate(sources):
            p = Path(src)
            progress(n, len(sources), f"Opening {p.name}", overall=n / len(sources))
            try:
                img, alpha, keep = cm.open_picture(src)
                if (src, target, method) not in self.models:
                    progress(n, len(sources), f"Lining up {p.name}", overall=n / len(sources))
                    self.models[(src, target, method)] = cm.learn(img, tgt, method)
                model, report = self.models[(src, target, method)]
                import numpy as np
                from PIL import Image
                out = Image.fromarray(cm.apply(model, np.asarray(img), strength, progress=lambda d, t, n=n, name=p.name:
                                               progress(n, len(sources), f"Matching {name}",
                                                        overall=(n + 0.9 * d / t) / len(sources))))
                if mode == "replace":
                    tmp = p.with_name(f".{p.stem}.matched{p.suffix}")
                    cm.save(out, alpha, keep, tmp)
                    try:
                        fileops.recycle(p)       # the original goes to the Recycle Bin, never deleted
                    except Exception:
                        tmp.unlink(missing_ok=True)   # our own half-made file; the original is untouched
                        raise
                    tmp.replace(p)
                    dest = p
                else:
                    where = Path(folder) if mode == "folder" else p.parent
                    dest = fileops.unique_path(where, f"{p.stem} (matched){p.suffix}") if mode == "next" else \
                        fileops.unique_path(where, p.name)
                    cm.save(out, alpha, keep, dest)
                saved.append(str(dest))
                log(f"{p.name}: {cm.describe(report)} → {dest}")
            except Exception as exc:
                errors.append(f"{p.name}: {exc}")
                log(f"Couldn't match {p.name}: {exc}")
        progress(len(sources), len(sources), "Done", overall=1.0)
        return {"summary": f"{plural(len(saved), 'picture')} matched" + (f", {len(errors)} skipped" if errors else ""),
                "saved": saved, "errors": errors,
                "next": ("Show in Explorer", lambda s=saved: s and __import__("media_utils").show_in_explorer(s[0]))
                if saved else None}

    def _saved(self, job):
        res = job.result if isinstance(job.result, dict) else {}
        if res.get("errors"):
            dialogs.error("Some pictures were skipped", "\n".join(res["errors"][:8]))
        iv.forget(self.sources)

    # ----- dropping -----
    def drop_text(self, paths_):
        pics = [p for p in paths_ if Path(p).suffix.lower() in iv.IMAGE_TYPES]
        if not pics:
            return ""
        if not self.target:
            return "The first picture becomes the target" + (f", {plural(len(pics) - 1, 'picture')} to change"
                                                             if len(pics) > 1 else "")
        return f"Add {plural(len(pics), 'picture')} to change"

    def dropped(self, paths_):
        pics = [str(Path(p)) for p in paths_ if Path(p).suffix.lower() in iv.IMAGE_TYPES]
        if not pics:
            return
        if not self.target:
            self.target = pics.pop(0)
        self.add_sources(pics) if pics else self.refresh()

    # ----- keys -----
    def key_event(self, key, mods):
        if mods & Qt.ControlModifier and key == Qt.Key_S:
            return self.save()
        if self.viewer.key(key, mods):
            return True
        if key in (Qt.Key_Up, Qt.Key_Down) and self.sources:
            row = max(0, min(len(self.sources) - 1, self.list.currentRow() + (-1 if key == Qt.Key_Up else 1)))
            self.list.setCurrentRow(row)
            return True
        return False

    def step(self, delta):
        return self.viewer.step(-1 if delta < 0 else 1)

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

    def fit(self, actual=False):
        return self.viewer.actual_size() if actual else self.viewer.fit()
