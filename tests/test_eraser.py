"""Eraser: see-through watermarks undone from many pictures; filling in (when the AI model is here); selecting."""
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

import color_match as cm
import eraser as er
from test_color_match import _photo

W, H = 700, 500


def _alpha(w=W, h=H, opacity=0.45):
    L = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(L)
    x, y = w - 380, h - 90
    d.text((x, y), "(c) SOMEONE 2026", fill=255, font=ImageFont.load_default(size=36))
    d.ellipse([x - 64, y - 6, x - 16, y + 42], outline=255, width=6)
    return np.asarray(L).astype(np.float32) / 255 * opacity


def _set(n=14, colour=255):
    a = _alpha()[..., None]
    clean, marked = [], []
    for i in range(n):
        c = np.asarray(_photo(W, H, seed=100 + i)).astype(np.float32)
        # some texture so there's something to recover
        c += np.random.default_rng(i).normal(0, 6, c.shape)
        c = c.clip(0, 255)
        clean.append(c.astype(np.uint8))
        marked.append((c * (1 - a) + colour * a).round().astype(np.uint8))
    return clean, marked


@pytest.mark.parametrize("colour", [255, 0])
def test_watermark_is_undone_from_many_pictures(colour):
    clean, marked = _set(colour=colour)
    paths = [f"pic{i}" for i in range(len(marked))]
    pics = dict(zip(paths, marked))
    box = (W - 470, H - 110, W - 10, H - 35)
    wm = er.estimate(paths, pics.__getitem__, 0, box)
    assert len(wm.found) >= len(paths) - 1
    true = _alpha()[box[1]:box[3], box[0]:box[2]]
    assert np.abs(wm.strength() - true)[true > 0.05].mean() < 0.05
    where = _alpha() > 0.02
    before = np.mean([cm.delta_e(m[where] / 255, c[where] / 255) for m, c in zip(marked, clean)])
    after = np.mean([cm.delta_e(er.remove_watermark(m, wm, wm.places[p], fill_solid=False)[where] / 255,
                                c[where] / 255) for p, m, c in zip(paths, marked, clean)])
    assert before > 15
    assert after < before / 4


def test_watermark_place_is_guessed_from_the_others():
    places = {"a": (500, 400, 1.0, 0.9), "b": (500, 400, 1.0, 0.8), "c": (1300, 900, 1.0, 0.7)}
    sizes = {"a": (800, 500), "b": (800, 500), "c": (1600, 1000)}
    # always 20 px from the right and 40 from the bottom for a 280 x 60 watermark
    x, y, s, _score = er.guess_place(places, sizes, (1000, 700), (280, 60))
    assert s == 1.0 and (x, y) == (700, 600)


def test_too_few_pictures_is_explained():
    _clean, marked = _set(n=2)
    with pytest.raises(RuntimeError, match="fewer than 3"):
        er.estimate(["a", "b"], {"a": marked[0], "b": marked[1]}.__getitem__, 0, (W - 470, H - 110, W - 10, H - 35))


def test_similar_colour_selects_the_connected_area():
    img = np.full((100, 100, 3), 200, np.uint8)
    img[20:40, 20:40] = (10, 20, 230)
    img[60:80, 60:80] = (10, 20, 230)
    one = er.similar_colour(img, 30, 30, 20)
    assert one[30, 30] and one.sum() == 400
    both = er.similar_colour(img, 30, 30, 20, connected=False)
    assert both.sum() == 800


def test_regions_keep_small_marks_at_full_detail():
    mask = np.zeros((3000, 4000), bool)
    mask[100:140, 200:300] = True               # a small logo on a big picture
    (x0, y0, x1, y1), = er.regions(mask)
    assert x1 - x0 == y1 - y0 and x1 - x0 <= 512 and x0 <= 200 and x1 >= 300


_HERE = {k: er.model_path(k) for k in er.MODELS} if not er.missing() else None
needs_model = pytest.mark.skipif(_HERE is None, reason="the AI models aren't downloaded here")


@needs_model
def test_fill_removes_a_logo_and_leaves_the_rest(monkeypatch):
    monkeypatch.setattr(er, "model_path", _HERE.__getitem__)
    base = np.asarray(_photo(600, 400, seed=9))
    img = base.copy()
    img[150:230, 250:380] = (255, 255, 255)
    mask = np.zeros(img.shape[:2], bool)
    mask[150:230, 250:380] = True
    out = er.fill(img, mask)
    far = ~er.grow(mask, 6)
    assert np.array_equal(out[far], img[far])
    assert cm.delta_e(out[mask] / 255, base[mask] / 255) < cm.delta_e(img[mask] / 255, base[mask] / 255) / 3
