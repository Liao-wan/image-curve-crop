"""公共测试夹具。"""
from __future__ import annotations

import numpy as np
import pytest
from PIL import Image


def make_image(width: int, height: int, seed: int = 0) -> np.ndarray:
    """生成带方向性梯度与角标的正交测试图（便于检测翻转/旋转）。"""
    yy, xx = np.mgrid[0:height, 0:width]
    r = (xx * 255 // max(1, width - 1)).astype(np.uint8)
    g = (yy * 255 // max(1, height - 1)).astype(np.uint8)
    b = ((xx + yy + seed) % 256).astype(np.uint8)
    arr = np.stack([r, g, b], axis=-1)
    arr[0:8, 0:8] = np.array([255, 0, 0], dtype=np.uint8)          # 左上角标
    arr[0:8, max(0, width - 8):width] = np.array([0, 255, 0], dtype=np.uint8)   # 右上
    arr[max(0, height - 8):height, 0:8] = np.array([0, 0, 255], dtype=np.uint8)  # 左下
    return arr


def save_image(path, array: np.ndarray, exif_orientation=None):
    img = Image.fromarray(array)
    if exif_orientation:
        exif = Image.Exif()
        exif[274] = int(exif_orientation)
        img.save(path, exif=exif)
    else:
        img.save(path)
    return path


@pytest.fixture
def qapp():
    from curve_crop.gui.app import create_app

    app = create_app([])
    yield app


@pytest.fixture
def image_folder(tmp_path):
    """创建一个含 3 张大图 + 1 张小图 + 1 张损坏图的文件夹。"""
    folder = tmp_path / "图片 数据集"
    folder.mkdir()
    save_image(folder / "img2.jpg", make_image(1600, 1200, 2))
    save_image(folder / "img10.JPG", make_image(1400, 1500, 10))
    save_image(folder / "img1.jpeg", make_image(3000, 900, 1))
    save_image(folder / "tiny.jpg", make_image(600, 500, 3))
    (folder / "broken.jpg").write_bytes(b"not a real jpeg")
    return folder
