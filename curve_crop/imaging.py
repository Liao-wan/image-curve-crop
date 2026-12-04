"""图片扫描、读取与 EXIF 方向校正。"""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageFile, ImageOps

# 允许读取略微截断的 JPEG（很多数据集存在），但不允许静默返回半张图
ImageFile.LOAD_TRUNCATED_IMAGES = True
Image.MAX_IMAGE_PIXELS = None

__all__ = [
    "IMAGE_SUFFIXES",
    "ImageLoadError",
    "natural_key",
    "is_export_name",
    "list_images",
    "read_image_info",
    "load_image",
    "fingerprint",
]

IMAGE_SUFFIXES = {".jpg", ".jpeg"}

# 本工具导出的文件名：原名_C01_T0001.jpg
_EXPORT_NAME_RE = re.compile(r"_C\d{2,}_T\d{4,}\.(jpg|jpeg)$", re.IGNORECASE)


class ImageLoadError(Exception):
    """图片读取失败（文件损坏、格式不支持等）。"""


def natural_key(name: str):
    """自然排序键：img2.jpg 排在 img10.jpg 之前。"""
    text = str(name)
    parts = re.split(r"(\d+)", text)
    key = []
    for part in parts:
        if part.isdigit():
            key.append((0, int(part), ""))
        elif part:
            key.append((1, 0, part.casefold()))
    key.append((2, 0, text.casefold()))
    return key


def is_export_name(name: str) -> bool:
    return bool(_EXPORT_NAME_RE.search(str(name)))


def list_images(folder, out_dir=None, recursive: bool = False):
    """列出文件夹中的 JPG/JPEG（大小写不敏感），按文件名自然排序。

    - 默认不递归子目录
    - 输出目录及其内容始终被排除在扫描范围之外
    """
    folder = Path(folder)
    if not folder.is_dir():
        raise NotADirectoryError("不是有效文件夹：%s" % folder)
    out_abs = Path(out_dir).resolve() if out_dir else None
    folder_abs = folder.resolve()

    def accept(path: Path):
        if path.suffix.lower() not in IMAGE_SUFFIXES:
            return False
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        if out_abs is not None:
            try:
                resolved.relative_to(out_abs)
                return False  # 位于输出目录内
            except ValueError:
                pass
        if out_abs is not None and resolved.parent == out_abs:
            return False
        # 输出目录与输入目录相同时，排除本工具生成的导出文件
        if out_abs is not None and resolved.parent == folder_abs and is_export_name(path.name):
            return False
        return True

    result = []
    if recursive:
        for root, dirs, files in os.walk(folder):
            root_path = Path(root)
            dirs[:] = [d for d in dirs if not (out_abs is not None and (root_path / d).resolve() == out_abs)]
            for f in files:
                p = root_path / f
                if accept(p):
                    result.append(p)
    else:
        for p in folder.iterdir():
            if p.is_file() and accept(p):
                result.append(p)
    result.sort(key=lambda p: natural_key(p.name))
    return result


def _exif_orientation(img: Image.Image) -> int:
    try:
        exif = img.getexif()
    except Exception:
        return 1
    if not exif:
        return 1
    try:
        return int(exif.get(274, 1) or 1)
    except Exception:
        return 1


def read_image_info(path):
    """只读取头部信息，返回 (宽, 高)（已按 EXIF 方向校正）。"""
    try:
        with Image.open(path) as img:
            w, h = img.size
            orientation = _exif_orientation(img)
    except Exception as exc:  # noqa: BLE001
        raise ImageLoadError("无法读取图片信息：%s（%s）" % (path, exc)) from exc
    if orientation in (5, 6, 7, 8):
        w, h = h, w
    return int(w), int(h)


def load_image(path, apply_exif: bool = True) -> np.ndarray:
    """读取图片为 RGB uint8 数组，并按 EXIF 方向校正（不修改原文件）。"""
    try:
        with Image.open(path) as img:
            img.load()
            if apply_exif:
                img = ImageOps.exif_transpose(img)
            if img.mode != "RGB":
                img = img.convert("RGB")
            arr = np.asarray(img, dtype=np.uint8)
    except Exception as exc:  # noqa: BLE001
        raise ImageLoadError("无法读取图片：%s（%s）" % (path, exc)) from exc
    if arr.ndim == 2:
        arr = np.stack([arr] * 3, axis=-1)
    if arr.ndim != 3 or arr.shape[2] < 3:
        raise ImageLoadError("不支持的图片通道数：%s" % (arr.shape,))
    return np.ascontiguousarray(arr[:, :, :3])


def fingerprint(path, chunk: int = 65536) -> str:
    """文件指纹：大小 + 首尾各 64KB 的 SHA1，用于检测图片被替换或修改。"""
    try:
        stat = os.stat(path)
        digest = hashlib.sha1()
        digest.update(str(stat.st_size).encode("utf-8"))
        with open(path, "rb") as fh:
            head = fh.read(chunk)
            digest.update(head)
            if stat.st_size > chunk * 2:
                fh.seek(-chunk, os.SEEK_END)
                digest.update(fh.read(chunk))
        return digest.hexdigest()
    except OSError as exc:
        raise ImageLoadError("无法读取文件：%s（%s）" % (path, exc)) from exc
