"""裁切与导出测试：严格 1024x1024、不旋转、镜像补齐、预览与导出一致。"""
from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from curve_crop.exporter import (build_tile, mirror_indices, padding_info, padding_text,
                                 save_tile, tile_filename)
from tests.conftest import make_image

SIZE = 1024


def test_tile_is_exactly_1024_square_for_big_image():
    img = make_image(1600, 1200, 5)
    tile = build_tile(img, 300, 100, SIZE)
    assert tile.shape == (SIZE, SIZE, 3)
    assert tile.dtype == np.uint8


@pytest.mark.parametrize("width,height", [(1024, 1024), (600, 500), (1200, 300), (300, 1200)])
def test_tile_size_always_exact(width, height):
    img = make_image(width, height, 1)
    tile = build_tile(img, -50, -80, SIZE)
    assert tile.shape == (SIZE, SIZE, 3)
    tile2 = build_tile(img, 0, 0, SIZE)
    assert tile2.shape == (SIZE, SIZE, 3)


def test_tile_is_axis_aligned_and_not_rotated():
    img = make_image(2000, 2000, 7)
    tile = build_tile(img, 400, 600, SIZE)
    # 每一行必须与原图对应行完全一致（没有转置 / 旋转 / 翻转）
    for row in (0, 1, 500, SIZE - 1):
        assert np.array_equal(tile[row], img[600 + row, 400:400 + SIZE])
    # 每一列同理
    for col in (0, 1, 700, SIZE - 1):
        assert np.array_equal(tile[:, col], img[600:600 + SIZE, 400 + col])


def test_tile_edges_parallel_to_original_axes():
    img = make_image(3000, 2000, 3)
    tile = build_tile(img, 1000, 500, SIZE)
    assert tile[0, 0].tolist() == img[500, 1000].tolist()
    assert tile[SIZE - 1, SIZE - 1].tolist() == img[500 + SIZE - 1, 1000 + SIZE - 1].tolist()


def test_mirror_padding_for_small_image():
    img = make_image(600, 500, 2)
    tile = build_tile(img, -100, -60, SIZE)
    assert tile.shape == (SIZE, SIZE, 3)
    # 越界区域必须来自镜像（且不重复边缘像素），而不是黑边或放大
    assert tile[0, 0].tolist() == img[59, 99].tolist()        # x=-100 -> 99, y=-60 -> 59
    assert tile[0, 100].tolist() == img[59, 0].tolist()       # x=0
    assert tile[60, 0].tolist() == img[0, 99].tolist()        # y=0
    assert tile[60, 100].tolist() == img[0, 0].tolist()
    assert tile[60, 101].tolist() == img[0, 1].tolist()
    assert not np.all(tile[0, 0] == 0)


def test_mirror_indices_behaviour():
    assert mirror_indices(np.array([-1, 0, 4, 5, 9, 10]), 5).tolist() == [0, 0, 4, 4, 0, 0]
    assert mirror_indices(np.array([0, 3]), 1).tolist() == [0, 0]


def test_padding_info_and_text():
    info = padding_info(-100, 20, SIZE, 600, 1200)
    assert info == {"left": 100, "top": 0, "right": 324, "bottom": 0}
    assert padding_text(info).startswith("镜像补齐")
    assert padding_text(padding_info(0, 0, SIZE, 2000, 2000)) == "无"


def test_tile_filename_format():
    assert tile_filename("img2", 1, 1) == "img2_C01_T0001.jpg"
    assert tile_filename("照片 03", 12, 345) == "照片 03_C12_T0345.jpg"


def test_exported_file_matches_preview_array(tmp_path):
    img = make_image(1500, 1300, 9)
    tile = build_tile(img, 300, 200, SIZE)
    out = tmp_path / "t.jpg"
    save_tile(tile, out, quality=100)
    loaded = np.asarray(Image.open(out).convert("RGB"))
    assert loaded.shape == (SIZE, SIZE, 3)
    # JPEG 有压缩误差，但平均误差必须极小
    assert np.abs(loaded.astype(np.int16) - tile.astype(np.int16)).mean() < 3.0


def test_original_file_not_modified(tmp_path):
    path = tmp_path / "orig.jpg"
    img = make_image(1400, 1100, 4)
    Image.fromarray(img).save(path, quality=95)
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    build_tile(img, 100, 100, SIZE)
    save_tile(build_tile(img, 100, 100, SIZE), tmp_path / "out.jpg")
    after = hashlib.sha256(path.read_bytes()).hexdigest()
    assert before == after
