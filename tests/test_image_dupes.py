"""Duplicate images and the image viewer's details: exact copies, resized copies, crops and similar pictures."""
import shutil
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

import image_dupes as idp
import image_viewer as iv


def _picture(w=900, h=600, seed=1):
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:h, 0:w]
    base = np.stack([(x * 255 // w), (y * 255 // h), ((x + y) * 255 // (w + h))], axis=-1).astype(np.uint8)
    im = Image.fromarray(base)
    d = ImageDraw.Draw(im)
    for _ in range(40):
        x0, y0 = int(rng.integers(0, w - 60)), int(rng.integers(0, h - 60))
        d.ellipse([x0, y0, x0 + int(rng.integers(20, 160)), y0 + int(rng.integers(20, 160))],
                  fill=tuple(int(c) for c in rng.integers(0, 255, 3)))
    return im


@pytest.fixture
def pictures(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    (a / "sub").mkdir(parents=True)
    b.mkdir()
    pic = _picture()
    pic.save(a / "orig.png")
    shutil.copy(a / "orig.png", b / "copy.png")
    pic.resize((450, 300)).save(b / "small.jpg", quality=85)
    pic.crop((150, 100, 750, 520)).save(a / "sub" / "crop.jpg", quality=90)
    _picture(seed=7).save(b / "other.png")
    return a, b


def test_finds_every_kind(places, pictures):
    a, b = pictures
    groups = idp.find([str(a), str(b)], [], {"exact", "resized", "cropped", "similar"}, 90, "all",
                      lambda *_a: None, lambda *a, **k: None)
    assert len(groups) == 1
    names = {Path(i["path"]).name: i["relation"] for i in groups[0]["items"]}
    assert names == {"orig.png": "best", "copy.png": "exact", "small.jpg": "resized", "crop.jpg": "cropped"}


def test_left_out_folder_and_scope(places, pictures):
    a, b = pictures
    groups = idp.find([str(a), str(b)], [str(a / "sub")], {"exact", "resized", "cropped"}, 90, "all",
                      lambda *_a: None, lambda *a, **k: None)
    assert "crop.jpg" not in {Path(i["path"]).name for g in groups for i in g["items"]}
    within = idp.find([str(a), str(b)], [], {"exact", "resized", "cropped"}, 90, "within",
                      lambda *_a: None, lambda *a, **k: None)
    for g in within:  # only pictures from the same added folder group together
        assert len({i["root"] for i in g["items"]}) == 1


def test_viewer_details(pictures):
    a, _b = pictures
    i = iv.info(a / "orig.png")
    assert (i["width"], i["height"], i["format"], i["lossless"]) == (900, 600, "PNG", True)
    assert "900 × 600 · PNG" in iv.describe(i)[0]
    small = iv.info(_b / "small.jpg")
    assert iv.best_index([small, i]) == 1
