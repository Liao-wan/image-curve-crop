"""裁切、边界补齐与导出。

预览与导出共用 build_tile()，保证「所见即所得」。
"""
from __future__ import annotations

import csv
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

__all__ = [
    "MANIFEST_NAME",
    "MANIFEST_HEADER",
    "mirror_indices",
    "build_tile",
    "padding_info",
    "padding_text",
    "format_interval",
    "format_intervals",
    "tile_filename",
    "save_tile",
    "ManifestWriter",
]

MANIFEST_NAME = "manifest.csv"
MANIFEST_HEADER = [
    "原图",
    "曲线编号",
    "小图编号",
    "裁切中心X",
    "裁切中心Y",
    "裁切左上X",
    "裁切左上Y",
    "覆盖弧长区间",
    "新增弧长区间",
    "边界补齐",
    "输出文件名",
]


def mirror_indices(idx: np.ndarray, n: int) -> np.ndarray:
    """把任意整数下标镜像映射到 [0, n)（不重复边缘像素）。"""
    idx = np.asarray(idx, dtype=np.int64)
    if n <= 1:
        return np.zeros_like(idx)
    period = 2 * n
    m = np.mod(idx, period)
    return np.where(m < n, m, period - 1 - m)


def build_tile(image: np.ndarray, x0: int, y0: int, size: int = 1024) -> np.ndarray:
    """从原图裁出 size x size 的正方形（原图坐标，轴对齐，无旋转）。

    裁切框超出原图时使用镜像补齐（不放大、不拉伸）。
    """
    if image is None:
        raise ValueError("image 不能为空")
    h, w = int(image.shape[0]), int(image.shape[1])
    if size <= 0:
        raise ValueError("size 必须为正数")
    x0 = int(x0)
    y0 = int(y0)
    if 0 <= x0 and 0 <= y0 and x0 + size <= w and y0 + size <= h:
        return np.ascontiguousarray(image[y0:y0 + size, x0:x0 + size])
    xs = mirror_indices(np.arange(x0, x0 + size, dtype=np.int64), w)
    ys = mirror_indices(np.arange(y0, y0 + size, dtype=np.int64), h)
    return np.ascontiguousarray(image[np.ix_(ys, xs)])


def padding_info(x0: int, y0: int, size: int, width: int, height: int) -> dict:
    return {
        "left": int(max(0, -(int(x0)))),
        "top": int(max(0, -(int(y0)))),
        "right": int(max(0, int(x0) + size - width)),
        "bottom": int(max(0, int(y0) + size - height)),
    }


def padding_text(info: dict) -> str:
    total = sum(int(v) for v in info.values())
    if total <= 0:
        return "无"
    parts = []
    for key, label in (("left", "左"), ("right", "右"), ("top", "上"), ("bottom", "下")):
        if info.get(key):
            parts.append("%s%d" % (label, info[key]))
    return "镜像补齐(" + ",".join(parts) + ")"


def format_interval(start: float, end: float) -> str:
    return "[%.2f, %.2f]" % (float(start), float(end))


def format_intervals(intervals) -> str:
    arr = np.asarray(intervals, dtype=np.float64)
    if arr.size == 0:
        return ""
    arr = arr.reshape(-1, 2)
    return "; ".join(format_interval(a, b) for a, b in arr)


def tile_filename(stem: str, curve_no: int, tile_no: int, ext: str = ".jpg") -> str:
    """原图名_C01_T0001.jpg"""
    return "%s_C%02d_T%04d%s" % (stem, int(curve_no), int(tile_no), ext)


def save_tile(tile: np.ndarray, path, quality: int = 95) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.fromarray(np.ascontiguousarray(tile))
    img.save(str(path), format="JPEG", quality=int(quality), subsampling=0, optimize=True)


class ManifestWriter:
    """manifest.csv 写入器（UTF-8 BOM，便于 Excel 直接打开）。"""

    def __init__(self, path):
        self.path = Path(path)
        self._fh = None
        self._writer = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.path, "w", encoding="utf-8-sig", newline="")
        self._writer = csv.writer(self._fh)
        self._writer.writerow(MANIFEST_HEADER)
        return self

    def write_row(self, row) -> None:
        if self._writer is None:
            raise RuntimeError("ManifestWriter 未打开")
        self._writer.writerow(row)
        self._fh.flush()

    def __exit__(self, exc_type, exc, tb):
        if self._fh is not None:
            self._fh.close()
            self._fh = None
        return False
