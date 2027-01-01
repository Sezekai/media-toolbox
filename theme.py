"""Turns the current look (appearance.py) into tokens and a Qt style sheet (DESIGN.md).

Every colour comes from a token. The accent is a gradient (qlineargradient); its last stop is used where only
one colour fits (icons, the selected outline). apply() restyles the running app in place, so the Look screen's
changes show straight away."""
import math
import os
import tempfile

from PySide6.QtGui import QColor, QFont, QPalette

import appearance
import tool_groups

# ----- fixed sizes from DESIGN.md -----
GAP = 8           # between controls and between panels
PAD = 10          # inside panels
PAGE = 12         # around the page
LABEL_W = 88      # the shared label column in toolbars
ICON = 16         # icons in controls
RAIL_ICON = 19    # larger icons (empty states)

# ----- tokens, set by use() -----
THEME = None
GROUND = RAIL = PANEL = RAISED = RAISED2 = FIELD = LINE = LINE2 = TEXT = SEC = FAINT = STAGE = "#000000"
OK = WARN = DANGER = "#000000"
STOPS = ["#b6f05a", "#2fd6b4"]
ANGLE = 90
ACCENT = ACC1 = ACC2 = "#2fd6b4"   # ACCENT is the last stop, for icons and outlines
ON_ACCENT = "#0b0c0f"
TINT_SELECT = TINT_TICK = TINT_PILL = TINT_HOVER = "#000000"
OUTLINE, OUTLINE_W, HIGHLIGHT = "#000000", 2, "#000000"
# edges that make controls visible (DESIGN.md, "Edges"), worked out from the look so they hold in every theme
EDGE = EDGE_BUTTON = EDGE_QUIET = EDGE_TICK = "#000000"
ON_GROUP = "#111111"   # dark ink on a group's colour (filled tabs, ticks, tags)
FAMILY, MONO = "Inter", "JetBrains Mono"
HEAD, TABS, LABELS = "Doto", "Unbounded", "Geist Mono"   # headings, group names, small capital labels
FONT_SIZE = 13
CONTROL_H, ROW_H = 28, 24
R_CONTROL, R_PANEL = 6, 10
GLOW = False
LIGHT = False
_listeners = []

# names used by older parts of the code
MUTED = SEC
CARD_BORDER = BORDER = LINE
GREEN = ACCENT
ON_GREEN = ON_ACCENT
SELECT = SELECT_SOFT = TRACK = RAISED_HOVER = "#000000"


def luminance(colour):
    c = QColor(colour)
    out = []
    for v in (c.redF(), c.greenF(), c.blueF()):
        out.append(v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4)
    return 0.2126 * out[0] + 0.7152 * out[1] + 0.0722 * out[2]


def contrast(a, b):
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def reach(start, towards, target, against):
    """start moved towards `towards` just far enough to stand out target:1 from every colour in `against`."""
    for step in range(0, 101, 2):
        c = mix(start, towards, step / 100)
        if all(contrast(c, a) >= target for a in against):
            return c
    return towards


def mix(a, b, t):
    """Colour a moved t of the way towards b."""
    ca, cb = QColor(a), QColor(b)
    return QColor(round(ca.red() + (cb.red() - ca.red()) * t), round(ca.green() + (cb.green() - ca.green()) * t),
                  round(ca.blue() + (cb.blue() - ca.blue()) * t)).name()


def use(theme):
    """Make a theme the current one (call apply(app) to restyle the window)."""
    global THEME, GROUND, RAIL, PANEL, RAISED, RAISED2, FIELD, LINE, LINE2, TEXT, SEC, FAINT, STAGE, OK, WARN, DANGER
    global STOPS, ANGLE, ACCENT, ACC1, ACC2, ON_ACCENT, TINT_SELECT, TINT_TICK, TINT_PILL, TINT_HOVER
    global OUTLINE, OUTLINE_W, HIGHLIGHT, EDGE, EDGE_BUTTON, EDGE_QUIET, EDGE_TICK
    global FONT_SIZE, CONTROL_H, ROW_H, R_CONTROL, R_PANEL, GLOW, LIGHT
    global MUTED, CARD_BORDER, BORDER, GREEN, ON_GREEN, SELECT, SELECT_SOFT, TRACK, RAISED_HOVER
    t = appearance.normalize(theme)
    THEME = t
    bg = t["background"]
    GROUND, RAIL, PANEL, RAISED, RAISED2 = bg["ground"], bg["rail"], bg["panel"], bg["raised"], bg["raised2"]
    FIELD, LINE, LINE2, TEXT, SEC, FAINT, STAGE = (bg["field"], bg["line"], bg["line2"], bg["text"], bg["sec"],
                                                   bg["faint"], bg["stage"])
    OK, WARN, DANGER = t["states"]["ok"], t["states"]["warn"], t["states"]["danger"]
    STOPS, ANGLE = t["accent"]["stops"], t["accent"]["angle"]
    ACC1, ACC2 = STOPS[0], STOPS[-1]
    ACCENT = ACC2
    ON_ACCENT = appearance.on_accent(t)
    OUTLINE = t["outline"]["colour"] or ACCENT
    OUTLINE_W = t["outline"]["width"]
    HIGHLIGHT = t["highlight"]["colour"] or ACCENT
    TINT_SELECT = mix(FIELD, HIGHLIGHT, 0.12)
    TINT_TICK = mix(FIELD, HIGHLIGHT, 0.17)
    TINT_PILL = mix(PANEL, HIGHLIGHT, 0.20)
    TINT_HOVER = mix(FIELD, TEXT, 0.04)
    # Text boxes, drop-downs, spin boxes and tick boxes need an edge you can see (3:1, WCAG 1.4.11) against
    # both the panel around them and their own fill; buttons carry a label, so theirs can be softer.
    around = (PANEL, FIELD, RAISED, GROUND)
    EDGE = reach(LINE2, TEXT, 3.0, around)
    EDGE_TICK = reach(LINE2, TEXT, 3.4, around)
    EDGE_BUTTON = reach(LINE2, TEXT, 2.1, (PANEL, RAISED, GROUND))
    EDGE_QUIET = reach(LINE, TEXT, 1.6, (PANEL, GROUND))
    FONT_SIZE = t["font"]["size"]
    CONTROL_H, ROW_H = t["density"]["control"], t["density"]["row"]
    R_CONTROL, R_PANEL = t["corners"]["control"], t["corners"]["panel"]
    GLOW = t["buttons"]["style"] == "glow"
    LIGHT = appearance.is_light(t)
    MUTED, CARD_BORDER, BORDER, GREEN, ON_GREEN = SEC, LINE, LINE, ACCENT, ON_ACCENT
    SELECT, SELECT_SOFT, TRACK, RAISED_HOVER = TINT_TICK, TINT_SELECT, RAISED2, RAISED2


use(appearance.DEFAULT_THEME)


def on_change(fn):
    """fn() runs after every restyle, e.g. to redraw icons in the new accent."""
    _listeners.append(fn)


def px(n):
    return max(0, round(n))


def radius(n):
    return max(0, round(n))


def small_px():
    """The smallest text anywhere (captions, notes, small labels): one under the text size, but never under 13
    unless the text itself is smaller (DESIGN.md, "Type")."""
    return max(min(FONT_SIZE, 13), FONT_SIZE - 1)


def text_px(role="body"):
    return {"caption": small_px(), "body": FONT_SIZE, "heading": FONT_SIZE,
            "title": FONT_SIZE + 2}.get(role, FONT_SIZE)


WEIGHTS = {"body": 400, "caption": 400, "heading": 600, "title": 700, "button": 600}


def font(role="body", bold=False):
    f = QFont(FAMILY)
    f.setPixelSize(text_px(role))
    weight = 600 if bold and role in ("body", "caption") else WEIGHTS.get(role, 400)
    f.setWeight(QFont.Weight(weight))
    return f


def label_px():
    """Small capital labels (the job pill, column headers, counts): the same size as captions."""
    return small_px()


def screen_px():
    """A screen's name in Doto."""
    return round(FONT_SIZE * 2.3)


def head_font(size=38):
    """Doto, the dot-matrix face, for screen names, Home's group headings and big numbers."""
    f = QFont(HEAD)
    f.setPixelSize(size)
    f.setWeight(QFont.Weight.Normal)  # the bundled file is the Black weight, registered as the only face
    return f


def tabs_font(size=None):
    f = QFont(TABS)
    f.setPixelSize(size or FONT_SIZE)
    f.setWeight(QFont.Weight.Normal)  # the SemiBold weight, registered as the only face
    return f


def label_font(size=None):
    """Geist Mono in small capitals with a little tracking: the job pill and small labels."""
    f = QFont(LABELS)
    f.setPixelSize(size or label_px())
    f.setWeight(QFont.Weight.Normal)
    f.setCapitalization(QFont.AllUppercase)
    f.setLetterSpacing(QFont.AbsoluteSpacing, 1.0)
    return f


BUILDING_GROUP = None  # the group of the screen being built, for widgets that read their colour before they're placed


def accent_of(widget):
    """The colour of the group a widget's screen belongs to (its tools, ticks and progress), else the accent."""
    w = widget
    while w is not None:
        g = w.property("group") if hasattr(w, "property") else None
        if g:
            group = tool_groups.BY_ID.get(g)
            return group[3] if group else ACCENT
        w = w.parentWidget() if hasattr(w, "parentWidget") else None
    group = tool_groups.BY_ID.get(BUILDING_GROUP)
    return group[3] if group else ACCENT


def ink(colour):
    """A group colour used as text: as it is on dark grounds, deepened on light ones so it stays readable."""
    return mix(colour, "#000000", 0.42) if LIGHT else colour


def tint_of(widget, amount=0.17):
    """The tint behind ticked rows, in the group's colour."""
    acc = accent_of(widget)
    return TINT_TICK if acc == ACCENT else mix(FIELD, acc, amount)


def outline_of(widget):
    """The selected item's outline, in the group's colour (the theme's outline outside the groups)."""
    acc = accent_of(widget)
    return OUTLINE if acc == ACCENT else acc


def mono_font(size=None):
    f = QFont(MONO)
    f.setPixelSize(size or text_px("caption"))
    return f


def grad(stops=None, angle=None):
    """The accent as a QSS brush: a solid colour, or a qlineargradient drawn at the CSS angle."""
    stops = stops or STOPS
    angle = ANGLE if angle is None else angle
    if len(stops) == 1:
        return stops[0]
    a = math.radians(angle)
    sx, sy = math.sin(a), -math.cos(a)
    x1, y1, x2, y2 = 0.5 - sx / 2, 0.5 - sy / 2, 0.5 + sx / 2, 0.5 + sy / 2
    parts = ", ".join(f"stop:{i / (len(stops) - 1):.3f} {c}" for i, c in enumerate(stops))
    return f"qlineargradient(x1:{x1:.3f}, y1:{y1:.3f}, x2:{x2:.3f}, y2:{y2:.3f}, {parts})"


def qgradient(rect_w, rect_h, stops=None, angle=None):
    """The accent as a QLinearGradient for painting (progress bars drawn in code, the logo tile)."""
    from PySide6.QtGui import QLinearGradient
    stops = stops or STOPS
    angle = ANGLE if angle is None else angle
    a = math.radians(angle)
    sx, sy = math.sin(a), -math.cos(a)
    cx, cy = rect_w / 2, rect_h / 2
    half = (abs(sx) * rect_w + abs(sy) * rect_h) / 2
    g = QLinearGradient(cx - sx * half, cy - sy * half, cx + sx * half, cy + sy * half)
    for i, c in enumerate(stops):
        g.setColorAt(i / max(1, len(stops) - 1), QColor(c))
    return g


def _resolve_family():
    from PySide6.QtGui import QFontDatabase
    global FAMILY, MONO
    available = set(QFontDatabase.families())
    wanted = THEME["font"]["family"]
    FAMILY = wanted if wanted in available else "Inter"  # a missing font falls back to Inter
    MONO = "JetBrains Mono" if "JetBrains Mono" in available else "Consolas"
    global HEAD, TABS, LABELS
    HEAD = "Doto" if "Doto" in available else FAMILY
    TABS = "Unbounded" if "Unbounded" in available else FAMILY
    LABELS = "Geist Mono" if "Geist Mono" in available else MONO


def _palette():
    p = QPalette()
    for role, colour in ((QPalette.Window, GROUND), (QPalette.WindowText, TEXT), (QPalette.Base, FIELD),
                         (QPalette.AlternateBase, PANEL), (QPalette.Text, TEXT), (QPalette.Button, RAISED),
                         (QPalette.ButtonText, TEXT), (QPalette.Highlight, TINT_TICK),
                         (QPalette.HighlightedText, TEXT), (QPalette.ToolTipBase, PANEL),
                         (QPalette.ToolTipText, TEXT), (QPalette.PlaceholderText, FAINT), (QPalette.Link, ACCENT)):
        p.setColor(role, QColor(colour))
    if hasattr(QPalette, "Accent"):
        p.setColor(QPalette.Accent, QColor(ACCENT))
    for role in (QPalette.Text, QPalette.ButtonText, QPalette.WindowText):
        p.setColor(QPalette.Disabled, role, QColor(FAINT))
    return p


def _png(name, draw):
    """A tiny generated image (chevrons, ticks, sort arrows) so the style sheet needs no bundled files.
    @2x and @3x copies sit beside it; Qt picks the sharp one on high-DPI screens."""
    path = os.path.join(tempfile.gettempdir(), f"mediatoolbox3_{name}.png")
    if not os.path.exists(path):
        from PIL import Image, ImageDraw
        img = Image.new("RGBA", (168, 168), (0, 0, 0, 0))
        draw(ImageDraw.Draw(img), 3)
        for scale, suffix in ((3, "@3x"), (2, "@2x"), (1, "")):
            img.resize((14 * scale, 14 * scale), Image.LANCZOS).save(path.replace(".png", f"{suffix}.png"))
    return path.replace("\\", "/")


def _chevron(colour):
    return _png("chev_" + colour.lstrip("#"),
                lambda d, k: d.line([(14 * k, 21 * k), (28 * k, 35 * k), (42 * k, 21 * k)], fill=colour, width=6 * k,
                                    joint="curve"))


def _check(colour):
    return _png("check_" + colour.lstrip("#"),
                lambda d, k: d.line([(13 * k, 29 * k), (24 * k, 40 * k), (44 * k, 16 * k)], fill=colour, width=7 * k,
                                    joint="curve"))


def _tri(colour, up):
    pts = [(14, 36), (42, 36), (28, 18)] if up else [(14, 20), (42, 20), (28, 38)]
    return _png(("up_" if up else "down_") + colour.lstrip("#"),
                lambda d, k: d.polygon([(x * k, y * k) for x, y in pts], fill=colour))


def _dots():
    """The dot-grid ground: one faint dot every 16 px, tiled behind the screens."""
    colour = mix(GROUND, TEXT, 0.11 if not LIGHT else 0.16)
    path = os.path.join(tempfile.gettempdir(), f"mediatoolbox3_dots_{colour.lstrip('#')}.png")
    if not os.path.exists(path):
        from PIL import Image, ImageDraw
        rgb = QColor(colour)
        for scale, suffix in ((1, ""), (2, "@2x"), (3, "@3x")):
            img = Image.new("RGB", (16 * scale, 16 * scale), QColor(GROUND).getRgb()[:3])
            d = ImageDraw.Draw(img)
            c = 8 * scale
            r = max(1, scale) * 0.55 + 0.45
            d.ellipse([c - r, c - r, c + r, c + r], fill=(rgb.red(), rgb.green(), rgb.blue()))
            img.save(path.replace(".png", f"{suffix}.png"))
    return path.replace("\\", "/")


def _group_rules():
    """Inside a group's screens, its colour takes the accent's place: ticks, selection, progress, tags, sliders."""
    out = []
    for gid, _name, _head, c, _keys in tool_groups.GROUPS:
        w = f'QWidget[group="{gid}"]'
        sel = mix(FIELD, c, 0.22)
        check = _check(ON_GROUP)
        out.append(f"""
    {w} QCheckBox::indicator:checked, {w} QTreeView::indicator:checked, {w} QListView::indicator:checked,
    {w} QTableView::indicator:checked {{ background: {c}; border: 1px solid {c}; image: url("{check}"); }}
    {w} QRadioButton::indicator:checked {{ background: {c}; border: 4px solid {FIELD}; }}
    {w} QTreeView::item:selected, {w} QListView::item:selected, {w} QTableView::item:selected,
    {w} QTreeView::branch:selected {{ background: {sel}; }}
    {w} QTreeView, {w} QListView, {w} QTableView {{ selection-background-color: {sel}; }}
    {w} QProgressBar::chunk {{ background: {c}; }}
    {w} QSlider::sub-page:horizontal {{ background: {c}; }}
    {w} QTabBar::tab:selected {{ border-bottom: 2px solid {c}; }}
    {w} QLabel[role="accent"] {{ color: {c}; }}
    {w} QLabel[tag="acc"] {{ background: {c}; color: {ON_GROUP}; }}
    {w} QPushButton[active="true"], {w} QPushButton[kind="ghost"][active="true"] {{ color: {c}; border: 1px solid {c}; }}
    {w} QFrame#ipane[best="true"], {w} QFrame#ctile[best="true"], {w} QFrame#copy[best="true"] {{ border-color: {c}; }}
    {w} QFrame#selbar {{ background: {mix(PANEL, c, 0.08)}; border: 1px solid {mix(PANEL, c, 0.3)}; }}
    QFrame#hometile[group="{gid}"]:hover, QFrame#hometile[group="{gid}"]:focus {{ border: 1px solid {c}; }}""")
    return "\n".join(out)


def _tag(name, colour, fill):
    fc = text_px("caption")
    return (f'QLabel[tag="{name}"] {{ background: {fill}; color: {colour}; border-radius: 10px; padding: 0px 8px; '
            f'font-size: {fc}px; font-weight: 600; min-height: 20px; max-height: 20px; }}')


def stylesheet():
    rh, rc, rp = ROW_H, R_CONTROL, R_PANEL
    fpad = max(8, rc - 2)  # text in a pill-shaped field starts clear of the curve
    inner = CONTROL_H - 2  # inside a one-pixel border
    ow = OUTLINE_W  # the focus ring and selection outline
    g = grad()
    g_hover = grad([mix(s, "#ffffff", 0.12) for s in STOPS])
    fs, fc = text_px("body"), text_px("caption")
    tags = "\n".join([_tag("acc", TEXT, TINT_PILL), _tag("ok", OK, mix(PANEL, OK, 0.16)),
                      _tag("warn", WARN, mix(PANEL, WARN, 0.16)), _tag("danger", DANGER, mix(PANEL, DANGER, 0.16)),
                      _tag("plain", SEC, RAISED2)])
    return f"""
    * {{ outline: 0; }}
    QWidget {{ color: {TEXT}; font-family: "{FAMILY}"; font-size: {fs}px; }}
    QMainWindow {{ background: {GROUND}; }}
    QWidget#root {{ background-color: {GROUND}; background-image: url("{_dots()}"); }}
    QStackedWidget, QWidget#page, QWidget#pagehost, QWidget#contenthost {{ background: transparent; }}
    QLabel#drophint {{ background: {mix(GROUND, HIGHLIGHT, 0.14)}; border: 2px dashed {OUTLINE};
        border-radius: {rp}px; color: {TEXT}; font-size: {text_px("title") + 2}px; font-weight: 600; }}
    QFrame#setrow {{ background: transparent; border: none; border-top: 1px solid {mix(PANEL, LINE, 0.7)}; border-radius: 0; }}
    QFrame#section {{ background: transparent; border: none; }}
    QFrame#ipane {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: {rp}px; }}
    QFrame#ipane[best="true"] {{ border: {ow}px solid {ACCENT}; }}
    QFrame#ctile {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: {rp}px; }}
    QFrame#ctile[best="true"] {{ border: {ow}px solid {ACCENT}; }}
    QFrame#ctile[drop="true"] {{ border: 1px dashed {DANGER}; background: {GROUND}; }}
    QLabel#tilenum {{ background: {RAISED2}; border-radius: 4px; padding: 0 6px; }}
    QLabel#comparenote {{ background: rgba(0, 0, 0, 160); color: {TEXT}; border-radius: 6px; padding: 6px 12px; }}
    QFrame#filterbar {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: {rp}px; }}
    QPushButton[active="true"], QPushButton[kind="ghost"][active="true"] {{ color: {ACCENT}; border: 1px solid {ACCENT}; }}
    QFrame#keyrow {{ border-bottom: 1px solid {mix(PANEL, LINE, 0.6)}; border-radius: 0px; }}
    QFrame#keyrow[alt="true"] {{ background: {mix(PANEL, RAISED, 0.7)}; }}
    QLabel#keycap {{ background: {RAISED}; border: 1px solid {LINE2}; border-radius: 4px; padding: 1px 6px;
        color: {TEXT}; }}
    QWidget#root[framed="true"] {{ border: 1px solid {LINE2}; }}
    QLabel {{ background: transparent; }}
    QLabel[role="title"] {{ font-size: {text_px('title')}px; font-weight: 700; }}
    QLabel[role="screen"] {{ font-family: "{HEAD}"; font-size: {screen_px()}px; font-weight: 400; color: {TEXT}; }}
    QLabel[role="hhead"] {{ font-family: "{HEAD}"; font-size: {round(FONT_SIZE * 1.7)}px; font-weight: 400; }}
    QLabel[role="label"] {{ font-family: "{LABELS}"; font-size: {label_px()}px; color: {SEC}; }}
    QLabel[role="heading"] {{ font-weight: 600; }}
    QLabel[role="muted"] {{ color: {SEC}; }}
    QLabel[role="caption"] {{ color: {FAINT}; font-size: {fc}px; }}
    QLabel[role="empty"] {{ color: {FAINT}; }}
    QLabel[role="intro"] {{ font-family: "{HEAD}"; font-size: {round(FONT_SIZE * 3)}px; font-weight: 400; color: {TEXT}; }}
    QLabel[role="introtext"] {{ font-size: {FONT_SIZE + 2}px; color: {SEC}; }}
    QLabel[role="value"] {{ color: {TEXT}; }}
    QLabel[role="mono"] {{ font-family: "{MONO}"; font-size: {fc}px; color: {SEC}; }}
    QLabel[role="warn"] {{ color: {WARN}; }}
    QLabel[role="danger"] {{ color: {DANGER}; }}
    QLabel[role="ok"] {{ color: {OK}; }}
    QLabel[role="accent"] {{ color: {ACCENT}; }}
    {tags}

    QFrame#titlebar {{ background: {GROUND}; border-bottom: 1px solid {LINE}; }}
    QFrame#topbar {{ background: {RAIL}; border: none; }}
    QLabel#brand {{ font-family: "{HEAD}"; font-size: {round(FONT_SIZE * 1.45)}px; color: {TEXT}; padding-top: 1px; }}
    QFrame#navrow {{ background: {RAIL}; border: none; border-bottom: 1px solid {mix(RAIL, LINE, 0.8)}; }}
    QPushButton#roundbtn {{ background: transparent; border: 1px solid transparent; border-radius: 15px; padding: 0px;
        min-width: 30px; max-width: 30px; min-height: 30px; max-height: 30px; }}
    QPushButton#roundbtn:hover {{ background: {RAISED2}; }}
    QPushButton#roundbtn[active="true"] {{ background: {RAISED}; border: 1px solid {LINE2}; }}
    QFrame#hometile {{ background: {PANEL}; border: 1px solid {mix(PANEL, LINE, 0.9)}; border-radius: {rp}px; }}
    QPushButton#winbtn, QPushButton#winclose {{ background: {RAIL}; border: none; border-radius: 0px; padding: 0px;
        min-height: 40px; max-height: 40px; min-width: 46px; max-width: 46px; }}
    QPushButton#winbtn:hover {{ background: {RAISED2}; }}
    QPushButton#winclose:hover {{ background: #c42b1c; }}
    QPushButton#pill {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: 11px; padding: 0px 10px;
        min-height: 20px; max-height: 20px; color: {SEC}; font-size: {fc}px; font-weight: 400; }}
    QPushButton#pill:hover {{ background: {TINT_PILL}; color: {TEXT}; }}


    QFrame#toolbar, QFrame#panel, QFrame#card {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: {rp}px; }}
    QFrame#homecard {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: {rp}px; }}
    QFrame#homecard:hover {{ background: {RAISED}; border: 1px solid {LINE2}; }}
    QFrame#homecard:focus {{ border: {ow}px solid {OUTLINE}; }}
    QLabel#homebadge {{ background: {RAISED2}; border-radius: {rp}px; }}
    QScrollArea#homescroll, QScrollArea#homescroll > QWidget > QWidget {{ background: transparent; }}
    QFrame#tile {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: {rp}px; }}
    QFrame#tile[chosen="true"] {{ border: {ow}px solid {OUTLINE}; }}
    QFrame#copy {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: {rp}px; }}
    QFrame#copy:hover {{ border: 1px solid {LINE2}; }}
    QFrame#copy[best="true"] {{ border: 1px solid {ACCENT}; }}
    QFrame#preview, QLabel#stage, QWidget#stage {{ background: {STAGE}; border: 1px solid {LINE};
        border-radius: {max(0, rc - 1)}px; }}
    QFrame#divider {{ background: {LINE}; border: none; }}
    QFrame#drawer {{ background: {PANEL}; border-top: 1px solid {LINE2}; }}
    QFrame#selbar {{ background: {mix(PANEL, ACCENT, 0.08)}; border: 1px solid {mix(PANEL, ACCENT, 0.26)};
        border-radius: {rc}px; }}
    QFrame#banner {{ background: {mix(PANEL, ACCENT, 0.06)}; border: 1px solid {mix(PANEL, ACCENT, 0.26)};
        border-radius: {rp}px; }}
    QWidget#scrim {{ background: rgba(0, 0, 0, 140); }}
    QFrame#dialog {{ background: {PANEL}; border: 1px solid {LINE2}; border-radius: 12px; }}
    QFrame#toast {{ background: {RAISED}; border: 1px solid {LINE2}; border-radius: {rp}px; }}
    QFrame#popup {{ background: {PANEL}; border: 1px solid {LINE2}; border-radius: {rp}px; }}

    QPushButton, QToolButton {{ background: {RAISED}; color: {TEXT}; border: 1px solid {EDGE_BUTTON}; border-radius: {rc}px;
        padding: 0px 12px; min-height: {inner}px; max-height: {inner}px; font-weight: 600; }}
    QPushButton:hover, QToolButton:hover {{ background: {RAISED2}; border-color: {EDGE}; }}
    QPushButton:focus, QToolButton:focus {{ border: {ow}px solid {OUTLINE}; padding: 0px {13 - ow}px; }}
    QPushButton:disabled, QToolButton:disabled {{ color: {FAINT}; background: {PANEL}; border-color: {LINE2}; }}
    QPushButton:checked {{ background: {RAISED2}; }}
    QPushButton[kind="primary"] {{ background: {g}; color: {ON_ACCENT}; border: 1px solid {ACC2}; }}
    QPushButton[kind="primary"]:hover {{ background: {g_hover}; }}
    QPushButton[kind="primary"]:focus {{ border: {ow}px solid {OUTLINE if OUTLINE != ACC2 else TEXT}; }}
    QPushButton[kind="primary"]:disabled {{ background: {RAISED}; color: {FAINT}; border: 1px solid {LINE}; }}
    QPushButton[kind="ghost"] {{ background: transparent; border: 1px solid {EDGE_QUIET}; color: {mix(TEXT, SEC, 0.35)}; }}
    QPushButton[kind="ghost"]:hover {{ background: {RAISED}; color: {TEXT}; border-color: {EDGE_BUTTON}; }}
    QPushButton[kind="ghost"]:disabled {{ background: transparent; color: {FAINT}; border-color: {LINE}; }}
    QPushButton[kind="ghost"]:focus {{ border: {ow}px solid {OUTLINE}; }}
    QPushButton[kind="danger-ghost"] {{ background: transparent; color: {DANGER}; border: 1px solid {mix(PANEL, DANGER, 0.45)}; }}
    QPushButton[kind="danger-ghost"]:hover {{ background: {mix(PANEL, DANGER, 0.12)}; }}
    QPushButton[kind="danger"] {{ background: {DANGER}; color: #ffffff; border: 1px solid {DANGER}; }}
    QPushButton[kind="danger"]:hover {{ background: {mix(DANGER, '#ffffff', 0.12)}; }}
    QPushButton[kind="danger"]:focus {{ border: {ow}px solid {TEXT}; }}
    QPushButton[kind="danger"]:disabled {{ background: {RAISED}; color: {FAINT}; border: 1px solid {LINE}; }}
    QToolButton::menu-indicator {{ image: url("{_chevron(SEC)}"); subcontrol-position: right center; right: 8px;
        width: 12px; height: 12px; }}
    QToolButton[popupMode="2"] {{ padding-right: 26px; }}

    QFrame#seg {{ background: {FIELD}; border: 1px solid {EDGE_BUTTON}; border-radius: {rc}px; }}
    QPushButton#segbtn {{ background: transparent; border: none; border-radius: {max(0, rc - 2)}px; color: {SEC};
        padding: 0px 10px; min-height: {inner - 4}px; max-height: {inner - 4}px; font-weight: 400; }}
    QPushButton#segbtn:hover {{ color: {TEXT}; }}
    QPushButton#segbtn:checked {{ background: {RAISED2}; color: {TEXT}; }}
    QPushButton#segbtn:focus {{ border: {ow}px solid {OUTLINE}; padding: 0px {10 - ow}px; }}

    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ background: {FIELD}; color: {TEXT}; border: 1px solid {EDGE};
        border-radius: {rc}px; padding: 0px {fpad}px; min-height: {inner}px; max-height: {inner}px;
        selection-background-color: {TINT_TICK}; selection-color: {TEXT}; }}
    QComboBox {{ background: {RAISED}; padding-right: 26px; }}
    QSpinBox, QDoubleSpinBox {{ padding: 0px 8px; }}
    QSpinBox:focus, QDoubleSpinBox:focus {{ padding: 0px {max(0, 9 - ow)}px; }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border: {ow}px solid {OUTLINE};
        padding: 0px {max(0, fpad + 1 - ow)}px; }}
    QComboBox:focus {{ padding-right: 25px; }}
    QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{ color: {FAINT}; }}
    QLineEdit#mono {{ font-family: "{MONO}"; font-size: {fc}px; }}
    QComboBox::drop-down {{ border: none; width: 26px; }}
    QComboBox::down-arrow {{ image: url("{_chevron(SEC)}"); width: 14px; height: 14px; }}
    QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
        width: 0px; border: none; }}
    QComboBox QAbstractItemView {{ background: {PANEL}; color: {TEXT}; border: 1px solid {LINE2};
        selection-background-color: {TINT_TICK}; padding: 4px; outline: 0; }}

    QCheckBox, QRadioButton {{ spacing: 8px; background: transparent; }}
    QCheckBox::indicator, QTreeView::indicator, QListView::indicator, QTableView::indicator {{
        width: 14px; height: 14px; border-radius: {min(7, max(3, rc // 2))}px; border: 1px solid {EDGE_TICK}; background: {FIELD}; }}
    QCheckBox::indicator:hover {{ border: 1px solid {TEXT}; }}
    QCheckBox:focus {{ color: {TEXT}; }}
    QCheckBox::indicator:focus {{ border: {ow}px solid {OUTLINE}; }}
    QCheckBox::indicator:checked, QTreeView::indicator:checked, QListView::indicator:checked, QTableView::indicator:checked {{
        background: {g}; border: 1px solid {ACC2}; image: url("{_check(ON_ACCENT)}"); }}
    QRadioButton::indicator {{ width: 14px; height: 14px; border-radius: 7px; border: 1px solid {EDGE_TICK}; background: {FIELD}; }}
    QRadioButton::indicator:checked {{ background: {g}; border: 4px solid {FIELD}; }}
    QCheckBox:disabled, QRadioButton:disabled {{ color: {FAINT}; }}

    QTreeView, QListView, QTableView {{ background: {FIELD}; color: {TEXT}; border: 1px solid {LINE};
        border-radius: {rc}px; selection-background-color: {TINT_SELECT}; selection-color: {TEXT};
        alternate-background-color: {FIELD}; gridline-color: {LINE}; }}
    QTreeView, QListView, QTableView {{ font-size: {FONT_SIZE}px; }}
    QTreeView::item, QListView::item, QTableView::item {{ min-height: {rh}px; padding: 0px 4px; border: none; }}
    QTreeView::item:hover, QListView::item:hover, QTableView::item:hover {{ background: {TINT_HOVER}; }}
    QTreeView::item:selected, QListView::item:selected, QTableView::item:selected {{
        background: {TINT_SELECT}; color: {TEXT}; }}
    QTreeView {{ show-decoration-selected: 1; }}
    QTreeView::branch:selected {{ background: {TINT_SELECT}; }}
    QListView#grid::item, QListView#grid::item:selected, QListView#grid::item:hover {{ background: transparent; border: none; }}
    QTreeView::branch {{ background: transparent; }}
    QHeaderView {{ background: {PANEL}; border: none; }}
    QHeaderView::section {{ background: {PANEL}; color: {FAINT}; border: none; border-bottom: 1px solid {LINE};
        border-right: 1px solid {mix(PANEL, LINE, 0.6)}; padding: 0px 8px; min-height: {rh + 2}px;
        font-family: "{LABELS}"; font-size: {label_px()}px; font-weight: 400; }}
    QHeaderView::section:last {{ border-right: none; }}
    QHeaderView::up-arrow {{ image: url("{_tri(ACCENT, True)}"); width: 10px; height: 10px; }}
    QHeaderView::down-arrow {{ image: url("{_tri(ACCENT, False)}"); width: 10px; height: 10px; }}
    QTableCornerButton::section {{ background: {PANEL}; border: none; }}

    QPlainTextEdit, QTextEdit {{ background: {FIELD}; color: {SEC}; border: 1px solid {EDGE}; border-radius: {rc}px;
        padding: 6px; font-family: "{MONO}"; font-size: {fc}px; selection-background-color: {TINT_TICK}; }}

    QProgressBar {{ background: {RAISED2}; border: none; border-radius: 3px; min-height: 6px; max-height: 6px; }}
    QProgressBar::chunk {{ background: {g}; border-radius: 3px; }}
    QSlider::groove:horizontal {{ background: {RAISED2}; height: 4px; border-radius: 2px; }}
    QSlider::sub-page:horizontal {{ background: {g}; height: 4px; border-radius: 2px; }}
    QSlider::handle:horizontal {{ background: {TEXT}; width: 12px; height: 12px; margin: -4px 0px; border-radius: 6px; }}

    QScrollArea {{ background: transparent; border: none; }}
    QScrollArea > QWidget > QWidget {{ background: transparent; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
    QScrollBar::handle {{ background: {RAISED2}; border-radius: 3px; min-width: 24px; min-height: 24px; }}
    QScrollBar::handle:hover {{ background: {LINE2}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0px; height: 0px; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

    QSplitter::handle {{ background: transparent; }}
    QSplitter::handle:hover {{ background: {LINE}; }}
    QTabBar::tab {{ background: transparent; color: {SEC}; padding: 4px 12px; border: none;
        border-bottom: 2px solid transparent; font-weight: 600; }}
    QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
    QTabWidget::pane {{ border: none; }}

    QMenu {{ background: {PANEL}; border: 1px solid {LINE2}; padding: 4px; }}
    QMenu::item {{ padding: 5px 16px; border-radius: 4px; }}
    QMenu::item:selected {{ background: {TINT_TICK}; }}
    QMenu::item:disabled {{ color: {FAINT}; }}
    QMenu::separator {{ height: 1px; background: {LINE}; margin: 4px 6px; }}
    QToolTip {{ background: {PANEL}; color: {TEXT}; border: 1px solid {LINE2}; padding: 4px 6px; }}
    {_group_rules()}
    """


def apply(app):
    """Apply the current look to the whole application, in place."""
    from PySide6.QtWidgets import QPushButton
    _resolve_family()
    f = font("body")
    try:
        f.setFeature(QFont.Tag("tnum"), 1)  # even-width numbers wherever digits line up
    except Exception:
        pass
    app.setFont(f)
    app.setPalette(_palette())
    app.setStyleSheet(stylesheet())
    for w in app.allWidgets():
        if isinstance(w, QPushButton) and w.property("kind") == "primary":
            set_glow(w)
    for fn in list(_listeners):
        try:
            fn()
        except Exception:
            pass


def set_glow(button):
    """The Glow button style: a soft accent glow along the bottom of primary buttons (off by default)."""
    from PySide6.QtWidgets import QGraphicsDropShadowEffect
    if GLOW:
        effect = QGraphicsDropShadowEffect(button)
        effect.setColor(QColor(ACCENT))
        effect.setBlurRadius(16)
        effect.setOffset(0, 3)
        button.setGraphicsEffect(effect)
    elif button.graphicsEffect() is not None:
        button.setGraphicsEffect(None)
