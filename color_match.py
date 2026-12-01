"""Match one picture's colours to another's (the target).

How it works:
1. Line the pictures up. They're usually the same scene but can differ in size, crop and position, so the
   picture is searched for inside the target (and the target inside the picture) on small grey copies, then
   refined. Grey copies are compared by correlation, which doesn't care about brightness, contrast or colour.
2. Learn the colour change from the same spots in both: a smooth colour transform (each output channel a
   second-order polynomial of red, green and blue, so it covers white balance, temperature, tints and casts,
   brightness, contrast, curves, saturation and colour filters). It's fitted so that spots that really are
   different (something moved, a changed object, text) count less and less: they don't pull the colours off.
   Edges, clipped highlights and deep shadows are left out of the fit.
3. When the pictures don't line up (different framing, only some parts shared), the overall colour
   distributions are matched instead, in Lab (lightness and the two colour axes separately).
The result is baked into a 33×33×33 colour table and applied to the full-size picture; transparency, size and
the file's own details (EXIF, colour profile) are kept. A strength below 100% blends with the original.

How close it got is measured as the average colour difference (ΔE, in Lab) between the matched spots of the
picture and the target, before and after: under about 2 is hard to see, under 5 is close."""
from pathlib import Path

import numpy as np

LUT_SIZE = 33
FIT_SIDE = 384        # size the colour fit is learnt at
ALIGN_SIDE = 160      # size the line-up search runs at


# ----- reading and writing -----
def open_picture(path):
    """(RGB PIL image, alpha or None, the original PIL info to keep when saving)."""
    from PIL import Image, ImageOps
    im = Image.open(path)
    keep = {"format": im.format, "exif": im.info.get("exif"), "icc_profile": im.info.get("icc_profile"),
            "dpi": im.info.get("dpi")}
    im = ImageOps.exif_transpose(im)
    alpha = None
    if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        alpha = im.getchannel("A")
    rgb = im.convert("RGB")
    return rgb, alpha, keep


def _small(img, side):
    from PIL import Image
    im = img.copy()
    im.thumbnail((side, side), Image.LANCZOS)
    return np.asarray(im, dtype=np.float32) / 255.0


# ----- colour spaces -----
def _lin(c):
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _gam(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


_M = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
_W = np.array([0.95047, 1.0, 1.08883])


def to_lab(rgb):
    xyz = _lin(rgb) @ _M.T / _W
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def from_lab(lab):
    fy = (lab[..., 0] + 16) / 116
    fx = fy + lab[..., 1] / 500
    fz = fy - lab[..., 2] / 200
    f = np.stack([fx, fy, fz], -1)
    xyz = np.where(f > 0.2069, f ** 3, (f - 16 / 116) / 7.787) * _W
    return _gam(xyz @ np.linalg.inv(_M).T)


# ----- 1. lining up -----
def _ncc(a, b):
    a = a - a.mean()
    b = b - b.mean()
    den = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return float((a * b).sum() / den) if den > 1e-9 else 0.0


def _grey(arr):
    return arr @ np.array([0.299, 0.587, 0.114], dtype=np.float32)


def _search(big, small_img, aspect_small, fracs, refine_around=None):
    """Where small_img (grey, any size) best matches a part of big (grey): ((x0, y0, x1, y1) fractions, score)."""
    from PIL import Image
    bh, bw = big.shape
    bimg = Image.fromarray((big * 255).astype(np.uint8))
    tw = 48
    th = max(8, int(round(tw / aspect_small)))
    s = np.asarray(Image.fromarray((small_img * 255).astype(np.uint8)).resize((tw, th), Image.BILINEAR),
                   dtype=np.float32)
    best, where = -2.0, None
    for frac in fracs:
        cw = bw * frac
        ch = cw / aspect_small
        if ch > bh:
            ch = bh * frac
            cw = ch * aspect_small
        if cw < 10 or ch < 10 or cw > bw + 0.5 or ch > bh + 0.5:
            continue
        if refine_around is None:
            nx = max(1, int((bw - cw) / max(1.5, cw / 16)))
            ny = max(1, int((bh - ch) / max(1.5, ch / 16)))
            xs = [(bw - cw) * i / nx for i in range(nx + 1)] if bw - cw > 0.5 else [0.0]
            ys = [(bh - ch) * i / ny for i in range(ny + 1)] if bh - ch > 0.5 else [0.0]
        else:
            cx, cy = refine_around
            step = max(0.5, cw / 60)
            xs = [min(max(0.0, cx - cw / 2 + d * step), bw - cw) for d in range(-4, 5)]
            ys = [min(max(0.0, cy - ch / 2 + d * step), bh - ch) for d in range(-4, 5)]
        for x0 in xs:
            for y0 in ys:
                part = np.asarray(bimg.resize((tw, th), Image.BILINEAR, box=(x0, y0, x0 + cw, y0 + ch)),
                                  dtype=np.float32)
                score = _ncc(part, s)
                if score > best:
                    best, where = score, (x0 / bw, y0 / bh, (x0 + cw) / bw, (y0 + ch) / bh)
    return where, best


def align(src_img, tgt_img):
    """How the picture and the target overlap: {"src": box in the picture, "tgt": box in the target (both as
    fractions), "score": 0–1}. score under ~0.5 means they don't line up."""
    s = _grey(_small(src_img, ALIGN_SIDE))
    t = _grey(_small(tgt_img, ALIGN_SIDE))
    sa = src_img.width / src_img.height
    ta = tgt_img.width / tgt_img.height
    coarse = [1.0, 0.94, 0.88, 0.82, 0.76, 0.7, 0.64, 0.58, 0.52, 0.46, 0.4]
    # the picture inside the target, and the target inside the picture
    w1, s1 = _search(t, s, sa, coarse)
    w2, s2 = _search(s, t, ta, coarse)
    if s1 >= s2 and w1:
        mode, box, score = "src_in_tgt", w1, s1
    elif w2:
        mode, box, score = "tgt_in_src", w2, s2
    else:
        return {"src": (0, 0, 1, 1), "tgt": (0, 0, 1, 1), "score": 0.0}
    # refine on bigger copies, around the coarse answer, with finer sizes
    s2_ = _grey(_small(src_img, ALIGN_SIDE * 2))
    t2_ = _grey(_small(tgt_img, ALIGN_SIDE * 2))
    big, sm, asp = (t2_, s2_, sa) if mode == "src_in_tgt" else (s2_, t2_, ta)
    bh, bw = big.shape
    frac = box[2] - box[0]
    fine = sorted({max(0.05, min(1.0, frac * k)) for k in (0.97, 0.985, 1.0, 1.015, 1.03)})
    center = ((box[0] + box[2]) / 2 * bw, (box[1] + box[3]) / 2 * bh)
    w3, s3 = _search(big, sm, asp, fine, refine_around=center)
    if w3 and s3 >= score:
        box, score = w3, s3
    full = (0.0, 0.0, 1.0, 1.0)
    return ({"src": full, "tgt": box, "score": score} if mode == "src_in_tgt" else
            {"src": box, "tgt": full, "score": score})


# ----- 2. matching spots and fitting -----
def pairs(src_img, tgt_img, al, side=FIT_SIDE):
    """Colours at the same spots of the picture and the target: (src (N,3), tgt (N,3)), 0–1."""
    from PIL import Image, ImageFilter
    sb, tb = al["src"], al["tgt"]
    sw, sh = src_img.size
    tw, th = tgt_img.size
    sbox = (sb[0] * sw, sb[1] * sh, sb[2] * sw, sb[3] * sh)
    tbox = (tb[0] * tw, tb[1] * th, tb[2] * tw, tb[3] * th)
    aspect = (sbox[2] - sbox[0]) / max(1e-6, sbox[3] - sbox[1])
    W = side if aspect >= 1 else max(16, int(side * aspect))
    H = max(16, int(W / aspect)) if aspect >= 1 else side
    # a little blur hides the last pixel or two of misalignment
    a = src_img.resize((W, H), Image.BOX, box=sbox).filter(ImageFilter.GaussianBlur(1.2))
    b = tgt_img.resize((W, H), Image.BOX, box=tbox).filter(ImageFilter.GaussianBlur(1.2))
    A = np.asarray(a, dtype=np.float32) / 255.0
    B = np.asarray(b, dtype=np.float32) / 255.0
    ga, gb = _grey(A), _grey(B)

    def edges(g):
        gx = np.abs(np.diff(g, axis=1, append=g[:, -1:]))
        gy = np.abs(np.diff(g, axis=0, append=g[-1:, :]))
        return gx + gy
    e = np.maximum(edges(ga), edges(gb))
    keep = e < np.quantile(e, 0.75)                           # flat areas: alignment errors barely matter there
    keep &= (A.max(-1) < 0.985) & (B.max(-1) < 0.985)          # clipped highlights carry no colour
    keep &= (A.max(-1) > 0.02) & (B.max(-1) > 0.02)            # nor do black shadows
    if keep.sum() < 200:
        keep = np.ones_like(keep)
    ys, xs = np.nonzero(keep)
    return A[keep], B[keep], (ys, xs, keep.shape)


def _features(x):
    r, g, b = x[:, 0], x[:, 1], x[:, 2]
    return np.stack([r, g, b, r * r, g * g, b * b, r * g, r * b, g * b, np.ones_like(r)], 1)


def _irls(X, Y, w, iters, lam=1e-4):
    coef = None
    for _ in range(iters):
        Xw = X * w[:, None]
        coef = np.linalg.solve(X.T @ Xw + lam * np.eye(X.shape[1]), Xw.T @ Y)
        res = np.linalg.norm(X @ coef - Y, axis=1)
        scale = 1.4826 * np.median(res[w > 0]) + 1e-4
        u = res / (4.685 * scale)
        w = np.where(u < 1, (1 - u * u) ** 2, 0.0)
        if w.sum() < 50:
            w = np.ones(len(X))
    return coef, w, res


def _patches(res, where, bad):
    """Spots in an area that mostly doesn't fit are dropped too, even where they happen to fit: a changed
    object is a patch, not scattered pixels."""
    ys, xs, shape = where
    grid = np.zeros(shape, np.float32)
    have = np.zeros(shape, np.float32)
    grid[ys, xs] = (res > bad).astype(np.float32)
    have[ys, xs] = 1
    r = max(2, min(shape) // 40)
    def blur(a):  # box blur by summed areas
        c = np.pad(a, ((r + 1, r), (r + 1, r)), mode="edge").cumsum(0).cumsum(1)
        h, w = a.shape
        k = 2 * r + 1
        return (c[k:k + h, k:k + w] - c[:h, k:k + w] - c[k:k + h, :w] + c[:h, :w]) / (k * k)
    share = blur(grid) / np.maximum(blur(have), 1e-6)
    return share[ys, xs] < 0.35


def fit_poly(src, tgt, iters=8, where=None):
    """Robust least squares. First a simple colour matrix finds the spots that don't fit (really different
    content); areas made mostly of those are dropped; then the full colour transform is fitted, with spots that
    still don't fit counting less and less."""
    Y = tgt.astype(np.float64)
    X1 = np.concatenate([src.astype(np.float64), np.ones((len(src), 1))], 1)
    _c, w, res = _irls(X1, Y, np.ones(len(X1)), 6)
    area_ok = np.ones(len(X1), bool)
    if where is not None:
        scale = 1.4826 * np.median(res) + 1e-4
        area_ok = _patches(res, where, 3.5 * scale)
        if area_ok.sum() < 200:
            area_ok = np.ones(len(X1), bool)
        w = w * area_ok
    X = _features(src.astype(np.float64))
    lam = 1e-4
    coef = None
    for _ in range(iters):
        Xw = X * w[:, None]
        coef = np.linalg.solve(X.T @ Xw + lam * np.eye(X.shape[1]), Xw.T @ Y)
        res = np.linalg.norm(X @ coef - Y, axis=1)
        scale = 1.4826 * np.median(res[area_ok]) + 1e-4
        u = res / (4.685 * scale)
        w = np.where(u < 1, (1 - u * u) ** 2, 0.0) * area_ok  # Tukey: far-off spots stop counting
        if w.sum() < 50:
            w = area_ok.astype(np.float64)
    return coef, w


def fit_distribution(src, tgt, bins=256):
    """When nothing lines up: match lightness and colour distributions in Lab, channel by channel."""
    ls, lt = to_lab(src.astype(np.float64)), to_lab(tgt.astype(np.float64))
    maps = []
    for c in range(3):
        qs = np.linspace(0, 1, bins)
        maps.append((np.quantile(ls[:, c], qs), np.quantile(lt[:, c], qs)))
    return maps


def _apply_dist(maps, rgb):
    lab = to_lab(rgb)
    out = np.empty_like(lab)
    for c, (xs, ys) in enumerate(maps):
        xs_u, idx = np.unique(xs, return_index=True)
        out[..., c] = np.interp(lab[..., c], xs_u, ys[idx])
    return from_lab(out)


def bake(fn, n=LUT_SIZE):
    """A n×n×n colour table of fn over every RGB colour."""
    g = np.linspace(0, 1, n)
    rr, gg, bb = np.meshgrid(g, g, g, indexing="ij")
    grid = np.stack([rr, gg, bb], -1).reshape(-1, 3)
    return np.clip(fn(grid), 0, 1).reshape(n, n, n, 3).astype(np.float32)


def apply_lut(arr_u8, lut, strength=1.0, chunk=1 << 20):
    """Apply a colour table to an (H, W, 3) uint8 picture with trilinear interpolation, in chunks."""
    n = lut.shape[0]
    flat = arr_u8.reshape(-1, 3)
    out = np.empty_like(flat)
    for a in range(0, len(flat), chunk):
        x = flat[a:a + chunk].astype(np.float32) / 255.0 * (n - 1)
        i0 = np.clip(np.floor(x).astype(np.int32), 0, n - 2)
        f = x - i0
        r0, g0, b0 = i0[:, 0], i0[:, 1], i0[:, 2]
        fr, fg, fb = f[:, 0:1], f[:, 1:2], f[:, 2:3]
        c = (lut[r0, g0, b0] * (1 - fr) * (1 - fg) * (1 - fb) + lut[r0 + 1, g0, b0] * fr * (1 - fg) * (1 - fb) +
             lut[r0, g0 + 1, b0] * (1 - fr) * fg * (1 - fb) + lut[r0, g0, b0 + 1] * (1 - fr) * (1 - fg) * fb +
             lut[r0 + 1, g0 + 1, b0] * fr * fg * (1 - fb) + lut[r0 + 1, g0, b0 + 1] * fr * (1 - fg) * fb +
             lut[r0, g0 + 1, b0 + 1] * (1 - fr) * fg * fb + lut[r0 + 1, g0 + 1, b0 + 1] * fr * fg * fb)
        if strength < 1:
            c = c * strength + (x / (n - 1)) * (1 - strength)
        out[a:a + chunk] = np.clip(c * 255 + 0.5, 0, 255).astype(np.uint8)
    return out.reshape(arr_u8.shape)


def delta_e(a, b):
    return float(np.mean(np.linalg.norm(to_lab(a.astype(np.float64)) - to_lab(b.astype(np.float64)), axis=-1)))


# ----- the whole match -----
def learn(src_img, tgt_img, method="auto"):
    """The colour table that turns src's colours into tgt's, and a report of how it was found."""
    al = align(src_img, tgt_img) if method != "overall" else {"score": 0.0}
    lined_up = method != "overall" and al["score"] >= (0.45 if method == "auto" else -1)
    if lined_up:
        s, t, where = pairs(src_img, tgt_img, al)
        coef, w = fit_poly(s, t, where=where)

        def fn(x):
            return _features(x) @ coef
        lut = bake(fn)
        used = w > 0.05
        report = {"method": "parts", "overlap": round(al["score"], 3), "kept": float(used.mean()),
                  "before": delta_e(s[used], t[used]), "after": delta_e(np.clip(fn(s[used]), 0, 1), t[used]),
                  "align": al}
    else:
        s = _small(src_img, FIT_SIDE).reshape(-1, 3)
        t = _small(tgt_img, FIT_SIDE).reshape(-1, 3)
        maps = fit_distribution(s, t)
        lut = bake(lambda x: _apply_dist(maps, x))
        ls, lt = to_lab(s.astype(np.float64)), to_lab(t.astype(np.float64))
        la = to_lab(np.clip(_apply_dist(maps, s.astype(np.float64)), 0, 1))
        before = float(np.linalg.norm(ls.mean(0) - lt.mean(0)) + np.abs(ls.std(0) - lt.std(0)).mean())
        after = float(np.linalg.norm(la.mean(0) - lt.mean(0)) + np.abs(la.std(0) - lt.std(0)).mean())
        report = {"method": "overall", "overlap": round(float(al.get("score", 0.0)), 3), "kept": 1.0,
                  "before": before, "after": after}
    return lut, report


def match(src_path, tgt_path, method="auto", strength=1.0, preview_side=None):
    """(matched PIL image, alpha, saved info, report). preview_side makes a smaller picture, quickly."""
    from PIL import Image
    src, alpha, keep = open_picture(src_path)
    tgt, _a, _k = open_picture(tgt_path)
    lut, report = learn(src, tgt, method)
    if preview_side:
        src = src.copy()
        src.thumbnail((preview_side, preview_side), Image.LANCZOS)
        if alpha is not None:
            alpha = alpha.resize(src.size, Image.LANCZOS)
    out = Image.fromarray(apply_lut(np.asarray(src), lut, strength))
    return out, alpha, keep, report


def describe(report):
    how = ("matched the same parts of the two pictures" + (f" ({report['overlap'] * 100:.0f}% alike in shape)")
           if report["method"] == "parts" else "matched the overall colours (the pictures didn't line up)")
    return f"Colour difference to the target {report['before']:.1f} → {report['after']:.1f} (ΔE; under 2 is " \
           f"hard to see) · {how}"


def short(report):
    """One line for a status bar: how far off it was, how close it is now, and how it was matched."""
    how = "matched shared parts" if report["method"] == "parts" else "matched overall colours"
    return f"Difference {report['before']:.1f} → {report['after']:.1f} · {how}"


def save(img, alpha, keep, dest):
    """Save the matched picture in its original format, with its EXIF and colour profile."""
    dest = Path(dest)
    fmt = (keep.get("format") or dest.suffix.lstrip(".")).upper()
    if fmt == "JPG":
        fmt = "JPEG"
    out = img
    if alpha is not None and fmt in ("PNG", "WEBP", "TIFF", "GIF"):
        out = img.copy()
        out.putalpha(alpha)
    kw = {}
    if keep.get("icc_profile"):
        kw["icc_profile"] = keep["icc_profile"]
    if keep.get("exif") and fmt in ("JPEG", "WEBP", "PNG", "TIFF"):
        kw["exif"] = _no_rotation(keep["exif"])
    if keep.get("dpi"):
        kw["dpi"] = keep["dpi"]
    if fmt == "JPEG":
        kw.update(quality=95, subsampling=0, optimize=True)
    elif fmt == "WEBP":
        kw.update(quality=95, method=5)
    elif fmt == "PNG":
        kw.update(optimize=True)
    elif fmt == "GIF":
        out = out.convert("P", palette=1, colors=256)
    tmp = dest.with_name(f".{dest.stem}.saving{dest.suffix}")
    out.save(tmp, format=fmt if fmt != "JPG" else "JPEG", **kw)
    tmp.replace(dest)
    return dest


def _no_rotation(exif_bytes):
    """The picture is saved already turned upright, so its EXIF orientation is reset to 'normal'."""
    try:
        from PIL import Image
        ex = Image.Exif()
        ex.load(exif_bytes)
        if ex.get(0x0112, 1) != 1:
            ex[0x0112] = 1
        return ex.tobytes()
    except Exception:
        return exif_bytes
