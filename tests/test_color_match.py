"""Match colours: casts, filters, crops and changed areas are undone; saving keeps the format and size."""
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter

import color_match as cm


def _photo(w=900, h=600, seed=3):
    """Something photo-like: soft gradients and shapes in mid tones, with a little grain."""
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:h, 0:w]
    base = np.stack([90 + 70 * x / w, 110 + 50 * y / h, 150 - 60 * (x + y) / (w + h)], axis=-1)
    im = Image.fromarray(base.clip(0, 255).astype(np.uint8))
    d = ImageDraw.Draw(im)
    for _ in range(45):
        x0, y0 = int(rng.integers(0, w - 80)), int(rng.integers(0, h - 80))
        d.ellipse([x0, y0, x0 + int(rng.integers(40, 200)), y0 + int(rng.integers(40, 200))],
                  fill=tuple(int(c) for c in rng.integers(40, 215, 3)))
    im = im.filter(ImageFilter.GaussianBlur(2))
    a = np.asarray(im).astype(np.float32) + rng.normal(0, 2, (h, w, 3))
    return Image.fromarray(a.clip(0, 255).astype(np.uint8))


def _warm(im):
    a = np.asarray(im).astype(np.float32) / 255
    a = a ** np.array([0.85, 1.0, 1.2]) * np.array([1.08, 1.0, 0.85]) * 0.92 + 0.03
    return Image.fromarray((a.clip(0, 1) * 255).round().astype(np.uint8))


def _filter(im):
    """A faded, green-tinted look with lifted blacks and less saturation."""
    a = np.asarray(im).astype(np.float32) / 255
    g = a.mean(axis=2, keepdims=True)
    a = g + (a - g) * 0.6
    a = 0.12 + a * 0.78 + np.array([-0.02, 0.04, -0.01])
    return Image.fromarray((a.clip(0, 1) * 255).round().astype(np.uint8))


@pytest.mark.parametrize("change", ["warm", "crop", "filter", "changed"])
def test_matching_undoes_the_change(change):
    target = _photo()
    src = _filter(target) if change == "filter" else _warm(target)
    if change == "crop":
        src = src.crop((120, 60, 820, 560)).resize((560, 400), Image.LANCZOS)
    if change == "changed":     # part of the picture is really different and mustn't pull the match off
        d = ImageDraw.Draw(src)
        d.rectangle([40, 40, 330, 300], fill=(230, 40, 60))
    lut, report = cm.learn(src, target, "auto")
    assert report["method"] == "parts"
    assert report["before"] > 8
    assert report["after"] < report["before"] / 3
    assert report["after"] < 4


def test_overall_colours_when_pictures_do_not_line_up():
    target = _photo(seed=3)
    other = _warm(_photo(seed=9))           # a different picture with a warm cast
    lut, report = cm.learn(other, target, "auto")
    assert report["method"] == "overall"
    out = cm.apply_lut(np.asarray(other), lut, 1.0)
    # the overall colour balance moves towards the target's
    t, before, after = (np.asarray(x, dtype=np.float32).reshape(-1, 3).mean(0) for x in (target, other, out))
    assert np.abs(after - t).sum() < np.abs(before - t).sum() / 2


def test_strength_blends(tmp_path):
    target = _photo()
    src = _warm(target)
    lut, _r = cm.learn(src, target, "parts")
    a = np.asarray(src)
    assert np.array_equal(cm.apply_lut(a, lut, 0.0), a)
    full = cm.apply_lut(a, lut, 1.0).astype(int)
    half = cm.apply_lut(a, lut, 0.5).astype(int)
    assert np.abs(half - (a.astype(int) + full) / 2).max() <= 1


def test_match_and_save_keep_format_and_size(tmp_path):
    target = _photo()
    tp, sp = tmp_path / "target.png", tmp_path / "source.jpg"
    target.save(tp)
    _warm(target).save(sp, quality=92)
    img, alpha, keep, report = cm.match(sp, tp)
    dest = tmp_path / "source (matched).jpg"
    cm.save(img, alpha, keep, dest)
    with Image.open(dest) as im:
        assert im.format == "JPEG" and im.size == target.size
    # transparency is kept for PNGs
    rgba = target.convert("RGBA")
    rgba.putalpha(Image.new("L", target.size, 128))
    ap = tmp_path / "alpha.png"
    _warm(target).convert("RGBA").save(ap)
    rgba.save(ap)
    img, alpha, keep, _r = cm.match(ap, tp)
    out = tmp_path / "alpha (matched).png"
    cm.save(img, alpha, keep, out)
    with Image.open(out) as im:
        assert im.mode == "RGBA" and im.getpixel((5, 5))[3] == 128
