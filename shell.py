"""The window shell (DESIGN.md, "Layout"): the 40 px top bar (name, the running job, actions, window buttons),
two rows of tabs (Home and the four groups, then the open group's tools), the screens, the log drawer, toasts
and the keyboard. On Windows the top bar is the title bar, drawn by the app while Windows keeps resizing,
snapping and the window shadow working."""
import os
import sys
import time

from PySide6.QtCore import QEasingCurve, QEvent, QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QPainter
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractSpinBox, QApplication, QComboBox,
                               QFrame, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QPlainTextEdit, QPushButton,
                               QScrollArea, QSizePolicy, QStackedWidget, QTabBar, QTextEdit, QVBoxLayout, QWidget)

import dialogs
import fileops
import gpu
import icons
import jobs
import logs
import movelog
import paths
import settings
import theme
import tool_groups
import version
from widgets import Bridge, ElidedLabel, button, label, repolish

TOP_H = 40      # the top bar
CATS_H = 48     # Home and the groups
TOOLS_H = 42    # the open group's tools
DRAWER_H = 220
STALL_SECONDS = 20


# ----- the top bar: name, the running job, actions and the window buttons -----
class TopBar(QFrame):
    """The 40 px strip at the very top (DESIGN.md, "Layout"). It is the window's title bar too: dragging any
    empty part moves the window, double-clicking maximises it."""

    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.setObjectName("topbar")
        self.setFixedHeight(TOP_H)
        h = QHBoxLayout(self)
        h.setContentsMargins(20, 0, 0, 0)
        h.setSpacing(8)
        self.brand = QLabel("media toolbox")
        self.brand.setObjectName("brand")
        self.brand.setToolTip(f"Media Toolbox {version.__version__}")
        h.addWidget(self.brand)
        h.addStretch(1)
        # The job and its buttons sit in the middle of the window, placed by _place() (not by the layout)
        self.cluster = QWidget(self)
        c = QHBoxLayout(self.cluster)
        c.setContentsMargins(0, 0, 0, 0)
        c.setSpacing(6)
        self.pill = JobPill(window.pill_clicked)
        c.addWidget(self.pill, 1)
        self.pause_btn = self._round("pause", "Pause the running job", self._toggle_pause)
        self.stop_btn = self._round("stop", "Stop this job and empty the queue. Finished work is kept.",
                                    lambda: window.queue.stop())
        for b in (self.pause_btn, self.stop_btn):
            b.hide()
            c.addWidget(b)
        self.next_btn = button("", "ghost")
        self.next_btn.hide()
        self._next_fn = None
        self.next_btn.clicked.connect(lambda: self._next_fn and self._next_fn())
        c.addWidget(self.next_btn)
        self.chip = GpuChip()
        c.addWidget(self.chip)
        self.update_btn = button("", "primary", icons.icon("download", theme.ON_ACCENT, 16))
        self.update_btn.hide()
        self._update_fn = None
        self.update_btn.clicked.connect(lambda: self._update_fn and self._update_fn())
        h.addWidget(self.update_btn)
        h.addSpacing(10)
        self.actions = {}
        for key, icon_name, tip, fn in (("look", "look", "Look (colours, fonts, themes)", lambda: window.show_page("look")),
                                        ("settings", "settings", "Settings (S)", lambda: window.show_page("settings")),
                                        ("log", "log", "Log (L)", window.toggle_drawer),
                                        ("keys", "keys", "Keyboard shortcuts (K)", lambda: window.keys_popup.toggle())):
            b = self._round(icon_name, tip, fn)
            self.actions[key] = b
            h.addWidget(b)
        h.addSpacing(6)
        self.buttons = []
        for name, obj, slot in (("win_min", "winbtn", window.showMinimized),
                                ("win_max", "winbtn", window.toggle_maximized),
                                ("win_close", "winclose", window.close)):
            b = QPushButton()
            b.setObjectName(obj)
            b.setFocusPolicy(Qt.NoFocus)
            b.setIconSize(QSize(16, 16))
            b.clicked.connect(slot)
            b.setProperty("icon_name", name)
            h.addWidget(b, 0, Qt.AlignTop)
            self.buttons.append(b)
        self.max_button = self.buttons[1]
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.refresh_icons()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place()

    def _place(self):
        """The job in the middle of the window; when the sides leave less room, it moves over and shortens."""
        if self.layout() is not None:
            self.layout().activate()
        left = self.brand.geometry().right() + 16
        right_items = [w for w in [self.update_btn] + list(self.actions.values()) + self.buttons if w.isVisible()]
        right = (min(w.geometry().left() for w in right_items) if right_items else self.width()) - 16
        room = max(0, right - left)
        mid = self.width() // 2
        even = 2 * max(0, min(mid - left, right - mid))  # the widest it can be and stay in the middle
        if self.cluster.minimumSizeHint().width() <= even:
            want = min(self.cluster.sizeHint().width(), even)   # centred; the pill drops detail to fit
        else:
            want = min(self.cluster.sizeHint().width(), room)   # too tight: as near the middle as it fits
        x = max(left, min((self.width() - want) // 2, right - want))
        geo = QRect(int(x), (self.height() - 30) // 2, int(want), 30)
        if self.cluster.geometry() != geo:
            self.cluster.setGeometry(geo)

    def _round(self, icon_name, tip, fn):
        b = QPushButton()
        b.setObjectName("roundbtn")
        b.setFocusPolicy(Qt.NoFocus)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip(tip)
        b.setAccessibleName(tip)
        b.setIconSize(QSize(17, 17))
        b.setProperty("icon_name", icon_name)
        b.clicked.connect(lambda _c=False: fn())
        return b

    def show_window_buttons(self, on):
        for b in self.buttons:
            b.setVisible(on)

    def refresh_icons(self):
        for b in self.buttons:
            name = b.property("icon_name")
            if name == "win_max" and self.window_.is_maxed():
                name = "win_restore"
            b.setIcon(icons.icon(name, theme.SEC, 16))
        self.buttons[0].setToolTip("Minimise")
        self.buttons[1].setToolTip("Restore" if self.window_.is_maxed() else "Maximise")
        self.buttons[2].setToolTip("Close")
        for b in list(self.actions.values()) + [self.pause_btn, self.stop_btn]:
            active = b.property("active") == "true"
            b.setIcon(icons.icon(b.property("icon_name"), theme.TEXT if active else theme.SEC, 17))
        self.update_btn.setIcon(icons.icon("download", theme.ON_ACCENT, 16))
        self.pill.update()

    def set_active(self, key):
        for k, b in self.actions.items():
            b.setProperty("active", "true" if k == key else "false")
            repolish(b)
        self.refresh_icons()

    def is_drag_area(self, pos):
        """True where dragging moves the window: the strip, except its buttons and the job pill."""
        child = self.childAt(pos)
        return not isinstance(child, QAbstractButton)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton and self.is_drag_area(event.position().toPoint()) \
                and self.window_.frameless:
            self.window_.toggle_maximized()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.is_drag_area(event.position().toPoint()) \
                and self.window_.frameless:
            self.window_.start_move(event.globalPosition().toPoint())

    # ----- the running job (STANDARDS.md: bar, percentage, time elapsed and time left, always visible) -----
    def update_chip(self, text, fn):
        """"Update: X" (or "Restart to update to X") in the top bar; None hides it."""
        self._update_fn = fn
        self.update_btn.setText(text or "")
        self.update_btn.setVisible(bool(text))

    def _paused(self):
        job = self.window_.queue.current
        return bool(job and job.paused)

    def _toggle_pause(self):
        job = self.window_.queue.current
        if not job or not job.pause_target:
            return
        if job.paused:
            job.resume()
            self.window_.log("Continued.")
        else:
            job.pause()
            self.window_.log("Paused. Keep the app open; click Continue to carry on.")
        self.refresh()

    def refresh(self):
        queue = self.window_.queue
        job = queue.current
        waiting = len(queue.waiting)
        if job is None:
            self._show_idle(queue.last)
            return
        share = job.fraction()
        sliding = share is None
        shown = None if sliding else min(share, 0.99)  # capped until truly finished
        what = job.what or ""
        if job.size and job.total:
            speed = job.speed()
            what = (f"{what} · {fileops.human_size(job.done_count)} of {fileops.human_size(job.total)}"
                    + (f" · {fileops.human_size(speed)}/s" if speed else ""))
        elif job.size:
            what = f"{what} · size not known yet · {fileops.human_size(job.done_count)} so far"
        elif sliding:
            what = f"{what} · size not known yet"
        if waiting:
            what += f" · {waiting} more queued"
        stalled = job.stalled_for()
        warn = stalled >= STALL_SECONDS
        if warn:
            what += f" · no progress for {fileops.clock(stalled)}, the log shows what is running"
        elapsed = fileops.clock(job.elapsed())
        left = job.time_left()
        if job.paused:
            times = ["paused", f"{elapsed} elapsed"]
        elif warn:
            times = [f"{elapsed} elapsed", "time left unknown"]
        elif left is None:
            times = [f"{elapsed} elapsed", "working out time left"]
        else:
            times = [f"{elapsed} elapsed", f"{fileops.clock(left)} left"]
        count = f" {job.done_count}/{job.total}" if job.total and not job.size else ""
        state = "warn" if warn else "paused" if job.paused else "run"
        self.pill.set(f"{job.short}{count}", what.strip(" ·"), shown, times, state,
                      tool_groups.colour_of(getattr(job, "page_key", None)), sliding)
        if job.gpu == "gpu":
            self.chip.show_gpu()
        elif job.gpu == "cpu":
            self.chip.show_cpu()
        else:
            self.chip.hide()
        self.pause_btn.setVisible(job.pause_target is not None)
        self.pause_btn.setProperty("icon_name", "play" if job.paused else "pause")
        self.pause_btn.setToolTip("Continue the job" if job.paused else "Pause the running job")
        self.pause_btn.setIcon(icons.icon("play" if job.paused else "pause", theme.SEC, 17))
        self.stop_btn.show()
        self.next_btn.hide()
        self._place()

    def _show_idle(self, last):
        self.chip.hide()
        self.pause_btn.hide()
        self.stop_btn.hide()
        if last is None:
            self.pill.set("Nothing running", "", None, [], "idle", theme.LINE2, False)
            self.next_btn.hide()
            return
        took = fileops.clock(last.elapsed())
        colour = tool_groups.colour_of(getattr(last, "page_key", None))
        if last.finished == "done":
            self.pill.set("Finished", last.summary or last.title, 1.0, [f"took {took}"], "done", colour, False)
        elif last.finished == "stopped":
            self.pill.set("Stopped", f"{last.title} · work finished before stopping is kept", last.fraction() or 0,
                          [f"after {took}"], "stopped", colour, False)
        else:
            self.pill.set("Failed", f"{last.title} · {last.error} · the log has the details", None, [],
                          "failed", theme.DANGER, False)
        if last.next_step and last.finished == "done":
            self.next_btn.setText(last.next_step[0])
            self._next_fn = last.next_step[1]
            self.next_btn.show()
        else:
            self.next_btn.hide()
        self._place()


class JobPill(QAbstractButton):
    """"● SILENT VIDEOS 3/12  checking IMG_4471.MOV  ●●●●●●○○○  66%  1:15 ELAPSED  0:39 LEFT": the running job
    on every screen, in its tool's colour. Clicking it opens that tool (or the log).

    Every part is measured and drawn here, so nothing overlaps whatever the font or UI scale; the detail text
    is the part that shortens when room runs out."""
    PAD, DOT, GAP, DOTS, DOT_D, DOT_GAP, WHAT_MAX = 14, 8, 10, 16, 6, 4, 320

    def __init__(self, on_click):
        super().__init__()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setAttribute(Qt.WA_Hover, True)
        self.clicked.connect(on_click)
        self.setFixedHeight(30)
        self.title, self.what, self.share, self.times, self.state = "Nothing running", "", None, [], "idle"
        self.colour, self.sliding, self.phase = theme.LINE2, False, 0
        self.anim = QTimer(self)
        self.anim.setInterval(110)
        self.anim.timeout.connect(self._tick)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

    def set(self, title, what, share, times, state, colour, sliding):
        changed = (title, what, share, tuple(times), state, colour, sliding) != \
                  (self.title, self.what, self.share, tuple(self.times), self.state, self.colour, self.sliding)
        if not changed:
            return
        self.title, self.what, self.share, self.times = title, what, share, list(times)
        self.state, self.colour, self.sliding = state, colour, sliding
        self.anim.start() if sliding else self.anim.stop()
        pct = "" if share is None else f" · {share * 100:.0f}%"
        self.setToolTip("\n".join(x for x in (f"{title}{pct}", what, " · ".join(times),
                                              "Click to open the tool · L opens the log" if state != "idle"
                                              else "L opens the log") if x))
        self.updateGeometry()
        self.update()

    def _tick(self):
        self.phase += 1
        self.update()

    COMPACT = {"working out time left": "left …", "time left unknown": "left ?"}

    def _fonts(self):
        lab, small = theme.label_font(), theme.font("caption")
        return lab, small, QFontMetrics(lab), QFontMetrics(small)

    @staticmethod
    def _w(fm, text):
        return fm.horizontalAdvance(text.upper()) + len(text)  # capitals plus the 1 px tracking

    def _layouts(self):
        """Ways to show the job, fullest first: (dots, times, show the detail). The first that fits is used."""
        compact = [self.COMPACT.get(t, t) for t in self.times]
        return [(self.DOTS, self.times, True), (self.DOTS, self.times, False), (10, self.times, False),
                (8, compact, False), (6, compact, False)]

    def _need(self, dots, times, what, title_w=None):
        _lab, _small, fl, fs = self._fonts()
        has_meter = self.state not in ("idle", "failed")
        w = self.PAD + self.DOT + self.GAP + (self._w(fl, self.title) if title_w is None else title_w)
        if what and self.what:
            w += self.GAP + min(self.WHAT_MAX, fs.horizontalAdvance(self.what)) if what is True else self.GAP + what
        if has_meter:
            w += self.GAP + dots * (self.DOT_D + self.DOT_GAP) - self.DOT_GAP
        if self.share is not None or self.sliding:
            w += self.GAP + fl.horizontalAdvance("100%") + 4
        for t in times:
            w += self.GAP + self._w(fl, t)
        return w + self.PAD

    def sizeHint(self):
        return QSize(self._need(self.DOTS, self.times, True), 30)

    def minimumSizeHint(self):
        dots, times, _what = self._layouts()[-1]
        return QSize(self._need(dots, times, False, title_w=min(90, self._w(self._fonts()[2], self.title))), 30)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        hover = self.underMouse() and self.state != "idle"
        colour = QColor(self.colour)
        if self.state == "warn":
            colour = QColor(theme.WARN)
        elif self.state == "paused":
            colour = QColor(theme.SEC)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)  # the outline stays whole at any display scale
        p.setPen(QColor(colour if hover else theme.LINE))
        p.setBrush(QColor(theme.PANEL))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        lab, small, fl, fs = self._fonts()
        dots, times, show_what = self._layouts()[-1]
        for layout in self._layouts():
            if self._need(layout[0], layout[1], 60 if layout[2] else False) <= self.width():
                dots, times, show_what = layout
                break
        mid = self.height() / 2
        x = self.PAD
        p.setPen(Qt.NoPen)
        p.setBrush(colour)
        p.drawEllipse(int(x), int(mid - self.DOT / 2), self.DOT, self.DOT)
        x += self.DOT + self.GAP
        # the right-hand parts are laid out from the right edge; the name and the detail share what's left
        right = self.width() - self.PAD
        slots = []
        for t in reversed(times):
            tw = self._w(fl, t)
            slots.append(("time", t, right - tw, tw))
            right -= tw + self.GAP
        if self.share is not None or self.sliding:
            pw = fl.horizontalAdvance("100%") + 4
            slots.append(("pct", None, right - pw, pw))
            right -= pw + self.GAP
        if self.state not in ("idle", "failed"):
            mw = dots * (self.DOT_D + self.DOT_GAP) - self.DOT_GAP
            slots.append(("meter", None, right - mw, mw))
            right -= mw + self.GAP
        text_col = QColor(theme.TEXT if hover else theme.SEC)
        title_w = min(self._w(fl, self.title), max(0, right - x))
        p.setFont(lab)
        p.setPen(text_col)
        p.drawText(QRect(int(x), 0, int(title_w) + 2, self.height()), int(Qt.AlignVCenter | Qt.AlignLeft),
                   fl.elidedText(self.title.upper(), Qt.ElideRight, int(title_w) + 2))
        x += title_w + self.GAP
        if show_what and self.what and right - x > 30:
            p.setFont(small)
            p.setPen(QColor(theme.SEC if hover else theme.FAINT))
            p.drawText(QRect(int(x), 0, int(right - x), self.height()), int(Qt.AlignVCenter | Qt.AlignLeft),
                       fs.elidedText(self.what, Qt.ElideRight, int(right - x)))
        for kind, text, sx, sw in slots:
            if kind == "meter":
                lit = {(self.phase - i) % (dots + 3) for i in range(3)} if self.sliding else set()
                filled = max(1, round((self.share or 0) * dots)) if (self.share or 0) > 0 else 0
                for i in range(dots):
                    if self.sliding:
                        c = colour if i in lit else QColor(theme.RAISED2)
                    elif filled and i < filled - 1:
                        c = colour
                    elif filled and i == filled - 1:
                        c = QColor(theme.TEXT) if self.state == "run" else colour
                    else:
                        c = QColor(theme.RAISED2)
                    p.setPen(Qt.NoPen)
                    p.setBrush(c)
                    p.drawEllipse(int(sx + i * (self.DOT_D + self.DOT_GAP)), int(mid - self.DOT_D / 2),
                                  self.DOT_D, self.DOT_D)
            else:
                p.setFont(lab)
                p.setPen(text_col)
                t = ("—" if self.sliding else f"{(self.share or 0) * 100:.0f}%") if kind == "pct" else text.upper()
                p.drawText(QRect(int(sx), 0, int(sw) + 2, self.height()),
                           int(Qt.AlignVCenter | (Qt.AlignRight if kind == "pct" else Qt.AlignLeft)), t)
        p.end()


# ----- the two rows of tabs (Darkroom's navigation): groups, then the group's tools -----
class CatPill(QAbstractButton):
    """A group tab: a pill with the group's dot, its name and how many tools it has; filled with the group's
    colour when it's the open group."""

    def __init__(self, key, text, colour, count=None, icon_name=None):
        super().__init__()
        self.key, self.text_, self.colour, self.count, self.icon_name = key, text, colour, count, icon_name
        self.attention = False
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setAttribute(Qt.WA_Hover, True)
        self.setAccessibleName(text)
        self.setFixedHeight(32)

    def sizeHint(self):
        fm = QFontMetrics(theme.tabs_font())
        w = 16 + (16 if self.icon_name else 9) + 9 + fm.horizontalAdvance(self.text_)
        if self.count is not None:
            w += 8 + QFontMetrics(theme.label_font()).horizontalAdvance(str(self.count))
        return QSize(w + 16, 32)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on, hover = self.isChecked(), self.underMouse()
        col = QColor(self.colour)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(col if (on or hover) else QColor(theme.LINE))
        p.setBrush(col if on else QColor(theme.PANEL))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        ink = QColor("#111111") if on else QColor(theme.TEXT if hover else theme.mix(theme.TEXT, theme.SEC, 0.4))
        x, mid = 16, self.height() / 2
        if self.icon_name:
            p.drawPixmap(int(x), int(mid - 8), icons.pixmap(self.icon_name, ink.name(), 16))
            x += 16
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#111111") if on else col)
            p.drawEllipse(int(x), int(mid - 4.5), 9, 9)
            x += 9
        x += 9
        f = theme.tabs_font()
        p.setFont(f)
        p.setPen(ink)
        tw = QFontMetrics(f).horizontalAdvance(self.text_)
        p.drawText(QRect(int(x), 0, tw + 2, self.height()), int(Qt.AlignVCenter | Qt.AlignLeft), self.text_)
        x += tw + 8
        if self.count is not None:
            lf = theme.label_font()
            p.setFont(lf)
            c = QColor(ink)
            c.setAlphaF(0.6)
            p.setPen(c)
            p.drawText(QRect(int(x), 0, 40, self.height()), int(Qt.AlignVCenter | Qt.AlignLeft), str(self.count))
        if self.attention and not on:
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawEllipse(self.width() - 10, 3, 7, 7)
        p.end()


class ToolTab(QAbstractButton):
    """A tool in the second row: its icon in the group's colour and its name; underlined in the colour when open."""

    def __init__(self, key, text, icon_name, colour):
        super().__init__()
        self.key, self.text_, self.icon_name, self.colour = key, text, icon_name, colour
        self.attention = False
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setAttribute(Qt.WA_Hover, True)
        self.setAccessibleName(text)
        self.setToolTip(text)

    def _font(self):
        f = theme.font("body")
        f.setPixelSize(theme.FONT_SIZE + 1)
        f.setWeight(QFont.Weight(500 if not self.isChecked() else 600))
        return f

    def sizeHint(self):
        f = theme.font("body")
        f.setPixelSize(theme.FONT_SIZE + 1)
        f.setWeight(QFont.Weight(600))
        return QSize(16 + 8 + QFontMetrics(f).horizontalAdvance(self.text_) + 2, TOOLS_H)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on, hover = self.isChecked(), self.underMouse()
        mid = self.height() / 2
        p.drawPixmap(0, int(mid - 8), icons.pixmap(self.icon_name, self.colour, 16))
        f = self._font()
        p.setFont(f)
        p.setPen(QColor(theme.TEXT if (on or hover) else theme.mix(theme.TEXT, theme.SEC, 0.7)))
        p.drawText(QRect(24, 0, self.width() - 24, self.height()), int(Qt.AlignVCenter | Qt.AlignLeft), self.text_)
        if on:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(self.colour))
            p.drawRect(0, self.height() - 2, self.width(), 2)
        if self.attention:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(self.colour))
            p.drawEllipse(self.width() - 6, 8, 6, 6)
        p.end()


class GroupBar(QFrame):
    """The first row: Home and the four groups."""

    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.setObjectName("catbar")
        self.setFixedHeight(CATS_H)
        h = QHBoxLayout(self)
        h.setContentsMargins(20, 0, 20, 0)
        h.setSpacing(8)
        self.pills = {}
        home = CatPill("home", "Home", tool_groups.GENERAL, icon_name="home")
        home.clicked.connect(lambda: window.show_page("home"))
        self.pills["home"] = home
        h.addWidget(home)
        for gid, name, _head, colour, keys in tool_groups.GROUPS:
            pill = CatPill(gid, name, colour, len(keys))
            pill.setToolTip(f"{name}: {', '.join(window.page_titles.get(k, k) for k in keys)}")
            pill.clicked.connect(lambda _c=False, g=gid: window.show_page(f"group:{g}"))
            self.pills[gid] = pill
            h.addWidget(pill)
        h.addStretch(1)

    def set_active(self, key):
        """key: "home", a group's id, or None (Look and Settings belong to no group)."""
        for k, pill in self.pills.items():
            pill.setChecked(k == key)
            pill.update()

    def set_attention(self, keys):
        for gid, _n, _h, _c, tools in tool_groups.GROUPS:
            self.pills[gid].attention = any(k in keys for k in tools)
            self.pills[gid].update()


class ToolRow(QFrame):
    """The second row: the open group's tools. On Home it shows the tools you used last; on Look and Settings,
    those two."""

    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.setObjectName("toolrow")
        self.setFixedHeight(TOOLS_H)
        self.h = QHBoxLayout(self)
        self.h.setContentsMargins(24, 0, 24, 0)
        self.h.setSpacing(26)
        self.tabs = []
        self.attention = set()
        self._shown_for = None

    def show_for(self, key):
        group = tool_groups.group_of(key)
        if key == "home":
            recent = [k for k in settings.load().get("recent_tools", []) if k in self.window_.pages][:6]
            wanted = ("recent", tuple(recent))
        elif group:
            wanted = ("group", group[0])
        else:
            wanted = ("app",)
        if wanted != self._shown_for:
            self._shown_for = wanted
            while self.h.count():
                item = self.h.takeAt(0)
                if item.widget():
                    item.widget().hide()
                    item.widget().deleteLater()
            self.tabs = []
            if wanted[0] == "recent":
                lead = label("Recent" if wanted[1] else "Tools you use show here", "label")
                lead.setText(lead.text().upper())
                self.h.addWidget(lead)
                for k in wanted[1]:
                    self._tab(k, tool_groups.colour_of(k))
            elif wanted[0] == "group":
                for k in group[4]:
                    if k in self.window_.pages:
                        self._tab(k, group[3])
            else:
                for k in ("look", "settings"):
                    if k in self.window_.pages:
                        self._tab(k, tool_groups.GENERAL)
            self.h.addStretch(1)
        for t in self.tabs:
            t.setChecked(t.key == key)
            t.attention = t.key in self.attention
            t.update()

    def _tab(self, key, colour):
        t = ToolTab(key, self.window_.page_titles.get(key, key), self.window_.page_icons.get(key, "logo"), colour)
        t.setFixedHeight(TOOLS_H)
        t.clicked.connect(lambda _c=False, k=key: self.window_.show_page(k))
        self.tabs.append(t)
        self.h.addWidget(t)


class GpuChip(QWidget):
    """A 22 px round chip with a tiny load bar, then the GPU's name, load and memory. On the CPU: a warning."""

    def __init__(self):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(7)
        self.ring = _ChipRing()
        h.addWidget(self.ring)
        self.text = label("", "caption")
        h.addWidget(self.text)
        self.last_poll = 0
        self.hide()

    def show_gpu(self):
        if time.monotonic() - self.last_poll < 2:
            return
        self.last_poll = time.monotonic()
        stats = gpu.stats()
        if stats:
            self.ring.load = stats["load"] / 100
            self.ring.warn = False
            self.text.setProperty("role", "caption")
            self.text.setText(gpu.chip_text(stats))
        else:
            self.text.setText("GPU details not available")
        repolish(self.text)
        self.ring.update()
        self.show()

    def show_cpu(self):
        self.ring.load = 0
        self.ring.warn = True
        self.text.setProperty("role", "warn")
        self.text.setText("On the CPU (slow)")
        repolish(self.text)
        self.ring.update()
        self.show()


class _ChipRing(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(22, 22)
        self.load = 0.0
        self.warn = False

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QColor(theme.WARN if self.warn else theme.LINE2))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(1, 1, 20, 20)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.RAISED2))
        p.drawRoundedRect(6, 10, 10, 3, 1, 1)
        if self.load:
            p.setBrush(QColor(theme.TEXT))
            p.drawRoundedRect(6, 10, max(1, int(10 * self.load)), 3, 1, 1)
        p.end()


# ----- the log drawer -----
class LogDrawer(QFrame):
    """Slides up over the bottom of the screen: the activity log, and the move log with Undo."""

    def __init__(self, window):
        super().__init__(window.content_host)
        self.window_ = window
        self.setObjectName("drawer")
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 6, 12, 8)
        v.setSpacing(6)
        head = QHBoxLayout()
        self.tabs = QTabBar()
        self.tabs.addTab("Activity")
        self.tabs.addTab("Moves")
        self.tabs.setDrawBase(False)
        self.tabs.currentChanged.connect(self._tab)
        head.addWidget(self.tabs)
        head.addStretch(1)
        self.file_label = ElidedLabel("", "caption", Qt.ElideMiddle)
        head.addWidget(self.file_label, 1)
        self.copy_btn = button("Copy", "ghost", tip="Copy the log to the clipboard")
        self.copy_btn.clicked.connect(self._copy)
        self.clear_btn = button("Clear", "ghost", tip="Clear what's shown here (the file on disk stays)")
        self.clear_btn.clicked.connect(self._clear)
        close = button("Close", "ghost", tip="Close the log (L or Esc)")
        close.clicked.connect(window.toggle_drawer)
        for b in (self.copy_btn, self.clear_btn, close):
            head.addWidget(b)
        v.addLayout(head)
        self.stack = QStackedWidget()
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setMaximumBlockCount(5000)
        self.stack.addWidget(self.text)
        self.moves = MovesList(window)
        self.stack.addWidget(self.moves)
        v.addWidget(self.stack, 1)
        self.hide()

    def _tab(self, i):
        self.stack.setCurrentIndex(i)
        self.copy_btn.setVisible(i == 0)
        self.clear_btn.setVisible(i == 0)
        if i == 1:
            self.moves.reload()

    def _copy(self):
        QGuiApplication.clipboard().setText(self.text.toPlainText())
        self.window_.toast("Copied the log.", "ok")

    def _clear(self):
        self.text.clear()

    def show_moves(self):
        self.tabs.setCurrentIndex(1)


class MovesList(QScrollArea):
    """Every logged move, newest first, each with Undo."""

    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.host = QWidget()
        self.v = QVBoxLayout(self.host)
        self.v.setContentsMargins(0, 0, 4, 0)
        self.v.setSpacing(0)
        self.setWidget(self.host)
        movelog.on_change(lambda: window.on_main(self.reload))

    def reload(self):
        while self.v.count():
            item = self.v.takeAt(0)
            if item.widget():
                item.widget().hide()  # hidden at once, so the old rows never show under the new ones
                item.widget().deleteLater()
        entries = movelog.entries()
        if not entries:
            self.v.addWidget(label("No moves yet. Every move a tool makes is listed here, with Undo.", "empty"))
        for e in entries[:200]:
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 3, 0, 3)
            h.setSpacing(10)
            h.addWidget(label(e["time"][5:16], "caption"))
            n = len(e["items"])
            text = ElidedLabel(f"{e['title']} · {n} file{'s' if n != 1 else ''} · "
                               f"{e['items'][0]['src']} → {e['items'][0]['dst']}"
                               + (f" and {n - 1} more" if n > 1 else ""), "value", Qt.ElideMiddle)
            h.addWidget(text, 1)
            if e.get("undone"):
                h.addWidget(label(e.get("note") or "Undone", "caption"))
            else:
                b = button("Undo", "ghost", icon=icons.icon("undo", theme.SEC, 16))
                b.clicked.connect(lambda _c=False, i=e["id"]: self.window_.undo_move(i))
                h.addWidget(b)
            self.v.addWidget(row)
        self.v.addStretch(1)


# ----- the main window -----
class MainWindow(QMainWindow):
    MIN_W, MIN_H = 1100, 680

    def __init__(self, tools, bottom, safe_mode=False):
        """tools: [(key, name, short label, icon, page class)]; bottom: [(key, name, icon, page class or None)]."""
        super().__init__()
        self.safe_mode = safe_mode
        self.frameless = not safe_mode  # safe mode uses the standard Windows title bar
        self._maxed = False
        self._normal_geometry = None
        self._cursor_shape = None
        self.native = False  # Windows keeps the frame's behaviour (snap, drag to the top, shadow); the app draws it
        self.setWindowTitle("Media Toolbox")
        self.bridge = Bridge()
        self.queue = jobs.JobQueue(self.log, self.on_main)
        self.queue.changed.connect(self._queue_changed)
        self.pages = {}
        self.page_titles = {}
        self.current_key = None
        self.panels_hidden = False
        self._previous_key = None
        self.tool_list = tools  # Home lists them
        self.page_icons = {k: i for k, _n, _s, i, _c in tools}
        self.page_icons.update({k: i for k, _n, i, _c in bottom})
        self._attention = set()
        self._build(tools, bottom)
        dialogs.set_host(self.root)
        from keys_popup import KeysPopup
        self.keys_popup = KeysPopup(self.root, lambda: getattr(self.page(), "own_keys", None))
        self.toasts = dialogs.Toasts(self.content_host, bottom_offset=16)
        theme.on_change(self._recolour)
        if self.frameless:
            self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint | Qt.WindowSystemMenuHint
                                | Qt.WindowMinimizeButtonHint | Qt.WindowMaximizeButtonHint)
        if self.frameless and sys.platform == "win32" and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            try:
                _native_frame(int(self.winId()))
                self.native = True
            except Exception as exc:
                logs.write(f"Couldn't hand the window frame to Windows ({exc}); resizing is done by the app.")
        if self.frameless and not self.native:
            self._edge_timer = QTimer(self)
            self._edge_timer.setInterval(60)
            self._edge_timer.timeout.connect(self._edge_cursor)
            self._edge_timer.start()
        self.setMinimumSize(self.MIN_W, self.MIN_H)
        self._restore_geometry()
        self._frame_changed()
        QApplication.instance().installEventFilter(self)

    # ----- building -----
    def _build(self, tools, bottom):
        self.root = QWidget()
        self.root.setObjectName("root")
        self.root.setAttribute(Qt.WA_StyledBackground, True)
        v = QVBoxLayout(self.root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.titlebar = TopBar(self)
        self.titlebar.show_window_buttons(self.frameless)  # safe mode keeps Windows' own title bar
        self.status = self.titlebar  # the running job, Pause, Stop and the update button live in the top bar
        v.addWidget(self.titlebar)
        self.content_host = QWidget()
        self.content_host.setObjectName("contenthost")
        cv = QVBoxLayout(self.content_host)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(0)
        self.banner_host = QVBoxLayout()
        self.banner_host.setContentsMargins(theme.PAGE, theme.PAGE, theme.PAGE, 0)
        self.banner_host.setSpacing(theme.GAP)
        cv.addLayout(self.banner_host)
        self.stack = QStackedWidget()
        cv.addWidget(self.stack, 1)
        self.setCentralWidget(self.root)
        self.drawer = LogDrawer(self)
        self.content_host.installEventFilter(self)
        from home_page import GroupPage
        for key, name, _short, _icon, cls in tools:
            self._add_page(key, name, cls)
        for gid, name, _head, _colour, _keys in tool_groups.GROUPS:
            self._add_page(f"group:{gid}", name, lambda app, g=gid: GroupPage(app, g))
        for key, name, _icon, cls in bottom:
            if cls is not None:
                self._add_page(key, name, cls)
        self.groupbar = GroupBar(self)
        self.groupbar.set_attention(self._attention)
        self.toolrow = ToolRow(self)
        self.toolrow.attention = self._attention
        v.addWidget(self.groupbar)
        v.addWidget(self.toolrow)
        v.addWidget(self.content_host, 1)

    def _add_page(self, key, name, cls):
        holder = QWidget()
        holder.setObjectName("pagehost")
        holder.setFocusPolicy(Qt.ClickFocus)  # takes focus when shown, so no button wears a focus ring at start
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(theme.PAGE + 12, theme.PAGE + 4, theme.PAGE + 12, theme.PAGE + 4)
        holder.setProperty("group", tool_groups.group_id(key))  # the group's colour styles what's inside
        theme.BUILDING_GROUP = tool_groups.group_id(key)
        try:
            page = cls(self)
        finally:
            theme.BUILDING_GROUP = None
        hl.addWidget(page)
        self.stack.addWidget(holder)
        self.pages[key] = page
        self.page_titles[key] = name

    def add_banner(self, widget):
        self.banner_host.addWidget(widget)

    # ----- pages -----
    def pill_clicked(self):
        """The job pill opens the tool the job belongs to (or the log, for a job that has no screen)."""
        job = self.queue.current or self.queue.last
        key = getattr(job, "page_key", None) if job else None
        if key in self.pages and key != self.current_key:
            self.show_page(key)
        else:
            self.toggle_drawer()

    def show_page(self, key):
        if key not in self.pages:
            return
        if key != self.current_key:
            self._previous_key = self.current_key
            old = self.pages.get(self.current_key)
            if old is not None and hasattr(old, "hidden"):
                old.hidden()  # e.g. Compare pauses its videos when you leave it
            try:
                import preview
                preview.stop_all()  # nothing keeps playing on a screen you've left
            except Exception:
                pass
        self.current_key = key
        self.stack.setCurrentWidget(self.pages[key].parentWidget())
        group = tool_groups.group_of(key)
        self.groupbar.set_active("home" if key == "home" else group[0] if group else None)
        if tool_groups.group_of(key) and not key.startswith("group:"):
            recent = [key] + [k for k in settings.load().get("recent_tools", []) if k != key]
            settings.save({"recent_tools": recent[:8]})
        self.toolrow.show_for(key)
        self.titlebar.set_active(key if key in ("look", "settings") else None)
        self.setWindowTitle(f"Media Toolbox · {self.page_titles[key]}")
        self.pages[key].set_panels_hidden(self.panels_hidden)
        self.pages[key].parentWidget().setFocus()
        self.pages[key].shown()
        settings.save({"last_page": key})

    def page(self):
        return self.pages.get(self.current_key)

    def set_attention(self, key, on):
        """A dot on a tool's tab (and its group's) when it has something to show you."""
        (self._attention.add if on else self._attention.discard)(key)
        if not hasattr(self, "groupbar"):
            return  # a screen asked while the window is still being built; the bars read the set when made
        self.groupbar.set_attention(self._attention)
        self.toolrow.attention = self._attention
        if self.current_key:
            self.toolrow.show_for(self.current_key)

    # ----- jobs -----
    def start(self, job):
        """Run a job now, or add it to the queue when another one is running."""
        queued = self.queue.busy()
        if not getattr(job, "page_key", None):
            # the job pill takes the tool's colour and opens it when clicked
            job.page_key = job.page if isinstance(job.page, str) and job.page in self.pages else self.current_key
        self.queue.add(job)
        if queued:
            self.toast(f"Added to the queue: {job.title}", "info")
        return job

    def _queue_changed(self):
        busy = self.queue.busy()
        for page in self.pages.values():
            try:
                page.queue_changed(busy)
            except Exception as exc:
                self.log(f"ERROR: {exc}")
        self.titlebar.refresh()

    # ----- log, toasts, thread-safe calls -----
    def log(self, msg):
        line = str(msg)
        logs.write(line)
        self.on_main(lambda: self._append_log(line))

    def _append_log(self, line):
        self.drawer.text.appendPlainText(f"{time.strftime('%H:%M:%S')}  {line}")
        if line.startswith("ERROR") and not self.drawer.isVisible():
            self.toggle_drawer(True)  # a failure should never go unseen

    def on_main(self, fn):
        """Run fn on the UI thread (safe to call from background threads)."""
        self.bridge.call.emit(fn)

    def toast(self, text, kind="ok", seconds=5):
        self.on_main(lambda: self.toasts.show(text, kind, seconds))

    def toggle_drawer(self, show=None):
        visible = self.drawer.isVisible()
        show = (not visible) if show is None else show
        if show == visible:
            return
        self._place_drawer()
        end = self.drawer.geometry()
        start = QRect(end.x(), end.y() + 40, end.width(), end.height())
        if show:
            self.drawer.setGeometry(start)
            self.drawer.show()
            self.drawer.raise_()
            self.drawer.file_label.setText(str(logs.run_log_path() or ""))
            anim = QPropertyAnimation(self.drawer, b"geometry", self)
            anim.setDuration(180)
            anim.setStartValue(start)
            anim.setEndValue(end)
            anim.setEasingCurve(QEasingCurve.OutCubic)
            anim.start()
            self._drawer_anim = anim
        else:
            self.drawer.hide()
        self.titlebar.set_active("log" if show else (self.current_key if self.current_key in ("look", "settings")
                                                     else None))

    def _place_drawer(self):
        h = self.content_host
        self.drawer.setGeometry(0, h.height() - DRAWER_H, h.width(), DRAWER_H)

    def undo_move(self, entry_id=None):
        entry = movelog.last_undoable() if entry_id is None else next(
            (e for e in movelog.entries() if e["id"] == entry_id), None)
        if entry is None:
            self.toast("There's no move to undo.", "info")
            return
        done, problems = movelog.undo(entry["id"], self.log)
        if problems:
            dialogs.info("Undo finished with problems", f"{done} file(s) went back. Some couldn't:",
                         items=problems, icon_name="warn")
        else:
            self.toast(f"Undone: {entry['title']} ({done} file{'s' if done != 1 else ''} put back)", "ok")
        for page in self.pages.values():
            if hasattr(page, "after_undo"):
                page.after_undo(entry)

    # ----- look -----
    def _recolour(self):
        self.titlebar.refresh_icons()
        for w in (self.groupbar, self.toolrow):
            w.update()
            for c in w.findChildren(QAbstractButton):
                c.updateGeometry()
                c.update()
        self.update()

    # ----- window -----
    def changeEvent(self, event):
        if event.type() == QEvent.WindowStateChange:
            self._frame_changed()
        super().changeEvent(event)

    def toggle_fullscreen(self):
        if self.isFullScreen():
            # back to how the window was before full screen: maximised stays maximised
            if getattr(self, "_was_maximized", False):
                if self.native or not (self.frameless and sys.platform == "win32"):
                    self.showMaximized()
                else:
                    self.showNormal()
                    self.setGeometry(self.screen().availableGeometry())
            else:
                self.showNormal()
            self.titlebar.show_window_buttons(self.frameless)
        else:
            self._was_maximized = self.isMaximized() or self._maxed
            self.titlebar.show_window_buttons(False)  # full screen keeps the job pill, not the window buttons
            self.showFullScreen()
        self._frame_changed()

    def _show_tabs(self):
        on = not self.panels_hidden and not settings.load().get("rail_hidden", False)
        self.groupbar.setVisible(on)
        self.toolrow.setVisible(on)

    def toggle_panels(self):
        self.panels_hidden = not self.panels_hidden
        self._show_tabs()
        if self.page():
            self.page().set_panels_hidden(self.panels_hidden)

    def toggle_rail(self):
        """M: hide or show the two rows of tabs (remembered)."""
        settings.save({"rail_hidden": not settings.load().get("rail_hidden", False)})
        self._show_tabs()

    def _restore_geometry(self):
        from PySide6.QtCore import QByteArray
        saved = settings.load().get("window")
        if saved:
            self.restoreGeometry(QByteArray.fromBase64(saved.encode()))
        else:
            self.resize(1440, 900)
        # never open off screen or bigger than the screen (a monitor may have been unplugged)
        avail = (self.screen() or QGuiApplication.primaryScreen()).availableGeometry()
        geo = self.geometry()
        if not avail.intersects(geo) or geo.width() > avail.width() or geo.height() > avail.height():
            w, h = min(geo.width(), avail.width()), min(geo.height(), avail.height())
            self.setGeometry(avail.x() + (avail.width() - w) // 2, avail.y() + (avail.height() - h) // 2, w, h)
        if settings.load().get("window_maxed") and self.native:
            QTimer.singleShot(0, self.showMaximized)
        elif settings.load().get("window_maxed") and self.frameless and sys.platform == "win32":
            self._normal_geometry = self.geometry()
            self._maxed = True
            self.setGeometry(avail)
        self._show_tabs()

    def eventFilter(self, obj, event):
        if obj is self.content_host and event.type() == QEvent.Resize and self.drawer.isVisible():
            self._place_drawer()
        if (event.type() == QEvent.MouseButtonPress and self.frameless and event.button() == Qt.LeftButton
                and isinstance(obj, QWidget) and obj.window() is self):
            edges = self._edges_at(event.globalPosition().toPoint())
            if edges and self.windowHandle():
                self.windowHandle().startSystemResize(edges)
                return True
        if event.type() == QEvent.KeyPress and self.isActiveWindow():
            return self._key(event)
        if event.type() == QEvent.KeyRelease and event.key() == Qt.Key_Space and not event.isAutoRepeat() \
                and self.isActiveWindow():
            page = self.page()
            if page is not None and hasattr(page, "space_release"):
                page.space_release()
        if (event.type() == QEvent.MouseButtonPress and event.button() == Qt.BackButton
                and isinstance(obj, QWidget) and obj.window() is self):
            page = self.page()  # the mouse's back button leaves Gallery for the view you came from
            if page is not None and hasattr(page, "leave_full_view") and page.leave_full_view():
                return True
        return False

    def quit_properly(self):
        """Close the way Quit does, without asking (--quit, Tether, Restart now): running jobs are stopped the
        normal way (finished work is kept), then the window closes and everything is saved."""
        self._quitting = True
        if self.queue.busy():
            self.queue.stop()
            waited = [0]

            def wait():
                waited[0] += 1
                if self.queue.busy() and waited[0] < 120:      # up to 30 seconds for the job to stop
                    QTimer.singleShot(250, wait)
                else:
                    self.close()
            QTimer.singleShot(250, wait)
        else:
            self.close()

    def closeEvent(self, event):
        if self.queue.busy() and not getattr(self, "_quitting", False):
            if not dialogs.ask("Stop the running job and close?", f"{self.queue.current.title} is still running. "
                               "Work finished so far is kept.", "Stop and close", kind="danger"):
                event.ignore()
                return
            self.queue.stop()
        elif self.queue.busy():
            self.queue.stop()
        if not getattr(self, "reset_on_close", False):
            if self._maxed and self._normal_geometry is not None:
                self.setGeometry(self._normal_geometry)  # save the normal size, and that it was maximised
            settings.save({"window": bytes(self.saveGeometry().toBase64()).decode(),
                           "window_maxed": self._maxed or (self.native and self.isMaximized())})
        for page in self.pages.values():
            if hasattr(page, "closing"):
                page.closing()
        try:
            import update_ui
            update_ui.on_quit(self)     # an update waiting for "When I quit" goes in now
        except Exception as exc:
            self.log(f"The waiting update couldn't start: {exc}")
        logs.end_session()
        event.accept()

    # ----- keyboard (STANDARDS.md, "Keyboard") -----
    def _typing(self):
        w = QApplication.focusWidget()
        if isinstance(w, (QLineEdit, QAbstractSpinBox, QPlainTextEdit, QTextEdit)):
            return not (isinstance(w, QPlainTextEdit) and w.isReadOnly())
        return isinstance(w, QComboBox) and w.isEditable()

    def _key(self, event):
        key, mods = event.key(), event.modifiers()
        ctrl = bool(mods & Qt.ControlModifier)
        shift = bool(mods & Qt.ShiftModifier)
        if self.keys_popup.isVisible():
            if key in (Qt.Key_Escape, Qt.Key_K) and not ctrl:
                self.keys_popup.close_popup()
            return True  # while the shortcuts are showing, other keys do nothing
        if dialogs.host() is not None and any(c.objectName() == "scrim" and c.isVisible()
                                               for c in self.root.children() if isinstance(c, QWidget)):
            return False  # a dialog is open: it handles its own keys
        if key == Qt.Key_Escape:
            return self._escape()
        typing = self._typing()
        page = self.page()
        if ctrl and shift and key == Qt.Key_I:
            self.copy_debug_report()
            return True
        if ctrl and key == Qt.Key_F:
            return self._focus_filter()
        if ctrl and key in (Qt.Key_Z, Qt.Key_Y) and not typing and page is not None and \
                hasattr(page, "key_event") and page.key_event(key, mods):
            return True       # the page has its own undo (the Eraser)
        if ctrl and key == Qt.Key_Z and not typing:
            self.undo_move()
            return True
        if ctrl and key == Qt.Key_A and not typing:
            if page:
                page.tick_all()
            return True
        if page is not None and hasattr(page, "key_event") and not typing and not (mods & Qt.AltModifier):
            if page.key_event(key, mods):
                return True
        if ctrl or (mods & Qt.AltModifier) or typing:
            return False
        in_list = isinstance(QApplication.focusWidget(), QAbstractItemView)
        letters = {Qt.Key_K: self.keys_popup.toggle, Qt.Key_S: lambda: self.show_page("settings"),
                   Qt.Key_L: self.toggle_drawer, Qt.Key_M: self.toggle_rail, Qt.Key_H: self.toggle_panels,
                   Qt.Key_F: self.toggle_fullscreen, Qt.Key_F11: self.toggle_fullscreen}
        if key in letters:
            letters[key]()
            return True
        if key == Qt.Key_Slash:
            return self._focus_filter()
        if page is None:
            return False
        if key in (Qt.Key_Plus, Qt.Key_Equal):
            page.zoom(1)
            return True
        if key == Qt.Key_Minus:
            page.zoom(-1)
            return True
        if key in (Qt.Key_0, Qt.Key_1) and hasattr(page, "fit"):
            return bool(page.fit(key == Qt.Key_1))
        if key == Qt.Key_Space and hasattr(page, "space"):
            return bool(page.space())
        if key in (Qt.Key_Return, Qt.Key_Enter) and hasattr(page, "enter"):
            if page.enter():
                return True
        if key == Qt.Key_T and hasattr(page, "toggle_gallery"):
            if page.toggle_gallery():
                return True
        if in_list:
            return False  # lists move with their own arrow keys
        steps = {Qt.Key_Left: -1, Qt.Key_Right: 1, Qt.Key_PageUp: -1, Qt.Key_PageDown: 1,
                 Qt.Key_Home: float("-inf"), Qt.Key_End: float("inf")}
        if key in steps:
            return bool(page.step(steps[key]))
        if key in (Qt.Key_Up, Qt.Key_Down) and hasattr(page, "updown"):
            return bool(page.updown(1 if key == Qt.Key_Up else -1))
        return False

    def _focus_filter(self):
        page = self.page()
        box = getattr(page, "filter_box", None) if page else None
        if box is None:
            self.toast("This screen has no search or filter box.", "info", 4)
            return True
        box.setFocus()
        if isinstance(box, QLineEdit):
            box.selectAll()
        return True

    def _escape(self):
        """Close or leave, innermost first: full view, full screen, the log, hidden panels, a focused box."""
        page = self.page()
        if page and hasattr(page, "leave_full_view") and page.leave_full_view():
            return True
        if self.isFullScreen():
            self.toggle_fullscreen()
            return True
        if self.drawer.isVisible():
            self.toggle_drawer(False)
            return True
        if self.panels_hidden:
            self.toggle_panels()
            return True
        if self._typing():
            QApplication.focusWidget().clearFocus()
            return True
        return False

    def copy_debug_report(self):
        """Ctrl+Shift+I: a report for bug reports (versions, places, settings), copied to the clipboard."""
        import platform
        from PySide6 import __version__ as pyside
        lines = [f"Media Toolbox {version.__version__}", f"Python {platform.python_version()} · PySide6 {pyside}",
                 f"Windows: {platform.platform()}", f"Safe mode: {self.safe_mode}", ""]
        for place in paths.PLACES:
            lines.append(f"{place.title}: {place.path()}" + (" (drive missing)" if place.missing() else ""))
        lines += ["", "Last log lines:"] + logs.recent_lines()[-30:]
        QGuiApplication.clipboard().setText("\n".join(lines))
        self.toast("Copied a debug report for bug reports.", "ok")

    # ----- own title bar: Qt draws the whole window, Windows draws no frame at all -----
    def _edges_at(self, global_pos):
        """Which window edges the pointer is on (for resizing), or 0."""
        if not self.frameless or self.native or self.is_maxed() or self.isFullScreen():
            return Qt.Edges()
        p = self.mapFromGlobal(global_pos)
        x, y, w, h = p.x(), p.y(), self.width(), self.height()
        if not (-2 <= x <= w + 2 and -2 <= y <= h + 2):
            return Qt.Edges()
        e = Qt.Edges()
        if x < EDGE:
            e |= Qt.LeftEdge
        elif x >= w - EDGE:
            e |= Qt.RightEdge
        if y < EDGE:
            e |= Qt.TopEdge
        elif y >= h - EDGE:
            e |= Qt.BottomEdge
        return e

    def _edge_cursor(self):
        """Show a resize pointer near the edges (checked on a timer, so no widget needs mouse tracking)."""
        if not self.isActiveWindow() or QApplication.mouseButtons() != Qt.NoButton:
            return
        e = self._edges_at(QCursor.pos())
        shape = None
        if e in (Qt.LeftEdge | Qt.TopEdge, Qt.RightEdge | Qt.BottomEdge):
            shape = Qt.SizeFDiagCursor
        elif e in (Qt.RightEdge | Qt.TopEdge, Qt.LeftEdge | Qt.BottomEdge):
            shape = Qt.SizeBDiagCursor
        elif e in (Qt.LeftEdge, Qt.RightEdge):
            shape = Qt.SizeHorCursor
        elif e in (Qt.TopEdge, Qt.BottomEdge):
            shape = Qt.SizeVerCursor
        if shape != self._cursor_shape:
            if self._cursor_shape is not None:
                QApplication.restoreOverrideCursor()
            if shape is not None:
                QApplication.setOverrideCursor(shape)
            self._cursor_shape = shape

    def is_maxed(self):
        return self._maxed or self.isMaximized()

    def toggle_maximized(self):
        if self.native or not (self.frameless and sys.platform == "win32"):
            self.showNormal() if self.isMaximized() else self.showMaximized()
            return
        # A frameless window maximised by Windows would cover the taskbar, so the app fills the screen's work
        # area itself and remembers the size to go back to.
        if self._maxed:
            self._maxed = False
            self.setGeometry(self._normal_geometry)
        else:
            self._normal_geometry = self.geometry()
            self._maxed = True
            self.setGeometry(self.screen().availableGeometry())
        self._frame_changed()

    def start_move(self, global_pos):
        if self.native:
            if self.windowHandle():
                self.windowHandle().startSystemMove()  # Windows snaps, maximises at the top, restores on drag
            return
        if self._maxed:
            # dragging a maximised window: back to its normal size, under the pointer
            ratio = (global_pos.x() - self.x()) / max(1, self.width())
            self.toggle_maximized()
            self.move(int(global_pos.x() - self.width() * ratio), global_pos.y() - TOP_H // 2)
        if self.windowHandle():
            self.windowHandle().startSystemMove()

    def _frame_changed(self):
        """The 1 px edge shows only when the window isn't filling the screen."""
        edge = 0 if (self.is_maxed() or self.isFullScreen() or not self.frameless or self.native) else 1
        self.root.layout().setContentsMargins(edge, edge, edge, edge)
        self.root.setProperty("framed", "true" if edge else "false")
        repolish(self.root)
        self.titlebar.refresh_icons()

    def nativeEvent(self, event_type, message):
        if not self.native:
            return False, 0
        try:
            return _native_event(self, message)
        except Exception:
            return False, 0


EDGE = 6  # px from the window's edge that resize it


# ----- Windows: the app draws the title bar, Windows keeps the frame's behaviour -----
# The window keeps WS_THICKFRAME, WS_CAPTION and the maximise box, so Windows still snaps it to the screen's
# edges and corners, maximises it when it's dragged to the top, restores it when a maximised window is
# dragged, and gives it a shadow. WM_NCCALCSIZE makes the whole window client area (so Windows draws no
# frame), and WM_NCHITTEST tells Windows where the edges and the draggable title strip are.
if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.windll.user32
    WM_NCCALCSIZE, WM_NCHITTEST = 0x0083, 0x0084
    GWL_STYLE = -16
    WS_CAPTION, WS_THICKFRAME, WS_MINIMIZEBOX, WS_MAXIMIZEBOX, WS_SYSMENU = (0x00C00000, 0x00040000, 0x00020000,
                                                                           0x00010000, 0x00080000)
    WVR_REDRAW = 0x0300
    HTCAPTION = 2
    HTLEFT, HTRIGHT, HTTOP, HTTOPLEFT, HTTOPRIGHT, HTBOTTOM, HTBOTTOMLEFT, HTBOTTOMRIGHT = (10, 11, 12, 13, 14, 15,
                                                                                         16, 17)

    class _MARGINS(ctypes.Structure):
        _fields_ = [("left", ctypes.c_int), ("right", ctypes.c_int), ("top", ctypes.c_int), ("bottom", ctypes.c_int)]

    class _NCCALCSIZE_PARAMS(ctypes.Structure):
        _fields_ = [("rgrc", wintypes.RECT * 3), ("lppos", ctypes.c_void_p)]

    class _APPBARDATA(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uCallbackMessage", wintypes.UINT),
                    ("uEdge", wintypes.UINT), ("rc", wintypes.RECT), ("lParam", wintypes.LPARAM)]

    _user32.GetWindowLongW.restype = ctypes.c_long
    _user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    _user32.IsZoomed.argtypes = [wintypes.HWND]

    def _native_frame(hwnd):
        style = _user32.GetWindowLongW(hwnd, GWL_STYLE)
        _user32.SetWindowLongW(hwnd, GWL_STYLE,
                               style | WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_SYSMENU)
        margins = _MARGINS(-1, -1, -1, -1)  # the window's shadow
        ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(wintypes.HWND(hwnd), ctypes.byref(margins))

    def _metric(hwnd, index):
        try:
            dpi = _user32.GetDpiForWindow(wintypes.HWND(hwnd))
            return _user32.GetSystemMetricsForDpi(index, dpi)
        except Exception:
            return _user32.GetSystemMetrics(index)

    def _border(hwnd, horizontal):
        """The resize border Windows adds around a maximised window (it hangs off the screen)."""
        value = _metric(hwnd, 32 if horizontal else 33) + _metric(hwnd, 92)  # SM_CXSIZEFRAME + SM_CXPADDEDBORDER
        return value if value > 0 else 8

    def _taskbar_autohides():
        data = _APPBARDATA()
        data.cbSize = ctypes.sizeof(_APPBARDATA)
        return bool(ctypes.windll.shell32.SHAppBarMessage(4, ctypes.byref(data)) & 1)  # ABM_GETSTATE, ABS_AUTOHIDE

    def _native_event(window, message):
        msg = wintypes.MSG.from_address(int(message))
        if not msg.hWnd:
            return False, 0
        if msg.message == WM_NCCALCSIZE:
            if msg.wParam:
                rect = _NCCALCSIZE_PARAMS.from_address(msg.lParam).rgrc[0]
            else:
                rect = wintypes.RECT.from_address(msg.lParam)
            if _user32.IsZoomed(msg.hWnd) and not window.isFullScreen():
                tx, ty = _border(msg.hWnd, True), _border(msg.hWnd, False)
                rect.left += tx
                rect.right -= tx
                rect.top += ty
                rect.bottom -= ty
                if _taskbar_autohides():
                    rect.bottom -= 2  # leave a sliver so an auto-hiding taskbar can still pop up
            return True, (WVR_REDRAW if msg.wParam else 0)
        if msg.message == WM_NCHITTEST:
            pos = QCursor.pos()
            x, y = pos.x() - window.x(), pos.y() - window.y()
            w, h = window.frameGeometry().width(), window.frameGeometry().height()
            if not window.isMaximized() and not window.isFullScreen():
                left, right, top, bottom = x < EDGE, x > w - EDGE, y < EDGE, y > h - EDGE
                for hit, code in (((top and left), HTTOPLEFT), ((top and right), HTTOPRIGHT),
                                  ((bottom and left), HTBOTTOMLEFT), ((bottom and right), HTBOTTOMRIGHT),
                                  (left, HTLEFT), (right, HTRIGHT), (top, HTTOP), (bottom, HTBOTTOM)):
                    if hit:
                        return True, code
            bar = window.titlebar
            if bar.isVisible():
                local = bar.mapFromGlobal(pos)
                if bar.rect().contains(local) and bar.is_drag_area(local):
                    return True, HTCAPTION  # Windows drags, snaps and double-click-maximises from here
            return False, 0
        return False, 0
else:
    def _native_frame(hwnd):
        raise RuntimeError("only on Windows")

    def _native_event(window, message):
        return False, 0
