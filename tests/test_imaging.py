"""图片扫描 / EXIF / 指纹测试。"""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from curve_crop.imaging import (ImageLoadError, fingerprint, list_images, load_image,
                                natural_key, read_image_info)
from tests.conftest import make_image, save_image


def test_natural_sort_puts_img2_before_img10():
    names = ["img10.jpg", "img2.jpg", "IMG1.jpg", "img20.jpeg", "img3.JPG"]
    ordered = sorted(names, key=natural_key)
    assert ordered == ["IMG1.jpg", "img2.jpg", "img3.JPG", "img10.jpg", "img20.jpeg"]


def test_list_images_case_insensitive_and_non_recursive(tmp_path):
    save_image(tmp_path / "b.JPG", make_image(1100, 1100))
    save_image(tmp_path / "a.jpeg", make_image(1100, 1100))
    (tmp_path / "c.txt").write_bytes(b"not an image")
    sub = tmp_path / "sub"
    sub.mkdir()
    save_image(sub / "d.jpg", make_image(1100, 1100))
    found = [p.name for p in list_images(tmp_path)]
    assert found == ["a.jpeg", "b.JPG"]


def test_list_images_excludes_output_directory(tmp_path):
    out = tmp_path / "裁切结果_1024"
    out.mkdir()
    save_image(tmp_path / "a.jpg", make_image(1100, 1100))
    save_image(out / "a_C01_T0001.jpg", make_image(1024, 1024))
    found = [p.name for p in list_images(tmp_path, out_dir=out)]
    assert found == ["a.jpg"]
    # 即使不传 out_dir，导出文件名也会被排除
    found2 = [p.name for p in list_images(tmp_path, out_dir=out)]
    assert "a_C01_T0001.jpg" not in found2


def test_exif_orientation_is_applied(tmp_path):
    arr = make_image(60, 30, 1)          # 宽 60 高 30
    path = tmp_path / "rot.jpg"
    save_image(path, arr, exif_orientation=6)   # 顺时针旋转 90 度
    assert read_image_info(path) == (30, 60)
    loaded = load_image(path)
    assert loaded.shape[:2] == (60, 30)
    # 顺时针旋转 90 度后：新左上角来自原图左下角，新右上角来自原图左上角
    assert np.allclose(loaded[0, 0], arr[29, 0], atol=14)
    assert np.allclose(loaded[0, 29], arr[0, 0], atol=14)
    assert np.allclose(loaded[59, 29], arr[0, 59], atol=14)


def test_corrupt_file_raises(tmp_path):
    path = tmp_path / "broken.jpg"
    path.write_bytes(b"definitely not an image")
    with pytest.raises(ImageLoadError):
        load_image(path)
    with pytest.raises(ImageLoadError):
        read_image_info(path)


def test_fingerprint_detects_change(tmp_path):
    path = tmp_path / "a.jpg"
    save_image(path, make_image(1200, 1200, 1))
    fp1 = fingerprint(path)
    save_image(path, make_image(1200, 1200, 2))
    fp2 = fingerprint(path)
    assert fp1 != fp2


def test_load_image_returns_contiguous_rgb(tmp_path):
    path = tmp_path / "gray.jpg"
    Image.fromarray(make_image(1200, 1200, 1)[:, :, 0], mode="L").save(path)
    arr = load_image(path)
    assert arr.shape[2] == 3
    assert arr.flags["C_CONTIGUOUS"]
