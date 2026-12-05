"""Erase things from pictures and fill in what was behind them.

Two ways:
- Fill in (any picture): the area you select is filled in by LaMa, an AI model made for removing objects
  (github.com/advimman/lama, Apache-2.0; this is OpenCV's ONNX copy of it). It works on a square around each
  selected area with plenty of surroundings for context, at 512 x 512, so small marks on big pictures keep their
  detail; the result is blended back in at full resolution and only the selected pixels change.
- Undo a see-through watermark (many pictures with the same one): a semi-transparent watermark is the same colour
  laid over each picture with the same opacity: picture = opacity x colour + (1 - opacity) x what's behind. With
  several pictures carrying the same watermark, the watermark's colour and opacity at every pixel can be worked
  out, and then the overlay is reversed: what was behind it comes back, not a guess. Wherever the watermark is too
  solid to see through, LaMa fills in instead.

The models are downloaded on first use (after asking): LaMa (~93 MB) and a small text finder (~2.4 MB, PP-OCRv3
from OpenCV Zoo, Apache-2.0) for "Find text". They run on the GPU through DirectML when there is one, otherwise on
the CPU."""
import hashlib
import threading

import numpy as np

import paths

MODELS = {
    "lama": {"name": "LaMa inpainting model", "file": "inpainting_lama_2025jan.onnx", "size": 92591623,
             "url": "https://huggingface.co/opencv/inpainting_lama/resolve/main/inpainting_lama_2025jan.onnx",
             "sha256": "7df918ac3921d3daf0aae1d219776cf0dc4e4935f035af81841b40adcf74fdf2"},
    "text": {"name": "text finder (PP-OCRv3)", "file": "text_detection_en_ppocrv3_2023may.onnx", "size": 2423490,
             "url": "https://huggingface.co/opencv/text_detection_ppocr/resolve/main/"
                    "text_detection_en_ppocrv3_2023may.onnx",
             "sha256": "03f550c6b406fda8bf54bd8327815f6c7e2edd98cea02348c93d879254366587"},
}
SIDE = 512


def _cv2():
    import cv2
    return cv2


# ----- the models -----
def model_path(key):
    return paths.place("eraser") / MODELS[key]["file"]


def missing():
    """Keys of the models not downloaded yet."""
    return [k for k in MODELS if not model_path(k).exists()]


def download_size(keys):
    return sum(MODELS[k]["size"] for k in keys)


def install(keys, log, progress):
    """Download the models (a job). Each is checked against its known fingerprint before it's kept."""
    import duplicates_engine as de
    folder = paths.place("eraser")
    for k in keys:
        m = MODELS[k]
        dest = folder / m["file"]
        tmp = folder / (m["file"] + ".download")
        de.download(m["url"], tmp, log, progress, m["name"])
        h = hashlib.sha256()
        with open(tmp, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != m["sha256"]:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(f"The {m['name']} didn't download correctly (its fingerprint doesn't match). "
                               "Try again.")
        tmp.replace(dest)
    return {"summary": "The Eraser's AI models are ready"}


_session = {}
_lock = threading.Lock()


def _lama():
    """The LaMa session, made once; on the GPU (DirectML) when possible."""
    with _lock:
        if "lama" in _session:
            return _session["lama"]
        import onnxruntime as ort
        ort.set_default_logger_severity(3)
        import gpu
        providers = ["CPUExecutionProvider"]
        if "DmlExecutionProvider" in ort.get_available_providers() and gpu.mode() != "cpu":
            providers.insert(0, "DmlExecutionProvider")
        opts = ort.SessionOptions()
        opts.log_severity_level = 3
        try:
            sess = ort.InferenceSession(str(model_path("lama")), sess_options=opts, providers=providers)
        except Exception:
            sess = ort.InferenceSession(str(model_path("lama")), sess_options=opts,
                                        providers=["CPUExecutionProvider"])
        _session["lama"] = sess
        return sess


def device():
    """"GPU" or "CPU": where filling in runs."""
    try:
        return "GPU" if "DmlExecutionProvider" in _lama().get_providers() else "CPU"
    except Exception:
        return "CPU"


def _run_lama(img512, mask512):
    sess = _lama()
    x = (img512.astype(np.float32) / 255).transpose(2, 0, 1)[None]
    m = (mask512 > 0).astype(np.float32)[None, None]
    x = x * (1 - m)
    try:
        out = sess.run(None, {"image": x, "mask": m})[0][0]
    except Exception:
        if "DmlExecutionProvider" in sess.get_providers():     # a GPU problem: carry on, on the CPU
            _session.pop("lama", None)
            import onnxruntime as ort
            _session["lama"] = ort.InferenceSession(str(model_path("lama")), providers=["CPUExecutionProvider"])
            out = _session["lama"].run(None, {"image": x, "mask": m})[0][0]
        else:
            raise
    return np.clip(out.transpose(1, 2, 0), 0, 255).astype(np.uint8)


# ----- filling in -----
def grow(mask, px):
    cv2 = _cv2()
    if px <= 0:
        return mask
    k = 2 * int(px) + 1
    return cv2.dilate(mask.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))) > 0


def regions(mask, context=1.0, min_side=160):
    """Squares to fill in: each selected area with surroundings around it (context x its size on each side),
    merged where they overlap."""
    cv2 = _cv2()
    h, w = mask.shape
    n, _labels, stats, _c = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    boxes = []
    for i in range(1, n):
        x, y, bw, bh, _a = stats[i]
        side = max(bw, bh)
        # enough surroundings to know what goes there, but not so much that a big area is shrunk a lot to fit
        # the model's 512 px: small marks get their size again on each side, big ones a third
        share = context if side <= 200 else max(0.33, context * 200 / side)
        pad = max(int(side * share), (min_side - side) // 2, 24)
        boxes.append([x - pad, y - pad, x + bw + pad, y + bh + pad])
    merged = True
    while merged:
        merged = False
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                    boxes[i] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
                    del boxes[j]
                    merged = True
                    break
            if merged:
                break
    out = []
    for x0, y0, x1, y1 in boxes:
        # square, inside the picture
        side = min(max(x1 - x0, y1 - y0), max(w, h))
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        sw, sh = min(side, w), min(side, h)
        X0 = int(round(min(max(cx - sw / 2, 0), w - sw)))
        Y0 = int(round(min(max(cy - sh / 2, 0), h - sh)))
        out.append((X0, Y0, X0 + int(sw), Y0 + int(sh)))
    return out


def fill(rgb, mask, progress=None, grow_px=None):
    """The picture (uint8 RGB) with the masked area filled in."""
    cv2 = _cv2()
    h, w = rgb.shape[:2]
    mask = mask.astype(bool)
    if not mask.any():
        return rgb.copy()
    # include the soft edge round whatever was selected: a half-covered pixel left outside the fill shows as an
    # outline the model then carries on
    mask = grow(mask, grow_px if grow_px is not None else max(2, round(max(h, w) / 700)))
    out = rgb.copy()
    boxes = regions(mask)
    for n, (x0, y0, x1, y1) in enumerate(boxes):
        if progress:
            progress(n, len(boxes))
        crop = rgb[y0:y1, x0:x1]
        m = mask[y0:y1, x0:x1]
        ch, cw = crop.shape[:2]
        img512 = cv2.resize(crop, (SIDE, SIDE), interpolation=cv2.INTER_AREA if max(ch, cw) > SIDE
                            else cv2.INTER_CUBIC)
        m512 = cv2.resize(m.astype(np.uint8) * 255, (SIDE, SIDE), interpolation=cv2.INTER_AREA) > 0
        m512 = grow(m512, 3)
        filled = _run_lama(img512, m512)
        back = cv2.resize(filled, (cw, ch), interpolation=cv2.INTER_CUBIC if max(ch, cw) > SIDE else cv2.INTER_AREA)
        if max(ch, cw) > SIDE:
            back = _add_grain(back, crop, m)
        # blend in over a soft edge just inside the selection
        soft = cv2.GaussianBlur(m.astype(np.float32), (0, 0), max(1.0, max(ch, cw) / SIDE))
        soft = np.maximum(soft, cv2.erode(m.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(np.float32))
        soft = np.clip(soft * m, 0, 1)[..., None]       # nothing outside the selection changes
        region = out[y0:y1, x0:x1].astype(np.float32)
        out[y0:y1, x0:x1] = (region * (1 - soft) + back.astype(np.float32) * soft + 0.5).astype(np.uint8)
    if progress:
        progress(len(boxes), len(boxes))
    return out


def _add_grain(back, crop, m):
    """Filling a big area happens at 512 px and is scaled up, which comes out smoother than the picture round
    it: add back fine grain like the surroundings' so it doesn't look painted over."""
    cv2 = _cv2()
    ring = grow(m, 12) & ~m
    if ring.sum() < 50:
        return back
    detail = crop.astype(np.float32) - cv2.GaussianBlur(crop.astype(np.float32), (0, 0), 1.5)
    amount = float(np.std(detail[ring]))
    if amount < 0.5:
        return back
    noise = np.random.default_rng(0).normal(0, 1, back.shape).astype(np.float32)
    noise = noise - cv2.GaussianBlur(noise, (0, 0), 1.5)
    noise *= amount / max(float(np.std(noise)), 1e-6)
    return np.clip(back.astype(np.float32) + noise, 0, 255).astype(np.uint8)


# ----- selecting -----
def similar_colour(rgb, x, y, tolerance=24, connected=True):
    """The area around (x, y) with nearly the same colour (a magic wand)."""
    cv2 = _cv2()
    h, w = rgb.shape[:2]
    x, y = int(min(max(x, 0), w - 1)), int(min(max(y, 0), h - 1))
    if connected:
        img = np.ascontiguousarray(rgb[..., ::-1])
        ff = np.zeros((h + 2, w + 2), np.uint8)
        t = (tolerance,) * 3
        cv2.floodFill(img, ff, (x, y), (0, 0, 0), t, t, flags=8 | (255 << 8) | cv2.FLOODFILL_MASK_ONLY |
                      cv2.FLOODFILL_FIXED_RANGE)
        return ff[1:-1, 1:-1] > 0
    ref = rgb[y, x].astype(np.int16)
    return np.abs(rgb.astype(np.int16) - ref).max(axis=2) <= tolerance


def find_text(rgb):
    """Where there's text: a mask covering each line of text found (PP-OCRv3)."""
    cv2 = _cv2()
    h, w = rgb.shape[:2]
    net = cv2.dnn_TextDetectionModel_DB(cv2.dnn.readNet(str(model_path("text"))))
    net.setBinaryThreshold(0.3)
    net.setPolygonThreshold(0.5)
    net.setUnclipRatio(2.0)
    net.setMaxCandidates(400)
    net.setInputMean((123.675, 116.28, 103.53))
    net.setInputScale(1.0 / 255.0 / np.array([0.229, 0.224, 0.225]))
    mask = np.zeros((h, w), np.uint8)
    # whole picture at a working size, plus tiles for small text on big pictures
    tiles = [(0, 0, w, h)]
    if max(w, h) > 1400:
        t = 960
        step = int(t * 0.8)
        for y0 in range(0, max(1, h - t // 5), step):
            for x0 in range(0, max(1, w - t // 5), step):
                tiles.append((x0, y0, min(w, x0 + t), min(h, y0 + t)))
    for x0, y0, x1, y1 in tiles:
        crop = np.ascontiguousarray(rgb[y0:y1, x0:x1, ::-1])
        cw, ch = x1 - x0, y1 - y0
        s = 736 / max(cw, ch)
        iw, ih = max(32, int(round(cw * s / 32)) * 32), max(32, int(round(ch * s / 32)) * 32)
        net.setInputSize((iw, ih))
        try:
            polys, _conf = net.detect(cv2.resize(crop, (iw, ih), interpolation=cv2.INTER_AREA))
        except Exception:
            continue
        for p in polys:
            pts = np.array(p, np.float32)
            pts[:, 0] = pts[:, 0] * cw / iw + x0
            pts[:, 1] = pts[:, 1] * ch / ih + y0
            cv2.fillPoly(mask, [pts.astype(np.int32)], 255)
    return mask > 0


def text_strokes(rgb, area):
    """Within each found line of text, just the letters: the pixels whose colour isn't one of the colours round
    the line. Filling in only the letters keeps more of the picture than filling the whole box. Where the letters
    are most of the box anyway, the whole box is used."""
    cv2 = _cv2()
    n, labels, stats, _c = cv2.connectedComponentsWithStats(area.astype(np.uint8), connectivity=8)
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    out = np.zeros(area.shape, bool)
    for i in range(1, n):
        x, y, w, h, _a = stats[i]
        pad = max(4, int(min(w, h) * 0.25))
        X0, Y0 = max(0, x - pad), max(0, y - pad)
        X1, Y1 = min(area.shape[1], x + w + pad), min(area.shape[0], y + h + pad)
        box = labels[Y0:Y1, X0:X1] == i
        ring = grow(box, pad) & ~grow(box, 1)
        px = lab[Y0:Y1, X0:X1]
        bg = px[ring]
        if len(bg) < 20:
            out[Y0:Y1, X0:X1] |= box
            continue
        k = min(4, len(bg) // 10)
        _cmp, _l, centres = cv2.kmeans(bg, k, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 0.5),
                                       2, cv2.KMEANS_PP_CENTERS)
        spread = float(np.percentile(np.min(np.linalg.norm(bg[:, None, :] - centres[None], axis=-1), axis=-1), 90))
        near = np.linalg.norm(px[:, :, None, :] - centres[None, None], axis=-1) <= max(spread * 1.5, 18)  # h,w,k
        # a colour is background when it's commoner round the line than inside it (big neighbouring letters
        # can put the letters' own colour in the ring too)
        ring_share = near[ring].mean(axis=0)
        box_share = near[box].mean(axis=0)
        is_bg = ring_share > box_share * 0.8
        if not is_bg.any():
            is_bg = ring_share >= ring_share.max()
        letters = ~near[..., is_bg].any(axis=-1) & box
        letters = cv2.morphologyEx(letters.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) > 0
        if letters.sum() > 0.7 * box.sum() or letters.sum() < 0.02 * box.sum():
            letters = box
        out[Y0:Y1, X0:X1] |= grow(letters, 2) & grow(box, 2)
    return out


# ----- see-through watermarks on many pictures -----
class Watermark:
    """What the watermark adds (a = opacity x colour, 0..1) and what's left of the picture under it (b = 1 -
    opacity), on a patch the size of the box it was found in, plus where it sits in each picture."""

    def __init__(self, a, b, size, places):
        self.a, self.b = a, b
        self.size = size                  # (w, h) of the patch in the reference picture
        self.places = places              # path -> (x, y, scale, score)

    def solid(self, limit=0.12):
        """Where it's too solid to see through: those pixels are filled in instead."""
        return self.b < limit

    def strength(self):
        return 1 - self.b


def _edges(grey):
    cv2 = _cv2()
    g = grey.astype(np.float32)
    return np.hypot(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3))


def locate(rgb, template_edges, ref_size, ref_box):
    """Where the watermark is in a picture: (x, y, scale, score). It's looked for at the same size, and at the
    size it would be if it scaled with the picture."""
    cv2 = _cv2()
    h, w = rgb.shape[:2]
    rw, rh = ref_size
    edges = _edges(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY))
    best = None
    for s in sorted({1.0, round(w / rw, 4), round(h / rh, 4)}):
        th, tw = template_edges.shape
        tw2, th2 = max(8, int(round(tw * s))), max(8, int(round(th * s)))
        if tw2 >= w or th2 >= h:
            continue
        t = cv2.resize(template_edges, (tw2, th2), interpolation=cv2.INTER_AREA) if s != 1 else template_edges
        res = cv2.matchTemplate(edges, t, cv2.TM_CCOEFF_NORMED)
        _mn, score, _l, (x, y) = cv2.minMaxLoc(res)
        if best is None or score > best[3]:
            best = (int(x), int(y), s, float(score))
    return best


def guess_place(places, sizes, pic_size, size):
    """Where the watermark most likely is in a picture of pic_size, from where it was found in the others:
    measured from whichever corner (or as a share of the picture) it keeps most steadily."""
    W, H = pic_size
    rows = []
    for p, (x, y, s, _score) in places.items():
        w, h = sizes[p]
        tw, th = size[0] * s, size[1] * s
        rows.append((x, y, w - x - tw, h - y - th, x / w, y / h, s, w, h))
    r = np.array(rows, np.float64)
    s = float(np.median(r[:, 6] * (W / r[:, 7])) if np.std(r[:, 6]) > 0.01 else np.median(r[:, 6]))
    tw, th = size[0] * s, size[1] * s
    # horizontal: from the left, from the right, or a share of the width; the same for vertical
    xs = [(np.std(r[:, 0]), np.median(r[:, 0])), (np.std(r[:, 2]), W - tw - np.median(r[:, 2])),
          (np.std(r[:, 4] * W), np.median(r[:, 4]) * W)]
    ys = [(np.std(r[:, 1]), np.median(r[:, 1])), (np.std(r[:, 3]), H - th - np.median(r[:, 3])),
          (np.std(r[:, 5] * H), np.median(r[:, 5]) * H)]
    x = min(xs)[1]
    y = min(ys)[1]
    return (int(round(min(max(x, 0), W - tw))), int(round(min(max(y, 0), H - th))), s, 0.0)


def _patch(rgb, place, size):
    cv2 = _cv2()
    x, y, s, _score = place
    tw, th = int(round(size[0] * s)), int(round(size[1] * s))
    p = rgb[y:y + th, x:x + tw]
    if p.shape[0] < 2 or p.shape[1] < 2:
        return np.zeros((size[1], size[0], 3), np.uint8)
    if p.shape[:2] != (size[1], size[0]):
        p = cv2.resize(p, size, interpolation=cv2.INTER_AREA)
    return p


def estimate(paths_, load, ref_index, box, log=None, progress=None):
    """Work out the watermark from many pictures. paths_: the pictures; load(path) gives one as a uint8 RGB
    array (they're read one at a time, so a big folder doesn't fill the memory); box: where the watermark is in
    the reference picture (x0, y0, x1, y1), roughly. Returns a Watermark; its places say where it is in every
    picture (found, or where it most likely is)."""
    import jobs
    cv2 = _cv2()
    ref_path = paths_[ref_index]
    ref = load(ref_path)
    x0, y0, x1, y1 = [int(v) for v in box]
    size = (x1 - x0, y1 - y0)
    ref_size = (ref.shape[1], ref.shape[0])
    template = _edges(cv2.cvtColor(ref[y0:y1, x0:x1], cv2.COLOR_RGB2GRAY))
    del ref
    sizes, places, patches = {}, {}, {}
    for rounds in range(2):
        places, patches = {}, {}
        for n, path in enumerate(paths_):
            jobs.check_stop()
            if progress:
                progress(n + rounds * len(paths_), 2 * len(paths_), "Finding the watermark in each picture")
            try:
                rgb = load(path)
            except Exception as exc:
                if log:
                    log(f"Couldn't read {path}: {exc}")
                continue
            sizes[path] = (rgb.shape[1], rgb.shape[0])
            loc = (x0, y0, 1.0, 1.0) if path == ref_path else locate(rgb, template, ref_size, box)
            if loc and loc[3] > 0.25:
                places[path] = loc
                patches[path] = _patch(rgb, loc, size)
        # the watermark is what all the pictures' edges have in common there
        if len(patches) >= 3:
            template = np.median(np.stack([_edges(cv2.cvtColor(p, cv2.COLOR_RGB2GRAY)) for p in patches.values()]),
                                 axis=0).astype(np.float32)
    if len(patches) < 3:
        raise RuntimeError("The watermark was found in fewer than 3 pictures, which isn't enough to work it out. "
                           "Check the box is round the watermark, and add more pictures that have it.")
    found = dict(places)
    for path in paths_:
        if path not in places and path in sizes:
            places[path] = guess_place(found, sizes, sizes[path], size)
    if log:
        log(f"Found the watermark in {len(found)} of {len(paths_)} pictures.")
    if progress:
        progress(0, 1, "Working out the watermark's colour and opacity")
    a, b = _solve(np.stack(list(patches.values())).astype(np.float32) / 255)
    wm = Watermark(a, b, size, places)
    wm.found = set(found)
    return wm


def _solve(P):
    """a and b from the aligned patches P (k, h, w, 3, 0..1): P = a + b x underneath at every pixel."""
    cv2 = _cv2()
    med = np.median(np.stack([_edges(cv2.cvtColor((q * 255).astype(np.uint8), cv2.COLOR_RGB2GRAY)) for q in P]),
                    axis=0)
    thr = max(float(np.percentile(med, 75)) * 1.5, 8.0)
    strokes = med > thr
    where = cv2.morphologyEx(strokes.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)) > 0
    where = grow(where, 3)
    # what each picture probably looks like under the watermark, from the pixels round it
    J = np.empty_like(P)
    hole = where.astype(np.uint8) * 255
    for i in range(len(P)):
        J[i] = cv2.inpaint((P[i] * 255).astype(np.uint8), hole, 5, cv2.INPAINT_TELEA).astype(np.float32) / 255
    a = np.zeros(P.shape[1:], np.float32)
    b = np.ones(P.shape[1:3], np.float32)
    ys, xs = np.nonzero(where)
    if len(ys) == 0:
        return a, b
    p = P[:, ys, xs, :]                   # k, n, 3
    j = J[:, ys, xs, :]
    w = np.ones(p.shape[:2], np.float32)  # k, n
    for _ in range(4):
        # b shared by the colour channels, a per channel; pictures that disagree count less
        wm = w[..., None]
        sw = np.maximum(wm.sum(0), 1e-6)
        mj, mp = (wm * j).sum(0) / sw, (wm * p).sum(0) / sw
        cov = (wm * (j - mj) * (p - mp)).sum(0).sum(-1)
        var = (wm * (j - mj) ** 2).sum(0).sum(-1)
        bb = np.clip(cov / np.maximum(var, 1e-6), 0.0, 1.0)
        aa = np.clip(mp - bb[:, None] * mj, 0, 1)
        r = np.abs(p - aa[None] - bb[None, :, None] * j).max(-1)
        c = np.maximum(np.median(r, axis=0) * 4.7, 0.02)
        w = np.where(r < c, (1 - (r / c) ** 2) ** 2, 0).astype(np.float32)
    b[ys, xs] = bb
    a[ys, xs] = aa
    b = cv2.bilateralFilter(b, 5, 0.08, 2)
    return a, b


def remove_watermark(rgb, wm, place, fill_solid=True):
    """One picture with the watermark taken off (uint8 RGB)."""
    cv2 = _cv2()
    out = rgb.astype(np.float32) / 255
    x, y, s, _score = place
    tw, th = int(round(wm.size[0] * s)), int(round(wm.size[1] * s))
    a, b = wm.a, wm.b
    if s != 1:
        a = cv2.resize(a, (tw, th), interpolation=cv2.INTER_LINEAR)
        b = cv2.resize(b, (tw, th), interpolation=cv2.INTER_LINEAR)
    H, W = rgb.shape[:2]
    tw, th = min(tw, W - x), min(th, H - y)
    a, b = a[:th, :tw], b[:th, :tw]
    patch = out[y:y + th, x:x + tw]
    safe = np.maximum(b, 0.12)[..., None]
    out[y:y + th, x:x + tw] = np.clip((patch - a) / safe, 0, 1)
    result = (out * 255 + 0.5).astype(np.uint8)
    if fill_solid:
        solid = np.zeros((H, W), bool)
        solid[y:y + th, x:x + tw] = b < 0.15
        if solid.any() and not missing_lama():
            result = fill(result, solid, grow_px=1)
    return result


def missing_lama():
    return not model_path("lama").exists()
