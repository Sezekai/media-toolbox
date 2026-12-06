"""Compare images: the side-by-side layouts and choosing the two pictures for Hold and Split."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication  # noqa: E402

import image_viewer as iv  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def viewer():
    v = iv.Viewer()
    v.set_items([iv.info(f"/nowhere/{k}.png") for k in range(7)], best=0)
    return v


def test_layouts(viewer):
    viewer.set_layout("row")
    assert viewer.grid_shape() == (7, 1)
    viewer.set_layout("column")
    assert viewer.grid_shape() == (1, 7)
    viewer.set_layout("grid")
    viewer._grid_set("cols", 3)
    assert viewer.grid_shape() == (3, 3)
    viewer._grid_set("rows", 2)
    assert viewer.grid_shape() == (4, 2)
    viewer.set_layout("auto")
    assert viewer.grid_shape() is None


def test_choosing_and_swapping_the_pair(viewer):
    viewer.set_mode("split")
    viewer.set_pair(ref=3)
    viewer.set_pair(current=5)
    assert (viewer.ref, viewer.current) == (3, 5)
    viewer.set_pair(current=3)          # picking the reference as the other side swaps them
    assert (viewer.ref, viewer.current) == (5, 3)
    assert viewer.swap() and (viewer.ref, viewer.current) == (3, 5)
    viewer.set_items(list(viewer.infos), keep_view=True, pair=(1, 2))
    assert (viewer.ref, viewer.current) == (1, 2)
