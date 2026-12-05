"""Find the picture(s) inside a border and crop to them.

Works for art-book scans (wide white margins with the artist's name or a page number in them), photos with a thin
border, and borders of any colour. Text in the border is left out because it's thin and sparse, while art is a
solid block. Pages with a slight tilt are straightened, and pages with more than one picture are split.

How:
1. The border colour comes from the picture's outer edge. At least two sides have to agree on a fairly even
   colour, so a photo whose top edge is plain sky isn't mistaken for having a border.
2. Everything clearly different from that colour is "content". How different it has to be depends on how noisy
   the border itself is (paper texture, scan noise, JPEG).
3. Small gaps in the content are closed, then anything thinner than a few percent of the page is opened away:
   letters, captions, page numbers, specks of dust. What's left are the solid blocks: the pictures.
4. Each block is grown back over the content it touches (so a thin sword or a hand reaching out isn't cut off),
   but not over text separated from it by border.
5. A block that's a slightly tilted rectangle gives the page's tilt: the page is rotated to straighten it and
   found again.
6. Every block big enough becomes a picture; blocks that overlap are merged.

Everything is worked out on a smaller copy (up to ANALYSE_SIDE) and the boxes scaled back to the full picture."""
import math

import numpy as np

ANALYSE_SIDE = 1400
MAX_TILT = 8.0          # degrees: more than this is probably the art itself, not a crooked scan
MIN_TILT = 0.15


def _cv2():
    import cv2
    return cv2


class Crop:
    """What to do with one picture: rotate by angle (degrees, counter-clockwise, about the centre, growing the
    canvas) and then cut out each box (x0, y0, x1, y1 in the rotated picture's pixels)."""

    def __init__(self, size, angle=0.0, boxes=None, border=None, note=""):
        self.size = size                  # the original picture's (width, height)
        self.angle = angle
        self.boxes = boxes or []
        self.border = border              # (r, g, b) or None when no border was found
        self.note = note

    @property
    def rotated_size(self):
        return rotated_size(self.size, self.angle)

    def copy(self):
        return Crop(self.size, self.angle, [tuple(b) for b in self.boxes], self.border, self.note)

    def to_json(self):
        return {"size": list(self.size), "angle": self.angle, "boxes": [list(b) for b in self.boxes],
                "border": list(self.border) if self.border else None, "note": self.note}

    @classmethod
    def from_json(cls, d):
        return cls(tuple(d["size"]), d.get("angle", 0.0), [tuple(b) for b in d.get("boxes", [])],
                   tuple(d["border"]) if d.get("border") else None, d.get("note", ""))

    def changes_anything(self):
        w, h = self.rotated_size
        return abs(self.angle) > 1e-6 or len(self.boxes) != 1 or tuple(self.boxes[0]) != (0, 0, w, h)


def rotated_size(size, angle):
    if not angle:
        return tuple(size)
    w, h = size
    a = math.radians(angle)
    c, s = abs(math.cos(a)), abs(math.sin(a))
    return int(math.ceil(w * c + h * s - 1e-6)), int(math.ceil(w * s + h * c - 1e-6))


def rotate(arr, angle, fill):
    """The picture (H x W x C uint8) turned by angle degrees counter-clockwise, on a canvas big enough to hold
    all of it, with the new corners filled with fill."""
    if not angle:
        return arr
    cv2 = _cv2()
    h, w = arr.shape[:2]
    nw, nh = rotated_size((w, h), angle)
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    M[0, 2] += nw / 2 - w / 2
    M[1, 2] += nh / 2 - h / 2
    val = tuple(int(v) for v in fill) if fill is not None else (0,) * arr.shape[2]
    return cv2.warpAffine(arr, M, (nw, nh), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT,
                          borderValue=val)


# ----- 1. the border colour -----
def border_colour(arr):
    """(colour, noise) of the border, or (None, None) when the picture doesn't seem to have one. arr is uint8 RGB."""
    h, w = arr.shape[:2]
    d = max(2, min(h, w) // 200)
    sides = [arr[:d].reshape(-1, 3), arr[-d:].reshape(-1, 3), arr[:, :d].reshape(-1, 3), arr[:, -d:].reshape(-1, 3)]
    found = []
    for px in sides:
        px = px.astype(np.float32)
        med = np.median(px, axis=0)
        dist = np.abs(px - med).max(axis=1)
        even = float(np.mean(dist < 24))
        if even >= 0.9:            # mostly one colour (a little text or a speck of dust is fine)
            found.append((med, float(np.percentile(dist, 90)), len(px)))
    if len(found) < 2:
        return None, None
    # the colour most even sides agree on
    best = None
    for med, _n, _c in found:
        agree = [f for f in found if np.abs(f[0] - med).max() < 28]
        if best is None or len(agree) > len(best):
            best = agree
    if len(best) < 2:
        return None, None
    weights = np.array([c for _m, _n, c in best], dtype=np.float64)
    colour = np.average(np.array([m for m, _n, _c in best]), axis=0, weights=weights)
    noise = float(np.average([n for _m, n, _c in best], weights=weights))
    return colour, noise


# ----- 2-6. the pictures -----
def _content(arr, colour, noise):
    """Where the picture is clearly different from the border colour."""
    cv2 = _cv2()
    diff = np.abs(arr.astype(np.int16) - colour.astype(np.int16)[None, None]).max(axis=2).astype(np.float32)
    diff = cv2.GaussianBlur(diff, (0, 0), 0.8)
    thr = max(14.0, noise * 2.5 + 6)
    return (diff > thr).astype(np.uint8)


def _fill_holes(mask):
    cv2 = _cv2()
    h, w = mask.shape
    flood = np.pad(mask, 1).copy()
    ff = np.zeros((h + 4, w + 4), np.uint8)
    cv2.floodFill(flood, ff, (0, 0), 1)
    holes = flood[1:-1, 1:-1] == 0
    return mask | holes.astype(np.uint8)


def _reconstruct(marker, mask):
    """Grow marker over mask, but only where it's connected (morphological reconstruction)."""
    cv2 = _cv2()
    n, labels = cv2.connectedComponents(mask, connectivity=8)
    keep = np.unique(labels[(marker > 0) & (mask > 0)])
    keep = keep[keep > 0]
    return np.isin(labels, keep).astype(np.uint8)


def find_blocks(content, min_share=0.01):
    """The solid blocks in a content mask: [(x0, y0, x1, y1, component mask)], biggest first."""
    cv2 = _cv2()
    h, w = content.shape
    small = max(3, int(min(h, w) * 0.004)) | 1
    closed = cv2.morphologyEx(content, cv2.MORPH_CLOSE, np.ones((small, small), np.uint8))
    closed = cv2.morphologyEx(closed, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))   # dust
    filled = _fill_holes(closed)
    k = max(5, int(min(h, w) * 0.035)) | 1
    core = cv2.morphologyEx(filled, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    n, labels, stats, _c = cv2.connectedComponentsWithStats(core, connectivity=8)
    blocks = []
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if area < min_share * h * w:
            continue
        grown = _reconstruct((labels == i).astype(np.uint8), filled)
        ys, xs = np.nonzero(grown)
        blocks.append([int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1, grown, int(area)])
    # a long thin strip along the page's edge is a scan's shadow (the spine, the scanner lid), not a picture
    def shadow(b):
        x0, y0, x1, y1 = b[:4]
        bw, bh = x1 - x0, y1 - y0
        at_edge = x0 <= 1 or y0 <= 1 or x1 >= w - 1 or y1 >= h - 1
        return at_edge and ((bw < 0.1 * w and bh > 0.5 * h) or (bh < 0.1 * h and bw > 0.5 * w))
    blocks = [b for b in blocks if not shadow(b)]
    if not blocks:
        return []
    blocks.sort(key=lambda b: -b[5])
    biggest = blocks[0][5]
    blocks = [b for b in blocks if b[5] >= biggest * 0.05]
    # merge blocks whose boxes overlap
    merged = True
    while merged:
        merged = False
        for i in range(len(blocks)):
            for j in range(i + 1, len(blocks)):
                a, b = blocks[i], blocks[j]
                if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                    blocks[i] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]),
                                 a[4] | b[4], a[5] + b[5]]
                    del blocks[j]
                    merged = True
                    break
            if merged:
                break
    return [tuple(b[:5]) for b in blocks]


def _tilt(component):
    """The tilt (degrees, counter-clockwise to straighten) of a block that's a slightly turned rectangle, or 0."""
    cv2 = _cv2()
    cnts, _h = cv2.findContours(component, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return 0.0
    c = max(cnts, key=cv2.contourArea)
    (_cx, _cy), (rw, rh), ang = cv2.minAreaRect(c)
    if rw < 20 or rh < 20:
        return 0.0
    fill = cv2.contourArea(c) / (rw * rh)
    if fill < 0.93:                       # not a rectangle: nothing to straighten by
        return 0.0
    # OpenCV's angle is in [0, 90): bring it to the smallest turn
    a = ang if ang <= 45 else ang - 90
    if abs(a) < MIN_TILT or abs(a) > MAX_TILT:
        return 0.0
    # minAreaRect measures clockwise in image coordinates (y down); rotating by +a (counter-clockwise) undoes it
    return float(a)


def analyse(img, straighten=True, split=True, trim=2):
    """How to crop a picture (PIL image): a Crop."""
    from PIL import Image
    full = img.convert("RGB")
    W, H = full.size
    scale = min(1.0, ANALYSE_SIDE / max(W, H))
    small = full.resize((max(1, round(W * scale)), max(1, round(H * scale))), Image.BILINEAR) if scale < 1 else full
    arr = np.asarray(small)
    colour, noise = border_colour(arr)
    if colour is None:
        return Crop((W, H), 0.0, [(0, 0, W, H)], None, "No border found")
    content = _content(arr, colour, noise)
    blocks = find_blocks(content)
    if not blocks:
        return Crop((W, H), 0.0, [(0, 0, W, H)], tuple(int(c) for c in colour), "Nothing found inside the border")
    angle = 0.0
    if straighten:
        angle = _tilt(blocks[0][4])
        if angle:
            arr = rotate(arr, angle, colour)
            content = _content(arr, colour, noise)
            # the corners the turn adds are border colour already; find the blocks again, straight
            blocks = find_blocks(content) or blocks
    if not split:
        blocks = [(min(b[0] for b in blocks), min(b[1] for b in blocks), max(b[2] for b in blocks),
                   max(b[3] for b in blocks), None)]
    rw, rh = rotated_size((W, H), angle)
    sx, sy = rw / arr.shape[1], rh / arr.shape[0]
    boxes = []
    for x0, y0, x1, y1, _m in blocks:
        # back to full size; then pull each edge in to the exact edge at full resolution
        boxes.append((int(math.floor(x0 * sx)), int(math.floor(y0 * sy)), int(math.ceil(x1 * sx)),
                      int(math.ceil(y1 * sy))))
    crop = Crop((W, H), angle, boxes, tuple(int(c) for c in colour))
    crop.boxes = refine(full, crop, colour, noise, trim)
    # reading order: top to bottom, then left to right
    crop.boxes.sort(key=lambda b: (round(b[1] / max(1, rh * 0.15)), b[0]))
    crop.note = summary(crop)
    return crop


def refine(img, crop, colour, noise, trim):
    """Tighten each box to the content's exact edge at full resolution, then trim a few pixels for the soft
    edge scans usually have."""
    arr = np.asarray(img)
    if crop.angle:
        arr = rotate(arr, crop.angle, colour)
    h, w = arr.shape[:2]
    out = []
    for x0, y0, x1, y1 in crop.boxes:
        pad = max(4, int(0.01 * max(w, h)))
        X0, Y0, X1, Y1 = max(0, x0 - pad), max(0, y0 - pad), min(w, x1 + pad), min(h, y1 + pad)
        region = _content(arr[Y0:Y1, X0:X1], colour, noise)
        # the block, not the text around it: rows/columns where a good share of the box's span is content
        inner = region[max(0, y0 - Y0):y1 - Y0, max(0, x0 - X0):x1 - X0]
        cols = inner.mean(axis=0) if inner.size else np.zeros(0)
        rows = inner.mean(axis=1) if inner.size else np.zeros(0)
        fx = np.nonzero(cols > 0.02)[0]
        fy = np.nonzero(rows > 0.02)[0]
        if len(fx) and len(fy):
            bx0, bx1 = max(0, x0 - X0) + fx[0], max(0, x0 - X0) + fx[-1] + 1
            by0, by1 = max(0, y0 - Y0) + fy[0], max(0, y0 - Y0) + fy[-1] + 1
            x0, x1, y0, y1 = X0 + bx0, X0 + bx1, Y0 + by0, Y0 + by1
        t = trim if (x1 - x0) > 4 * trim + 8 and (y1 - y0) > 4 * trim + 8 else 0
        # only trim sides that actually had a border
        out.append((int(x0 + (t if x0 > 0 else 0)), int(y0 + (t if y0 > 0 else 0)),
                    int(x1 - (t if x1 < w else 0)), int(y1 - (t if y1 < h else 0))))
    return out


def summary(crop):
    w, h = crop.rotated_size
    bits = []
    if crop.angle:
        bits.append(f"straightened {abs(crop.angle):.1f}°")
    if len(crop.boxes) > 1:
        bits.append(f"{len(crop.boxes)} pictures")
    elif crop.boxes:
        x0, y0, x1, y1 = crop.boxes[0]
        if (x0, y0, x1, y1) == (0, 0, w, h) and not crop.angle:
            return crop.note or "No border found"
        bits.append(f"{x1 - x0} × {y1 - y0}")
    return " · ".join(bits)


def apply(img, crop):
    """The cropped pictures (PIL images, same mode as img)."""
    from PIL import Image
    arr = np.asarray(img)
    if crop.angle:
        mode = img.mode
        fill = crop.border or (255, 255, 255)
        if arr.ndim == 2:
            arr = rotate(arr[..., None], crop.angle, (int(np.mean(fill)),))[..., 0]
        else:
            f = tuple(fill) + ((255,) if arr.shape[2] == 4 else ())
            arr = rotate(arr, crop.angle, f[:arr.shape[2]])
        img = Image.fromarray(arr, mode if mode in ("RGB", "RGBA", "L") else None)
    return [img.crop(tuple(b)) for b in crop.boxes]
