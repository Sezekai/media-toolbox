"""Match one picture's colours to another's (the target).

How it works:
1. Line the pictures up. They're usually the same picture or scene, but one may be cropped, resized, shifted,
   re-framed or partly re-drawn, so distinctive points are found in both (SIFT) and matched, and the
   transform between them is found with RANSAC (more than one when parts have been moved around). A fine
   per-pixel alignment (optical flow) then takes care of small local shifts. All of this works on shapes, not
   colours, so colour differences don't upset it.
2. Leave out what really differs: wherever the two pictures' structure doesn't agree (a logo or text on one,
   a part painted over, the edge of the overlap), the area isn't used. Strong edges are left out too, as a
   pixel's worth of misalignment there would mix two colours.
3. Learn the colour change from the rest, in two layers:
   - one smooth 3D colour table for the whole picture (white balance, temperature, tints and casts,
     brightness, contrast, curves, saturation, filters, faded or crushed blacks). It's fitted robustly, so
     spots that disagree count less and less, and it's kept smooth, so colours that weren't seen follow the
     overall change instead of jumping somewhere odd;
   - a local layer: the picture is split into overlapping regions and each gets a small, smooth correction on
     top, for pictures where some parts changed colour differently from others (a lighter glow behind
     someone, a re-coloured background). Corrections blend between regions and fade out where nothing could
     be compared.
4. When the pictures don't share anything, the overall colours are matched instead: lightness by its
   distribution, colour by its average and spread (a linear Monge-Kantorovich transfer in Lab), so the result
   isn't washed out.
Transparency, size and the file's own details (EXIF, colour profile) are kept. A strength below 100% blends with
the original.

How close it got is the average colour difference (ΔE, in Lab) between the compared spots of the picture and
the target, before and after: under about 2 is hard to see, under 5 is close."""
from pathlib import Path

import numpy as np

WORK_SIDE = 1200      # the pictures are lined up and compared at this size
GRID = 13             # the whole-picture colour table: GRID x GRID x GRID points
LOCAL_TILES = 16      # regions along the picture's long side for the local layer
MAX_PAIRS = 90000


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
    """A uint8 RGB array of the picture, no bigger than side."""
    from PIL import Image
    im = img.copy()
    im.thumbnail((side, side), Image.LANCZOS)
    return np.ascontiguousarray(np.asarray(im, dtype=np.uint8))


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



def _cv2():
    import cv2
    return cv2


# ----- 1. lining up -----
def register(a8, b8):
    """Transforms (3x3, a's pixels -> b's pixels) that line the pictures up, best first, with their number of
    agreeing points."""
    cv2 = _cv2()
    sift = cv2.SIFT_create(5000)
    ka, da = sift.detectAndCompute(cv2.cvtColor(a8, cv2.COLOR_RGB2GRAY), None)
    kb, db = sift.detectAndCompute(cv2.cvtColor(b8, cv2.COLOR_RGB2GRAY), None)
    if da is None or db is None or len(ka) < 8 or len(kb) < 8:
        return []
    found = cv2.BFMatcher().knnMatch(da, db, k=2)
    good = [p[0] for p in found if len(p) == 2 and p[0].distance < 0.78 * p[1].distance]
    if len(good) < 12:
        return []
    pa = np.float32([ka[g.queryIdx].pt for g in good])
    pb = np.float32([kb[g.trainIdx].pt for g in good])
    out, rest = [], np.ones(len(good), bool)
    while rest.sum() >= 12 and len(out) < 6:
        H, inl = cv2.findHomography(pa[rest], pb[rest], cv2.RANSAC, 3.0)
        if H is None:
            break
        inl = inl.ravel().astype(bool)
        need = max(15, 0.15 * out[0][1]) if out else 15
        if inl.sum() < need or not _sane(H, a8.shape, b8.shape):
            break
        idx = np.where(rest)[0]
        rest[idx[inl]] = False
        out.append((H, int(inl.sum())))
    return out


def _sane(H, sa, sb):
    """Rejects transforms that fold the picture over or squash it to nothing."""
    cv2 = _cv2()
    h, w = sa[:2]
    c = cv2.perspectiveTransform(np.float32([[[0, 0], [w, 0], [w, h], [0, h]]]), H)[0]
    area = 0.5 * abs(np.dot(c[:, 0], np.roll(c[:, 1], 1)) - np.dot(c[:, 1], np.roll(c[:, 0], 1)))
    ratio = area / float(w * h)
    return 0.01 < ratio < 100 and cv2.isContourConvex(c.reshape(-1, 1, 2))


def _local_stats(img, k):
    cv2 = _cv2()
    m = cv2.blur(img, (k, k))
    v = cv2.blur(img * img, (k, k)) - m * m
    return m, np.sqrt(np.maximum(v, 0))


def _plain_areas_to_keep(plain, confirmed, differ, k):
    """Areas plain in both pictures can't be compared by their shapes, so they're judged by their surroundings:
    a plain area kept is one whose border matches in both pictures (the same flat sky or wall, even if its colour
    changed), not one outlined by shapes only one picture has (a logo, a caption, a painted-over patch)."""
    cv2 = _cv2()
    n, labels = cv2.connectedComponents(plain.astype(np.uint8), connectivity=8)
    if n <= 1:
        return np.zeros_like(plain)
    ring = cv2.dilate(plain.astype(np.uint8), np.ones((k, k), np.uint8)) > 0
    ring &= ~plain
    near = cv2.dilate(labels.astype(np.float32), np.ones((k, k), np.uint8)).astype(np.int64)
    lab = near[ring]
    good = np.bincount(lab, confirmed[ring].astype(float), n)
    bad = np.bincount(lab, differ[ring].astype(float), n)
    keep = good >= bad * 1.5
    keep[0] = False
    return keep[labels]


def correspondences(a8, b8, models):
    """The same spots in both pictures: (a's colours, b's colours, a's positions 0..1, share of b covered)."""
    cv2 = _cv2()
    hb, wb = b8.shape[:2]
    ha, wa = a8.shape[:2]
    gb = cv2.cvtColor(b8, cv2.COLOR_RGB2GRAY)
    gbf = gb.astype(np.float32)
    edge = np.hypot(cv2.Sobel(gbf, cv2.CV_32F, 1, 0), cv2.Sobel(gbf, cv2.CV_32F, 0, 1))
    bb = cv2.GaussianBlur(b8, (0, 0), 1.2).astype(np.float32) / 255
    mx, my = np.meshgrid(np.arange(wb, dtype=np.float32), np.arange(hb, dtype=np.float32))
    k = max(9, (max(hb, wb) // 60) | 1)
    claimed = np.zeros((hb, wb), bool)
    xs, ys, us, vs = [], [], [], []
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    for H, _n in models:
        aw = cv2.warpPerspective(a8, H, (wb, hb), flags=cv2.INTER_AREA)
        valid = cv2.warpPerspective(np.full((ha, wa), 255, np.uint8), H, (wb, hb), flags=cv2.INTER_NEAREST)
        ga = cv2.cvtColor(aw, cv2.COLOR_RGB2GRAY)
        flow = dis.calc(gb, ga, None)
        fx, fy = mx + flow[..., 0], my + flow[..., 1]
        aw = cv2.remap(aw, fx, fy, cv2.INTER_LINEAR)
        valid = cv2.remap(valid, fx, fy, cv2.INTER_NEAREST) > 0
        valid = cv2.erode(valid.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
        # where do the two pictures have the same structure?
        gaf = cv2.cvtColor(aw, cv2.COLOR_RGB2GRAY).astype(np.float32)
        ma, sa = _local_stats(gaf, k)
        mb, sb = _local_stats(gbf, k)
        ncc = (cv2.blur(gaf * gbf, (k, k)) - ma * mb) / (sa * sb + 1e-3)
        flat_a, flat_b = sa < 6, sb < 6
        both_flat = flat_a & flat_b & valid
        confirmed = (ncc > 0.6) & ~flat_a & ~flat_b & valid
        differ = valid & ~both_flat & ~confirmed
        same = confirmed | _plain_areas_to_keep(both_flat, confirmed, differ, k)
        same = cv2.erode(same.astype(np.uint8), np.ones((k, k), np.uint8)) > 0
        use = valid & same & ~claimed
        if use.sum() < 400:
            continue
        flat = edge < np.percentile(edge[use], 70)
        keep = use & flat
        claimed |= valid & same
        ab = cv2.GaussianBlur(aw, (0, 0), 1.2).astype(np.float32) / 255
        py, px = np.nonzero(keep)
        # where each kept spot is in picture a
        q = np.stack([fx[py, px], fy[py, px]], 1)[None]
        src = cv2.perspectiveTransform(q.astype(np.float64), np.linalg.inv(H))[0]
        xs.append(ab[py, px])
        ys.append(bb[py, px])
        us.append(np.clip(src[:, 0] / wa, 0, 1))
        vs.append(np.clip(src[:, 1] / ha, 0, 1))
    if not xs:
        return None
    X, Y, U, V = (np.concatenate(v) for v in (xs, ys, us, vs))
    if len(X) > MAX_PAIRS:
        sel = np.random.default_rng(0).choice(len(X), MAX_PAIRS, replace=False)
        X, Y, U, V = X[sel], Y[sel], U[sel], V[sel]
    return X.astype(np.float64), Y.astype(np.float64), U, V, float(claimed.mean())


# ----- 2. the whole-picture colour table -----
def _corners(x, n):
    """Trilinear corners and weights of colours x (k,3 in 0..1) on an n^3 grid."""
    g = np.clip(x, 0, 1) * (n - 1)
    i0 = np.minimum(g.astype(np.int32), n - 2)
    f = g - i0
    idx, w = [], []
    for dr in (0, 1):
        for dg in (0, 1):
            for db in (0, 1):
                idx.append(((i0[:, 0] + dr) * n + i0[:, 1] + dg) * n + i0[:, 2] + db)
                w.append((f[:, 0] if dr else 1 - f[:, 0]) * (f[:, 1] if dg else 1 - f[:, 1]) *
                         (f[:, 2] if db else 1 - f[:, 2]))
    return np.stack(idx, 1), np.stack(w, 1)


_SMOOTH = {}


def _smoothness(n):
    """Sum of squared second differences along each axis of an n^3 grid, as a matrix."""
    if n not in _SMOOTH:
        K = n ** 3
        L = np.zeros((K, K))
        ids = np.arange(K).reshape(n, n, n)
        for ax in range(3):
            a = np.moveaxis(ids, ax, 0)
            trip = (a[:-2].ravel(), a[1:-1].ravel(), a[2:].ravel())
            for p, cp in zip(trip, (1, -2, 1)):
                for q, cq in zip(trip, (1, -2, 1)):
                    np.add.at(L, (p, q), cp * cq)
        _SMOOTH[n] = L
    return _SMOOTH[n]


def _grid_points(n):
    return np.stack(np.meshgrid(*[np.linspace(0, 1, n)] * 3, indexing="ij"), -1).reshape(-1, 3)


def _tukey(r, w0):
    c = max(float(np.median(r)) * 4.7, 0.02)
    return w0 * np.where(r < c, (1 - (r / c) ** 2) ** 2, 0)


def fit_table(X, Y, n=GRID, smooth=0.3, prior=0.02, iters=4):
    """A smooth n^3 colour table taking X to Y, fitted robustly. Colours with no examples follow an overall
    (affine) change rather than wandering off."""
    K = n ** 3
    idx, wt = _corners(X, n)
    pts = np.c_[_grid_points(n), np.ones(K)]
    X1 = np.c_[X, np.ones(len(X))]
    pair = (idx[:, :, None] * K + idx[:, None, :]).ravel()
    w = np.ones(len(X))
    L = _smoothness(n)
    for _ in range(iters + 1):
        sw = np.sqrt(w)[:, None]
        aff = np.linalg.lstsq(X1 * sw, Y * sw, rcond=None)[0]
        M = np.bincount(pair, (wt[:, :, None] * wt[:, None, :] * w[:, None, None]).ravel(), K * K).reshape(K, K)
        rhs = np.zeros((K, 3))
        for c in range(8):
            ww = wt[:, c] * w
            for ch in range(3):
                rhs[:, ch] += np.bincount(idx[:, c], ww * Y[:, ch], K)
        scale = max(w.sum(), 1.0) / K
        T = np.linalg.solve(M + smooth * scale * L + prior * scale * np.eye(K), rhs + prior * scale * (pts @ aff))
        r = np.linalg.norm((T[idx] * wt[:, :, None]).sum(1) - Y, axis=1)
        w = _tukey(r, np.ones(len(X)))
    return T.reshape(n, n, n, 3)


def table_lookup(T, x):
    n = T.shape[0]
    idx, wt = _corners(x, n)
    flat = T.reshape(-1, 3).astype(x.dtype if x.dtype == np.float32 else np.float64)
    out = flat[idx[:, 0]] * wt[:, 0:1]
    for c in range(1, 8):
        out += flat[idx[:, c]] * wt[:, c:c + 1]
    return out


# ----- 3. the local layer -----
def _feats(x):
    r, g, b = x[:, 0], x[:, 1], x[:, 2]
    return np.stack([np.ones_like(r), r, g, b, r * r, g * g, b * b, r * g, r * b, g * b], 1)


def _tiles(aspect):
    """(columns, rows) of local regions for a picture this wide for its height."""
    if aspect >= 1:
        return LOCAL_TILES, max(3, round(LOCAL_TILES / aspect))
    return max(3, round(LOCAL_TILES * aspect)), LOCAL_TILES


def _hat(t, n):
    """Index of the region centre left of/above t (0..1) and the weight of the next one."""
    f = np.clip(t * n - 0.5, 0, n - 1)
    i0 = np.minimum(f.astype(np.int64), max(n - 2, 0))
    return i0, f - i0


def fit_local(X, Y, U, V, T, aspect, ridge=0.0015):
    tx, ty = _tiles(aspect)
    res_all = Y - table_lookup(T, X)
    F = _feats(X)
    iu, fu = _hat(U, tx)
    iv, fv = _hat(V, ty)
    coef = np.zeros((ty, tx, 10, 3))
    R = np.diag([1, 4, 4, 4, 8, 8, 8, 8, 8, 8]).astype(float)
    for j in range(ty):
        wv = np.where(iv == j, 1 - fv, 0) + np.where(iv + 1 == j, fv, 0)
        for i in range(tx):
            w0 = (np.where(iu == i, 1 - fu, 0) + np.where(iu + 1 == i, fu, 0)) * wv
            m = w0 > 0.02
            if m.sum() < 300:
                continue
            f, res, w = F[m], res_all[m], w0[m]
            for _ in range(4):
                A = (f * w[:, None]).T @ f + R * w.sum() * ridge
                C = np.linalg.solve(A, (f * w[:, None]).T @ res)
                w = _tukey(np.linalg.norm(f @ C - res, axis=1), w0[m])
            coef[j, i] = C
    # how much was compared around each place (the layer fades out where nothing was)
    sh, sw = 48, 48
    dens = np.zeros((sh, sw))
    np.add.at(dens, (np.minimum((V * sh).astype(int), sh - 1), np.minimum((U * sw).astype(int), sw - 1)), 1)
    cv2 = _cv2()
    dens = cv2.GaussianBlur(dens.astype(np.float32), (0, 0), 2.5)
    support = np.clip(dens / max(float(dens.max()) * 0.15, 1e-6), 0, 1)
    return {"coef": coef, "support": support}


def local_lookup(layer, x, u, v):
    coef, support = layer["coef"].astype(np.float32), layer["support"]
    ty, tx = coef.shape[:2]
    iu, fu = _hat(u, tx)
    iv, fv = _hat(v, ty)
    iu1, iv1 = np.minimum(iu + 1, tx - 1), np.minimum(iv + 1, ty - 1)
    sh, sw = support.shape
    s = _bilinear(support, v * sh - 0.5, u * sw - 0.5).astype(np.float32)
    fu, fv = fu.astype(np.float32), fv.astype(np.float32)
    f = _feats(x.astype(np.float32))
    out = np.zeros((len(x), 3), np.float32)
    for jj, ii, ww in ((iv, iu, (1 - fu) * (1 - fv)), (iv, iu1, fu * (1 - fv)), (iv1, iu, (1 - fu) * fv),
                       (iv1, iu1, fu * fv)):
        out += np.einsum("nf,nfc->nc", f, coef[jj, ii]) * (ww * s)[:, None]
    return out


def _bilinear(img, y, x):
    h, w = img.shape
    y = np.clip(y, 0, h - 1)
    x = np.clip(x, 0, w - 1)
    y0 = np.minimum(y.astype(np.int64), h - 2)
    x0 = np.minimum(x.astype(np.int64), w - 2)
    fy, fx = y - y0, x - x0
    return (img[y0, x0] * (1 - fy) * (1 - fx) + img[y0, x0 + 1] * (1 - fy) * fx + img[y0 + 1, x0] * fy * (1 - fx) +
            img[y0 + 1, x0 + 1] * fy * fx)


# ----- 4. overall colours (pictures that don't share anything) -----
def fit_overall(a8, b8, n=GRID + 4):
    """A colour table matching a's overall colours to b's: lightness by distribution, colour by average and
    spread."""
    A = to_lab(a8.reshape(-1, 3)[::3].astype(np.float64) / 255)
    B = to_lab(b8.reshape(-1, 3)[::3].astype(np.float64) / 255)
    qs = np.linspace(0, 100, 101)
    la, lb = np.percentile(A[:, 0], qs), np.percentile(B[:, 0], qs)
    la = np.maximum.accumulate(la + np.arange(101) * 1e-6)
    ca, cb = A[:, 1:] - A[:, 1:].mean(0), B[:, 1:] - B[:, 1:].mean(0)
    Sa, Sb = np.cov(ca.T) + np.eye(2) * 1e-3, np.cov(cb.T) + np.eye(2) * 1e-3

    def sqrtm(S):
        w, v = np.linalg.eigh(S)
        return (v * np.sqrt(np.maximum(w, 1e-9))) @ v.T
    ra = sqrtm(Sa)
    ira = np.linalg.inv(ra)
    Mt = ira @ sqrtm(ra @ Sb @ ra) @ ira          # the Monge-Kantorovich linear map
    pts = _grid_points(n)
    lab = to_lab(pts)
    out = np.empty_like(lab)
    out[:, 0] = np.interp(lab[:, 0], la, lb)
    out[:, 1:] = (lab[:, 1:] - A[:, 1:].mean(0)) @ Mt.T + B[:, 1:].mean(0)
    return np.clip(from_lab(out), 0, 1).reshape(n, n, n, 3)


def _overall_report(a8, b8, T):
    def stats(x):
        lab = to_lab(x.reshape(-1, 3)[::7].astype(np.float64) / 255)
        return np.r_[lab.mean(0), lab.std(0)]
    after = np.clip(table_lookup(T, a8.reshape(-1, 3)[::7].astype(np.float64) / 255), 0, 1)
    sb = stats(b8)
    sa = stats(a8)
    lab_after = to_lab(after)
    s_after = np.r_[lab_after.mean(0), lab_after.std(0)]
    return float(np.linalg.norm(sa - sb)), float(np.linalg.norm(s_after - sb))


# ----- the whole match -----
def delta_e(a, b):
    return float(np.mean(np.linalg.norm(to_lab(a) - to_lab(b), axis=-1)))


def learn(src_img, tgt_img, method="auto", log=None):
    """How to turn src's colours into tgt's: (model, report). method: "auto" (same parts, with local
    differences), "global" (same parts, one change for the whole picture) or "overall" (overall colours)."""
    a8, b8 = _small(src_img, WORK_SIDE), _small(tgt_img, WORK_SIDE)
    aspect = a8.shape[1] / a8.shape[0]
    pairs = None
    if method != "overall":
        models = register(a8, b8)
        if models:
            pairs = correspondences(a8, b8, models)
        if pairs is not None and len(pairs[0]) < 2000:
            pairs = None
    if pairs is None:
        T = fit_overall(a8, b8)
        before, after = _overall_report(a8, b8, T)
        return ({"table": T, "local": None},
                {"method": "overall", "overlap": 0.0, "before": before, "after": after, "parts": 0})
    X, Y, U, V, cover = pairs
    T = fit_table(X, Y)
    layer = fit_local(X, Y, U, V, T, aspect) if method == "auto" else None
    out = table_lookup(T, X)
    if layer is not None:
        out = out + local_lookup(layer, X, U, V)
    return ({"table": T, "local": layer},
            {"method": "parts", "local": layer is not None, "overlap": cover, "parts": len(models),
             "before": delta_e(X, Y), "after": delta_e(np.clip(out, 0, 1), Y)})


def apply(model, arr_u8, strength=1.0, rows=256, progress=None):
    """The matched picture (uint8 RGB array of any size)."""
    h, w = arr_u8.shape[:2]
    out = np.empty_like(arr_u8)
    T, layer = model["table"], model.get("local")
    for y0 in range(0, h, rows):
        blk = arr_u8[y0:y0 + rows].reshape(-1, 3).astype(np.float32) / 255
        res = table_lookup(T, blk)
        if layer is not None:
            yy, xx = np.mgrid[y0:y0 + len(arr_u8[y0:y0 + rows]), 0:w]
            res = res + local_lookup(layer, blk, (xx.ravel() + 0.5) / w, (yy.ravel() + 0.5) / h)
        if strength < 1:
            res = blk + (res - blk) * strength
        out[y0:y0 + rows] = (np.clip(res, 0, 1) * 255 + 0.5).astype(np.uint8).reshape(-1, w, 3)
        if progress:
            progress(min(h, y0 + rows), h)
    return out


def match(src_path, tgt_path, method="auto", strength=1.0, preview_side=None):
    """(matched PIL image, alpha, saved info, report). preview_side makes a smaller picture, quickly."""
    from PIL import Image
    src, alpha, keep = open_picture(src_path)
    tgt, _a, _k = open_picture(tgt_path)
    model, report = learn(src, tgt, method)
    if preview_side:
        src = src.copy()
        src.thumbnail((preview_side, preview_side), Image.LANCZOS)
        if alpha is not None:
            alpha = alpha.resize(src.size, Image.LANCZOS)
    out = Image.fromarray(apply(model, np.asarray(src), strength))
    return out, alpha, keep, report


def describe(report):
    if report["method"] == "parts":
        how = (f"lined up and matched the parts the pictures share ({report['overlap'] * 100:.0f}% of the target)"
               + (", including colours that changed differently in different places" if report.get("local") else ""))
        return f"Colour difference where the pictures match: {report['before']:.1f} → {report['after']:.1f} " \
               f"(ΔE; under 2 is hard to see) · {how}"
    return (f"Overall colour difference {report['before']:.1f} → {report['after']:.1f} · the pictures don't share "
            "anything that lines up, so the overall colours were matched")


def short(report):
    """One line for a status bar: how far off it was, how close it is now, and how it was matched."""
    how = (f"matched shared parts ({report['overlap'] * 100:.0f}%)" if report["method"] == "parts"
           else "matched overall colours")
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
