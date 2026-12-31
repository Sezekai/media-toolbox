"""The four groups of tools and their colours (DESIGN.md, "Groups").

Everything that belongs to a group wears its colour: its tab, its tools' icons, its Home tiles, and inside its
tools the ticks, the selected rows, the tags, the sliders and the running job's progress dots."""

GENERAL = "#f2f2f2"   # Home, Look, Settings and anything that belongs to no group

# (id, name, Home heading, colour, tool keys in tab order)
GROUPS = [
    ("videos", "Videos", "video tools", "#ff9f4a", ["silent", "gif", "cover", "stills", "dup", "compare"]),
    ("pictures", "Pictures", "picture tools", "#7fd3ff", ["imgcmp", "imgdup", "colours", "borders", "eraser", "webp"]),
    ("folders", "Folders", "folder tools", "#a6f070", ["zip", "copy"]),
    ("downloads", "Downloads", "downloads", "#ff8fc7", ["gdl"]),
]
BY_ID = {g[0]: g for g in GROUPS}
_OF_TOOL = {k: g for g in GROUPS for k in g[4]}


def group_of(key):
    """The group a screen belongs to: a tool's key, or "group:videos" for a group's own page. None for the rest."""
    if not key:
        return None
    if key.startswith("group:"):
        return BY_ID.get(key[6:])
    return _OF_TOOL.get(key)


def colour_of(key):
    g = group_of(key)
    return g[3] if g else GENERAL


def group_id(key):
    g = group_of(key)
    return g[0] if g else "general"
