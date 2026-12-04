"""项目文件（crop_project.json）：保存清单、曲线、裁切框与处理状态。"""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

import numpy as np

from .geometry import Curve
from .imaging import natural_key
from .planner import CropBox, CurvePlan, ImagePlan, summarize_curve

__all__ = [
    "PROJECT_FILENAME",
    "ImageStatus",
    "STATUS_LABELS",
    "ImageEntry",
    "Project",
]

PROJECT_FILENAME = "crop_project.json"
PROJECT_VERSION = 1


class ImageStatus(str, Enum):
    UNPROCESSED = "unprocessed"
    DRAWING = "drawing"
    PENDING = "pending"
    DONE = "done"
    SKIPPED = "skipped"
    ERROR = "error"


STATUS_LABELS = {
    ImageStatus.UNPROCESSED: "未处理",
    ImageStatus.DRAWING: "绘制中",
    ImageStatus.PENDING: "待确认",
    ImageStatus.DONE: "已完成",
    ImageStatus.SKIPPED: "已跳过",
    ImageStatus.ERROR: "读取失败",
}

STATUS_ORDER = [
    ImageStatus.UNPROCESSED,
    ImageStatus.DRAWING,
    ImageStatus.PENDING,
    ImageStatus.DONE,
    ImageStatus.SKIPPED,
    ImageStatus.ERROR,
]


def status_label(status) -> str:
    try:
        return STATUS_LABELS[ImageStatus(status)]
    except Exception:  # noqa: BLE001
        return str(status)


@dataclass
class ImageEntry:
    """一张图片的记录。"""

    name: str
    rel_path: str
    width: int = 0
    height: int = 0
    file_size: int = 0
    mtime: float = 0.0
    fingerprint: str = ""
    status: str = ImageStatus.UNPROCESSED.value
    error: str = ""
    curves: list = field(default_factory=list)     # [[[x, y], ...], ...]
    boxes: list = field(default_factory=list)      # list[CropBox]
    exported: int = 0
    manual: bool = False

    # -- 便捷方法 ---------------------------------------------------------- #
    def path(self, folder) -> Path:
        return Path(folder) / self.rel_path

    def as_curves(self):
        """把保存的点列表转成 Curve 对象（下标与 curves 一一对应，空曲线保持占位）。"""
        out = []
        for i, pts in enumerate(self.curves):
            out.append(Curve(pts, index=i) if len(pts) else Curve(np.zeros((0, 2)), index=i))
        return out

    def set_curves(self, curves):
        self.curves = [[[round(float(x), 3), round(float(y), 3)] for x, y in c.points] for c in curves]

    def summarize(self, box_size: int = 1024) -> ImagePlan:
        """按当前裁切框重算覆盖情况（未覆盖区段 / 重叠区段）。"""
        plans = []
        for i, pts in enumerate(self.curves):
            if len(pts) == 0:
                continue
            curve = Curve(pts, index=i)
            boxes = [b for b in self.boxes if int(b.curve_index) == i]
            plans.append(summarize_curve(curve, boxes))
        warnings = []
        for p in plans:
            if len(p.gaps):
                warnings.append("曲线 %d 存在未覆盖弧段，共 %.2f 像素" % (p.curve_index + 1, p.gap_length))
        return ImagePlan(image_size=(self.width, self.height), box_size=box_size,
                         plans=plans, warnings=warnings)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "rel_path": self.rel_path,
            "width": int(self.width),
            "height": int(self.height),
            "file_size": int(self.file_size),
            "mtime": float(self.mtime),
            "fingerprint": self.fingerprint,
            "status": self.status,
            "error": self.error,
            "exported": int(self.exported),
            "manual": bool(self.manual),
            "curves": self.curves,
            "boxes": [b.to_dict() for b in self.boxes],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ImageEntry":
        entry = cls(name=str(data.get("name", "")), rel_path=str(data.get("rel_path", "")))
        entry.width = int(data.get("width", 0))
        entry.height = int(data.get("height", 0))
        entry.file_size = int(data.get("file_size", 0))
        entry.mtime = float(data.get("mtime", 0.0))
        entry.fingerprint = str(data.get("fingerprint", ""))
        entry.status = str(data.get("status", ImageStatus.UNPROCESSED.value))
        entry.error = str(data.get("error", ""))
        entry.exported = int(data.get("exported", 0))
        entry.manual = bool(data.get("manual", False))
        entry.curves = [[[float(p[0]), float(p[1])] for p in c] for c in data.get("curves", [])]
        entry.boxes = [CropBox.from_dict(b) for b in data.get("boxes", [])]
        return entry


@dataclass
class Project:
    """一个标注项目。"""

    folder: str
    out_dir_name: str = "裁切结果_1024"
    box_size: int = 1024
    jpeg_quality: int = 95
    allow_out_of_bounds: bool = False
    auto_next: bool = True
    snap_to_curve: bool = True
    current: int = 0
    images: list = field(default_factory=list)
    version: int = PROJECT_VERSION

    # -- 路径 -------------------------------------------------------------- #
    @property
    def folder_path(self) -> Path:
        return Path(self.folder)

    @property
    def out_dir(self) -> Path:
        return self.folder_path / self.out_dir_name

    @property
    def project_path(self) -> Path:
        return self.folder_path / PROJECT_FILENAME

    # -- 统计 -------------------------------------------------------------- #
    def count_by_status(self) -> dict:
        counts = {s.value: 0 for s in ImageStatus}
        for e in self.images:
            counts[e.status] = counts.get(e.status, 0) + 1
        return counts

    def done_count(self) -> int:
        return sum(1 for e in self.images if e.status == ImageStatus.DONE.value)

    def next_unprocessed(self, current: int) -> int:
        n = len(self.images)
        for step in range(1, n + 1):
            idx = (current + step) % n
            if self.images[idx].status in (ImageStatus.UNPROCESSED.value, ImageStatus.DRAWING.value):
                return idx
        return -1

    # -- 序列化 ------------------------------------------------------------ #
    def to_dict(self) -> dict:
        return {
            "version": int(self.version),
            "folder": str(self.folder),
            "out_dir_name": self.out_dir_name,
            "box_size": int(self.box_size),
            "jpeg_quality": int(self.jpeg_quality),
            "allow_out_of_bounds": bool(self.allow_out_of_bounds),
            "auto_next": bool(self.auto_next),
            "snap_to_curve": bool(self.snap_to_curve),
            "current": int(self.current),
            "images": [e.to_dict() for e in self.images],
        }

    @classmethod
    def from_dict(cls, data: dict, folder=None) -> "Project":
        proj = cls(folder=str(folder or data.get("folder", "")))
        proj.version = int(data.get("version", PROJECT_VERSION))
        proj.out_dir_name = str(data.get("out_dir_name", "裁切结果_1024"))
        proj.box_size = int(data.get("box_size", 1024))
        proj.jpeg_quality = int(data.get("jpeg_quality", 95))
        proj.allow_out_of_bounds = bool(data.get("allow_out_of_bounds", False))
        proj.auto_next = bool(data.get("auto_next", True))
        proj.snap_to_curve = bool(data.get("snap_to_curve", True))
        proj.current = int(data.get("current", 0))
        proj.images = [ImageEntry.from_dict(d) for d in data.get("images", [])]
        return proj

    def save(self, path=None) -> Path:
        """原子保存：先写临时文件再替换，避免中断造成文件损坏。"""
        target = Path(path) if path else self.project_path
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.to_dict(), ensure_ascii=False, indent=1)
        fd, tmp_name = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=str(target.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, target)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        return target

    @classmethod
    def load(cls, path, folder=None) -> "Project":
        path = Path(path)
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        proj = cls.from_dict(data, folder=folder or path.parent)
        if folder is not None:
            proj.folder = str(folder)
        return proj

    # -- 文件校验 ---------------------------------------------------------- #
    def verify_files(self) -> list:
        """检查图片是否被移动、删除或内容变化。"""
        from .imaging import fingerprint as _fp

        issues = []
        for entry in self.images:
            path = entry.path(self.folder)
            if not path.is_file():
                issues.append({"kind": "missing", "entry": entry,
                               "message": "文件已不存在：%s" % entry.rel_path})
                continue
            try:
                stat = path.stat()
            except OSError as exc:
                issues.append({"kind": "missing", "entry": entry,
                               "message": "无法访问文件：%s（%s）" % (entry.rel_path, exc)})
                continue
            if entry.file_size and int(stat.st_size) != int(entry.file_size):
                issues.append({"kind": "changed", "entry": entry,
                               "message": "文件大小已变化：%s" % entry.rel_path})
                continue
            if entry.fingerprint:
                try:
                    if _fp(path) != entry.fingerprint:
                        issues.append({"kind": "changed", "entry": entry,
                                       "message": "文件内容已变化：%s" % entry.rel_path})
                except Exception as exc:  # noqa: BLE001
                    issues.append({"kind": "changed", "entry": entry,
                                   "message": "无法校验文件：%s（%s）" % (entry.rel_path, exc)})
        return issues

    def scan_new_files(self) -> list:
        """返回磁盘上存在、但项目中还没有的图片文件名。"""
        from .imaging import list_images

        known = {e.rel_path for e in self.images}
        found = []
        for p in list_images(self.folder, out_dir=self.out_dir):
            rel = p.name
            if rel not in known:
                found.append(rel)
        return found


def build_entries(folder, out_dir=None, size_only: bool = True, progress=None) -> list:
    """扫描文件夹并构建图片记录（含指纹），供后台线程调用。"""
    from .imaging import fingerprint, list_images, read_image_info

    paths = list_images(folder, out_dir=out_dir)
    entries = []
    total = len(paths)
    for i, p in enumerate(paths):
        if progress is not None:
            progress(i, total, p.name)
        entry = ImageEntry(name=p.name, rel_path=p.name)
        try:
            stat = p.stat()
            entry.file_size = int(stat.st_size)
            entry.mtime = float(stat.st_mtime)
            entry.fingerprint = fingerprint(p)
            entry.width, entry.height = read_image_info(p)
        except Exception as exc:  # noqa: BLE001
            entry.status = ImageStatus.ERROR.value
            entry.error = str(exc)
        entries.append(entry)
    if progress is not None:
        progress(total, total, "")
    entries.sort(key=lambda e: natural_key(e.name))
    return entries
