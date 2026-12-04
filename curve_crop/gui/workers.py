"""后台线程：扫描文件夹、生成裁切框、加载图片、导出。"""
from __future__ import annotations

import traceback

from PySide6.QtCore import QThread, Signal

from ..exporter import build_tile
from ..imaging import ImageLoadError, load_image
from ..pipeline import export_entries
from ..planner import plan_image
from ..project import build_entries

__all__ = ["ScanWorker", "PlanWorker", "LoadImageWorker", "ExportWorker", "PreviewWorker"]


class ScanWorker(QThread):
    """扫描文件夹，建立图片清单（含尺寸与指纹）。"""

    progress = Signal(int, int, str)
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, folder, out_dir, parent=None):
        super().__init__(parent)
        self.folder = folder
        self.out_dir = out_dir

    def run(self):  # noqa: D102
        try:
            entries = build_entries(
                self.folder, out_dir=self.out_dir,
                progress=lambda i, t, n: self.progress.emit(int(i), int(t), str(n)),
            )
            self.finished_ok.emit(entries)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit("%s\n%s" % (exc, traceback.format_exc()))


class PlanWorker(QThread):
    """为一张图片上的曲线生成裁切框（耗时较长，放在后台线程）。"""

    progress = Signal(int, int)
    finished_ok = Signal(int, object)
    failed = Signal(int, str)

    def __init__(self, index, curves, width, height, box_size, allow_out_of_bounds=False, parent=None):
        super().__init__(parent)
        self.index = int(index)
        self.curves = list(curves)
        self.width = int(width)
        self.height = int(height)
        self.box_size = int(box_size)
        self.allow_out_of_bounds = bool(allow_out_of_bounds)

    def run(self):  # noqa: D102
        try:
            plan = plan_image(
                self.curves, self.width, self.height, size=self.box_size,
                allow_out_of_bounds=self.allow_out_of_bounds,
                progress=lambda i, t: self.progress.emit(int(i), int(t)),
            )
            self.finished_ok.emit(self.index, plan)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(self.index, "%s\n%s" % (exc, traceback.format_exc()))


class LoadImageWorker(QThread):
    """按需加载当前图片（只加载当前一张，不一次性载入全部原图）。"""

    loaded = Signal(int, object, str, object)   # token, ndarray|None, error, meta

    def __init__(self, token, path, parent=None):
        super().__init__(parent)
        self.token = int(token)
        self.path = str(path)

    def run(self):  # noqa: D102
        try:
            array = load_image(self.path)
            self.loaded.emit(self.token, array, "", None)
        except ImageLoadError as exc:
            self.loaded.emit(self.token, None, str(exc), None)
        except Exception as exc:  # noqa: BLE001
            self.loaded.emit(self.token, None, "%s\n%s" % (exc, traceback.format_exc()), None)


class PreviewWorker(QThread):
    """后台裁切缩略图（与导出一致使用 build_tile，不阻塞界面）。"""

    done = Signal(int, object)

    def __init__(self, token, image, jobs, size, parent=None):
        super().__init__(parent)
        self.token = int(token)
        self.image = image
        self.jobs = list(jobs)
        self.size = int(size)

    def run(self):  # noqa: D102
        tiles = []
        try:
            for job in self.jobs:
                tiles.append(build_tile(self.image, job.box.x0, job.box.y0, self.size))
        except Exception:  # noqa: BLE001
            tiles = []
        self.done.emit(self.token, tiles)


class ExportWorker(QThread):
    """批量导出小图。"""

    progress = Signal(int, int, str)
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, project, indices, overwrite, quality, parent=None):
        super().__init__(parent)
        self.project = project
        self.indices = list(indices)
        self.overwrite = bool(overwrite)
        self.quality = int(quality)

    def run(self):  # noqa: D102
        try:
            result = export_entries(
                self.project, self.indices, overwrite=self.overwrite, quality=self.quality,
                on_progress=lambda i, t, n: self.progress.emit(int(i), int(t), str(n)),
            )
            self.finished_ok.emit(result)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit("%s\n%s" % (exc, traceback.format_exc()))
