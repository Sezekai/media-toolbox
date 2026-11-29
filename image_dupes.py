"""Duplicate images: exact copies, resized or re-saved copies, crops and similar pictures.

Each picture gets (and keeps, in a cache, until the file changes):
- its size and a whole-file checksum when another file has the same size: exact copies;
- two 64-bit fingerprints of the whole picture, a difference hash (9×8 grey, is each pixel brighter than the next)
  and a DCT hash (32×32 grey, low frequencies above or below their median): resized, re-saved and lightly
  edited copies differ in only a few bits (the same idea as Ginkgo and Collection Sorter, with a second hash);
- difference hashes of ten parts of the picture (the middle, the top, bottom, left and right three quarters, and
  the corners): a crop of the picture matches one of its parts; each such match is then checked pixel by pixel
  on small grey copies, trying nearby positions and sizes, before it counts;
- a small grey copy for that check.

Similarity is 0–100: for whole pictures, how many of the 128 fingerprint bits agree (scaled); for crops, how well
the crop matches the part of the picture it came from. Groups are built around the best picture (highest
resolution, then lossless, then file size), so similar pictures don't chain into one giant group."""
import hashlib
import os
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import fileops
import paths

IMAGE_TYPES = {".jpg", ".jpeg", ".jfif", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".avif"}
LOSSLESS = {"PNG", "BMP", "TIFF", "GIF"}
WINDOWS = [(0.15, 0.15, 0.85, 0.85), (0.25, 0.25, 0.75, 0.75), (0, 0, 1, 0.75), (0, 0.25, 1, 1), (0, 0, 0.75, 1),
           (0.25, 0, 1, 1), (0, 0, 0.75, 0.75), (0.25, 0, 1, 0.75), (0, 0.25, 0.75, 1), (0.25, 0.25, 1, 1)]
THUMB = 96          # longest side of the grey copy used to check crops
VERSION = 2         # bump when the fingerprints change


# ----- listing pictures -----
def walk(roots, omit=(), progress=None):
    """[(path, root)] for every picture under the roots, skipping omitted folders (and what's inside them)."""
    omit = {os.path.normcase(str(Path(o))) for o in omit}
    out = []
    for root in roots:
        for dirpath, dirnames, files in os.walk(root):
            if os.path.normcase(dirpath) in omit:
                dirnames[:] = []
                continue
            dirnames[:] = sorted(d for d in dirnames if not d.startswith(".")
                                 and os.path.normcase(os.path.join(dirpath, d)) not in omit)
            for f in sorted(files):
                if Path(f).suffix.lower() in IMAGE_TYPES and not f.startswith("."):
                    out.append((os.path.join(dirpath, f), root))
            if progress and len(out) % 500 < 5:
                progress(0, 0, f"Listing pictures: {len(out):,} so far", eta=False)
    return out


# ----- fingerprints -----
def _dhash(gray):
    """64-bit difference hash of a PIL greyscale image (any size)."""
    from PIL import Image
    small = gray.resize((9, 8), Image.BILINEAR).tobytes()
    bits = 0
    for y in range(8):
        row = small[y * 9:(y + 1) * 9]
        for x in range(8):
            if row[x] > row[x + 1]:
                bits |= 1 << (y * 8 + x)
    return bits


_dct = None


def _phash(gray):
    """64-bit DCT hash: 32×32 grey, the 8×8 lowest frequencies compared with their median."""
    global _dct
    import numpy as np
    from PIL import Image
    if _dct is None:
        n = 32
        k = np.arange(n)
        _dct = np.cos(np.pi * (2 * k[None, :] + 1) * k[:, None] / (2 * n)) * np.sqrt(2 / n)
        _dct[0] /= np.sqrt(2)
    a = np.asarray(gray.resize((32, 32), Image.BILINEAR), dtype=np.float32)
    d = (_dct @ a @ _dct.T)[:8, :8].flatten()
    med = np.median(d[1:])
    bits = 0
    for i, v in enumerate(d):
        if v > med:
            bits |= 1 << i
    return bits


def fingerprint(path):
    """Everything the matching needs about one picture (or None when it can't be read)."""
    from PIL import Image, ImageOps
    p = Path(path)
    st = p.stat()
    with Image.open(p) as im:
        fmt = im.format or p.suffix.lstrip(".").upper()
        w, h = im.size
        lossless = fmt in LOSSLESS or (fmt == "WEBP" and bool(im.info.get("lossless")))
        try:
            im.draft("L", (512, 512))  # JPEGs decode straight to a smaller size: much faster
        except Exception:
            pass
        try:
            im = ImageOps.exif_transpose(im)
        except Exception:
            pass
        gray = im.convert("L")
        if max(gray.size) > 512:
            gray.thumbnail((512, 512), Image.BILINEAR)
    if (w, h) != gray.size and ((gray.width > gray.height) != (w > h)):
        w, h = h, w  # turned by its EXIF orientation
    d, ph = _dhash(gray), _phash(gray)
    gw, gh = gray.size
    wins = []
    for x0, y0, x1, y1 in WINDOWS:
        box = (int(x0 * gw), int(y0 * gh), max(int(x0 * gw) + 2, int(x1 * gw)), max(int(y0 * gh) + 2, int(y1 * gh)))
        wins.append(_dhash(gray.crop(box)))
    t = gray.copy()
    t.thumbnail((THUMB, THUMB), Image.BILINEAR)
    return {"path": str(p), "size": st.st_size, "mtime": st.st_mtime, "w": w, "h": h, "fmt": fmt,
            "lossless": lossless, "d": d, "p": ph, "win": wins, "thumb": t.tobytes(), "tw": t.width, "th": t.height}


def _s64(u):
    return u - (1 << 64) if u >= 1 << 63 else u


def _u64(s):
    return s + (1 << 64) if s < 0 else s


class Cache:
    """Fingerprints kept in <data>\\image_fingerprints.sqlite3, used again while a file's size and date match."""

    def __init__(self):
        self.path = paths.ensure(paths.place("data")) / "image_fingerprints.sqlite3"
        self.lock = threading.Lock()
        self.con = sqlite3.connect(str(self.path), check_same_thread=False, timeout=30)
        self.con.execute("CREATE TABLE IF NOT EXISTS fp (path TEXT PRIMARY KEY, size INT, mtime REAL, v INT, w INT, "
                         "h INT, fmt TEXT, lossless INT, d INT, p INT, win BLOB, thumb BLOB, tw INT, th INT, "
                         "sha TEXT)")

    def get(self, path, size, mtime):
        with self.lock:
            row = self.con.execute("SELECT size, mtime, v, w, h, fmt, lossless, d, p, win, thumb, tw, th, sha FROM fp "
                                   "WHERE path=?", (path,)).fetchone()
        if not row or row[0] != size or abs(row[1] - mtime) > 1e-3 or row[2] != VERSION:
            return None
        win = row[9]
        return {"path": path, "size": size, "mtime": mtime, "w": row[3], "h": row[4], "fmt": row[5],
                "lossless": bool(row[6]), "d": _u64(row[7]), "p": _u64(row[8]),
                "win": [int.from_bytes(win[i:i + 8], "little") for i in range(0, len(win), 8)],
                "thumb": row[10], "tw": row[11], "th": row[12], "sha": row[13]}

    def put(self, fps):
        rows = [(f["path"], f["size"], f["mtime"], VERSION, f["w"], f["h"], f["fmt"], int(f["lossless"]),
                 _s64(f["d"]), _s64(f["p"]), b"".join(x.to_bytes(8, "little") for x in f["win"]), f["thumb"],
                 f["tw"], f["th"], f.get("sha")) for f in fps]
        with self.lock:
            with self.con:
                self.con.executemany("INSERT OR REPLACE INTO fp VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)

    def set_sha(self, path, sha):
        with self.lock:
            with self.con:
                self.con.execute("UPDATE fp SET sha=? WHERE path=?", (sha, path))

    def close(self):
        self.con.close()


def _sha(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# ----- matching -----
def _bits(a):
    import numpy as np
    return np.bitwise_count(a).astype(np.int16)


def _ncc(a, b):
    import numpy as np
    a = a - a.mean()
    b = b - b.mean()
    den = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return float((a * b).sum() / den) if den > 1e-6 else 0.0


def _crop_match(big, small):
    """How well `small` (a picture) matches some part of `big`: the best normalised correlation over positions
    and sizes, at 32×32. Returns (score 0–1, (x0, y0, x1, y1) as fractions of big)."""
    import numpy as np
    from PIL import Image
    bimg = Image.frombytes("L", (big["tw"], big["th"]), big["thumb"])
    simg = Image.frombytes("L", (small["tw"], small["th"]), small["thumb"])
    s = np.asarray(simg.resize((32, 32), Image.BILINEAR), dtype=np.float32)
    bw, bh = bimg.size
    aspect_small = small["w"] / max(1, small["h"])
    best, where = -1.0, None
    for frac in (1.0, 0.92, 0.85, 0.78, 0.7, 0.62, 0.55, 0.48, 0.4):
        # the crop's size inside big, keeping the crop's shape
        cw = bw * frac
        ch = cw / aspect_small
        if ch > bh:
            ch = bh * frac
            cw = ch * aspect_small
        if cw < 8 or ch < 8 or cw > bw + 0.5 or ch > bh + 0.5:
            continue
        steps_x = max(1, int((bw - cw) / max(2.0, cw / 10)))
        steps_y = max(1, int((bh - ch) / max(2.0, ch / 10)))
        for ix in range(steps_x + 1):
            x0 = (bw - cw) * ix / steps_x if steps_x else 0
            for iy in range(steps_y + 1):
                y0 = (bh - ch) * iy / steps_y if steps_y else 0
                part = bimg.resize((32, 32), Image.BILINEAR, box=(x0, y0, x0 + cw, y0 + ch))
                score = _ncc(np.asarray(part, dtype=np.float32), s)
                if score > best:
                    best, where = score, (x0 / bw, y0 / bh, (x0 + cw) / bw, (y0 + ch) / bh)
    return best, where


def score(f):
    """Bigger is better: resolution, then lossless, then file size."""
    return (f["w"] * f["h"], 1 if f["lossless"] else 0, f["size"])


def find(roots, omit, kinds, min_sim, scope, log, progress, workers=4):
    """Find duplicate groups. kinds: subset of {"exact", "resized", "cropped", "similar"}; min_sim 0–100;
    scope: "all" (anywhere), "within" (only inside each added folder) or "between" (only across added folders).
    Returns [{"items": [{"path", "relation", "similarity", ...}], "best": index, "kind": ...}]."""
    import numpy as np
    files = walk(roots, omit, progress)
    n = len(files)
    log(f"{n:,} pictures in {len(roots)} folder(s).")
    if n < 2:
        return []
    cache = Cache()
    try:
        fps = [None] * n
        todo = []
        for k, (p, _root) in enumerate(files):
            try:
                st = os.stat(p)
            except OSError:
                continue
            hit = cache.get(p, st.st_size, st.st_mtime)
            if hit:
                fps[k] = hit
            else:
                todo.append(k)
        if todo:
            log(f"Reading {len(todo):,} new or changed pictures ({n - len(todo):,} known from before).")
        done = [0]
        lock = threading.Lock()
        fresh = []
        failed = []

        def work(k):
            try:
                f = fingerprint(files[k][0])
            except Exception as exc:
                with lock:
                    failed.append((files[k][0], str(exc)))
                f = None
            with lock:
                done[0] += 1
                fps[k] = f
                if f:
                    fresh.append(f)
                if done[0] % 8 == 0 or done[0] == len(todo):
                    progress(done[0], len(todo), f"Reading pictures: {done[0]:,} of {len(todo):,}")
                if len(fresh) >= 200:
                    cache.put(fresh)
                    fresh.clear()

        if todo:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for _ in pool.map(work, todo):
                    import jobs
                    jobs.check_stop()
            if fresh:
                cache.put(fresh)
        for path, err in failed[:20]:
            log(f"Couldn't read {Path(path).name}: {err}")
        if len(failed) > 20:
            log(f"…and {len(failed) - 20} more that couldn't be read.")
        keep = [k for k in range(n) if fps[k]]
        fps = [fps[k] for k in keep]
        root_of = [files[k][1] for k in keep]
        n = len(fps)
        if n < 2:
            return []
        roots_idx = {r: i for i, r in enumerate(roots)}
        rid = np.array([roots_idx.get(r, 0) for r in root_of])

        def allowed(i, j):
            if scope == "within":
                return rid[i] == rid[j]
            if scope == "between":
                return rid[i] != rid[j]
            return True

        edges = {}   # (i, j) with i < j -> (relation, similarity 0–100)

        def add(i, j, rel, sim):
            if i == j or not allowed(i, j):
                return
            key = (i, j) if i < j else (j, i)
            rank = {"exact": 4, "resized": 3, "cropped": 2, "similar": 1}
            old = edges.get(key)
            if old is None or rank[rel] > rank[old[0]] or (rel == old[0] and sim > old[1]):
                edges[key] = (rel, sim)

        # exact: same size, then same checksum
        if "exact" in kinds:
            by_size = {}
            for i, f in enumerate(fps):
                by_size.setdefault(f["size"], []).append(i)
            same = [ids for ids in by_size.values() if len(ids) > 1]
            total = sum(len(ids) for ids in same)
            checked = 0
            for ids in same:
                by_sha = {}
                for i in ids:
                    f = fps[i]
                    if not f.get("sha"):
                        try:
                            f["sha"] = _sha(f["path"])
                            cache.set_sha(f["path"], f["sha"])
                        except OSError:
                            continue
                    by_sha.setdefault(f["sha"], []).append(i)
                    checked += 1
                    if checked % 20 == 0:
                        progress(checked, total, f"Checking exact copies: {checked:,} of {total:,}")
                for group in by_sha.values():
                    for j in group[1:]:
                        add(group[0], j, "exact", 100.0)

        D = np.array([f["d"] for f in fps], dtype=np.uint64)
        P = np.array([f["p"] for f in fps], dtype=np.uint64)
        aspect = np.array([f["w"] / max(1, f["h"]) for f in fps])
        # whole pictures: resized, re-saved and similar
        if kinds & {"resized", "similar"}:
            limit = min(min_sim, 90.0) if "resized" in kinds else min_sim
            block = 1024
            for a in range(0, n, block):
                b = min(n, a + block)
                dist = _bits(D[a:b, None] ^ D[None, :]) + _bits(P[a:b, None] ^ P[None, :])
                sim = 100.0 * (1 - dist / 128.0)
                ii, jj = np.nonzero(sim >= limit)
                for i, j in zip(ii + a, jj):
                    if i >= j:
                        continue
                    s = float(sim[i - a, j])
                    same_shape = abs(aspect[i] - aspect[j]) / max(aspect[i], aspect[j]) < 0.03
                    if "resized" in kinds and same_shape and s >= 97:
                        add(int(i), int(j), "resized", s)
                    elif "similar" in kinds and s >= min_sim:
                        add(int(i), int(j), "similar", s)
                progress(b, n, f"Comparing pictures: {b:,} of {n:,}")
                import jobs
                jobs.check_stop()
        # crops: one picture matches a part of another; checked pixel by pixel
        if "cropped" in kinds:
            W = np.array([f["win"] for f in fps], dtype=np.uint64)          # (n, 10)
            cand = []
            block = 256
            for a in range(0, n, block):
                b = min(n, a + block)
                # rows: the bigger picture's parts; columns: the whole of every other picture
                dist = _bits(W[a:b, :, None] ^ D[None, None, :]).min(axis=1)  # (block, n)
                ii, jj = np.nonzero(dist <= 10)
                for i, j in zip(ii + a, jj):
                    if i != j and (min(i, j), max(i, j)) not in edges and allowed(int(i), int(j)):
                        cand.append((int(i), int(j)))
                progress(b, n, f"Looking for crops: {b:,} of {n:,}")
                import jobs
                jobs.check_stop()
            cand = list(dict.fromkeys(cand))
            for k, (big, small) in enumerate(cand):
                if k % 25 == 0:
                    progress(k, len(cand), f"Checking possible crops: {k:,} of {len(cand):,}")
                    import jobs
                    jobs.check_stop()
                fb, fs = fps[big], fps[small]
                s, where = _crop_match(fb, fs)
                s100 = 100.0 * s
                if s100 >= max(min_sim, 80.0) and where is not None:
                    area = (where[2] - where[0]) * (where[3] - where[1])
                    if area < 0.97:
                        add(big, small, "cropped", s100)
                    elif "resized" in kinds:
                        add(big, small, "resized", s100)
        # groups around the best pictures
        neighbours = {}
        for (i, j), (rel, s) in edges.items():
            neighbours.setdefault(i, {})[j] = (rel, s)
            neighbours.setdefault(j, {})[i] = (rel, s)
        order = sorted(neighbours, key=lambda i: score(fps[i]), reverse=True)
        taken = set()
        groups = []
        for c in order:
            if c in taken:
                continue
            members = [j for j in neighbours[c] if j not in taken]
            if not members:
                continue
            taken.add(c)
            taken.update(members)
            items = [_item(fps[c], "Best", 100.0, root_of[c])]
            for j in sorted(members, key=lambda j: score(fps[j]), reverse=True):
                rel, s = neighbours[c][j]
                items.append(_item(fps[j], rel, s, root_of[j], fps[c]))
            kinds_in = sorted({it["relation"] for it in items[1:]})
            groups.append({"items": items, "best": 0, "kinds": kinds_in})
        groups.sort(key=lambda g: (-max({"exact": 4, "resized": 3, "cropped": 2, "similar": 1}[r] for r in g["kinds"]),
                                   -len(g["items"])))
        log(f"Found {len(groups):,} groups of duplicates ({sum(len(g['items']) for g in groups):,} pictures).")
        return groups
    finally:
        cache.close()


def _item(f, relation, sim, root, best=None):
    note = {"Best": "Best", "exact": "Exact copy", "resized": "Resized / re-saved", "cropped": "Cropped",
            "similar": "Similar"}[relation]
    if best is not None and relation in ("resized", "similar"):
        ratio = (f["w"] * f["h"]) / max(1, best["w"] * best["h"])
        if relation == "resized" and abs(ratio - 1) > 0.02:
            note = f"{'Smaller' if ratio < 1 else 'Bigger'} ({f['w']} × {f['h']})"
        elif relation == "resized":
            note = "Re-saved" if f["fmt"] == best["fmt"] else f"Same picture as {f['fmt']}"
    return {"path": f["path"], "relation": relation if relation != "Best" else "best", "note": note,
            "similarity": round(sim, 1), "w": f["w"], "h": f["h"], "size": f["size"], "fmt": f["fmt"],
            "lossless": f["lossless"], "root": root}


# ----- acting on the ticked ones -----
def recycle(items, log, progress):
    done, errors = [], []
    for k, p in enumerate(items):
        progress(k, len(items), f"Recycling {Path(p).name}")
        try:
            if Path(p).exists():
                fileops.recycle(p)
            done.append(p)
            log(f"Recycled {p}")
        except fileops.RecycleError as exc:
            errors.append(str(exc))
            log(f"Skipped: {exc}")
    progress(len(items), len(items), "Done")
    return done, errors


def move(items, dest, log, progress, title="Duplicate images"):
    import movelog
    moved, errors = [], []
    for k, p in enumerate(items):
        progress(k, len(items), f"Moving {Path(p).name}")
        try:
            target = fileops.move_file(p, dest)
            moved.append((p, str(target)))
            log(f"Moved {Path(p).name} → {target}")
        except OSError as exc:
            errors.append(f"Couldn't move {Path(p).name}: {exc}")
            log(errors[-1])
    movelog.record(title, f"Moved {len(moved)} picture(s) to {Path(dest).name}", [("move", s, t) for s, t in moved])
    return moved, errors


def move_groups(groups, dest, log, progress):
    """Each group (a list of paths, best first) into its own folder in dest: 'Group 3 - <best picture's name>'."""
    import movelog
    moved, errors = [], []
    total = sum(len(g) for g in groups)
    done = 0
    for n, paths_ in enumerate(groups, 1):
        stem = Path(paths_[0]).stem[:60].strip() or f"group {n}"
        folder = fileops.unique_path(dest, f"Group {n} - {stem}")
        for p in paths_:
            progress(done, total, f"Moving {Path(p).name}")
            try:
                target = fileops.move_file(p, folder)
                moved.append((p, str(target)))
            except OSError as exc:
                errors.append(f"Couldn't move {Path(p).name}: {exc}")
                log(errors[-1])
            done += 1
        log(f"Group {n}: {len(paths_)} picture(s) → {folder}")
    movelog.record("Duplicate images", f"Moved {len(groups)} group(s) of duplicates to {Path(dest).name}",
                   [("move", s, t) for s, t in moved])
    return moved, errors
