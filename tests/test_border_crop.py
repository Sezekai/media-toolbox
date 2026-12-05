"""Crop borders: art-book pages with text in the margins, tilted scans, several pictures, photo borders."""
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

import border_crop as bc
from test_color_match import _photo


def _font(size):
    return ImageFont.load_default(size=size)


def _page(bg=(250, 248, 244), size=(1600, 2200), box=(180, 240, 1420, 1840), seed=3):
    im = Image.new("RGB", size, bg)
    x0, y0, x1, y1 = box
    im.paste(_photo(x1 - x0, y1 - y0, seed=seed), (x0, y0))
    d = ImageDraw.Draw(im)
    d.text((180, 1880), "Yoshitaka Amano - Illustrations 1984", fill=(60, 60, 60), font=_font(34))
    d.text((760, 2100), "47", fill=(80, 80, 80), font=_font(30))
    d.text((180, 150), "CHAPTER III", fill=(120, 30, 30), font=_font(48))
    return im


def _close(got, want, tol=4):
    return len(got) == len(want) and all(abs(g - w) <= tol for gb, wb in zip(got, want) for g, w in zip(gb, wb))


def test_art_book_page_with_text_in_the_margins():
    c = bc.analyse(_page())
    assert c.angle == 0 and _close(c.boxes, [(180, 240, 1420, 1840)])


@pytest.mark.parametrize("bg", [(255, 255, 255), (20, 20, 20), (200, 180, 140)])
def test_any_border_colour(bg):
    c = bc.analyse(_page(bg=bg))
    assert _close(c.boxes, [(180, 240, 1420, 1840)])


def test_photo_with_a_thin_border():
    ph = Image.new("RGB", (1240, 840), (12, 12, 12))
    ph.paste(_photo(1200, 800, seed=6), (20, 20))
    assert _close(bc.analyse(ph).boxes, [(20, 20, 1220, 820)])


def test_no_border_left_alone_even_with_plain_sky():
    a = np.asarray(_photo(1200, 800, seed=7)).copy()
    a[:200] = (120, 170, 230)
    c = bc.analyse(Image.fromarray(a))
    assert c.boxes == [(0, 0, 1200, 800)] and not c.changes_anything()


def test_tilted_scan_is_straightened():
    page = _page().rotate(2.0, resample=Image.BICUBIC, fillcolor=(250, 248, 244))
    c = bc.analyse(page)
    assert abs(c.angle + 2.0) < 0.2
    (x0, y0, x1, y1), = c.boxes
    assert abs((x1 - x0) - 1240) < 12 and abs((y1 - y0) - 1600) < 12
    out = np.asarray(bc.apply(page, c)[0]).astype(int)
    # no border left in the corners after straightening
    for y, x in ((3, 3), (3, -4), (-4, 3), (-4, -4)):
        assert np.abs(out[y, x] - (250, 248, 244)).max() > 12


def test_two_pictures_are_split_in_reading_order():
    im = Image.new("RGB", (1800, 2400), (255, 255, 255))
    im.paste(_photo(1300, 900, seed=4), (250, 200))
    im.paste(_photo(1300, 900, seed=5), (250, 1300))
    ImageDraw.Draw(im).text((250, 2250), "Plate 12 & 13", fill=(0, 0, 0), font=_font(40))
    c = bc.analyse(im)
    assert _close(c.boxes, [(250, 200, 1550, 1100), (250, 1300, 1550, 2200)])
    assert len(bc.analyse(im, split=False).boxes) == 1


def test_spine_shadow_is_not_a_picture():
    a = np.asarray(_page(bg=(255, 255, 255))).astype(np.float32).copy()
    ramp = np.linspace(0.45, 1, 90)[:, None]                  # darkening towards the left edge
    a[:, :90] *= ramp.T[..., None] if False else ramp.reshape(1, -1, 1)
    c = bc.analyse(Image.fromarray(a.astype(np.uint8)))
    assert len(c.boxes) == 1 and _close(c.boxes, [(180, 240, 1420, 1840)])


def test_keeps_mode_and_crops_rgba():
    im = _page().convert("RGBA")
    c = bc.analyse(im)
    out = bc.apply(im, c)[0]
    assert out.mode == "RGBA" and abs(out.size[0] - 1240) <= 4
